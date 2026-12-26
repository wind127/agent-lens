"""Account once per source record and preserve explicit per-provider cache fields."""


def usage_record(raw, head, seen, index):
    from .schema import _first, _number, _token_counts

    # A log cannot attest to its own replay checks.
    head.metadata.pop('billing_replay_checked', None)
    role = head.metadata.get("antigravity_type")
    if role in ("CHECKPOINT", "PLANNER_RESPONSE"):
        usage = raw["usage"] if isinstance(raw.get("usage"), dict) else raw
        uid = _first(raw, "response_id", "step_index", default=index)
        key = (head.session_id, role, str(uid))
        prior = seen.setdefault(key, {})
        head.metadata['reported_usage'] = {k: _number(usage[k]) for k in (
            'input_tokens','output_tokens','cache_read_tokens','cache_write_tokens') if usage.get(k) is not None}
        for name, value in zip(("tokens_in", "tokens_out"), _token_counts(raw)):
            setattr(head, name, max(0, value - prior.get(name, 0)))
            prior[name] = max(prior.get(name, 0), value)
        for name in ("cache_read_tokens", "cache_write_tokens"):
            if usage.get(name) is not None:
                value = _number(usage[name])
                head.metadata[name] = max(0, value - prior.get(name, 0))
                prior[name] = max(prior.get(name, 0), value)
        head.metadata["usage_role"] = role
        head.metadata["usage_missing"] = [k for k in ("input_tokens","output_tokens","cache_read_tokens") if usage.get(k) is None]
        return

    # Codex reconciles thread totals and legacy snapshots inside _CodexUsage.
    # These formats report a message, request or step, possibly in fragments.
    source = head.source
    if raw.get('kind') == head.kind and (raw.get('response_id') or head.metadata.get('response_id')):
        # Repeated normalized records can carry the same response identity.
        uid = str(raw.get('response_id') or head.metadata['response_id'])
        prior = seen.setdefault((head.session_id, source, 'response', uid), {})
        head.metadata['usage_basis'] = 'replay' if prior else 'response'
        original = prior.setdefault('event', head)
        if head.metadata.get('usage_missing'):
            original.metadata['usage_missing'] = head.metadata['usage_missing']
        if original is not head and 'billing' in head.metadata:
            # A conflicting replay can arrive in a later turn. Invalidate the
            # original there too, without exposing the response identifier.
            from .billing import _same_bill
            if _same_bill(original, head):
                head.metadata['billing_replay_checked'] = True
            else:
                original.metadata['billing_conflict'] = True

        def difference(key, value):
            old = prior.get(key, 0)
            prior[key] = max(old, _number(value))
            return prior[key] - old
        head.tokens_in = difference('tokens_in', head.tokens_in)
        head.tokens_out = difference('tokens_out', head.tokens_out)
        for key in ('cache_read_tokens', 'cache_write_tokens', 'cached_input_tokens', 'unsplit_tokens'):
            if key in head.metadata:
                head.metadata[key] = difference(key, head.metadata[key])
        return
    if source in ('claude_code','cursor'):
        msg = raw.get('message') if isinstance(raw.get('message'),dict) else raw
        if source == 'claude_code' and raw.get('type') != 'assistant':
            return
        usage = msg.get('usage')
        uid = msg.get('id') or raw.get('requestId')
    elif source == 'opencode' and head.metadata.get('opencode_kind') in ('step-finish','assistant-done'):
        usage = raw.get('tokens') or raw.get('usage') or raw
        uid = raw.get('partID') or raw.get('part_id') or raw.get('response_id')
    elif source == 'cline' and head.name == 'API request':
        usage = head.input
        uid = raw.get('requestId') or raw.get('request_id')
    else:
        return
    if not isinstance(usage,dict):
        return
    prior = seen.setdefault((head.session_id, source, str(uid or ('row',index))), {})
    def increment(field, value):
        value = _number(value)
        old = prior.get(field,0)
        prior[field] = max(old,value)
        return max(0,value-old)

    tin,tout = _token_counts(usage)
    if source == 'opencode':
        tin,tout = usage.get('input',tin),usage.get('output',tout)
    elif source == 'cline':
        tin,tout = usage.get('tokensIn',tin),usage.get('tokensOut',tout)
    if source != 'claude_code':  # Claude already distributes message deltas across its content blocks.
        head.tokens_in = increment('in',tin)
        head.tokens_out = increment('out',tout)
    cache = usage.get('cache') if isinstance(usage.get('cache'),dict) else {}
    for mode, field in (('read','cache_read_input_tokens'),('write','cache_creation_input_tokens')):
        key = 'cache_'+mode+'_tokens'
        value = _first(usage,field,key,'cache'+mode.title()+'s',default=cache.get(mode))
        if value is not None:
            head.metadata[key] = increment(key,value)
