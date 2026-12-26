"""Validate a frozen comparison design. It contains labels, never paths to open."""
from __future__ import annotations

from datetime import datetime

from .acceptance import _label
from .quality import _METHOD, _METRICS
from .verification import fingerprint

RATES = {
    'code': ('test_pass_rate',),
    'writing': ('citation_accuracy', 'citation_coverage'),
    'experiment': ('run_success_rate', 'reproducibility'),
    'analysis': ('data_accuracy', 'analysis_completeness'),
    'literature': ('source_coverage',),
    'office': ('task_completion', 'format_compliance'),
}
REVISIONS = ('rule_revision', 'workflow_revision', 'dependencies_revision')


def timestamp(value):
    """Use absolute instants, so results never depend on the local machine's zone."""
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.removesuffix('Z') + ('+00:00' if value.endswith('Z') else ''))
        return parsed.timestamp() if parsed.tzinfo else None
    except (ValueError, OverflowError, OSError):
        return None


def _require(ok, section):
    if not ok:
        raise ValueError(f'Invalid effect plan. Check {section}.')


def labels(items, *, empty=False):
    return (isinstance(items, list) and (empty or bool(items)) and all(map(_label, items))
            and len(set(items)) == len(items))


def _index(plan, section):
    rows = plan.get(section)
    _require(isinstance(rows, list) and rows and all(isinstance(r, dict) for r in rows)
             and labels([r.get('id') for r in rows]), section)
    return {row['id']: row for row in rows}


def _positive(n):
    return type(n) is int and 0 < n <= 2**53 - 1


def _quality(change):
    guard = change.get('quality_metric')
    if guard is None:
        return  # A plan without guardrails can describe changes but cannot establish preservation.
    _require(isinstance(guard, dict) and guard.get('scenario') in change['scenarios'], 'quality_metric.scenario')
    key, tolerance = guard.get('id'), guard.get('tolerance')
    fields = {'scenario', 'id', 'direction', 'tolerance'}
    _require(type(tolerance) in (int, float) and 0 <= tolerance <= 1, 'quality_metric.tolerance')
    if key == 'review_rate':
        fields.update(('requirement_id', 'population', 'required'))
        _require(guard.get('requirement_id') in change['requirements'] and _label(guard.get('population'))
                 and _positive(guard.get('required')) and guard.get('direction') in ('higher', 'lower'),
                 'review_rate scope')
    else:
        _require(key in RATES.get(guard['scenario'], ()) and guard.get('direction') == 'higher',
                 'quality_metric.id and direction')
    _require(set(guard) == fields, 'quality_metric fields')


def _change(change):
    kind = change.get('change_kind')
    fields = {'id', 'change_kind', 'target', 'task_id', 'scenarios', 'requirements', 'min_pairs',
              'before', 'after', 'quality_metric', 'resource'}
    _require(change.keys() <= fields, 'change fields')
    _require(kind in ('workflow', 'rule') and _label(change.get('target')) and _label(change.get('task_id')),
             'change_kind, target and task_id')
    _require(labels(change.get('scenarios')) and all(s in _METHOD for s in change['scenarios'])
             and labels(change.get('requirements'), empty=set(change['scenarios']) <= {'code', 'experiment'}),
             'scenarios and requirements')
    _require(_positive(change.get('min_pairs')) and change['min_pairs'] >= 2, 'min_pairs')
    resource = change.get('resource')
    _require(isinstance(resource, dict) and set(resource) == {'metric', 'statistic'}
             and resource['metric'] in _METRICS and resource['statistic'] in ('median', 'total'), 'resource')
    for side in ('before', 'after'):
        version = change.get(side)
        _require(isinstance(version, dict) and all(_label(version.get(k)) for k in REVISIONS)
                 and type(version.get('triggered')) is bool, 'revisions and expected triggers')
        fields = {*REVISIONS, 'triggered'}
        if kind == 'workflow' or version['triggered']:
            ref = 'step_id' if kind == 'workflow' else 'rule_line'
            _require(version['triggered'] and _positive(version.get(ref)), ref)
            fields.add(ref)
        _require(set(version) == fields, 'version fields')
    a, b = change['before'], change['after']
    _require([key for key in REVISIONS if a[key] != b[key]] == [kind + '_revision']
             and (a['triggered'] or b['triggered']), 'one changed revision')
    _quality(change)


def registration(plan_id, item, change, side):
    """Exact run header shared by import and evidence verification."""
    return dict(plan_digest=plan_id, pair_id=item['id'], change_id=change['id'], side=side,
                task_id=change['task_id'], changed_targets=[change['target']],
                **{k: change[side][k] for k in REVISIONS})


def validate(plan):
    """Return the canonical identifier to record at the start of each independent run."""
    _require(isinstance(plan, dict) and set(plan) == {'windows', 'changes', 'pairs'}, 'top-level fields')
    windows, changes, pairs = (_index(plan, key) for key in ('windows', 'changes', 'pairs'))
    previous = None
    for window in windows.values():
        start, end = timestamp(window.get('start')), timestamp(window.get('end'))
        _require(set(window) == {'id', 'start', 'end'} and start is not None and end is not None
                 and start < end and (previous is None or start >= previous), 'ordered, disjoint windows')
        previous = end
    for change in changes.values():
        _change(change)
    for item in pairs.values():
        _require(set(item) == {'id', 'window', 'change', 'conditions'}
                 and _label(item['window']) and item['window'] in windows
                 and _label(item['change']) and item['change'] in changes, 'pair references')
        conditions = item['conditions']
        fields = {'model', 'permissions', 'cache_state', 'task_scale'}
        if 'code' in changes[item['change']]['scenarios']:
            fields.add('code_start')
        _require(isinstance(conditions, dict) and set(conditions) == fields
                 and all(_label(v) for v in conditions.values()), 'pair conditions')
    _require({p['change'] for p in pairs.values()} == changes.keys(), 'unused changes')
    return fingerprint(plan)
