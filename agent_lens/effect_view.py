"""One content-free set of headings, evidence links and labels for CLI, HTML and dashboard."""
from __future__ import annotations

from .accounting import METRICS, bi
from .presentation import SCENARIO_METRICS, STATES, UNKNOWN, scenarios, unit_name

REASONS = {
    'missing_baseline': bi('Missing baseline', '缺少基线'),
    'missing_retest': bi('Missing retest', '缺少复测'),
    'comparison': bi('Incompatible task, version or conditions', '任务、口径或运行条件不一致'),
    'task_scope': bi('Task or target differs from plan', '任务范围或目标与计划不符'),
    'conditions': bi('Conditions differ from plan', '运行条件与计划不符'),
    'window': bi('Run outside window or missing time zone', '不在预定时间窗内或缺少时区'),
    'review_scope': bi('Required review could not be traced', '无法追溯必查项'),
    'change_record': bi('Plan, change or revision unconfirmed', '未确认计划、唯一改动或版本'),
    'trigger': bi('Rule trigger unconfirmed', '规则触发证据不足'),
    'step': bi('Step and call links unconfirmed', '步骤与调用关联不足'),
    'overlap': bi('Runs overlap', '运行时段重叠'),
    'acceptance': bi('Acceptance incomplete or failed', '验收未通过或缺证据'),
    'measurement': bi('Incomplete comparison evidence', '比较证据不足'),
    'quality_missing': bi('Quality preservation unknown', '质量保持未知'),
    'quality_regression': bi('Quality loss exceeds tolerance', '质量退化超出容差'),
    'acceptance_failed': bi('A retest failed a required check', '复测存在未通过的必查项'),
    'incomplete_group': bi('Planned observations are missing or split across incompatible groups',
                           '预定记录缺失或分属不可合并的组'),
    'more_pairs': bi('More independent pairs required', '需补足预定的独立配对次数'),
    'alternate_order': bi('Repeat with the order reversed', '请交换两种方案的运行顺序再复测'),
    'goal_not_met': bi('No decrease on the registered objective', '预定目标未下降'),
}
DECISIONS = {
    'restore': bi('Restore the previous version', '停止推广，恢复原方案'),
    'collect_evidence': bi('Collect missing evidence', '补齐证据'),
    'observe': bi('Continue observing', '继续观察'),
    'unproven': bi('Benefit unconfirmed', '收益未证实'),
    'keep': bi('Keep within the tested scope', '建议在已验证范围内保留'),
}


def _numbers(ids):
    return ', '.join('#' + str(i) for i in ids)


def _number(n, lang):
    if n is None:
        return UNKNOWN[lang]
    if isinstance(n, float) and n.is_integer():
        return str(int(n))
    return str(n)


def _quality(data, lang):
    if not data:
        return UNKNOWN[lang]
    return f"{data['numerator']}/{data['denominator']} ({data['value']:.2%})"


def _distribution(group, lang):
    zh = lang == 'zh'
    counts = group['quality_transitions']
    labels = (('passed_to_passed', '持续通过', 'Pass → pass'), ('failed_to_passed', '失败转通过', 'Fail → pass'),
              ('passed_to_failed', '通过转失败', 'Pass → fail'), ('failed_to_failed', '持续失败', 'Fail → fail'),
              ('unknown', '未知', 'Unknown'))
    return ' · '.join((cn if zh else en) + ' ' + str(counts[k]) for k, cn, en in labels)


def _stats(part, unit, lang):
    zh = lang == 'zh'
    count = f"{part['resource_pairs']}/{part['planned']}"
    good = f"{part['preserved']}/{part['planned']}"
    loss = part['regressions']
    median = _number(part['median'], lang)
    spread = '' if part['median'] is None else f" ({part['min']} … {part['max']}) {unit}"
    yield (f"资源可比 {count} · 减少量中位数 {median}{spread}" if zh else
           f"Comparable resources {count} · Median reduction {median}{spread}")
    yield _distribution(part, lang)
    diff = part['median_quality_delta']
    change = UNKNOWN[lang] if diff is None else f'{100*diff:+.3g} ' + ('个百分点' if zh else 'pp')
    yield (f"质量保持 {good} · 超出容差 {loss} · 质量变化中位数 {change}" if zh else
           f"Quality preserved {good} · Beyond tolerance {loss} · Median quality change {change}")


def _group(group, lang):
    zh = lang == 'zh'
    kind = (bi('Rule', '规则') if group['change_kind'] == 'rule' else bi('Workflow', '工作流'))[lang]
    a, b = group['versions']
    metric, guard = group['metric'], group['quality_metric']
    title = (f"G{group['group']} · {kind} #{group['target']} · v{a} → v{b} · "
             + scenarios(group['scenarios'], lang) + ' · ' + METRICS[metric][1][lang])
    count = f"{group['linked']}/{group['planned']}"
    minimum = group['min_pairs']
    lines = [f'关联证据完整 {count} · 预定至少 {minimum} 对' if zh else
             f'Linked evidence {count} · Minimum {minimum} pairs']
    if group['status'] == 'single_pair':
        lines.append('单对仅供观察。' if zh else 'One observed pair only.')
    if guard:
        label = SCENARIO_METRICS.get(guard['id'], bi('Reviewed rate', '核查比例'))[lang]
        direction = (bi('Higher is better', '越高越好') if guard['direction'] == 'higher'
                     else bi('Lower is better', '越低越好'))[lang]
        limit = guard['tolerance'] * 100
        lines.append(f'{label} · {direction} · ' + (f'容许退化 {limit:g} 个百分点' if zh else
                                                   f'Tolerated loss {limit:g} pp'))
    else:
        lines.append(REASONS['quality_missing'][lang])
    lines.extend(_stats(group, unit_name(group['unit'], lang), lang))
    return dict(kind='group', title=title, lines=lines, pairs=group['pairs'])


def _decision(advice, lang):
    zh = lang == 'zh'
    group, adjustment = advice['group'], advice['adjustment']
    title = f"G{group} · " + DECISIONS[advice['decision']][lang]
    metric = METRICS[advice['metric']]
    unit = unit_name(metric[0], lang)
    stat = (bi('Total', '总量') if advice['statistic'] == 'total' else bi('Median per pair', '配对中位数'))[lang]
    value = _number(advice['difference'], lang)
    target = advice['target']
    coverage = f"{target['n']}/{advice['scope']['planned']}"
    lines = [REASONS[reason][lang] for reason in advice['reasons']]
    lines.append(f"目标 · 降低{metric[1][lang]} · {stat} · 减少量 {value} {unit} · 可比 {coverage}" if zh else
                 f"Objective · Reduce {metric[1][lang]} · {stat} · Reduction {value} {unit} · Comparable {coverage}")
    if target['subset']:
        lines.append('仅列有效子集，整组总量未知。' if zh else 'Valid subset only. Overall total unknown.')
    cost = advice['cost']
    if cost['total_reduction'] is not None:
        amounts = ' → '.join(_number(cost['total_'+k], lang) for k in ('before','after'))
        total = _number(cost['total_reduction'], lang)
        typical = _number(cost['median'], lang)
        lines.append(f'总支出 {amounts} USD · 总减量 {total} USD · 单次减量中位数 {typical} USD' if zh else
                     f'Total spend {amounts} USD · Total reduction {total} USD · Median reduction {typical} USD')
        if advice['total_cost_increased']:
            lines.append('总费用上升，不能据此宣称省钱。' if zh else 'Total spending rose. Do not claim cost savings.')
    else:
        lines.append('缺少完整可比的账单，总费用变化未知。' if zh else
                     'Incomplete comparable billing. Change in total spending unknown.')
    kind = (bi('Rule', '规则') if adjustment['kind']=='rule' else bi('Workflow', '工作流'))[lang]
    source = f"{kind} #{adjustment['target']} · v{adjustment['before']} → v{adjustment['after']}"
    a, b = adjustment['before_ref'], adjustment['after_ref']
    if a is not None and a == b:
        ref = (bi('Step number', '步骤编号') if adjustment['kind'] == 'workflow' else bi('Line number', '行号'))[lang]
        action = f'{kind}版本变更，{ref}仍为 {a}' if zh else f'{kind} version changed. {ref} remains {a}.'
    elif adjustment['kind'] == 'workflow':
        action = f'步骤 {a} 改为步骤 {b}' if zh else f'Replace step {a} with step {b}'
    elif b is None:
        action = f'移除规则行 {a}' if zh else f'Remove rule line {a}'
    elif a is None:
        action = f'启用规则行 {b}' if zh else f'Enable rule line {b}'
    else:
        action = f'规则行 {a} 改用新版第 {b} 行' if zh else f'Replace rule line {a} with revised line {b}'
    previous = advice['rollback']['restore_revision']
    lines.append((f'仅适用于 G{group} 的运行条件 · ' if zh else f'Only under G{group} conditions · ') + source)
    lines.append(('本次验证的调整 · ' if zh else 'Tested change · ') + action)
    lines.append(f'保留全部必查项。质量超限或漏验时恢复 v{previous} 并重新核查。' if zh else
                 f'Retain all required checks. If quality drops too far or a check is lost, restore v{previous} and recheck.')
    return dict(kind='decision', title=title, lines=lines, pairs=advice['pairs'])


def _evidence(data, lang):
    zh = lang == 'zh'
    pieces = []
    if data['triggered'] is False:
        pieces.append('按计划未触发' if zh else 'Not triggered as planned')
    elif data['triggered']:
        if data['rule_line']:
            pieces.append(('规则行 ' if zh else 'Rule line ') + str(data['rule_line']))
            pieces.append(('读取 ' if zh else 'Read ') + _numbers(i+1 for i in data['rule_reads']))
        if data['step_id']:
            pieces.append(('步骤 ' if zh else 'Step ') + str(data['step_id']))
        pieces.append(('调用 ' if zh else 'Calls ') + _numbers(i+1 for i in data['calls']))
        pieces.append(_number(data['activity_ms'], lang) + ' ms')
    if data['reviews']:
        pieces.append(('核查 ' if zh else 'Reviews ') + _numbers(i+1 for i in data['reviews']))
    if data['quality'] and data['quality']['indices']:
        pieces.append(('质量证据 ' if zh else 'Quality evidence ') + _numbers(i+1 for i in data['quality']['indices']))
    return ' · '.join(pieces)


def _pair(row, lang):
    zh = lang == 'zh'
    state = lambda side: STATES.get(row[side]['state'], UNKNOWN)[lang]
    label = '配对' if zh else 'Pair'
    title = f"{label} #{row['pair']} · G{row['group']} · {state('before')} → {state('after')}"
    if row['selection']:
        title += (' · 所选基线 ' if zh else ' · Selected baseline ') + str(row['selection'])
    lines = []
    if row['selection']:
        a, b = _quality(row['before']['quality'], lang), _quality(row['after']['quality'], lang)
        diff = row['quality_delta']
        delta = UNKNOWN[lang] if diff is None else f'{diff*100:+.3g} ' + ('个百分点' if zh else 'pp')
        lines.append(('质量 ' if zh else 'Quality ') + f'{a} → {b} · {delta}')
        metric = METRICS[row['metric']][1][lang]
        unit = unit_name(row['unit'], lang)
        values = ' → '.join(_number(row['resource_'+side], lang) for side in ('before','after'))
        decrease = _number(row['reduction'], lang)
        lines.append(f'{metric} {values} {unit} · ' + (f'严格减量 {decrease}' if zh else f'Verified difference {decrease}'))
        if row['coverage']:
            lines.append(row['coverage'][lang])
        for key, resource in row['resources'].items():
            if key == row['metric'] or resource['before'] is None and resource['after'] is None:
                continue
            amounts = ' → '.join(_number(resource[s], lang) for s in ('before','after'))
            unit = unit_name(resource['unit'], lang)
            delta = _number(resource['delta'], lang)
            lines.append(f"{METRICS[key][1][lang]} {amounts} {unit} · " +
                         (f'观察减量 {delta}' if zh else f'Observed reduction {delta}'))
        for key in dict.fromkeys((row['metric'], 'cost')):
            data = row['resources'][key]
            steps = [_numbers(i+1 for i in data[side+'_steps']) for side in ('before','after')]
            if any(steps):
                name = METRICS[key][1][lang]
                lines.append(name + ('证据 ' if zh else ' evidence ') + ' → '.join(s or UNKNOWN[lang] for s in steps))
        for side, name in (('before', '基线' if zh else 'Baseline'), ('after', '复测' if zh else 'Retest')):
            refs = _evidence(row[side], lang)
            if refs:
                lines.append(name + ' · ' + refs)
        if row['quality_preserved'] is True:
            lines.append('质量在容差内' if zh else 'Quality within tolerance')
        if not row['linked']:
            lines.append('仅展示观察差异，无法归因。' if zh else 'Observed differences only. Attribution unconfirmed.')
    lines.extend(REASONS[k][lang] for k in row['reasons'])
    return dict(kind='pair', title=title, lines=lines, pair=row['pair'], selection=row['selection'])


def sections(data, lang):
    zh = lang == 'zh'
    count = data['observed']
    if data['planned'] is None:
        return [dict(kind='overview', title=(f'已观察 {count} 对，未登记适用范围。' if zh else
                     f'Observed {count} pairs. Eligible population not registered.'), lines=[])]
    scope = f"{data['planned']} · " + ('已观察 ' if zh else 'Observed ') + str(count)
    intro = ('规则与工作流效果 · 预定 ' if zh else 'Rule and workflow effects · Planned ') + scope
    groups = data['groups']
    note = ('序号按计划排列，版本号为本报告内的代号。观察差异不能单独证明因果。' if zh else
            'Plan order and local version aliases. Observations alone do not establish causation.')
    result = [dict(kind='overview', title=intro, lines=[note, _distribution(data, lang)])]
    for group, advice in zip(groups, data['recommendations']):
        result.extend((_group(group, lang), _decision(advice, lang)))
    for window in data['trend']:
        title = ('时间窗 ' if zh else 'Window ') + str(window['window'])
        lines, links = [], []
        if window['version_break']:
            lines.append('版本变更，分段解读。' if zh else 'Version changed. Start a new comparison.')
        if window['mix_changed']:
            lines.append('样本构成变化，按组比较。' if zh else 'Sample mix changed. Compare within groups.')
        if not window['groups']:
            lines.append('无样本' if zh else 'No samples')
        for part in window['groups']:
            group = groups[part['group']-1]
            links.extend(part['pairs'])
            lines.append(f"G{part['group']} · " + _numbers(part['pairs']))
            lines.extend(_stats(part, unit_name(group['unit'], lang), lang))
        result.append(dict(kind='window', title=title, lines=lines, pairs=links))
    result.extend(_pair(row, lang) for row in data['pairs'])
    return result
