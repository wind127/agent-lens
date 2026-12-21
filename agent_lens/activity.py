"""Only combine intervals with observed boundaries. Retain uncertainty and chronology."""
from collections import Counter, defaultdict
import ntpath
import re

from .context import _command
from .replay import _timestamp_ms as ms


def activity(events, ledger):
    phases, intervals, sessions, totals = [], [], defaultdict(list), Counter()
    totals.update(span_ms=0, tool_ms=0, turn_gap_ms=0, retry_gap_ms=0, unknown_ms=0)
    for i,event in enumerate(events):
        sessions[event.session_id].append(i)
    for sid, indices in sessions.items():
        observed = [(i,ms(events[i].ts)) for i in indices if ms(events[i].ts) is not None]
        boundaries = []
        phase = None
        for i in indices:
            e = events[i]
            reason = ('turn' if e.kind == 'prompt' else 'checkpoint' if e.metadata.get('record_role') == 'compacted'
                      else 'plan_update' if e.tool == 'update_steps' else '')
            if not phase or reason:
                phase = dict(reason=reason or 'start', index=i, indices=[])
                phases.append(phase)
            phase['indices'].append(i)
        if not observed:
            continue
        def add(kind, start, end, a, b):
            if start is not None and end is not None and end >= start:
                intervals.append(dict(kind=kind, start=a, end=b, ms=end-start))
                boundaries.extend([(start,kind,1),(end,kind,-1)])
        for c in ledger['calls']:
            a,b = c['index'],c['end']
            r = events[b]
            if events[a].session_id == sid and r.metadata.get('measured'):
                add('tool',ms(events[a].ts),ms(r.ts),a,b)
        for (a,start),(b,end) in zip(observed, observed[1:]):
            if events[b].kind == 'prompt' and events[a].kind == 'assistant':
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
    for pos,c in enumerate(ledger['calls']):
        if c['status'] != 'error':
            continue
        i,j = c['index'], c['end']
        source = events[i]
        output = str(events[j].output)
        error = _ERROR.search(output)
        record = dict(index=i,end=j,state='unknown',reason=error[1] if error else 'failed')
        history.append(record)
        cmd = _command(source)
        if not cmd:
            continue
        missing = _MISSING.search(output)
        original = {ntpath.normcase(p) for p in _PATH.findall(cmd)}
        for next_call in ledger['calls'][pos+1:]:
            a,b = next_call['index'],next_call['end']
            if a <= j or events[a].session_id != source.session_id:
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
