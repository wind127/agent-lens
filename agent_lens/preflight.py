"""Content-free inspection of explicitly selected logs. Never serialize a raw summary."""
from __future__ import annotations

import json
import re
from collections import Counter, defaultdict

from . import quality
from .acceptance import compare_snapshots
from .accounting import METRICS
from .analyze import analyze
from .pairing import align, study_for
from .presentation import scenarios, unit_name
from .schema import execution_failed, load_events
from .series import _identity
from .verification import CONDITIONS, cohort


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


def _unknown_context(reads):
    """Count the first applicable context marker once per uncomparable reread."""
    order = ('concurrent', 'different_turn', 'requested_review', 'edit', 'context_restore',
             'recovery', 'conditional')
    return dict(Counter(next((k for k in order if k in r['tags']), 'no_marker')
                        for r in reads if r['reason'] == 'unknown'))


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
        elif any(not a.get('attributed') and sum(o['mode'] == 'read' for o in group) > 1
                 for a, group in zip((old, row), ops)):
            reason = 'multiple_reads'
        elif any(not a.get('attributed') and len(group) != 1 for a, group in zip((old, row), ops)):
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


def inspect_run(events, *, study=None):
    summary = analyze(events, include_context=True)
    if study:
        study.capture(events, summary)
    info = summary['context']['insights']
    base = info['baseline']
    checks = list(base['checks'].values())
    missing = quality.missing_fields(base)
    task = base['task']
    calls = summary['calls']
    signals = {c['index']: _signal(events[c['end']].output) for c in calls if c['status'] == 'error'}
    reads = [a for a in summary['accesses'] if a['mode'] == 'read' and a['counted']]
    reads_by_turn = defaultdict(list)
    for r in reads:
        reads_by_turn[r['turn']].append(r)
    turns = []
    for n, turn in enumerate(info['turns'], 1):
        m = turn['metrics']
        turns.append(dict(number=n, calls=m['calls'], reads=m['reads'], rereads=m['rereads'],
                          unknown_without_marker=_unknown_context(reads_by_turn[turn['id']]).get('no_marker', 0),
                          candidates=m['candidate_calls'], signals=dict(Counter(
                              signals[i] for i in turn['indices'] if i in signals))))
    # Only fixed keys and numeric values leave this function's public projection.
    public = dict(records=summary['raw_records'], events=len(events), calls=len(calls),
                  paired=sum(c['index'] != c['end'] for c in calls), unmatched=len(summary['unmatched']),
                  cancelled_before_dispatch=info['behavior']['cancelled_before_dispatch'],
                  failures=dict(Counter(signals.values())), recovery_unconfirmed=base['outstanding'],
                  recovery_evidence=dict(Counter(r.get('recovery_evidence', 'none') for r in summary['recoveries'])),
                  reads=len(reads), read_calls=len({r['index'] for r in reads}),
                  attributed_reads=sum(r.get('attributed') is True for r in reads),
                  unknown_context=_unknown_context(reads),
                  paths=len({r['path'] for r in reads}), rereads=summary['reread_count'],
                  candidates=info['metrics']['candidate_calls'],
                  blockers=_blockers(events, reads), test_targets=len(checks),
                  complete_lists=sum(bool(c['case_ids']) for c in checks),
                  scenarios=task['scenarios'], declaration=task['mode'],
                  primary_metric=task['primary_metric'], acceptance_state=quality.acceptance_state(base),
                  missing=missing, native=_native(events), turns=turns, behavior=info['behavior'])
    return public, base


def preflight(before, after=(), *, pair_plan=None, effect_plan=None, loaded=False):
    if not before:
        raise ValueError('Select at least one baseline.')
    after = align(before, after, pair_plan)
    study = study_for(pair_plan, effect_plan)
    seen_sessions, seen_logs = set(), set()

    def load(path, label):
        try:
            events = path if loaded else load_events(path)
            identity, digest = _identity(events)
            public, base = inspect_run(events, study=study)
        except (OSError, ValueError, TypeError, KeyError, AttributeError, IndexError, RecursionError, OverflowError):
            raise ValueError(f'{label} · Select one readable, nonempty single-session log.') from None
        if identity in seen_sessions or digest in seen_logs:
            raise ValueError(f'{label} · Duplicate session or copied log.')
        seen_sessions.add(identity)
        seen_logs.add(digest)
        return public, base

    samples, baselines, retests = [], [], []
    for i, path in enumerate(before, 1):
        source, a = load(path, f'Before {i}')
        baselines.append(a)
        metric = source['primary_metric']
        row = dict(number=i, before=source, primary_metric=metric, unit=METRICS[metric][0],
                   acceptance=compare_snapshots(a['acceptance']))
        if after and after[i-1] is None:
            retests.append(None)
            row.update(status='missing_retest')
        elif after:
            followup, b = load(after[i-1], f'After {i}')
            retests.append(b)
            row.update(after=followup, differences=[k for k in CONDITIONS if k in a['conditions']
                       and k in b['conditions'] and a['conditions'][k] != b['conditions'][k]])
        samples.append(row)
    result = cohort(baselines, retests, study=study)
    for row, pair in zip(samples, result['pairs']):
        row.update(comparable=pair['comparable'], verified=pair['verified'], quality=pair['quality'],
                   reduction=pair['strict_reduction'], reasons=pair['reasons'],
                   acceptance=pair.get('acceptance', row['acceptance']))
    # Never project snapshots, test fingerprints, file identities or pair labels.
    fields = ('all_pairs', 'pairs', 'total_pairs', 'valid_pairs', 'excluded', 'scenarios',
              'primary_metric', 'unit', 'median_reduction', 'min_reduction', 'max_reduction')
    groups = [{k: g[k] for k in fields} for g in result['groups']]
    return dict(samples=samples, pairs=len(after), comparable=result['valid_pairs'], effects=result['effects'],
                code_pairs=result['code_pairs'], matched_checks=result['matched_checks'],
                matched_acceptance=result['matched_acceptance'],
                missing_retests=result['missing_retests'], groups=groups,
                verified=sum(bool(p.get('verified')) for p in samples),
                median_reduction=result['median_reduction'])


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
            counts = run['behavior']
            window = counts['recovery_window']
            def fraction(n, d):
                return f'{n}/{d}' if d else ('未知' if zh else 'unknown')
            confirmed = fraction(counts['confirmed'], counts['eligible'])
            recovered = fraction(window['recovered'], window['eligible'])
            minutes = window['window_ms'] // 60000
            print(f"  已确认主因 {confirmed} · 用户纠正 {counts['corrections']} · 返工 {counts['rework']}" if zh else
                  f"  Confirmed causes {confirmed} · corrections {counts['corrections']} · rework {counts['rework']}")
            print(f"  {minutes} 分钟内恢复 {recovered} · 观察不足 {window['insufficient']}" if zh else
                  f"  Recovered within {minutes} min {recovered} · incomplete windows {window['insufficient']}")
            if run['declaration'] == 'legacy':
                print('  未声明场景，沿用代码验收。' if zh else '  No scenario declared. Using legacy code checks.')
            else:
                names = scenarios(run['scenarios'], lang)
                print('  ' + names + ' · ' + METRICS[run['primary_metric']][1][lang])
            if run['missing']:
                print(('  缺失或未确认 · ' if zh else '  Missing or unconfirmed · ') + ', '.join(run['missing']))
            else:
                print('  已记录必要字段。仍需核对配对条件。' if zh else '  Required fields present. Check pair conditions separately.')
            if run['blockers']:
                n = sum(run['blockers'].values())
                pending = run['unknown_context'].get('no_marker', 0)
                print(f'  {n} 次重读无法核对内容，其中 {pending} 次缺少复查背景标记。' if zh else
                      f'  {n} unreadable comparisons, including {pending} without a recheck marker.')
            if run['cancelled_before_dispatch']:
                n = run['cancelled_before_dispatch']
                print(f'  有 {n} 次调用在执行前取消，未计入读写或测试。' if zh else
                      f'  {n} calls cancelled before dispatch, excluded from file access and tests.')
            if run['attributed_reads']:
                n = run['attributed_reads']
                print(f'  已逐文件关联 {n} 次读取。' if zh else f'  {n} reads with per-file results.')
            if run['failures']:
                count = sum(run['failures'].values())
                wrapped = run['failures'].get('wrapper_completed', 0)
                print(f'  失败信号 {count} 条，其中外层脚本已完成 {wrapped} 条，需核对内部结果。' if zh else
                      f'  {count} failure signals, including {wrapped} completed wrappers. Check inner results.')
                confirmed = run['recovery_evidence'].get('confirmed', 0)
                print(f'  同一目标已确认恢复 {confirmed} 次。' if zh else f'  Confirmed recoveries on the same target · {confirmed}')
        if row.get('status') == 'missing_retest':
            print('  未提供对应复测，结果未知。' if zh else '  Retest not supplied. Outcome unknown.')
        checks = row['acceptance']
        if checks['before_state'] != 'unknown' or checks['after_state'] != 'unknown':
            for side, title in (('before', '基线' if zh else 'Baseline'), ('after', '复测' if zh else 'Retest')):
                if side in row:
                    total, failed = checks[side+'_count'], checks[side+'_failed']
                    if total is None:
                        print(f'  {title}验收清单无法核实。' if zh else f'  {title} checklist unavailable.')
                    else:
                        print(f'  {title}验收 {total} 项，未通过 {failed} 项。' if zh else
                              f'  {title} checklist · {total} items, {failed} failed.')
            if checks['retained'] is not None:
                kept, lost, added = checks['retained'], checks['removed'], checks['added']
                print(f'  验收清单保留 {kept} 项，缺少 {lost} 项，新增 {added} 项。' if zh else
                      f'  Checklist · {kept} retained, {lost} missing, {added} added.')
        if 'after' in row:
            for reason in row['reasons']:
                print('  ' + reason[lang])
    if data['pairs']:
        n, total, improved = data['comparable'], data['pairs'], data['verified']
        tests, accepted = data['matched_checks'], data['matched_acceptance']
        if count := data['code_pairs']:
            print(f'代码测试目标匹配 {tests}/{count}' if zh else f'Test targets matched {tests}/{count}')
        print(f'场景验收匹配 {accepted}/{total}' if zh else f'Acceptance matched {accepted}/{total}')
        print(f'可比 {n}/{total} 组 · 目标指标下降 {improved} 组' if zh else f'Comparable {n}/{total} · Verified {improved}')
        for group in data['groups']:
            ids = ', '.join(map(str, group['all_pairs']))
            scenes = scenarios(group['scenarios'], lang)
            count = f"{group['valid_pairs']}/{group['total_pairs']}"
            print(f'  配对 {ids} · {scenes} · 可比 {count}' if zh else
                  f'  Pairs {ids} · {scenes} · Comparable {count}')
            if group['excluded']:
                missing = ', '.join(str(item['pair']) for item in group['excluded'])
                print(f'    排除配对 {missing}，原因见各配对。' if zh else
                      f'    Excluded pairs {missing}. See reasons above.')
            change = group['median_reduction']
            label = METRICS[group['primary_metric']][1][lang]
            unit = unit_name(group['unit'], lang)
            if change is None:
                print(f'    {label}减少量未知。' if zh else f'    {label} · Reduction unknown.')
            else:
                bounds = f"{group['min_reduction']} … {group['max_reduction']} {unit}"
                print(f'    {label}减少量中位数 {change} {unit} · 范围 {bounds}' if zh else
                      f'    {label} · Median reduction {change} {unit} · Range {bounds}')
    else:
        print('未提供复测，无法判断变化。' if zh else 'No retest supplied. No change can be inferred.')
    from .effect_view import sections
    for section in sections(data['effects'], lang):
        print(section['title'])
        for line in section['lines']:
            print('  ' + line)
