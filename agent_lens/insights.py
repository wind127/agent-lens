"""Local explanations and references for the timeline, adviser and reports."""
from collections import defaultdict

from . import quality
from .accounting import Accountant, bi, read_stats
from .context import _command
from .verification import CONDITIONS, baseline, fingerprint


_GAPS = {
    **quality.QUALITY_REASONS,
    **{key: bi(f"{label['en']} missing.", f"{label['zh']}缺失。") for key, label in CONDITIONS.items()},
    'task_completed': bi('Completion unconfirmed.', '未确认任务完成。'),
    'coverage': bi('Code coverage unknown.', '代码覆盖率未知。'),
    'test_targets': bi('Test targets missing.', '缺少测试目标。'),
    'test_results': bi('Test results incomplete or failed.', '测试未通过或结果不完整。'),
    'test_ids': bi('Test case identifiers missing.', '缺少测试用例标识。'),
    'required_cases': bi('Required test cases missing.', '缺少必测用例。'),
    'unparsed': bi('Unparsed records.', '存在无法解析的记录。'),
    'acceptance_checks': bi('Checklist failed or incomplete.', '验收清单未通过或不完整。'),
    'unconfirmed_recovery': bi('Recovery unconfirmed.', '失败后未确认恢复。'),
    'candidate_calls': bi('Incomplete reread evidence.', '重读证据不完整。'),
    'activity_ms': bi('Incomplete call timing.', '调用计时不完整。'),
    'cost': bi('Check billed, observed and expected usage records and rate terms.', '请核对实计、用量、应计记录数和费率口径。'),
    'tokens': bi('Check usage coverage and cache accounting.', '请核对 Token 用量覆盖和缓存口径。'),
}


def behavior_counts(summary):
    """Content-free, additive observations for preflight and cohorts."""
    attribution = summary['attribution']
    coverage = attribution['coverage']
    reasons = ('rule', 'task', 'followup', 'correction', 'recovery', 'unknown')
    return dict(
        **{k: coverage[k] for k in ('attempts', 'eligible', 'confirmed', 'cancelled_before_dispatch', 'unknown')},
        **{k: attribution[k] for k in ('corrections', 'followups', 'rework')},
        by_reason={k: attribution['by_reason'].get(k, {}).get('calls', 0) for k in reasons},
        rate=coverage['rate'], recovery_window=summary['recovery_window'].copy(),
    )


def _failures(data, selected):
    calls = [c for c in data['calls'] if c['index'] in selected]
    failed = [c for c in calls if c['status']=='error']
    evidence = dict(signals=[i for i in data['failure_indices'] if i in selected],
                    failed_calls=[c['index'] for c in failed],
                    retries=[j for _, j in data['repeated_failures'] if j in selected],
                    unmatched=[i for i in data['unmatched'] if i in selected],
                    cancelled=[c['index'] for c in calls if c['status']=='cancelled'],
                    api=[i for i in data['api_indices'] if i in selected])
    retries = set(evidence['retries'])
    evidence['incidents'] = [i for i in evidence['failed_calls'] if i not in retries]
    for state in ('recovered', 'unresolved', 'unknown'):
        evidence[state] = [r['index'] for r in data['recoveries'] if r['state']==state and r['index'] in selected]
    totals = {k: len(v) for k,v in evidence.items()}
    types = defaultdict(list)
    for c in failed:
        types[c.get('failure_kind') or 'tool'].append(c['index'])
    types['cancelled'] = evidence['cancelled']
    types['unpaired'] = sorted(set(evidence['unmatched']) & set(evidence['signals']))
    types['service'] = sorted(set(types['service'] + evidence['api']))
    evidence.update(types)
    return dict(**totals, types={k: len(v) for k,v in types.items() if v}, evidence=evidence)


VERIFY = bi('Repeat the same task from the same revision. Keep every required check and compare its result and coverage.',
            '从同一代码起点复做该任务，保留全部必要检查，对比结果与覆盖范围。')
EXCEPTION = bi('Keep required checks. A diagnostic signal alone does not establish waste.',
               '保留必要检查，不能只凭提示认定浪费。')
NO_SAVING = bi('No comparable rerun yet. Avoidable time, tokens and charges are unknown.',
               '尚无可比复测，无法确认可节省的时间、Token 和费用。')


def _failure_cards(events, summary, book):
    findings = defaultdict(list)
    checks = {t['index']: t for t in summary['tests'] if t['status']=='error'}
    recovery = {r['index']: r for r in summary['recoveries']}
    for c in summary['calls']:
        if c['status'] != 'error':
            continue
        i = c['index']
        e = events[i]
        target = checks.get(i, {}).get('target') or (e.tool, e.path, e.input)
        findings[c['turn'], c.get('failure_kind'), fingerprint(target)].append(c)
    for n, ((turn, why, _), calls) in enumerate(findings.items(), 1):
        i = calls[0]['index']
        indices = set()
        for c in calls:
            r = recovery.get(c['index'], {})
            indices.update(x for x in (c['index'], c['end'], r.get('fix'), r.get('verification')) if x is not None)
        state = recovery.get(calls[-1]['index'], {}).get('state', 'unknown')
        command = _command(events[i])
        test = checks.get(i)
        outcome = {
            'recovered': bi('The same target later passed.', '同一目标后来已通过。'),
            'unresolved': bi('The same target failed again.', '同一目标复测仍失败。'),
            'unknown': bi('No confirmed recovery on the same target.', '缺少同一目标已恢复的证据。'),
        }[state]
        if test:
            runner = test['runner']
            command = command or runner
            title = bi(f'{runner} ran and failed', f'{runner} 已运行，测试失败')
            action = bi('Check the first failing assertion, correct its cause and rerun the full original test target.',
                        '先核对首个失败断言，修正原因后完整重跑原测试目标。')
        elif why in ('service', 'timeout'):
            title = bi('Service request failed or timed out', '服务请求失败或超时')
            action = bi('Check service availability and timeout settings. Retry only after checking side effects.',
                        '检查服务状态和超时设置，核对副作用后再尝试。')
        else:
            title = bi(f"{calls[0]['name']} failed", f"{calls[0]['name']} 执行失败")
            action = bi('Inspect the first error, working directory and arguments. Correct the cause before retrying.',
                        '先查看首条错误，核对工作目录和参数，修正失败条件后再重试。')
        if state == 'recovered':
            action = bi('Keep the successful verification. Check what changed since the first failure before adding a rule.',
                        '保留通过的复测，先查看从失败到成功发生了什么变化，再决定是否需要加规则。')
        count = test.get('count') if test else None
        what = bi(f'{len(calls)} failed call(s). ' + (f'First run included {count} tests. ' if count else '') + outcome['en'],
                  f"{len(calls)} 次调用失败。" + (f'首次运行了 {count} 项测试。' if count else '') + outcome['zh'])
        yield dict(id=f'F{n}', code='execution_failure', owner='tool' if why in ('service','timeout') else 'unknown',
                   strength='observed', severity='info' if state=='recovered' else 'high', turn=turn,
                   indices=sorted(indices), command=command, path=events[i].path, metrics=book.metrics(
                       [c['index'] for c in calls], 'issue'), title=title, what=what, impact=NO_SAVING,
                   action=action, exception=EXCEPTION, verify=VERIFY, draft=action, recovery=state)


def _repeat(card, book):
    # The first read is a reference, not part of the candidate cost.
    m = book.metrics(card['metrics']['evidence']['candidate_calls'], 'issue', card['path'])
    card['metrics'] = m
    n, amount = m['candidate_calls'], m['candidate_bytes']
    first = card['indices'][0]
    span = next((a.get('interval') for a in book.access[first] if a['path']==card['path']), None)
    lines = ''
    if span and len(span)==3 and span[0] in ('line', 'lines'):
        lines = f'{span[1]}–{span[2]}'
    draft = bi('Reuse the last complete excerpt within this turn. Read only missing lines. Recheck after edits, truncation, context loss or a required review.',
               '本轮优先复用刚读过的完整片段，只补读缺失行。文件有改动、输出被截断、上下文丢失或要求复核时重新读取。')
    card.update(owner='agent', strength='possible', severity='medium',
                title=bi('The same content was returned again', '同一段内容被重复返回'),
                what=bi((f'Lines {lines}. ' if lines else '') + f'{n} later calls returned identical content. No required recheck is recorded.',
                        (f'第 {lines} 行。' if lines else '') + f'后续 {n} 次调用返回了相同内容，未发现必须复核的记录。'),
                impact=bi(f'{amount:,} repeated bytes. Try removing {n} calls. ' + NO_SAVING['en'],
                          f'共 {amount:,} 个重复字节，可以尝试减少 {n} 次调用。' + NO_SAVING['zh']),
                action=bi('Reuse the last complete result and request only missing lines.', '复用上次完整返回，只补读缺失行。'),
                exception=bi('Recheck after edits, truncation, context loss or when requested.', '修改、截断、上下文丢失或明确要求复核时仍要重读。'),
                verify=bi(f'Check whether {n} extra calls fall to zero. ' + VERIFY['en'],
                          f'检查额外读取能否从 {n} 次降到 0 次。' + VERIFY['zh']), draft=draft)


def _cards(events, summary, book, turns, findings):
    cards = list(_failure_cards(events, summary, book))
    candidates = defaultdict(set)
    for a in summary['accesses']:
        if a.get('candidate') and a['reason']=='same_text' and a.get('duplicate_bytes'):
            candidates[a['turn'], a['path']].update([a['index'], a['previous']])
    for item in findings:
        ids = sorted(set(item['indices']))
        turn = turns.get(ids[0]) if ids else None
        code, path = item['code'], item.get('path', '')
        def wording(field):
            return {lang: item['text'][lang][field] for lang in ('zh','en')}
        if code=='redundant_read':
            candidates.pop((turn, path), None)
        card = dict(id=item['id'], code=code, owner='unknown', strength='possible', turn=turn,
                    indices=ids, command='', path=path, severity=item['severity'],
                    title=wording('title'), what=wording('observation'), impact=NO_SAVING,
                    action=wording('action'), exception=EXCEPTION, draft=wording('action'), verify=VERIFY,
                    metrics=book.metrics(ids, 'issue', path if code=='redundant_read' else ''))
        if code=='redundant_read' and card['metrics']['candidate_bytes']:
            _repeat(card, book)
        cards.append(card)
    for n, ((turn, path), refs) in enumerate(candidates.items(), 1):
        ids = sorted(refs)
        card = dict(id=f'R{n}', code='repeat_return', turn=turn, command='', path=path,
                    indices=ids, metrics=book.metrics(ids, 'issue', path))
        _repeat(card, book)
        cards.append(card)
    gaps = defaultdict(list)
    for a in summary['accesses']:
        if a['counted'] and a['mode']=='read' and a['reason']=='unknown':
            gaps[a['turn']].append(a['index'])
    failed = {k for c in summary['calls'] if c['status']=='error' for k in (c['index'], c['end'])}
    extra = [i for i in summary['failure_indices'] if i not in failed and i not in summary['replicas']]
    for i in extra:
        gaps[turns.get(i)].append(i)
    # Declared tasks list evidence gaps in the scope verdict. Do not invent a
    # first-call issue when no operation was flagged and all calls are paired.
    if (not cards and not gaps and summary['calls']
            and (summary['unmatched'] or not any('evaluation' in e.metadata for e in events))):
        gaps[None] = summary['unmatched'] or [c['index'] for c in summary['calls'][:1]]
    for n, (turn, ids) in enumerate(gaps.items(), 1):
        orphan = sorted(set(ids).intersection(extra))
        action = bi('Preserve the call ID, requested range, complete output and test status. Repeat only the missing check.',
                    '保留调用编号、读取范围、完整返回和测试状态，仅补做缺失的检查。')
        title = (bi('Failure signal without a confirmed call', '失败信号缺少可确认的调用') if orphan else
                 bi('Check missing evidence before changing the task', '先补齐证据，再决定是否调整任务'))
        what = (bi(f'{len(orphan)} signals cannot be assigned to a failed call.', f'{len(orphan)} 个信号无法归入已确认的失败调用。')
                if orphan else bi('Comparable results are missing or no avoidable work can be established.',
                                  '缺少可比较的结果，或当前没有能确认可避免的操作。'))
        cards.append(dict(id=f'D{n}', code='missing_evidence', owner='unknown', strength='unknown',
                          severity='medium' if orphan else 'info', turn=turn, indices=sorted(set(ids)), command='', path='',
                          metrics=book.metrics(ids, 'issue'), title=title, what=what, impact=NO_SAVING,
                          action=action, exception=EXCEPTION, verify=VERIFY, draft=action))
    failed_tests = {t['index'] for t in summary['tests'] if t['status']=='error'}
    cards.sort(key=lambda c: (dict(high=0, medium=1, info=2, positive=3)[c['severity']],
                              c.get('recovery') != 'unresolved',
                              not failed_tests.intersection(c['indices']), -c['metrics']['candidate_calls']))
    return cards


def insights(events, summary):
    context = summary['context']
    findings = context.get('all_findings', context['findings'])
    book = Accountant(events, summary)
    turn_ids = {i:t['id'] for t in summary['turns'] for i in t['indices']}
    cards = _cards(events, summary, book, turn_ids, findings)
    def scoped(ids, tid=''):
        subset = [card for card in cards if not tid or card['turn']==tid]
        metrics = book.metrics(ids, 'turn' if tid else 'session')
        selected = set(ids)
        reads = read_stats(a for a in summary['accesses'] if a['index'] in selected)
        metrics['evidence']['steps'] = metrics['evidence']['rereads']
        saved = baseline(events, summary, ids, metrics, subset, tid)
        scenario_metrics = {}
        if saved['task']['mode'] == 'declared':
            from .scenario_metrics import measure
            rows = [events[i] for i in ids]
            spec = next(e.metadata['evaluation'] for e in rows if 'evaluation' in e.metadata)
            for scenario in saved['task']['scenarios']:
                values = measure(scenario, spec, rows)
                if values:
                    for value in values.values():
                        value['indices'] = [ids[i] for i in value['indices']]
                    scenario_metrics[scenario] = values
        verdict = dict(state=quality.acceptance_state(saved), missing=quality.missing_fields(saved),
                       code_required='code' in saved['task']['scenarios'] or quality.has_code_conflict(saved))
        verdict['reasons'] = [_GAPS.get(key, bi(key, key)) for key in verdict['missing']]
        return dict(metrics=metrics, failures=_failures(summary, selected), reads=reads, quality=verdict,
                    cards=[c['id'] for c in subset] if tid else subset,
                    baseline=saved, scenario_metrics=scenario_metrics)
    totals = scoped(range(len(events)))
    turns = [{**turn, **scoped(turn['indices'], turn['id'])} for turn in summary['turns']]
    coverage = dict(findings=len(findings), alerts=context['issues'], notes=len(findings)-context['issues'],
                    groups=len({c['code'] for c in cards}))
    return dict(scope='session', **totals, turns=turns, coverage=coverage, behavior=behavior_counts(summary))
