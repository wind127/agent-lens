"""Shared CLI and standalone report labels. Decisions come from the analyzer."""
from .accounting import METRICS, bi
from .quality import QUALITY_REASONS

OLDER = bi('Older result. Reanalyze with the current version.', '旧版结果，请用当前版本重新分析。')
LEGACY = bi('No scenario declared. Using legacy code checks.', '未声明场景，沿用代码验收。')
NO_COVERAGE = bi('Code coverage does not apply.', '代码覆盖率不适用。')
UNKNOWN = bi('Unknown', '未知')
SCENARIOS = {
    'code': bi('Software development', '软件开发'), 'writing': bi('Academic writing', '论文写作'),
    'experiment': bi('Scientific experiments', '科学实验'), 'analysis': bi('Data analysis', '数据分析'),
    'literature': bi('Literature review', '文献调研'), 'office': bi('Office work', '日常办公'),
    'other': bi('Other', '其他'),
}
STATES = {'passed': bi('Passed', '通过'), 'failed': bi('Failed', '失败')}
RULE_STATES = {'triggered': bi('Confirmed triggers', '已确认触发'),
               'unknown': bi('Unconfirmed', '待核实'), 'not_triggered': bi('Not triggered', '未触发')}
METRIC_GAPS = {
    **QUALITY_REASONS,
    'missing_denominator': bi('No denominator', '缺少分母'),
    'missing_required_tests': bi('Required case list missing', '缺少必测用例清单'),
    'missing_resource': bi('Resource data missing', '资源记录不全'),
    'missing_bill': bi('Billing evidence missing', '缺少计费证据'),
    'missing_defect_review': bi('No defect review', '缺少缺陷检查'),
    'missing_rework': bi('No rework log', '缺少返工记录'),
    'missing_review': bi('Review evidence missing', '缺少核查证据'),
    'missing_delivery': bi('No delivery record', '缺少交付记录'),
    'partial_evidence': bi('Partial evidence', '证据不完整'),
}
SCENARIO_METRICS = {
    'test_pass_rate': bi('Test pass rate', '测试通过率'), 'defects': bi('Defects', '缺陷'),
    'rework_batches': bi('Rework batches', '返工批次'), 'revision_rounds': bi('Revision rounds', '修改轮次'),
    'citation_accuracy': bi('Citation accuracy', '引用准确性'), 'citation_coverage': bi('Citations checked', '引文核查覆盖率'),
    'omitted_requirements': bi('Requirements omitted', '要求遗漏'),
    'run_success_rate': bi('Experiment success rate', '实验成功率'), 'reproducibility': bi('Reproducibility', '可复现性'),
    'wall_ms': bi('Elapsed time', '实耗时间'), 'cpu_ms': bi('CPU time', 'CPU 时间'),
    'gpu_ms': bi('GPU time', 'GPU 时间'), 'peak_memory_bytes': bi('Peak memory', '峰值内存'),
    'cost': bi('Cost', '费用'),
}


def scenarios(names, lang):
    return ' + '.join(SCENARIOS.get(name, UNKNOWN)[lang] for name in names) or UNKNOWN[lang]


def unit_name(unit, lang):
    return ('次' if lang == 'zh' else 'calls') if unit == 'call' else unit


def value(n, lang, suffix=''):
    return UNKNOWN[lang] if n is None else f'{n}{suffix}'


def single_lines(info, lang):
    zh = lang == 'zh'
    base = info.get('baseline', {})
    task, verdict = base.get('task'), info.get('quality')
    if not task or not verdict:
        yield OLDER[lang]
        return
    yield scenarios(task['scenarios'], lang) + ' · ' + ('验收 ' if zh else 'Acceptance ') + STATES.get(
        verdict['state'], UNKNOWN)[lang]
    if task['mode'] == 'legacy':
        yield LEGACY[lang]
    metric = task['primary_metric']
    unit, label = METRICS[metric]
    yield f"{label[lang]} {value(info['metrics'][metric], lang, ' ' + unit_name(unit, lang))}"
    if verdict['code_required']:
        yield ('代码覆盖率 ' if zh else 'Code coverage ') + value(base['coverage'], lang, '%')
    elif task['mode'] == 'declared':
        yield NO_COVERAGE[lang]
    for name, check in task['profiles'].items():
        if check['required']:
            yield (scenarios([name], lang) + (' · 通过 ' if zh else ' · Passed ')
                   + f"{check['passed']}/{check['required']}")
    for reason in verdict['reasons']:
        yield reason[lang]


def comparison_lines(pair, lang, *, show_reduction=True):
    zh = lang == 'zh'
    quality = pair.get('quality') or {}
    if 'before_scenarios' not in quality or pair.get('mode') == 'reanalysis':
        yield OLDER[lang]
        return
    before, after = (scenarios(quality[k + '_scenarios'], lang) for k in ('before', 'after'))
    yield before if before == after else f'{before} → {after}'
    yield quality['label'][lang]
    check = pair['acceptance']
    if check.get('before_count') is not None:
        yield (('清单 · 保留 ' if zh else 'Checklist · Retained ')
               + f"{value(check['retained'], lang)}/{check['before_count']}")
    focus = next((r for r in pair['metrics'] if r['id'] == pair['focus']), None)
    if focus:
        unit = unit_name(focus['unit'], lang)
        yield (f"{focus['label'][lang]} {value(focus['before'], lang)} → "
               f"{value(focus['after'], lang)} {unit}")
        if show_reduction:
            yield ('严格减量 ' if zh else 'Verified difference ') + value(pair['strict_reduction'], lang, ' ' + unit)
    if quality['code_required']:
        yield (('代码覆盖率 ' if zh else 'Code coverage ')
               + f"{value(pair['before_coverage'], lang, '%')} → {value(pair['after_coverage'], lang, '%')}")
    elif 'unknown' not in quality['before_scenarios'] + quality['after_scenarios']:
        yield NO_COVERAGE[lang]


def metric_lines(info, lang):
    for fields in info.get('scenario_metrics', {}).values():
        for key, item in fields.items():
            number, unit = item['value'], item['unit']
            text = value(number, lang, ' ' + unit)
            if number is not None and unit == 'ratio':
                text = f"{number:.1%} ({item['numerator']}/{item['denominator']})"
            if item['missing_reason']:
                text += ' · ' + METRIC_GAPS.get(item['missing_reason'], UNKNOWN)[lang]
            yield SCENARIO_METRICS.get(key, bi(key, key))[lang] + ' ' + text, item['indices']
