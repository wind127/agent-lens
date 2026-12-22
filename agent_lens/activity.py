"""Only combine intervals with observed boundaries. Retain uncertainty and chronology."""
from collections import Counter, defaultdict
import ntpath
import re

from .context import _command
from .boundaries import checkpoint
from .replay import _timestamp_ms as ms


def activity(events, ledger):
    phases, intervals, sessions, totals = [], [], defaultdict(list), Counter()
    totals.update(span_ms=0, tool_ms=0, turn_gap_ms=0, retry_gap_ms=0, unknown_ms=0)
    for i,event in enumerate(events):
        sessions[event.session_id].append(i)
    starts = {t['indices'][0] for t in ledger['turns'] if not t['fragment'] and t['indices']}
    for sid, indices in sessions.items():
        observed = [(i,ms(events[i].ts)) for i in indices if ms(events[i].ts) is not None]
        boundaries = []
        phase = None
        for i in indices:
            e = events[i]
            reason = ('turn' if i in starts else 'checkpoint' if checkpoint(e)
                      else 'plan_update' if e.tool == 'update_steps' else '')
            if not phase or reason:
                phase = dict(reason=reason or 'start', index=i, indices=[])
                phases.append(phase)
            phase['indices'].append(i)
        if not observed:
            continue
        def add(kind, start, end, a, b, basis='observed'):
            if start is not None and end is not None and end >= start:
                intervals.append(dict(kind=kind, start=a, end=b, ms=end-start, basis=basis))
                boundaries.extend([(start,kind,1),(end,kind,-1)])
        for c in ledger['calls']:
            a,b = c['index'],c['end']
            r = events[b]
            call = events[a]
            if call.session_id != sid or a == b:
                continue
            start, end = ms(call.ts), ms(r.ts)
            if start is None or end is None or end < start:
                continue
            if r.metadata.get('measured'):
                basis = 'measured'
            elif (call.source != 'antigravity' and call.parent_id and call.parent_id == r.parent_id
                  and c['status'] in ('ok', 'error') and c['launch'] is None and end > start
                  and not r.metadata.get('notification') and call.kind != 'subagent'):
                # Wall time from invocation to the paired response, including
                # scheduling and transport. Never claim process CPU time.
                basis = 'paired'
            else:
                continue
            c['timing_basis'] = basis
            add('tool', start, end, a, b, basis)
        for (a,start),(b,end) in zip(observed, observed[1:]):
            if b in starts and events[a].kind == 'assistant':
                add('turn_gap',start,end,a,b)
            elif a in ledger['api_indices'] and (b in ledger['api_indices'] or
                                                 events[b].metadata.get('antigravity_type')=='PLANNER_RESPONSE'):
                planned = ms(events[b].metadata.get('planned_at'))
                add('retry_gap',start,planned if planned is not None else end,a,b)
        first,last = min(t for _,t in observed), max(t for _,t in observed)
        totals['span_ms'] += last - first
        prev, active = first, Counter()
        for instant,kind,delta in sorted(boundaries+[(last,'unknown',0)]):
            category = next((k for k in ('tool','turn_gap','retry_gap') if active[k]),'unknown')
            totals[category+'_ms'] += instant - prev
            prev = instant
            active[kind] += delta
    return dict(activity=dict(totals), intervals=intervals, phases=phases)


_PATH = re.compile(r"""(?:\bPath|\bopen)\(\s*r?["']([^'"\r\n]+)["']""")
_MISSING = re.compile(r"""FileNotFoundError:[^\r\n]*?: ['"]([^'"\r\n]+)['"]""")
_ERROR = re.compile(r'(?m)^\s*(\w+(?:Error|Exception)):')


def recovery(events, ledger):
    history = []
    tests = defaultdict(list)
    for check in ledger['tests']:
        tests[check['index']].append(check)
    for pos,c in enumerate(ledger['calls']):
        if c['status'] != 'error':
            continue
        i,j = c['index'], c['end']
        source = events[i]
        output = str(events[j].output)
        error = _ERROR.search(output)
        record = dict(index=i,end=j,state='unknown',reason=error[1] if error else 'failed')
        history.append(record)
        if tests[i]:
            failed = [t for t in tests[i] if t['status'] == 'error' and t['target']]
            if len(failed) != 1:
                continue
            record['reason'] = 'test'
            target = failed[0]['target']
            for follow in ledger['tests']:
                if (follow['index'] <= j or follow['turn'] != c['turn'] or follow['target'] != target
                        or follow['status'] not in ('ok', 'error')):
                    continue
                if (follow['status'] == 'ok' and failed[0]['count'] and
                        (follow['count'] or 0) < failed[0]['count']):
                    continue
                record.update(fix=follow['index'], verification=follow['end'], basis='same_test', target=target)
                if follow['status'] == 'ok':
                    record['state'] = 'recovered'
                    break
                record['state'] = 'unresolved'
            continue
        cmd = _command(source)
        if not cmd:
            continue
        missing = _MISSING.search(output)
        original = {ntpath.normcase(p) for p in _PATH.findall(cmd)}
        for next_call in ledger['calls'][pos+1:]:
            a,b = next_call['index'],next_call['end']
            if a <= j or next_call['turn'] != c['turn'] or tests[a]:
                continue
            check = _command(events[a])
            if not check:
                continue
            same = check == cmd
            correction = False
            if missing:
                target = ntpath.normcase(missing[1].replace('\\\\','\\'))
                candidates = {ntpath.normcase(p) for p in _PATH.findall(check)}
                correction = target in original and any(p != target and ntpath.basename(p)==ntpath.basename(target)
                                                        for p in candidates)
            if not (same or correction):
                continue
            state = next_call['status']
            record.update(fix=a, verification=b, basis='path_change' if correction else 'same_command')
            if state == 'error':
                record['state'] = 'unresolved'
            elif state == 'ok' and (same or re.search(r'Command output:\s*(?!</)\S',str(events[b].output))):
                record['state'] = 'recovered'
                break
    return history
