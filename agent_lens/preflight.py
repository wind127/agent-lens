"""Content-free inspection of explicitly selected logs. Never serialize a raw summary."""
from __future__ import annotations

import json
import re
from collections import Counter
from statistics import median

from .analyze import analyze
from .schema import execution_failed, load_events
from .series import _identity
from .verification import CONDITIONS, verify


def _signal(value):
    """Separate wrapper diagnostics from proof of a command's exit status."""
    if execution_failed(value) is True:
        return 'explicit_error'
    first = value[0] if isinstance(value, list) and value else value
    if isinstance(first, dict):
        first = first.get('text')
    if isinstance(first, str):
        if re.match(r'(?i)^\s*Script failed\b', first):
            return 'wrapper_failed'
        if re.match(r'(?i)^\s*Script completed\b', first):
            return 'wrapper_completed'
    return 'other_signal'


def _blockers(events, accesses):
    """One reason per uncomparable reread, looking at both calls."""
    blockers = Counter()
    previous = {}
    for row in accesses:
        if row['mode'] != 'read' or not row['counted']:
            continue
        i = row['index']
        key = events[i].session_id, row['path']
        old = previous.get(key)
        previous[key] = row
        if not old or row['reason'] != 'unknown':
            continue
        ops = [events[a['index']].metadata.get('operations', ()) for a in (old, row)]
        if old['end'] >= i:
            reason = 'overlapping_calls'
        elif any(sum(o['mode'] == 'read' for o in group) > 1 for group in ops):
            reason = 'multiple_reads'
        elif any(len(group) != 1 for group in ops):
            reason = 'compound_command'
        elif any('conditional' in a['tags'] for a in (old, row)):
            reason = 'conditional'
        elif old.get('interval') != row.get('interval'):
            reason = 'range'
        else:
            reason = 'other_or_incomplete'
        blockers[reason] += 1
    return dict(blockers)


def _native(events):
    """Presence of a recorded revision or policy is only a hint, not proof."""
    contexts = []
    head = False
    for event in events:
        if event.source != 'codex' or not isinstance(event.input, dict):
            continue
        role, payload = event.metadata.get('record_role'), event.input
        if role == 'session_meta' and isinstance(payload.get('git'), dict):
            commit = payload['git'].get('commit_hash')
            head |= bool(isinstance(commit, str) and re.fullmatch(r'[0-9a-fA-F]{40}(?:[0-9a-fA-F]{24})?', commit)
                         and commit.strip('0'))
        if role == 'turn_context':
            policy = payload.get('sandbox_policy'), payload.get('approval_policy')
            contexts.append(json.dumps(policy, sort_keys=True) if all(policy) else None)
    return dict(head_recorded=head, contexts=len(contexts), policy_records=sum(bool(x) for x in contexts),
                distinct_policies=len(set(contexts) - {None}),
                turn_ends=sum(e.metadata.get('record_role') == 'task_complete' for e in events),
                compactions=sum(e.metadata.get('codex_type') == 'compacted' for e in events))


def inspect_run(events):
    summary = analyze(events, include_context=True)
    info = summary['context']['insights']
    base = info['baseline']
    checks = list(base['checks'].values())
    missing = [k for k in CONDITIONS if k not in base['conditions']]
    if base['completed'] is not True:
        missing.append('task_completed')
    if base['coverage'] is None:
        missing.append('coverage')
    if not checks:
        missing.append('test_targets')
    else:
        if any(not c['known'] or c['status'] != 'ok' or not c['count'] for c in checks):
            missing.append('test_results')
        if any(not c['case_ids'] for c in checks):
            missing.append('test_ids')
    if base['unparsed']:
        missing.append('unparsed')
    calls = summary['calls']
    signals = {c['index']: _signal(events[c['end']].output) for c in calls if c['status'] == 'error'}
    turns = []
    for n, turn in enumerate(info['turns'], 1):
        m = turn['metrics']
        turns.append(dict(number=n, calls=m['calls'], reads=m['reads'], rereads=m['rereads'],
                          candidates=m['candidate_calls'], signals=dict(Counter(
                              signals[i] for i in turn['indices'] if i in signals))))
    reads = [a for a in summary['accesses'] if a['mode'] == 'read' and a['counted']]
    # Only fixed keys and numeric values leave this function's public projection.
    public = dict(records=summary['raw_records'], events=len(events), calls=len(calls),
                  paired=sum(c['index'] != c['end'] for c in calls), unmatched=len(summary['unmatched']),
                  failures=dict(Counter(signals.values())), recovery_unconfirmed=base['outstanding'],
                  reads=len(reads), read_calls=len({r['index'] for r in reads}),
                  paths=len({r['path'] for r in reads}), rereads=summary['reread_count'],
                  candidates=info['metrics']['candidate_calls'],
                  blockers=_blockers(events, reads), test_targets=len(checks),
                  complete_lists=sum(bool(c['case_ids']) for c in checks),
                  missing=missing, native=_native(events), turns=turns)
    return public, base


def preflight(before, after=()):
    if not before or after and len(before) != len(after):
        raise ValueError('Select at least one baseline and the same number of retests.')
    seen_sessions, seen_logs = set(), set()

    def load(path, label):
        try:
            events = load_events(path)
            identity, digest = _identity(events)
            public, base = inspect_run(events)
        except (OSError, ValueError, TypeError, KeyError, AttributeError, IndexError, RecursionError, OverflowError):
            raise ValueError(f'{label} · Select one readable, nonempty single-session log.') from None
        if identity in seen_sessions or digest in seen_logs:
            raise ValueError(f'{label} · Duplicate session or copied log.')
        seen_sessions.add(identity)
        seen_logs.add(digest)
        return public, base

    samples = []
    reductions = []
    for i, path in enumerate(before, 1):
        source, a = load(path, f'Before {i}')
        row = dict(number=i, before=source)
        if after:
            followup, b = load(after[i-1], f'After {i}')
            pair = verify(a, b)
            comparable = pair['comparable'] and not source['missing'] and not followup['missing']
            delta = source['candidates'] - followup['candidates'] if comparable else None
            if comparable:
                reductions.append(delta)
            row.update(after=followup, comparable=comparable, verified=comparable and pair['verified'],
                       reduction=delta, differences=[k for k in CONDITIONS if k in a['conditions']
                          and k in b['conditions'] and a['conditions'][k] != b['conditions']],
                       reasons=pair['reasons'])
        samples.append(row)
    return dict(samples=samples, pairs=len(after), comparable=len(reductions),
                verified=sum(bool(p.get('verified')) for p in samples),
                median_reduction=median(reductions) if reductions else None)


def render(data, lang):
    zh = lang == 'zh'
    for row in data['samples']:
        for side, title in (('before', '基线' if zh else 'Before'), ('after', '复测' if zh else 'After')):
            if side not in row:
                continue
            run = row[side]
            print(f"{title} {row['number']} · " + (
                f"{len(run['turns'])} 轮 · {run['calls']} 次调用 · {run['reads']} 次读取 · {run['rereads']} 次重读"
                if zh else f"{len(run['turns'])} turns · {run['calls']} calls · {run['reads']} reads · {run['rereads']} rereads"))
            if run['missing']:
                print(('  缺失或未确认 · ' if zh else '  Missing or unconfirmed · ') + ', '.join(run['missing']))
            else:
                print('  已记录必要字段。仍需核对配对条件。' if zh else '  Required fields present. Check pair conditions separately.')
            if run['blockers']:
                n = sum(run['blockers'].values())
                print(f'  其中 {n} 次无法核对返回内容。' if zh else f'  Cannot compare returns for {n} rereads.')
            if run['failures']:
                count = sum(run['failures'].values())
                wrapped = run['failures'].get('wrapper_completed', 0)
                print(f'  失败信号 {count} 条，其中外层脚本已完成 {wrapped} 条，需核对内部结果。' if zh else
                      f'  {count} failure signals, including {wrapped} completed wrappers. Check inner results.')
        if 'after' in row:
            for reason in row['reasons']:
                print('  ' + reason[lang])
    if data['pairs']:
        n, total, improved = data['comparable'], data['pairs'], data['verified']
        print(f'可比 {n}/{total} 组 · 确认改进 {improved} 组' if zh else f'Comparable {n}/{total} · Verified {improved}')
    else:
        print('未提供复测，无法判断变化。' if zh else 'No retest supplied. No change can be inferred.')
