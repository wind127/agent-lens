"""One evidence ledger for the API, timeline, comparison and reports."""
from __future__ import annotations

import json
import re
from collections import Counter, defaultdict

from .activity import result_time
from .antigravity import body
from .boundaries import CALLS, checkpoint, correlate, delimit, failure_kind, scope, task_groups, test_runs
from .context import _digest, _read_text
from .file_access import _path
from .replay import _timestamp_ms
from .schema import execution_failed


def outcome(event, failed):
    if event.status in ('cancelled','canceled'):
        return 'cancelled'
    if failed:
        return 'error'
    if isinstance(event.output, str) and re.match(
            r'(?i)^\s*(?:(?:chunk id|wall time):[^\n]*\n)*(?:script running with cell id|process running with session id)\s+\d+',
            event.output):
        return 'running'
    if event.status in ('ok','success','completed','succeeded','done'):
        return 'ok'
    if event.status in ('pending','running'):
        return 'running'
    if event.source != 'antigravity' and execution_failed(event.output) is False:
        return 'ok'
    return 'unknown'


_TRUNCATED = re.compile(r'\btruncated\b|output limit exceeded|omitted \d+ lines|已截断|输出省略', re.I)


def returned_before(events, source, end, index):
    """Require the result before the dependent operation, including timed inline calls."""
    if source > end or end >= index:
        return False
    call, result = events[source], events[end]
    start, next_start = _timestamp_ms(call.ts), _timestamp_ms(events[index].ts)
    finish = result_time(call, result)
    if start is not None and finish is not None and finish < start:
        return False
    return next_start is None or all(t is None or t <= next_start for t in (start, finish))


def _read(call, result, single):
    args = call.input if isinstance(call.input, dict) else {}
    text = str(result.output)
    value = body(text) if result.source == 'antigravity' else text
    part = re.match(r'Partial read .*?Showing bytes (\d{1,16})-(\d{1,16})', value)
    lines = re.match(r'(?:Partial read \()?Showing lines (\d{1,16})-(\d{1,16})', value)
    span = None
    if part:
        span = ['bytes', int(part[1]), int(part[2])]
    elif isinstance(args.get('ByteOffset'), int):
        span = ['bytes', args['ByteOffset'], None]
    elif lines:
        span = ['lines', int(lines[1]), int(lines[2])]
    elif isinstance(args.get('StartLine'), int) and isinstance(args.get('EndLine'), int):
        span = ['lines', args['StartLine'], args['EndLine']]
    elif isinstance(args.get('offset'), int) and isinstance(args.get('limit'), int):
        span = ['lines', args['offset'], args['offset']+args['limit']-1]
    if span and (span[1] < 0 or (span[2] is not None and span[2] < span[1])):
        span = None
    media = 'Showing binary file' in value[:150] or result.metadata.get('media')
    if media:
        return span, 'media', result.metadata.get('media_digest') if single else None
    if part or lines:
        value = value.partition('\n')[2]
    elif result.source != 'antigravity':
        value = result.output
    if not single or call.metadata.get('truncated') or result.metadata.get('truncated') or _TRUNCATED.search(text):
        return span, 'text', None
    return span, 'text', _read_text(value, shell=call.kind in ('shell','tool_call'))


def _common(old, new, unit, a, b, x, y):
    """Never apportion a mixed result or extrapolate from requested ranges."""
    if not old or not new:
        return None
    if unit == 'lines':
        left, right = old.splitlines(True), new.splitlines(True)
        if len(left) != b-a+1 or len(right) != y-x+1:
            return None
        return ''.join(left[j-a] for j in range(max(a,x),min(b,y)+1) if left[j-a] == right[j-x]) or None
    left, right = old.encode('utf8','replace'), new.encode('utf8','replace')
    if len(left) != b-a or len(right) != y-x:
        return None
    lo, hi = max(a,x), min(b,y)
    first, second = left[lo-a:hi-a], right[lo-x:hi-x]
    return first if first == second and first else None


def _classify(prev, now, write):
    row, kind, content, request = now
    if not prev:
        return 'first', None
    old, oldtype, original, prior_request = prev
    start, oldend = row['index'], old['end']
    if oldend >= start or oldtype != kind:
        return 'unknown', None
    if write and write['index'] >= old['index']:
        if oldend < write['index'] and write['end'] < start and write['status'] == 'ok':
            return 'post_write', None
        return 'unknown', None
    oldspan, span = old['interval'], row['interval']
    if oldspan != span:
        if not oldspan or not span or oldspan[0] != span[0]:
            return 'unknown', None
        unit, a, b = oldspan
        _, x, y = span
        if unit == 'bytes' and x == b:
            return 'byte_continuation', None
        if (b is not None and b < x) or (y is not None and y < a):
            return 'distinct_' + unit, None
        if b is not None and y is not None and kind == 'text':
            return 'overlap', _common(original, content, unit, a, b, x, y)
        return 'unknown', None
    if not original or not content or (not span and request != prior_request):
        return 'unknown', None
    if content == original:
        return 'same_' + kind, content if kind == 'text' else None
    return 'changed_' + kind, None


def _file_returns(event, result, ops):
    """Accept only explicit complete file results. Never split stdout or use list order."""
    output = result.output
    if not isinstance(output, dict) or 'files' not in output:
        return None
    files = output['files']
    args = event.input
    if (event.kind != 'file_read' or not isinstance(args, dict)
            or set(args) - {'paths', 'workdir', 'cwd'} or not isinstance(args.get('paths'), list)
            or len(args['paths']) != len(ops) or not isinstance(files, list) or len(files) != len(ops) or not files
            or result.status != 'ok' or result.metadata.get('truncated') or output.get('truncated')
            or event.metadata.get('truncated') or output.get('error')
            or set(output) - {'files', 'status', 'complete', 'truncated', 'error'}
            or output.get('status', 'ok') != 'ok' or output.get('complete', True) is not True
            or any(op['mode'] != 'read' or not op.get('path') or op.get('conditional') for op in ops)):
        return {}
    paths = {op['path'] for op in ops}
    if len(paths) != len(ops):
        return {}
    # Preserve the session directory already resolved by annotate_file_access.
    # Match by explicit name, accepting the request spelling or its resolved path.
    names = {_path(name, ''): op['path'] for name, op in zip(args['paths'], ops)}
    if '' in names or len(names) != len(paths):
        return {}
    contents = {}
    for item in files:
        if (not isinstance(item, dict) or item.get('complete') is not True or item.get('truncated')
                or set(item) - {'path', 'content', 'complete', 'truncated', 'status', 'error'}
                or item.get('status', 'ok') != 'ok' or item.get('error')):
            return {}
        name = _path(item.get('path'), '')
        path = names.get(name, name)
        text = item.get('content')
        if (not path or path not in paths or path in contents or not isinstance(text, str)
                or not text.strip() or _TRUNCATED.search(text)):
            return {}
        contents[path] = text
    return contents


def _compare(accesses, events, failed, turns):
    previous, writes, last_edit, last_failure, compacted = {}, {}, {}, {}, {}
    batches = defaultdict(list)
    last_call, contents = None, None
    cursor = 0
    for row in accesses:
        i, j = row['index'], row['end']
        event = events[i]
        session = event.session_id
        k = session, row['path']
        while cursor <= i:
            e = events[cursor]
            if checkpoint(e):
                compacted[scope(e)] = cursor
            if cursor in failed:
                last_failure[scope(e)] = cursor
            cursor += 1
        if row['mode'] == 'write':
            last_edit[session] = i
            if row['path']:
                writes[k] = row
            continue
        if not row['counted']:
            continue
        ops = event.metadata.get('operations', ())
        if last_call != i:
            last_call, contents = i, _file_returns(event, events[j], ops)
        if contents is not None:
            span, kind, content = None, 'text', contents.get(row['path'])
            request = ('whole_file', row['path'])
            row['attributed'] = content is not None
            if len(ops) > 1:
                batches[i].append(row)
        else:
            span, kind, content = _read(event, events[j], len(ops) == 1 and not row['tags'])
            request = _digest([event.kind, event.tool, event.input])
        row.update(interval=span, evidence=kind, comparable_return=bool(content))
        old = previous.get(k)
        now = row, kind, content, request
        reason, shared = _classify(old, now, writes.get(k))
        row['reason'] = reason
        if k in writes:
            row['write_index'] = writes[k]['index']
        if old:
            other = old[0]
            row.update(previous=other['index'], prior_end=other['end'], previous_order=other['order'])
            tags = row['tags']
            if row['turn'] != other['turn']:
                tags.append('different_turn')
            if turns[i]['recheck']:
                tags.append('requested_review')
            if last_edit.get(session, -1) >= other['index']:
                tags.append('edit')
            if last_failure.get(scope(event), -1) >= other['index']:
                tags.append('recovery')
            if compacted.get(scope(event), -1) >= other['index']:
                tags.append('context_restore')
            if not returned_before(events, other['index'], other['end'], i):
                tags.append('concurrent')
            if shared:
                if reason == 'overlap':
                    tags.append('partial')
                row['duplicate_bytes'] = len(shared if isinstance(shared, bytes) else shared.encode('utf8','replace'))
                row['duplicate_chars'] = len(shared) if isinstance(shared, str) else None
                row['candidate'] = not tags
        previous[k] = now
    # The call is only reusable if every item is. Per-file duplicate bytes remain observable.
    for rows in batches.values():
        if not all(row['candidate'] for row in rows):
            for row in rows:
                if row['candidate']:
                    row['candidate'] = False
                    row['tags'].append('mixed_batch')


def _repeat_failures(events, calls, tests):
    """Same target within a turn, even across intervening reads. Scoring keeps its
    stricter consecutive-identical-request metric separately in retries."""
    checks = defaultdict(list)
    for test in tests:
        checks[test['index']].append(test)
    history, pairs = defaultdict(dict), []
    for call in calls:
        i = call['index']
        event = events[i]
        seen = history[call['turn']]
        if any(op['mode'] == 'write' for op in event.metadata.get('operations', ())):
            seen.clear()
        if len(checks[i]) == 1 and checks[i][0]['target'] and checks[i][0]['status'] in ('ok', 'error'):
            key = checks[i][0]['target']
        elif event.input or event.path:
            key = _digest([event.kind, call['name'], event.path, event.input])
        else:
            continue
        if call['status'] == 'ok':
            seen.pop(key, None)
        elif call['status'] == 'error':
            previous = seen.get(key)
            if previous and previous['end'] < i and previous['failure_kind'] == call['failure_kind']:
                pairs.append([previous['index'], i])
            seen[key] = call
    return pairs


def collect(events, failures):
    pairs, replicas = correlate(events)
    groups, turns = task_groups(events, pairs, replicas)
    counts, commands, kinds = Counter(), Counter(), Counter()
    accesses, calls, unmatched, notifications, api, retries, tests = [], [], [], [], [], [], []
    last = {}
    sources = defaultdict(lambda: {'read': Counter(), 'write': Counter()})
    linked = set(pairs.values())
    launched = {(scope(e), e.parent_id): i for i,e in enumerate(events)
                if e.metadata.get('launch') and e.parent_id and i not in replicas}
    errors = set(failures)
    for i,e in enumerate(events):
        if i in replicas:
            continue
        m = e.metadata
        if e.kind == 'error' and m.get('antigravity_type') == 'ERROR_MESSAGE':
            api.append(i)
        if m.get('notification'):
            notifications.append(i)
        if (e.kind == 'tool_result' and i not in linked and not (m.get('launch') and e.parent_id)
                and m.get('record_role') != 'task_complete'):
            unmatched.append(i)
        if e.kind not in CALLS or (i in linked and m.get('record_role') == 'patch_apply_end'):
            continue
        j = pairs.get(i,i)
        r = events[j]
        missing = (j == i and not e.output and (e.parent_id or
                   m.get('record_role') in ('tool_call', 'function_call', 'custom_tool_call'))) or r.metadata.get('launch')
        if missing:
            unmatched.append(i)
        state = outcome(r, j in failures or i in failures)
        if missing and state == 'ok':
            state = 'unknown'
        name = e.tool or e.name or 'unknown'
        counts[name] += 1
        kinds[e.kind] += 1
        tid = turns[i]['id']
        item = dict(index=i, end=j, name=name, status=state, kind=e.kind, turn=tid,
                    launch=launched.get((scope(e),e.parent_id)), raw=m.get('raw_index', i),
                    result_raw=r.metadata.get('raw_index',j) if j != i else None,
                    basis=r.metadata.get('match_basis'), exit_code=r.metadata.get('exit_code'))
        undispatched = state == 'cancelled' and any(
            record.metadata.get('cancelled_before_dispatch') is True for record in (e, r))
        if undispatched:
            item['cancelled_before_dispatch'] = True
        checks = [] if undispatched else test_runs(e, r, item)
        tests.extend(checks)
        if any(check['status'] == 'error' for check in checks):
            state = item['status'] = 'error'
            errors.add(j)
        item['failure_kind'] = failure_kind(e, r, state, checks, missing)
        calls.append(item)
        if e.kind == 'shell':
            commands[state] += 1
        prior = last.get(tid)
        if state == 'error' and (e.input or e.path):
            key = _digest([name, e.input, e.path])
            if prior and prior[0] == key and prior[1] < i:
                retries.append([prior[2],i])
            last[tid] = key,j,i
        else:
            last.pop(tid,None)
        if undispatched:
            continue
        source = 'direct' if e.kind in ('file_read','file_write') else 'shell'
        args = e.input if isinstance(e.input,dict) else {}
        for op in m.get('operations', ()):
            mode = op['mode']
            if mode not in ('read', 'write'):
                continue
            path = op['path']
            # Compound commands can have a later failure. Preserve independent
            # earlier targets as inferences only, never as confirmed outputs.
            before_failure = any(t['status'] == 'error' and t['order'] is not None and
                                 op['order'] is not None and op['order'] < t['order'] for t in checks)
            valid = bool(path and ((path in m.get(mode+'_paths', []) and state not in
                                   ('error','cancelled','running')) or before_failure))
            access = dict(index=i, end=j, source=source, mode=mode, path=path,
                          status='unknown' if before_failure or (source=='shell' and state=='ok') else state,
                          counted=valid, reason='unknown', time=r.ts if j != i and state != 'running' else e.ts,
                          order=op['order'], turn=tid, tags=['conditional'] if op.get('conditional') else [],
                          previous=None, candidate=False, duplicate_bytes=None)
            accesses.append(access)
            if not valid:
                continue
            sources[source][mode][path] += 1
            if mode == 'write':
                edits = args.get('Edits',args.get('edits'))
                access['replacements'] = len(edits) if isinstance(edits,list) else int('Replacement' in args)
    _compare(accesses, events, errors, turns)
    delimit(events, groups, calls, tests, accesses)
    resolved = commands['ok'] + commands['error']
    cmd = {k:commands[k] for k in ('ok','error','cancelled','running','unknown')}
    cmd.update(total=sum(commands.values()), denominator=resolved, success_rate=commands['ok']/resolved if resolved else None)
    files = {}
    for source in ('direct','shell'):
        reads, writes = sources[source].values()
        files[source] = dict(reads=sum(reads.values()), read_paths=len(reads), writes=sum(writes.values()),
                             write_paths=len(writes), paths=len(reads.keys() | writes.keys()),
                             reasons=dict(Counter(a['reason'] for a in accesses if a['source']==source and a['mode']=='read' and a['counted'])))
    return dict(raw_records=len({e.metadata.get('raw_index',i) for i,e in enumerate(events)}),
                tool_calls=len(calls), tool_results=sum(e.kind=='tool_result' and i not in replicas
                          and not e.metadata.get('notification') for i,e in enumerate(events)),
                notifications=len(notifications), notification_indices=notifications, calls=calls, call_kinds=dict(kinds),
                commands=cmd, api_indices=api, accesses=accesses, file_sources=files, unmatched=unmatched,
                turns=groups, tests=tests, replicas=replicas, retries=retries,
                repeated_failures=_repeat_failures(events, calls, tests),
                tools=[dict(name=n,count=c) for n,c in counts.most_common()])


def usage(events, replicas=()):
    rows = []
    originals = {}
    cached_input = 0
    for i,e in enumerate(events):
        m = e.metadata
        if not (e.tokens_in or e.tokens_out or m.get('usage_role') or m.get('usage_basis') or any(
                k in m for k in ('cached_input_tokens','cache_read_tokens','cache_write_tokens','unsplit_tokens'))):
            continue
        row = dict(index=i, raw=m.get('raw_index',i), role=m.get('usage_role',m.get('record_role','usage')),
                   basis=m.get('usage_basis','record'), input=e.tokens_in, output=e.tokens_out,
                   unsplit=m.get('unsplit_tokens',0), read=m.get('cache_read_tokens',m.get('cached_input_tokens')),
                   write=m.get('cache_write_tokens'), missing=m.get('usage_missing',[]))
        if i in replicas:
            # Tool payloads can be replicas while the same response's counters
            # are still growing. usage_record has already computed the delta.
            if (m.get('usage_basis') != 'replay' or m.get('billing_replay_checked') is not True
                    or not isinstance(replicas, dict)):
                continue
            original = originals.get(replicas[i])
            if not original:
                continue
            added = [k for k in ('input','output','unsplit','read','write') if type(row[k]) is int and row[k] > 0]
            if not added:
                continue
            for key in added:
                original[key] = (original[key] or 0) + row[key]
            original.setdefault('increments', []).append(i)
        else:
            rows.append(row)
            if row['basis'] in ('response','replay'):
                originals[i] = row
        cached_input += m.get('cached_input_tokens') or 0
    def total(key):
        values = [r[key] for r in rows if isinstance(r[key],int)]
        return sum(values) if values else None
    result = dict(input_tokens=total('input') or 0, output_tokens=total('output') or 0,
                  unsplit_tokens=total('unsplit') or 0, cache_read_tokens=total('read'),
                  cache_write_tokens=total('write'), billable_tokens=None,
                  cached_input_tokens=cached_input)
    for role in ('CHECKPOINT','PLANNER_RESPONSE'):
        group = [r for r in rows if r['role']==role]
        if group:
            result[role.lower()+'_tokens'] = sum(r['input']+r['output'] for r in group)
    fields = [e.metadata['reported_usage'] for e in events if 'reported_usage' in e.metadata]
    if fields:
        result['cached_input_tokens'] = None
        result['antigravity_fields'] = {k: sum(f[k] for f in fields if k in f)
                                        for k in ('input_tokens','output_tokens','cache_read_tokens','cache_write_tokens')
                                        if any(k in f for f in fields)}
        result['antigravity_records'] = len(fields)
    unknown = any(events[r['index']].source not in ('codex','claude_code') and
                  (r['read'] is not None or r['write'] is not None) for r in rows)
    result['cache_relation'] = 'unverified' if fields or unknown else 'provider'
    result['ambiguous_indices'] = [r['index'] for r in rows if r['basis']=='older_or_reset']
    return result, rows
