"""Only combine intervals with observed boundaries. Retain uncertainty and chronology."""
from collections import Counter, defaultdict
import ntpath
import re

from .context import _command
from .boundaries import checkpoint, runner_text, single_summary
from .replay import _timestamp_ms as ms
from .schema import execution_failed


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


def _wrapper_only(event, output, checks):
    """A successful script may have printed only stdout, omitting the command's exit."""
    first = output[0] if isinstance(output, list) and output else output
    if isinstance(first, dict):
        first = first.get('text')
    wrapped = (isinstance(first, str) and re.match(r'(?i)^\s*Script completed\b', first)
               or event.source == 'codex' and (event.tool or event.name).lower() in ('exec', 'functions.exec'))
    if not wrapped or execution_failed(output) is False:
        return False
    return not (len(checks) == 1 and checks[0]['basis'] == 'runner' and checks[0]['status'] == 'ok'
                and checks[0]['count'] and single_summary(runner_text(output)))


def _command_scope(event):
    args = event.input
    if isinstance(args, dict):
        return args.get('workdir') or args.get('cwd') or ''
    # A literal nested command drops the wrapper's working directory. Require
    # the same script when it sets one instead of guessing the JS expression.
    if isinstance(args, str) and (event.tool or event.name).lower() in ('exec', 'functions.exec'):
        if re.search(r'\b(?:workdir|cwd)\b', args):
            return args
    return ''


def recovery(events, ledger):
    if not any(c['status'] == 'error' for c in ledger['calls']):
        return []
    history = []
    tests = defaultdict(list)
    for check in ledger['tests']:
        tests[check['index']].append(check)
    # A later success is context only until the original target is matched.
    successes, latest = set(), defaultdict(dict)
    for call in ledger['calls']:
        if call['status'] != 'ok':
            continue
        i = call['index']
        if _wrapper_only(events[i], events[call['end']].output, tests.get(i, ())):
            latest[call['turn']]['wrapper_only'] = i
        else:
            latest[call['turn']]['other_success'] = i
            successes.add(i)
    for pos,c in enumerate(ledger['calls']):
        if c['status'] != 'error':
            continue
        i,j = c['index'], c['end']
        source = events[i]
        output = str(events[j].output)
        error = _ERROR.search(output)
        later = latest[c['turn']]
        evidence = next((k for k in ('other_success', 'wrapper_only') if later.get(k, -1) > j), 'none')
        record = dict(index=i,end=j,state='unknown',reason=error[1] if error else 'failed',
                      recovery_evidence=evidence)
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
                if follow['status'] == 'ok' and (follow['index'] not in successes or
                        (follow['count'] or 0) < (failed[0]['count'] or 0)):
                    continue
                record.update(fix=follow['index'], verification=follow['end'], basis='same_test', target=target)
                if follow['status'] == 'ok':
                    record.update(state='recovered', recovery_evidence='confirmed')
                    break
                record['state'] = 'unresolved'
            continue
        cmd = _command(source)
        if not cmd:
            continue
        directory = _command_scope(source)
        missing = _MISSING.search(output)
        original = {ntpath.normcase(p) for p in _PATH.findall(cmd)}
        for next_call in ledger['calls'][pos+1:]:
            a,b = next_call['index'],next_call['end']
            if a <= j or next_call['turn'] != c['turn'] or tests[a]:
                continue
            check = _command(events[a])
            if not check:
                continue
            same = check == cmd and directory == _command_scope(events[a])
            correction = False
            if missing:
                target = ntpath.normcase(missing[1].replace('\\\\','\\'))
                candidates = {ntpath.normcase(p) for p in _PATH.findall(check)}
                correction = target in original and any(p != target and ntpath.basename(p)==ntpath.basename(target)
                                                        for p in candidates)
            if not (same or correction):
                continue
            state = next_call['status']
            if state == 'ok' and a not in successes:
                continue
            record.update(fix=a, verification=b, basis='path_change' if correction else 'same_command')
            if state == 'error':
                record['state'] = 'unresolved'
            elif state == 'ok' and (same or re.search(r'Command output:\s*(?!</)\S',str(events[b].output))):
                record.update(state='recovered', recovery_evidence='confirmed')
                break
    return history
