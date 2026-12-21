"""One evidence ledger for the API, timeline, comparison and reports."""
from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from hashlib import sha256

from .antigravity import body
from .context import _pairs, _read_text, _command
from .schema import execution_failed

CALLS = {'file_read','file_write','tool_call','shell','subagent'}


def outcome(event, failed):
    if event.status in ('cancelled','canceled'):
        return 'cancelled'
    if failed:
        return 'error'
    if event.status in ('ok','success','completed','succeeded','done'):
        return 'ok'
    if event.status in ('pending','running'):
        return 'running'
    if event.source != 'antigravity' and execution_failed(event.output) is False:
        return 'ok'
    return 'unknown'


def _read(call, result, single):
    args = call.input if isinstance(call.input, dict) else {}
    text = str(result.output)
    value = body(text) if result.source == 'antigravity' else text
    part = re.match(r'Partial read .*?Showing bytes (\d+)-(\d+)', value)
    lines = re.match(r'(?:Partial read \()?Showing lines (\d+)-(\d+)', value)
    span = None
    if part:
        span = ['bytes', int(part[1]), int(part[2])]
    elif 'ByteOffset' in args and isinstance(args['ByteOffset'], int):
        span = ['bytes', args['ByteOffset'], None]
    elif lines:
        span = ['lines', int(lines[1]), int(lines[2])]
    elif isinstance(args.get('StartLine'),int) and isinstance(args.get('EndLine'),int):
        span = ['lines', args['StartLine'], args['EndLine']]
    media = 'Showing binary file' in value[:150] or result.metadata.get('media')
    if media:
        return span, 'media', result.metadata.get('media_digest')
    if part or lines:
        value = value.partition('\n')[2]
    elif result.source != 'antigravity':
        value = result.output
    content = _read_text(value, shell=call.kind in ('shell','tool_call')) if single and 'truncated' not in text[:140].lower() else None
    return span, 'text', sha256(content.encode('utf8','replace')).digest() if content else None


def _classify(prev, now, write, start):
    if not prev:
        return 'first'
    oldspan, oldtype, oldhash, oldend = prev
    span, kind, digest, end = now
    if write and oldend < write[0] and write[1] < start:
        return 'post_write' if write[2] == 'ok' else 'unknown'
    if oldspan != span:
        if not oldspan or not span or oldspan[0] != span[0]:
            return 'unknown'
        unit, a, b = oldspan
        _, x, y = span
        if unit == 'bytes' and x == b:
            return 'byte_continuation'
        if (b is not None and b < x) or (y is not None and y < a):
            return 'distinct_' + unit
        return 'overlap' if b is not None and y is not None else 'unknown'
    if oldend >= start or oldtype != kind or not oldhash or not digest:
        return 'unknown'
    return ('same_' if digest == oldhash else 'changed_') + kind


def collect(events, failures):
    pairs = _pairs(events)
    counts, commands, kinds = Counter(), Counter(), Counter()
    accesses, calls, unmatched, notifications, api, retries = [], [], [], [], [], []
    previous, writes, last = {}, {}, {}
    sources = defaultdict(lambda: {'read':Counter(), 'write':Counter()})
    linked = set(pairs.values())
    launched = {(e.session_id,e.parent_id): i for i,e in enumerate(events) if e.metadata.get('launch') and e.parent_id}
    for i,e in enumerate(events):
        m = e.metadata
        if e.kind == 'prompt' or m.get('record_role') == 'compacted':
            last.pop(e.session_id,None)
        if e.kind == 'error' and m.get('antigravity_type') == 'ERROR_MESSAGE':
            api.append(i)
        if m.get('notification'):
            notifications.append(i)
        if e.kind == 'tool_result' and i not in linked and not (m.get('launch') and e.parent_id):
            unmatched.append(i)
        if e.kind not in CALLS:
            continue
        j = pairs.get(i,i)
        r = events[j]
        if j == i and m.get('record_role') == 'tool_call' or r.metadata.get('launch'):
            unmatched.append(i)
        state = outcome(r, j in failures or i in failures)
        name = e.tool or e.name or 'unknown'
        counts[name] += 1
        kinds[e.kind] += 1
        if e.kind == 'shell':
            commands[state] += 1
        item = dict(index=i, end=j, name=name, status=state, kind=e.kind,
                    launch=launched.get((e.session_id,e.parent_id)), raw=m.get('raw_index', i),
                    result_raw=r.metadata.get('raw_index',j) if j != i else None,
                    basis=r.metadata.get('match_basis'), exit_code=r.metadata.get('exit_code'))
        calls.append(item)
        key = json.dumps([name, e.input, e.path],sort_keys=True,ensure_ascii=False)
        prior = last.get(e.session_id)
        if state == 'error' and (e.input or e.path):
            if prior and prior[0] == key and prior[1] < i:
                retries.append([prior[2],i])
            last[e.session_id] = key,j,i
        else:
            last.pop(e.session_id,None)
        source = 'direct' if e.kind in ('file_read','file_write') else 'shell'
        args = e.input if isinstance(e.input,dict) else {}
        for mode in ('read','write'):
            paths = m.get('attempt_'+mode+'s',m.get(mode+'_paths',[]))
            if not paths and e.kind == 'file_'+mode and name.lower() in ('read_file','edit_file','write_file','read','edit','write'):
                paths = ['']
            for path in paths:
                k = (e.session_id,path)
                valid = path in m.get(mode+'_paths',[]) and state not in ('error','cancelled','running')
                access = dict(index=i, end=j, source=source, mode=mode, path=path,
                              status=state if source == 'direct' or state != 'ok' else 'unknown',
                              counted=valid, reason='unknown', time=r.ts if j != i and state != 'running' else e.ts)
                accesses.append(access)
                if not valid:
                    continue
                sources[source][mode][path] += 1
                if mode == 'write':
                    edits = args.get('Edits',args.get('edits'))
                    access['replacements'] = len(edits) if isinstance(edits,list) else int('Replacement' in args)
                    writes[k] = (i,j,access['status'])
                    continue
                now = (*_read(e,r,len(paths)==1), j)
                # Direct-tool comparisons stay independent of a coincident shell search.
                old = previous.get((source,k))
                access.update(interval=now[0], evidence=now[1], reason=_classify(old,now,writes.get(k),i))
                if old:
                    access['prior_end'] = old[-1]
                if writes.get(k):
                    access['write_index'] = writes[k][0]
                previous[source,k] = now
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
                tool_calls=len(calls), tool_results=sum(e.kind=='tool_result' for e in events)-len(notifications),
                notifications=len(notifications), notification_indices=notifications, calls=calls, call_kinds=dict(kinds),
                commands=cmd, api_indices=api, accesses=accesses, file_sources=files, unmatched=unmatched,
                retries=retries, tools=[dict(name=n,count=c) for n,c in counts.most_common()])


def usage(events):
    rows = []
    for i,e in enumerate(events):
        m = e.metadata
        if not (e.tokens_in or e.tokens_out or m.get('usage_role') or any(
                k in m for k in ('cached_input_tokens','cache_read_tokens','cache_write_tokens','unsplit_tokens'))):
            continue
        rows.append(dict(index=i, raw=m.get('raw_index',i), role=m.get('usage_role',m.get('record_role','usage')),
                         input=e.tokens_in, output=e.tokens_out, unsplit=m.get('unsplit_tokens',0),
                         read=m.get('cache_read_tokens',m.get('cached_input_tokens')), write=m.get('cache_write_tokens'),
                         missing=m.get('usage_missing',[])))
    def total(key):
        values = [r[key] for r in rows if isinstance(r[key],int)]
        return sum(values) if values else None
    result = dict(input_tokens=total('input') or 0, output_tokens=total('output') or 0,
                  unsplit_tokens=total('unsplit') or 0, cache_read_tokens=total('read'),
                  cache_write_tokens=total('write'), billable_tokens=None,
                  cached_input_tokens=sum(e.metadata.get('cached_input_tokens') or 0 for e in events))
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
    result['cache_relation'] = 'unverified' if fields else 'provider'
    return result, rows
