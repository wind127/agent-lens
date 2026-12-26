"""Only combine intervals with observed boundaries. Retain uncertainty and chronology."""
from collections import Counter, defaultdict
import ntpath
import re

from .context import _command
from .boundaries import CALLS, checkpoint, runner_text, scope, single_summary
from .replay import _timestamp_ms as ms
from .schema import execution_failed


def inline_start(event):
    """Native adapters need a documented start to place a duration on the clock."""
    basis = event.metadata.get('time_basis')
    return (basis == 'start' if basis is not None else
            event.source not in ('codex', 'antigravity', 'claude_code', 'cursor', 'opencode', 'cline'))


def result_time(call, result):
    """Use a paired result timestamp or a duration anchored to a known start."""
    end = ms(result.ts)
    if result is not call and end is not None:
        return end
    elapsed = call.duration_ms or result.duration_ms
    if call.kind in CALLS and elapsed > 0 and (result is not call or inline_start(call)):
        start = ms(call.ts)
        if start is not None:
            return start + elapsed
    return end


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
            if call.session_id != sid or a == b or c.get('cancelled_before_dispatch'):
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


def _command_scope(event, root):
    args = event.input
    directory = ''
    if isinstance(args, dict):
        directory = args.get('workdir') or args.get('cwd') or ''
        args = args.get('CommandLine') or args.get('command') or args.get('cmd') or args.get('shell_command')
    # Joining arguments with spaces can collapse distinct targets.
    if isinstance(args, list):
        return root, directory, args
    # A literal nested command drops the wrapper's working directory. Require
    # the same script when it sets one instead of guessing the JS expression.
    if isinstance(args, str) and (event.tool or event.name).lower() in ('exec', 'functions.exec'):
        if re.search(r'\b(?:workdir|cwd)\b', args):
            return root, args
    return root, directory


def _command_scopes(events):
    roots, scopes = {}, {}
    for i, event in enumerate(events):
        meta = event.metadata
        branch = scope(event)
        if 'cwd' in meta and (event.source == 'antigravity'
                              or meta.get('record_role') in ('session_meta', 'turn_context')):
            roots[branch] = meta['cwd']
        if event.kind in ('shell', 'tool_call'):
            scopes[i] = _command_scope(event, meta.get('cwd', roots.get(branch, '')))
    return scopes


def _record_retry(record, retry, times, basis, confirmed):
    """Prefer an exact target and its earliest timed success, regardless of launch order."""
    end = retry['end']
    if record['state'] == 'recovered':
        if not confirmed or basis == 'path_change':
            return
        failed, current, previous = times[record['end']], times[end], times[record['verification']]
        # Without a usable clock, keep the first successful invocation.
        if failed is None or current is None or current < failed:
            return
        if record['basis'] == basis and previous is not None and failed <= previous <= current:
            return
    record.update(fix=retry['index'], verification=end, basis=basis)
    if confirmed:
        record.update(state='recovered', recovery_evidence='confirmed')
    elif retry['status'] == 'error':
        record['state'] = 'unresolved'


def recovery(events, ledger):
    if not any(c['status'] == 'error' for c in ledger['calls']):
        return []
    from .case_evidence import case_fingerprints
    history = []
    scopes = _command_scopes(events)
    times = {c['end']: result_time(events[c['index']], events[c['end']]) for c in ledger['calls']}
    starts = {c['index']: ms(events[c['index']].ts) for c in ledger['calls']}

    def overlaps(end, retry):
        start = starts.get(retry)
        return start is not None and times[end] is not None and start < times[end]

    commands = {i: _command(events[i]) for i in scopes}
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
        output = str(events[j].output)
        error = _ERROR.search(output)
        later = latest[c['turn']]
        evidence = next((k for k in ('other_success', 'wrapper_only') if later.get(k, -1) > j), 'none')
        record = dict(index=i,end=j,state='unknown',reason=error[1] if error else 'failed',
                      recovery_evidence=evidence)
        history.append(record)
        directory = scopes.get(i)
        if tests[i]:
            failed = [t for t in tests[i] if t['status'] == 'error' and t['target']]
            if len(failed) != 1:
                continue
            record['reason'] = 'test'
            target = failed[0]['target']
            required, issue = case_fingerprints(events[failed[0]['end']], failed[0])
            for follow in ledger['tests']:
                if (follow['index'] <= j or overlaps(j, follow['index'])
                        or follow['turn'] != c['turn'] or follow['target'] != target
                        or scopes.get(follow['index']) != directory
                        or follow['status'] not in ('ok', 'error')):
                    continue
                if follow['status'] == 'ok' and (follow['index'] not in successes or
                        (follow['count'] or 0) < (failed[0]['count'] or 0)):
                    continue
                if follow['status'] == 'ok':
                    executed, problem = case_fingerprints(events[follow['end']], follow)
                    if (issue == 'invalid' or problem == 'invalid'
                            or required and not set(required).issubset(executed or ())):
                        continue
                record['target'] = target
                _record_retry(record, follow, times, 'same_test', follow['status'] == 'ok')
            continue
        cmd = commands.get(i)
        if not cmd:
            continue
        missing = _MISSING.search(output)
        original = {ntpath.normcase(p) for p in _PATH.findall(cmd)}
        for next_call in ledger['calls'][pos+1:]:
            a,b = next_call['index'],next_call['end']
            if a <= j or overlaps(j, a) or next_call['turn'] != c['turn'] or tests[a]:
                continue
            check = commands.get(a)
            if not check or directory != scopes.get(a):
                continue
            same = check == cmd
            correction = False
            if missing and not same:
                target = ntpath.normcase(missing[1].replace('\\\\','\\'))
                candidates = {ntpath.normcase(p) for p in _PATH.findall(check)}
                correction = target in original and any(p != target and ntpath.basename(p)==ntpath.basename(target)
                                                        for p in candidates)
            if not (same or correction):
                continue
            state = next_call['status']
            if state == 'ok' and a not in successes:
                continue
            verified = state == 'ok' and (same or re.search(r'Command output:\s*(?!</)\S', str(events[b].output)))
            _record_retry(record, next_call, times, 'path_change' if correction else 'same_command', verified)
    return history


def _confirmed_failure(result):
    if result.kind == 'tool_result' and isinstance(result.input, dict):
        if result.input.get('is_error') is True or result.input.get('isError') is True:
            return True
    if result.status.lower() in ('error', 'failed', 'failure') and not result.metadata.get('failure_signal_only'):
        return True
    return execution_failed(result.output) is True


def recovery_window(events, summary, window_ms=600000) -> dict:
    """Count confirmed recoveries only for failures with a full follow-up window."""
    if type(window_ms) is not int or window_ms <= 0:
        raise ValueError('window_ms must be a positive integer')
    runner_errors = {t['end'] for t in summary['tests']
                     if t['basis'] == 'runner' and t['status'] == 'error'}
    failures = {r['end']: r for r in summary['recoveries']
                if r['end'] in runner_errors or _confirmed_failure(events[r['end']])}
    unmatched = set(summary['unmatched'])
    eligible = recovered = 0
    observed_until = {}
    times = {c['end']: result_time(events[c['index']], events[c['end']])
             for c in summary['calls'] if c['status'] in ('ok', 'error')} if failures else {}
    # A timestamp earlier in the log cannot extend a later failure's observation.
    first = min(failures, default=len(events))
    for i in reversed(range(first, len(events))):
        event = events[i]
        sid = event.session_id
        instant = times[i] if i in times else ms(event.ts)
        if instant is None or i in summary['replicas']:
            continue
        latest = observed_until[sid] = max(instant, observed_until.get(sid, instant))
        if i not in failures or failures[i]['index'] in unmatched or latest - instant < window_ms:
            continue
        eligible += 1
        row = failures[i]
        if (row['recovery_evidence'] != 'confirmed'
                or row['basis'] not in ('same_test', 'same_command')):
            continue
        verification = events[row['verification']]
        finished = times.get(row['verification'])
        if verification.session_id == sid and finished is not None and 0 <= finished - instant <= window_ms:
            recovered += 1
    return dict(window_ms=window_ms, eligible=eligible, recovered=recovered,
                insufficient=len(failures) - eligible, rate=recovered / eligible if eligible else None)
