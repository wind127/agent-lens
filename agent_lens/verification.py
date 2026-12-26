"""Local, text-free paired observations. No identification by display ID alone."""
from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from decimal import Decimal
from statistics import median

from . import __version__, billing, quality
from .acceptance import compare_snapshots, is_completion, recorded, snapshot
from .accounting import METRICS, bi, complete_usage, usage_snapshot
from .boundaries import CALLS, user_request
from .case_evidence import case_fingerprints, check_cases

DEFINITION = 'agent-lens/attributed-11'
CONDITIONS = {
    'goal': bi('Task goal', '任务目标'),
    'code_start': bi('Starting revision', '代码起点'),
    'model': bi('Execution model', '执行模型'),
    'permissions': bi('Tool permissions', '工具权限'),
    'cache_state': bi('Cache conditions', '缓存条件'),
    'task_scale': bi('Task size', '任务规模'),
}


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'),
                                     ensure_ascii=False).encode('utf8', 'replace')).hexdigest()


def _number(x):
    return type(x) in (int, float) and 0 <= x <= 1e18


def _focus(card, index):
    code = card['code']
    metric = ('candidate_calls' if code in ('redundant_read', 'repeat_return') else
              'failed_calls' if code in ('execution_failure', 'failed_retry') else None)
    target = None
    if metric and card['indices']:
        first = card['indices'][0]
        target = index.get((first, card.get('path'))) if metric == 'candidate_calls' else index.get(first)
    return dict(code=code, indices=card['indices'], metric=metric, target=target)


def baseline(events, summary, indices, metrics, cards, turn=''):
    rows = [events[i] for i in indices]
    selected = set(indices)
    by_condition = defaultdict(list)
    for e in rows:
        for field in CONDITIONS:
            value = e.metadata.get(field)
            if field == 'goal':
                value = e.metadata.get('task_goal') or (e.input if user_request(e) else None)
            if recorded(value):
                by_condition[field].append(fingerprint(value))
    conditions = {}
    for key, values in by_condition.items():
        if key == 'goal' or len(set(values)) == 1:
            conditions[key] = fingerprint(values if key == 'goal' else values[0])
    checks = {}
    test_keys = {}
    observed = defaultdict(set)
    incomplete = set()
    for t in summary.get('tests', []):
        if t['index'] in selected:
            key = fingerprint((t['runner'], t.get('target')))
            test_keys[t['index']] = key
            prior = checks.get(key, {})
            largest = max(prior.get('required', 0), t.get('count') or 0)
            ids, problem = case_fingerprints(events[t['end']], t)
            # A later run may restore a subset, but cannot erase an unknown attempt.
            if ids is None:
                incomplete.add(key)
            else:
                observed[key].update(ids)
            if ids and (key in incomplete or len(ids) != len(observed[key])):
                ids, problem = None, 'invalid'
            checks[key] = dict(status=t['status'], count=t.get('count'), required=largest, steps=[t['index'], t['end']],
                               case_ids=ids, case_issue=problem, known=bool(t.get('target')))
    completions = [i for i,e in enumerate(rows) if 'task_completed' in e.metadata]
    completed = None
    if len(completions) == 1:
        end = completions[0]
        final = rows[end]
        if final.kind == 'assistant' and (final.metadata['task_completed'] is False
                                          or final.status in ('error', 'failed', 'failure')):
            completed = False
        elif is_completion(final) and not any(e.kind in CALLS or e.kind == 'tool_result' or user_request(e)
                                              for e in rows[end+1:]):
            completed = True
    coverage = [e.metadata['coverage'] for e in rows if 'coverage' in e.metadata]
    # Keep a count per semantic target including targets without a current warning.
    # A missing file or test is not evidence of zero redundant work on that target.
    targets, index = {}, {}
    candidate_evidence_complete = True
    for a in summary['accesses']:
        if a['index'] not in selected or not a['counted'] or a['mode'] != 'read':
            continue
        if a['reason'] == 'unknown':
            candidate_evidence_complete = False
        extent = 'whole_file' if a.get('attributed') else a.get('interval')
        key = fingerprint(('read', a['path'], extent))
        index[a['index'], a['path']] = key
        item = targets.setdefault(key, dict(count=0, unknown=False))
        item['count'] += int(bool(a.get('candidate')))
        item['unknown'] |= (a['reason'] == 'unknown' or not a['comparable_return']
                            or 'mixed_batch' in a['tags'])
    for c in summary['calls']:
        i = c['index']
        if i in selected:
            key = test_keys.get(i) or fingerprint((c['name'], events[i].input, events[i].path))
            index.setdefault(i, key)
            item = targets.setdefault(key, dict(count=0, unknown=False))
            item['count'] += int(c['status']=='error')
            item['unknown'] |= c['status'] not in ('ok', 'error')
    content = [(e.ts, e.kind, e.input, e.tool, e.path, e.output) for e in rows]
    return dict(version=__version__, definition=DEFINITION, scope='turn' if turn else 'session', turn=turn,
                identity=fingerprint(sorted({e.session_id for e in rows})), log=fingerprint(content),
                single=len({e.session_id for e in rows}) == 1, conditions=conditions,
                code_start_recorded='code_start' in by_condition,
                acceptance=snapshot(rows), task=quality.task_spec(rows),
                billing=billing.snapshot(events, selected, metrics, fingerprint, summary.get('replicas')),
                usage=usage_snapshot(events, selected, metrics, fingerprint, summary.get('replicas', {})),
                unparsed=any(e.kind == 'unknown' and e.name == 'Unparsed line' for e in rows),
                outstanding=sum(1 for r in summary['recoveries'] if r['index'] in selected and r['state'] != 'recovered'),
                completed=completed, multiple_tasks=not turn and len(summary.get('turns', ())) > 1,
                coverage=coverage[-1] if coverage and _number(coverage[-1]) and coverage[-1] <= 100 else None,
                checks=checks, issues={c['id']: _focus(c, index) for c in cards},
                candidate_evidence_complete=candidate_evidence_complete,
                targets=targets, evidence=metrics['evidence'], measured=metrics['coverage'],
                metrics={k: metrics[k] for k in METRICS if not k.startswith('savable_') and k!='duplicate_tokens'})


def _rows(before, after, mode):
    rows = []
    for key, (unit, label) in METRICS.items():
        if key.startswith('savable_') or key == 'duplicate_tokens':
            continue
        a, b = (s['metrics'].get(key) for s in (before, after))
        if not all(x is None or _number(x) for x in (a, b)):
            raise ValueError('Invalid metric')
        if key == 'cost':
            delta, percent, desc = billing.compare(before, after, mode)
        elif key == 'tokens' and (mode != 'rerun' or not all(complete_usage(s) for s in (before, after))
                                  or before['usage']['basis'] != after['usage']['basis']
                                  or before['scope'] != after['scope']
                                  or any(not before['conditions'].get(k)
                                         or before['conditions'][k] != after['conditions'].get(k)
                                         for k in ('cache_state','model'))):
            delta = percent = None
            desc = bi('Incomplete token usage or mismatched cache accounting.',
                      'Token 用量不完整或缓存计量口径不一致。')
        elif key in ('candidate_calls', 'candidate_bytes') and any(
                s.get('candidate_evidence_complete') is not True for s in (before, after)):
            delta = percent = None
            desc = bi('Incomplete reread evidence', '重读证据不完整')
        elif a is None or b is None or mode == 'reanalysis':
            delta = percent = None
            desc = bi('Definitions differ or values missing', '口径不同或存在缺测')
        else:
            delta = round(a-b, 10)
            percent = round(100*delta/a, 2) if a else None
            counts = [len(refs) if isinstance(refs, list) else 0
                      for refs in (s['evidence'].get(key) for s in (before, after))]
            desc = bi(f'Evidence steps {counts[0]} → {counts[1]}', f'证据步骤 {counts[0]} → {counts[1]}')
        if delta is not None and key in ('tool_ms','activity_ms'):
            text = ' → '.join(f"{n}/{s['metrics']['calls']}" for n,s in zip(counts,(before,after)))
            desc = bi('Timed calls ' + text, '已计时调用 ' + text)
            if any(n != s['metrics']['calls'] for n,s in zip(counts,(before,after))):
                delta = percent = None
                desc = bi('Incomplete timing ' + text, '计时不全 ' + text)
        rows.append(dict(id=key, unit=unit, label=label, before=a, after=b, delta=delta, percent=percent, coverage=desc))
    return rows


def _code_checks(before, after, reasons):
    a,b = before['coverage'], after['coverage']
    if not (_number(a) and _number(b)) or b < a:
        reasons.append(bi('Coverage missing or lower.', '测试覆盖信息不完整或覆盖下降。'))
    checks = []
    required = before['checks']
    if not required or set(required) != set(after['checks']):
        reasons.append(bi('Required test targets missing or changed.', '必要测试目标缺失或发生变化。'))
    for i, key in enumerate(dict.fromkeys([*required, *after['checks']]), 1):
        old, new = (s['checks'].get(key, {}) for s in (before, after))
        n, m = old.get('count'), new.get('count')
        cases = check_cases(old, new)
        checks.append(dict(target='Test '+str(i)+' · '+key[:8], before=old.get('status','missing'),
                           after=new.get('status','missing'), before_count=n, after_count=m, cases=cases,
                           before_indices=old.get('steps',[]), after_indices=new.get('steps',[])))
        if not (old.get('known') and new.get('known') and old.get('status') == new.get('status') == 'ok'
                and _number(n) and _number(m) and 0 < n <= m
                and n >= old['required'] and m >= new['required']):
            reasons.append(bi(f'Test {i} missing, failed, reduced or unconfirmed.', f'测试 {i} 缺失、未通过、数量减少或无法核实。'))
        elif cases['state'] == 'changed':
            reasons.append(bi(f"Test {i} omitted {cases['removed']} baseline case(s).",
                              f"测试 {i} 缺少 {cases['removed']} 个基线用例。"))
        elif cases['state'] not in ('same', 'expanded'):
            reasons.append(bi(f'Test {i} lacks a reliable case list.', f'测试 {i} 缺少可核对的完整用例清单。'))
    return checks


def _checklist_retention(before, after):
    """Same identifiers with different requirements do not preserve a check."""
    empty = dict(state='unknown', checks=None)
    result = compare_snapshots(before.get('acceptance', empty), after.get('acceptance', empty) or {})
    if not result['retained']:
        return result
    def definitions(run):
        task = run.get('task')
        groups = task.get('requirements') if isinstance(task, dict) else None
        if not isinstance(groups, dict):
            return {}
        return {key: (scenario, value) for scenario, group in groups.items()
                if isinstance(group, dict) for key, value in group.items()}
    a, b = definitions(before), definitions(after)
    shared = before['acceptance']['checks'].keys() & after['acceptance']['checks'].keys()
    changed = sum(a.get(key) != b.get(key) for key in shared)
    if changed:
        result.update(state='changed', changed=changed, retained=result['retained'] - changed)
    return result


def _consistent_counts(run):
    refs, measures = run['evidence'], run['metrics']
    for field in ('calls', 'candidate_calls', 'failed_calls'):
        indices = refs.get(field)
        if (not isinstance(indices, list) or not all(type(i) is int and i >= 0 for i in indices)
                or len(set(indices)) != len(indices) or len(indices) != measures.get(field)):
            return False
    return all(set(refs[key]).issubset(refs['calls']) for key in ('candidate_calls', 'failed_calls'))


def _scenarios(run):
    """Saved snapshots may predate the task declaration or contain arbitrary text."""
    task = run.get('task')
    names = task.get('scenarios') if isinstance(task, dict) else None
    return list(names) if quality._names(names, quality._METHOD) else ['unknown']


def _primary(run):
    task = run.get('task')
    metric = task.get('primary_metric') if isinstance(task, dict) else None
    if metric in quality._METRICS:
        return metric, METRICS[metric][0]
    return 'unknown', 'unknown'


def verify(before, after, issue=None):
    """Check independent conditions and quality before interpreting a decrease."""
    reasons = []
    mode = 'rerun'
    if any(run.get('definition') != DEFINITION or run.get('version') != __version__
           or not isinstance(run.get('task'), dict) for run in (before, after)):
        mode = 'reanalysis'
        reasons.append(bi('Recompute both logs with this analyzer. Recognition changes are not savings.',
                          '请用本版重算两份日志，识别变化不能计为实际节省。'))
    elif before['log'] == after['log'] or before['identity'] == after['identity']:
        mode = 'same_log'
        reasons.append(bi('Same session or copied log. Choose an independent run.', '同一会话或镜像，请选择独立复测。'))
    if (before['scope'] != after['scope'] or before['scope'] not in ('session','turn')
            or not all(x['single'] is True for x in (before, after))):
        reasons.append(bi('Select two single sessions or matching turns.', '请选择两个独立会话或对应的任务轮次。'))
    if before.get('multiple_tasks') or after.get('multiple_tasks'):
        reasons.append(bi('Select one task turn per log.', '包含多个任务，请分别选择对应轮次。'))
    acceptance = _checklist_retention(before, after)
    checklist_ok = (acceptance['before_state'] == acceptance['after_state'] == 'unknown'
                    or acceptance['state'] in ('same', 'expanded'))
    if not checklist_ok:
        reasons.append(bi('Acceptance checklist missing, inconsistent or not fully passed.',
                          '验收清单缺失、前后不一致或未全部通过。'))
    if before.get('unparsed') or after.get('unparsed'):
        reasons.append(bi('A log has unparsed records. Check the original export.',
                          '日志含无法解析的记录，请核对原始导出。'))
    verdict = quality.compare_quality(before, after)
    left, right = _scenarios(before), _scenarios(after)
    verdict.update(before_scenarios=left, after_scenarios=right,
                   scenario_matches=('unknown' not in left and set(left) == set(right)
                                     and before['task'].get('mode') in ('declared', 'legacy')
                                     and before['task'].get('mode') == after['task'].get('mode')
                                     and before['task'].get('methods') == after['task'].get('methods')
                                     and 'task_invalid' not in verdict['reason_codes']))
    for reason in verdict['reason_codes']:
        reasons.append(quality.QUALITY_REASONS.get(reason, quality.QUALITY_REASONS['task_invalid']))
    required = set()
    for run in (before, after):
        task = run.get('task')
        if isinstance(task, dict) and isinstance(task.get('scenarios'), list):
            required.update(quality.required_conditions(task))
        if quality.has_code_conflict(run):
            required.add('code_start')
    verdict['code_required'] = 'code_start' in required
    for key, label in CONDITIONS.items():
        if key not in required:
            continue
        a,b = (s['conditions'].get(key) for s in (before,after))
        if not a or not b or a != b:
            reasons.append(bi(label['en'] + (' differs.' if a and b else ' missing.'),
                              label['zh'] + ('不同。' if a and b else '缺失。')))
    if any(x['completed'] is False for x in (before, after)):
        reasons.append(bi('At least one run explicitly reports an incomplete task.', '至少一次运行明确记录了任务未完成。'))
    elif not all(x['completed'] is True for x in (before, after)):
        reasons.append(bi('Both runs must record task completion.', '缺少两次任务均完成的证据。'))
    if before.get('outstanding') or after.get('outstanding'):
        reasons.append(bi('A failure has no confirmed recovery.', '存在未确认恢复的失败调用。'))
    code_reasons = []
    checks = _code_checks(before, after, code_reasons) if verdict['code_required'] else []
    reasons.extend(code_reasons)
    for side, run in (('before', before), ('after', after)):
        state = verdict[side + '_state']
        verdict[side + '_state'] = quality.acceptance_state(run, validated_state=state)
        if quality.missing_required_cases(run) and 'required_cases' not in verdict['reason_codes']:
            verdict['reason_codes'].append('required_cases')
            reasons.append(bi('A predeclared test case was omitted.', '未执行事先声明的必要用例。'))
    if not reasons and (verdict['before_state'] != 'passed' or verdict['after_state'] != 'passed'):
        reasons.append(bi('Acceptance is incomplete.', '验收未通过或证据不完整。'))
    if verdict['code_required'] and (any(c['cases']['state'] == 'changed' for c in checks)
            or all(_number(s.get('coverage')) for s in (before,after)) and after['coverage'] < before['coverage']):
        verdict['after_state'] = 'failed'
    elif (verdict['code_required'] and verdict['after_state'] == 'passed'
          and before['checks'].keys() - after['checks'].keys()):
        # A legacy log may be silent about a whole baseline target. Explicit
        # omissions of declared cases have already been classified as failures.
        verdict['after_state'] = 'unknown'
    verdict['acceptance_matched'] = (mode == 'rerun' and verdict['scenario_matches']
                                     and checklist_ok and not code_reasons and not verdict['reason_codes']
                                     and verdict['before_state'] == verdict['after_state'] == 'passed')
    states = {'passed': bi('Passed', '通过'), 'unknown': bi('Unknown', '未知'), 'failed': bi('Failed', '失败')}
    old, new = states[verdict['before_state']], states[verdict['after_state']]
    verdict['label'] = bi(f"Acceptance {old['en']} → {new['en']}", f"验收 {old['zh']} → {new['zh']}")
    rows = _rows(before, after, mode)
    task = after.get('task') if isinstance(after.get('task'), dict) else {}
    metric = task.get('primary_metric')
    if metric not in quality._METRICS:
        metric = 'candidate_calls'
    if not all(_consistent_counts(run) for run in (before, after)):
        reasons.append(bi('Call counts do not match the recorded steps.', '调用数量与证据步骤不一致。'))
    if not issue and metric == 'activity_ms' and any(
            run['evidence'].get('activity_ms') != run['evidence'].get('calls')
            or run['measured'].get('timed') != run['metrics'].get('calls') for run in (before, after)):
        reasons.append(bi('Active time requires timing for every call.', '活动时长要求所有调用均有计时证据。'))
    if not issue and metric == 'candidate_calls':
        if any(run.get('candidate_evidence_complete') is not True for run in (before, after)):
            reasons.append(bi('Incomplete reread evidence prevents a full candidate count.',
                              '部分重读证据不完整，无法确认候选调用总数。'))
        for ref in before['issues'].values():
            if ref['metric'] != metric:
                continue
            if any(s['targets'].get(ref['target'], {}).get('unknown', True) for s in (before,after)):
                reasons.append(bi('A baseline read target or complete return is missing.',
                                  '缺少基线对应的读取目标或完整返回。'))
                break
    if issue:
        focus = before['issues'][issue]
        metric = focus['metric']
        if metric:
            prior, current = (x['targets'].get(focus['target']) for x in (before, after))
            x = y = None
            desc = bi('The same operation or range cannot be checked.', '无法核对相同操作或读取范围。')
            if not prior or not current or prior['unknown'] or current['unknown']:
                reasons.append(desc)
            elif any(type(row.get('count')) is not int or not _number(run['metrics'].get(metric))
                     or not 0 <= row['count'] <= run['metrics'][metric]
                     for row, run in ((prior, before), (current, after))):
                desc = bi('Selected count is inconsistent with the scope.', '所选目标的次数与范围统计不符。')
                reasons.append(desc)
            else:
                x,y = prior['count'], current['count']
                desc = bi('Same operation or range', '同一操作或范围')
            rows.insert(0, dict(id='target', label=bi('Selected target · '+METRICS[metric][1]['en'],
                              '所选目标 · '+METRICS[metric][1]['zh']), unit='call', before=x, after=y,
                              delta=x-y if mode=='rerun' and x is not None else None,
                              percent=round(100*(x-y)/x, 2) if x and mode=='rerun' else None, coverage=desc))
            metric = 'target'
        else:
            reasons.append(bi('This finding needs a manual evidence check.', '此提示需要人工核对，不能以数量下降判定有效。'))
    target = next((r for r in rows if r['id'] == metric), None)
    if metric in ('tokens', 'cost') and target['delta'] is None:
        reasons.append(target['coverage'])
    if not reasons and (target is None or target['delta'] is None):
        reasons.append(bi('Incomplete measurement for the selected metric.', '所选指标的计量证据不完整。'))
    comparable = not reasons
    reduction = target['delta'] if comparable else None
    improved = reduction is not None and reduction > 0
    if comparable and not improved:
        reasons.append(bi('No measured decrease in the target metric.', '所选指标没有可核实的下降。'))
    return dict(mode=mode, focus=metric, comparable=comparable, verified=comparable and improved,
                strict_reduction=reduction, quality_preserved=None, quality=verdict,
                before_coverage=before['coverage'], after_coverage=after['coverage'],
                before_completed=before['completed'], after_completed=after['completed'],
                reasons=reasons, checks=checks, acceptance=acceptance,
                metrics=rows, before_turn=before['turn'], after_turn=after['turn'])


def group_key(base):
    """Never expose the matching fingerprints as group labels."""
    checks = sorted((k, sorted(v.get('case_ids') or [])) for k,v in base['checks'].items())
    checklist = sorted((base.get('acceptance') or {}).get('checks') or {})
    bill = base.get('billing')
    task = base.get('task') if isinstance(base.get('task'), dict) else {}
    # The declaration fingerprint covers material, protocol, standards and test IDs.
    return fingerprint((base.get('definition'), base['scope'], base['conditions'], checks, checklist,
                        task.get('mode'), sorted(_scenarios(base)), task.get('methods'),
                        task.get('fingerprint'), _primary(base),
                        (base.get('usage') or {}).get('basis') if task.get('primary_metric') == 'tokens' else None,
                        bill.get('basis') if isinstance(bill, dict) else None))


def _aggregate(pairs, ids, before, after, total_pairs):
    values = defaultdict(list)
    charges = []
    for i in ids:
        for row in pairs[i-1]['metrics']:
            if row['delta'] is not None:
                if row['id'] == 'cost':
                    charges.append((Decimal(before[i-1]['billing']['subtotal']),
                                    Decimal(after[i-1]['billing']['subtotal'])))
                else:
                    values[row['id']].append(row['delta'])
    rows = []
    for k,v in values.items():
        rows.append(dict(id=k, unit=METRICS[k][0], label=METRICS[k][1],
                         median=median(v), min=min(v), max=max(v), n=len(v)))
    if charges:
        rows.append(dict(id='cost', unit=METRICS['cost'][0], label=METRICS['cost'][1],
                         **billing.distribution(charges, total_pairs)))
    return rows


def _group_summary(pairs, all_ids, before, after, expected):
    valid = [i for i in all_ids if pairs[i-1]['comparable']]
    excluded = [dict(pair=i, reasons=pairs[i-1]['reasons']) for i in all_ids if not pairs[i-1]['comparable']]
    base = before[all_ids[0]-1]
    metric, unit = _primary(base)
    metrics = _aggregate(pairs, valid, before, after, expected)
    primary = next((row for row in metrics if row['id'] == metric), {})
    return dict(all_pairs=all_ids, pairs=valid, total_pairs=len(all_ids), valid_pairs=len(valid),
                excluded=excluded, scenarios=_scenarios(base), primary_metric=metric, unit=unit,
                median_reduction=primary.get('median'), min_reduction=primary.get('min'),
                max_reduction=primary.get('max'), metrics=metrics)


def _test_match(before, after):
    """Target-level match only. A matching target may still have dropped cases."""
    passed = {k for k, v in before['checks'].items() if v.get('known') and v.get('status') == 'ok'}
    current = {k: v.get('status') for k, v in after['checks'].items() if v.get('known')} if after else {}
    return len(passed), bool(passed) and passed.issubset(current) and all(v == 'ok' for v in current.values())


def cohort(before, after, *, study=None):
    if after and len(before) != len(after):
        raise ValueError('Align the pairs before computing the cohort.')
    for key in ('identity', 'log'):
        values = [run[key] for side in (before, after) for run in side if run is not None]
        if len(set(values)) != len(values):
            raise ValueError('Duplicate session or export. Select distinct runs.')
    pairs, grouped = [], defaultdict(list)
    for i, (a, b) in enumerate(zip(before, after), 1):
        grouped[group_key(a), study.strata[i-1] if study else None].append(i)
        if b is None:
            pairs.append(dict(mode='missing_retest', comparable=False, verified=False,
                              strict_reduction=None, quality_preserved=None, metrics=[], checks=[],
                              quality=dict(before_scenarios=_scenarios(a), after_scenarios=['unknown'],
                                           code_required='code' in _scenarios(a) or quality.has_code_conflict(a),
                                           before_state=quality.acceptance_state(a), after_state='unknown',
                                           scenario_matches=False, acceptance_matched=False, reason_codes=[]),
                              reasons=[bi('Retest not supplied.', '未提供复测。')]))
        else:
            pairs.append(verify(a, b))
        pairs[-1]['check_count'], pairs[-1]['matched_checks'] = (
            _test_match(a, b) if pairs[-1]['quality']['code_required'] else (0, False))
    groups = [_group_summary(pairs, ids, before, after, study.planned[key] if study else len(ids))
              for (_, key), ids in grouped.items()]
    effects = (study.evaluate(before, after) if study else
               dict(planned=None, observed=sum(b is not None for b in after)))
    for row in effects.get('pairs', ()):
        if row['selection']:
            pairs[row['selection']-1]['quality_preserved'] = row['quality_preserved']
    return dict(pairs=pairs, valid_pairs=sum(len(g['pairs']) for g in groups), total_pairs=len(pairs),
                effects=effects,
                missing_retests=sum(b is None for b in after), groups=groups,
                code_pairs=sum(p['quality']['code_required'] for p in pairs),
                matched_checks=sum(p['matched_checks'] for p in pairs),
                matched_acceptance=sum(p['quality']['acceptance_matched'] for p in pairs),
                median_reduction=groups[0]['median_reduction'] if len(groups)==1 else None,
                metrics=groups[0]['metrics'] if len(groups)==1 else [])
