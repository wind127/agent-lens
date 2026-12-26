"""Interpret task declarations without saving task text or artifact identifiers."""
from __future__ import annotations

import json
import re
from dataclasses import replace
from hashlib import sha256

from . import acceptance, billing, scenario_reviews
from .accounting import bi, complete_usage
from .boundaries import CALLS, scope, user_request


_METHOD = dict(code='code', writing='writing', experiment='experiment', analysis='analysis',
               literature='literature', office='office', other='custom')
_METRICS = ('candidate_calls', 'activity_ms', 'tokens', 'cost')
_DECLARATION_ERRORS = {
    'scenario_invalid', 'profile_missing', 'task_boundary', 'input_revision_missing',
    'metric_invalid', 'requirement_invalid', 'requirement_missing', 'invalid_protocol',
}

QUALITY_REASONS = {
    'scenario_invalid': bi('Invalid scenario declaration.', '场景声明无效。'),
    'profile_missing': bi('Every scenario needs its own acceptance method.', '部分场景缺少对应的验收方法。'),
    'task_boundary': bi('Declare the task at its start and keep its evidence in one turn.',
                        '请在任务起点声明场景，并在同一轮内提供验收证据。'),
    'input_revision_missing': bi('Starting material revision missing.', '缺少起始材料版本。'),
    'metric_invalid': bi('Unknown primary metric.', '主指标无效。'),
    'requirement_invalid': bi('Invalid or inconsistent requirements.', '验收要求无效或与声明不符。'),
    'requirement_missing': bi('A scenario has no required checks.', '存在缺少必查项的场景。'),
    'checklist_missing': bi('The final checklist is missing.', '缺少最终验收清单。'),
    'review_missing': bi('Missing evidence for a required check.', '缺少必查项的核查证据。'),
    'review_ambiguous': bi('Ambiguous review reference.', '核查记录无法唯一定位。'),
    'review_unpaired': bi('The review has no matching request.', '核查记录缺少配对的请求。'),
    'review_conflict': bi('Review and completion records disagree.', '核查与完成记录存在冲突。'),
    'review_stale': bi('Review does not cover the final deliverable.', '核查证据未覆盖终稿，需重新核查。'),
    'deliverable_missing': bi('The reviewed output or scope is missing.', '缺少受检产物或范围。'),
    'review_skipped': bi('A required check was explicitly skipped.', '明确跳过了必查项，流程验收失败。'),
    'review_failed': bi('A required check failed.', '必查项未通过。'),
    'review_scope': bi('Evidence does not match the declared scope or standard.',
                       '核查证据与预定范围或标准不符。'),
    'question_omitted': bi('A required analysis question or subgroup was skipped.', '漏掉指定分析问题或子组。'),
    'search_missing': bi('A required source lacks a valid search record.', '指定来源缺少有效检索记录。'),
    'source_omitted': bi('A required source search was skipped.', '漏检指定来源。'),
    'claim_failed': bi('A claim failed the evidence checklist.', '论点未通过证据核查。'),
    'delivery_failed': bi('A required delivery or its content failed inspection.', '必交项的内容或交付状态未通过核查。'),
    'field_failed': bi('A required template field failed inspection.', '模板必填字段未通过核查。'),
    'code_scope_conflict': bi('A starting revision and test targets require the code scenario.',
                              '已记录代码起点和测试目标，场景声明须包含代码。'),
    'scope_changed': bi('Task scenarios or methods differ.', '场景或验收方法发生变化。'),
    'metric_changed': bi('Primary metrics differ.', '主指标发生变化。'),
    'spec_changed': bi('Starting material, requirements or protocol differ.', '起始材料、验收标准或实验协议发生变化。'),
    'invalid_protocol': bi('Experiment protocol missing or invalid.', '缺少有效的实验协议。'),
    'missing_measurement': bi('Required experiment results missing.', '缺少必要的实验结果。'),
    'invalid_measurement': bi('Invalid measurement or unit.', '测量值或单位无效。'),
    'duplicate_run': bi('Repeated experiment identifier.', '实验运行编号重复。'),
    'extra_run': bi('Unexpected experiment runs.', '实验运行次数超出预定范围。'),
    'run_failed': bi('An experiment run failed.', '实验运行失败。'),
    'outside_tolerance': bi('Result outside the declared tolerance.', '结果超出预定容差。'),
    'task_invalid': bi('Acceptance evidence unavailable. Recompute both logs.', '验收证据不可用，请重算两份日志。'),
}


def required_conditions(task: dict) -> tuple[str, ...]:
    common = ('goal', 'model', 'permissions', 'cache_state', 'task_scale')
    if task.get('mode') == 'legacy' or 'code' in task.get('scenarios', ()):
        return (*common, 'code_start')
    return common


def has_code_conflict(base: dict) -> bool:
    """A recorded revision and an identified test target establish code scope together."""
    task, conditions, checks = base.get('task'), base.get('conditions'), base.get('checks')
    return (isinstance(task, dict) and task.get('mode') == 'declared'
            and isinstance(task.get('scenarios'), list) and 'code' not in task['scenarios']
            and isinstance(conditions, dict)
            and (bool(conditions.get('code_start')) or base.get('code_start_recorded') is True)
            and isinstance(checks, dict)
            and any(isinstance(c, dict) and c.get('known') is True for c in checks.values()))


def _digest(data):
    text = json.dumps(data, sort_keys=True, separators=(',', ':'), allow_nan=False)
    return sha256(text.encode('utf8')).hexdigest()


def _names(values, allowed):
    return (isinstance(values, list) and bool(values)
            and all(isinstance(item, str) and item in allowed for item in values)
            and len(values) == len(set(values)))


def _methods_ok(scenario, methods):
    method = _METHOD[scenario]
    # Older custom-only declarations remain comparable with their own method.
    return (_names(methods, (method, 'custom'))
            and (method in methods or scenario in scenario_reviews.KINDS))


def _requires_review(scenario, methods):
    return scenario not in ('code', 'experiment') or 'custom' in methods


def _same_task(events, start):
    # Ignore export headers, but never accept a declaration after work began.
    if events[start].metadata.get('truncated') or not user_request(events[start]) or any(
            e.kind in CALLS or e.kind in ('assistant', 'tool_result', 'error') for e in events[:start]):
        return False
    turns = {str(e.metadata['turn_id']) for e in events if e.metadata.get('turn_id') not in (None, '')}
    return (len(turns) <= 1 and sum(map(user_request, events)) == 1
            and all(scope(e) == scope(events[start]) for e in events))


def _summary(state, required=0, passed=0, missing=0, reasons=()):
    return dict(state=state, required=required, passed=passed, missing=missing,
                reason_codes=list(dict.fromkeys(reasons)))


def _state(profiles):
    states = {p['state'] for p in profiles.values()}
    return 'failed' if 'failed' in states else 'unknown' if 'unknown' in states else 'passed'


def _reasons(profiles):
    # Saved snapshots may reorder object keys.
    return list(dict.fromkeys(r for s in sorted(profiles) for r in profiles[s]['reason_codes']))


def _profile(scenario, reviews, events, protocol):
    # Native code targets and coverage are evaluated separately by verification.
    result = _summary('passed')
    if scenario == 'experiment':
        from .scenario_metrics import experiment_evidence
        result = experiment_evidence(events, protocol)
    for review in reviews:
        result['required'] += 1
        state = review['state']
        result['passed'] += state == 'passed'
        result['missing'] += state == 'unknown'
        if state != 'passed':
            if result['state'] != 'failed':
                result['state'] = state
            if review['reason'] not in result['reason_codes']:
                result['reason_codes'].append(review['reason'])
    return result


def _invalid(reason, scenarios=(), metric='candidate_calls', errors=None):
    profiles = {s: _summary('unknown', reasons=(errors or {}).get(s, [])) for s in scenarios}
    return dict(mode='invalid', state='unknown', scenarios=list(scenarios), primary_metric=metric,
                profiles=profiles, fingerprint=None, test_ids=[],
                reason_codes=list(dict.fromkeys([reason, *_reasons(profiles)])))


def _legacy():
    return dict(mode='legacy', state='passed', scenarios=['code'], primary_metric='candidate_calls',
                profiles={'code': _summary('passed')}, fingerprint=None, test_ids=[], reason_codes=[])


def _test_ids(spec, scenarios):
    if 'test_ids' not in spec:
        return []
    names = spec['test_ids']
    if ('code' not in scenarios or not isinstance(names, list) or not names
            or not all(isinstance(x, str) and acceptance.recorded(x)
                       and x.isprintable() and x.strip() == x for x in names)
            or len(names) != len(set(names))):
        return None
    return sorted(sha256(x.encode('utf8')).hexdigest() for x in names)


def _declared(spec, events, reviews):
    if not isinstance(spec, dict) or not _names(spec.get('scenarios'), _METHOD):
        return _invalid('scenario_invalid')
    scenarios = spec['scenarios']
    metric = spec.get('primary_metric', 'candidate_calls')
    if metric not in _METRICS:
        return _invalid('metric_invalid', scenarios)
    methods = spec.get('profiles')
    if not isinstance(methods, dict):
        methods = {}
    errors = {s: ['profile_missing'] for s in scenarios if not _methods_ok(s, methods.get(s))}
    if errors or methods.keys() != set(scenarios):
        return _invalid('profile_missing', scenarios, metric, errors)
    revision = spec.get('input_revision')
    if set(scenarios) - {'code'} and not (isinstance(revision, str) and acceptance.recorded(revision)):
        return _invalid('input_revision_missing', scenarios, metric)

    requirements = spec.get('requirements', [])
    definitions = acceptance.requirement_fingerprints(requirements)
    test_ids = _test_ids(spec, scenarios)
    if test_ids is None or definitions is None or any(r['scenario'] not in scenarios for r in requirements):
        return _invalid('requirement_invalid', scenarios, metric)
    grouped = {s: {} for s in scenarios}
    for req, (key, definition) in zip(requirements, definitions.items()):
        grouped[req['scenario']][key] = definition
    errors = {s: ['requirement_missing'] for s in scenarios
              if _requires_review(s, methods[s]) and not grouped[s]}
    native_ids = set()
    for s in scenarios:
        if s not in scenario_reviews.KINDS:
            continue
        items = [r for r in requirements if r['scenario'] == s]
        if s not in methods[s]:
            if any(isinstance(r.get('kind'), str) and r['kind'] in scenario_reviews.KINDS[s] for r in items):
                errors[s] = ['profile_missing']
            continue
        if reason := scenario_reviews.declaration_error(s, methods[s], items):
            errors[s] = [reason]
        native_ids.update(r['id'] for r in items if r.get('kind') != 'custom')
    protocol = spec.get('protocol')
    if 'experiment' in scenarios:
        from .scenario_metrics import valid_protocol
        if not valid_protocol(protocol):
            errors.setdefault('experiment', []).append('invalid_protocol')
    elif 'protocol' in spec:
        return _invalid('invalid_protocol', scenarios, metric)
    if errors:
        return _invalid(next(iter(errors.values()))[0], scenarios, metric, errors)

    # A completion cannot supply new criteria after execution has begun.
    checklist = acceptance.snapshot(events)
    if checklist['state'] == 'invalid' or (checklist['checks'] or {}).keys() - definitions.keys():
        return _invalid('requirement_invalid', scenarios, metric)
    reviews.update({s: [] for s in scenarios})
    if requirements:
        resolved = acceptance.review_evidence(events, requirements, require_latest=native_ids)
        for req, result in zip(requirements, resolved):
            s = req['scenario']
            if req['id'] in native_ids:
                result = scenario_reviews.check(req, result, events)
            reviews[s].append(result)
    profiles = {s: _profile(s, reviews[s], events, protocol) for s in scenarios}
    definition = dict(methods={s: sorted(methods[s]) for s in scenarios}, requirements=grouped, test_ids=test_ids,
                      input_revision=_digest(revision) if set(scenarios) - {'code'} else None,
                      protocol=_digest(protocol) if protocol else None, primary_metric=metric,
                      repetitions=protocol['repetitions'] if protocol else 0)
    return dict(mode='declared', state=_state(profiles), scenarios=list(scenarios), profiles=profiles,
                reason_codes=_reasons(profiles), fingerprint=_digest(definition), **definition)


def task_and_reviews(events):
    """Resolve the full declaration before deriving any individual metric."""
    events = list(events)
    starts = [i for i, e in enumerate(events) if 'evaluation' in e.metadata]
    if not starts:
        return _legacy(), {}
    if len(starts) != 1 or not _same_task(events, starts[0]):
        return _invalid('task_boundary'), {}
    reviews = {}
    task = _declared(events[starts[0]].metadata['evaluation'], events, reviews)
    return task, reviews


def task_spec(events) -> dict:
    """Only an entirely undeclared log qualifies for the legacy code path."""
    return task_and_reviews(events)[0]


def _code_profile(events, reviews):
    """Count the starting revision, coverage and complete test suite alongside reviews."""
    from .analyze import analyze
    # Baseline construction calls task_spec directly. Only standalone assessments
    # need to reconstruct its runner evidence, and annotations stay on these copies.
    rows = [replace(e, metadata=e.metadata.copy()) for e in events]
    base = analyze(rows, include_context=True)['context']['insights']['baseline']
    suite = {'test_targets', 'test_results', 'test_ids', 'required_cases'}
    codes = [k for k in missing_fields(base) if k in suite or k in ('code_start', 'coverage')]
    failed = 'required_cases' in codes or any(c['status'] == 'error' for c in base['checks'].values())
    missing = sum(k in codes for k in ('code_start', 'coverage'))
    missing += int(not failed and bool(suite.intersection(codes)))
    state = 'failed' if failed or reviews['state'] == 'failed' else 'unknown' if missing else reviews['state']
    return _summary(state, reviews['required'] + 3, reviews['passed'] + 3 - missing - int(failed),
                    reviews['missing'] + missing, [*reviews['reason_codes'], *codes])


def assess_profile(profile: str, spec: dict, events) -> dict:
    """Evaluate one scenario or the custom checks bound to all applicable scenarios."""
    events = list(events)
    task = task_spec(events)
    original = next((e.metadata['evaluation'] for e in events if 'evaluation' in e.metadata), None)
    if not isinstance(spec, dict) or (original != spec and task != spec):
        return _summary('unknown', reasons=['task_boundary'])
    if task['mode'] == 'invalid':
        return _summary('unknown', reasons=task['reason_codes'])
    if profile == 'code' and 'code' in task['profiles']:
        return _code_profile(events, task['profiles']['code'])
    if profile == 'custom' and task['mode'] == 'declared':
        requirements = []
        for r in original.get('requirements', []):
            s = r['scenario']
            methods = task['methods'][s]
            if 'custom' in methods and (s not in scenario_reviews.KINDS or s not in methods
                                        or r.get('kind') == 'custom'):
                requirements.append(r)
        if requirements:
            return _profile(profile, acceptance.review_evidence(events, requirements), events, None)
    return task['profiles'].get(profile, _summary('not_applicable'))


def _digest_ok(value):
    return isinstance(value, str) and re.fullmatch('[0-9a-f]{64}', value) is not None


def _profile_ok(data, required):
    if not isinstance(data, dict) or any(type(data.get(k)) is not int or data[k] < 0
                                        for k in ('required', 'passed', 'missing')):
        return False
    codes = data.get('reason_codes')
    if data['required'] != required or data['passed'] + data['missing'] > required:
        return False
    if data.get('state') == 'passed':
        return data['passed'] == required and codes == []
    if not _names(codes, QUALITY_REASONS):
        return False
    if data.get('state') == 'failed':
        return data['passed'] + data['missing'] < required
    return (data.get('state') == 'unknown' and data['missing'] > 0
            and data['passed'] + data['missing'] == required)


def _declared_ok(task):
    scenarios = task.get('scenarios')
    if not _names(scenarios, _METHOD) or task.get('primary_metric') not in _METRICS:
        return False
    if not all(isinstance(task.get(k), dict) and task[k].keys() == set(scenarios)
               for k in ('methods', 'profiles', 'requirements')):
        return False
    reps = task.get('repetitions')
    if type(reps) is not int or (reps <= 0 if 'experiment' in scenarios else reps != 0):
        return False
    ids = task.get('test_ids')
    if (not isinstance(ids, list) or (ids and 'code' not in scenarios)
            or not all(map(_digest_ok, ids)) or ids != sorted(set(ids))):
        return False
    for key, needed in [('input_revision', set(scenarios) - {'code'}), ('protocol', 'experiment' in scenarios)]:
        if key not in task or not (_digest_ok(task[key]) if needed else task[key] is None):
            return False
    seen = set()
    for s in scenarios:
        methods, definitions = task['methods'][s], task['requirements'][s]
        if (not _methods_ok(s, methods) or not isinstance(definitions, dict)
                or (_requires_review(s, methods) and not definitions)
                or not all(_digest_ok(k) and _digest_ok(v) for k, v in definitions.items())
                or seen.intersection(definitions)):
            return False
        seen.update(definitions)
        required = len(definitions) + (reps if s == 'experiment' else 0)
        if not _profile_ok(task['profiles'][s], required):
            return False
    definition = {k: task[k] for k in ('methods', 'requirements', 'test_ids', 'input_revision', 'protocol',
                                       'primary_metric', 'repetitions')}
    return (task.get('fingerprint') == _digest(definition)
            and task.get('state') == _state(task['profiles'])
            and task.get('reason_codes') == _reasons(task['profiles']))


def _validated(base):
    task = base.get('task')
    if isinstance(task, dict):
        if task == _legacy() and _profile_ok(task['profiles']['code'], 0):
            return task
        if task.get('mode') == 'declared' and _declared_ok(task):
            if has_code_conflict(base):
                return _invalid('code_scope_conflict')
            # A saved success must still cover the exact declared review IDs,
            # even if both exports now contain the same replacement checklist.
            if task['state'] == 'passed':
                keys = {key for group in task['requirements'].values() for key in group}
                if keys:
                    saved = base.get('acceptance')
                    if (acceptance.compare_snapshots(saved)['state'] != 'recorded'
                            or saved['checks'].keys() != keys):
                        return _invalid('task_invalid')
            return task
        if task.get('mode') == 'invalid' and _names(task.get('reason_codes'), _DECLARATION_ERRORS):
            return dict(mode='invalid', state='unknown', reason_codes=task['reason_codes'])
    return _invalid('task_invalid')


def compare_quality(before: dict, after: dict) -> dict:
    """Check the saved scope and evidence before comparing measured values."""
    left, right = _validated(before), _validated(after)
    reasons = [*left['reason_codes'], *right['reason_codes']]
    if 'invalid' not in (left['mode'], right['mode']):
        if left['mode'] != right['mode'] or left.get('methods') != right.get('methods'):
            reasons.append('scope_changed')
        elif left['primary_metric'] != right['primary_metric']:
            reasons.append('metric_changed')
        elif left['fingerprint'] != right['fingerprint']:
            reasons.append('spec_changed')
    return dict(before_state=left['state'], after_state=right['state'],
                reason_codes=list(dict.fromkeys(reasons)))


def missing_required_cases(base):
    """An omission is conclusive only when all recorded suites have complete case lists."""
    task = base.get('task')
    required = task.get('test_ids') if isinstance(task, dict) else None
    if not isinstance(required, list) or not required or not all(map(_digest_ok, required)):
        return False
    checks = list(base['checks'].values())
    return bool(checks and all(c.get('case_ids') for c in checks) and
                not set(required).issubset(case for check in checks for case in check['case_ids']))


def missing_fields(base):
    """Only fixed categories leave a single-run inspection."""
    task = base['task']
    fields = [key for key in required_conditions(task) if not base['conditions'].get(key)]
    if base['completed'] is not True:
        fields.append('task_completed')
    if base.get('multiple_tasks'):
        fields.append('task_boundary')
    if has_code_conflict(base):
        fields.append('code_scope_conflict')
    if 'code' in task['scenarios'] or has_code_conflict(base):
        checks = list(base['checks'].values())
        if base['coverage'] is None:
            fields.append('coverage')
        if not checks:
            fields.append('test_targets')
        else:
            if any(not c['known'] or c['status'] != 'ok' or not c['count']
                   or c['count'] < c['required'] for c in checks):
                fields.append('test_results')
            if any(not c['case_ids'] for c in checks):
                fields.append('test_ids')
            elif missing_required_cases(base):
                fields.append('required_cases')
    if base['unparsed']:
        fields.append('unparsed')
    if acceptance.compare_snapshots(base.get('acceptance'))['state'] in ('invalid', 'failed'):
        fields.append('acceptance_checks')
    if task['state'] != 'passed':
        fields.extend(task['reason_codes'] or ['task_invalid'])
    if base['outstanding']:
        fields.append('unconfirmed_recovery')
    if task['primary_metric'] == 'candidate_calls' and base.get('candidate_evidence_complete') is not True:
        fields.append('candidate_calls')
    if task['primary_metric'] == 'activity_ms':
        calls = base['metrics']['calls']
        timed = base['evidence'].get('activity_ms')
        if not calls or not isinstance(timed, list) or len(timed) != calls or base['metrics']['activity_ms'] is None:
            fields.append('activity_ms')
    if task['primary_metric'] == 'cost' and billing._validated(base) is None:
        fields.append('cost')
    if task['primary_metric'] == 'tokens' and not complete_usage(base):
        fields.append('tokens')
    return list(dict.fromkeys(fields))


def acceptance_state(base, *, validated_state=None):
    """All applicable checks must be supported, including legacy code evidence."""
    if base.get('multiple_tasks'):
        return 'unknown'
    if base.get('completed') is False:
        return 'failed'
    task = base.get('task')
    if not isinstance(task, dict) or task.get('mode') == 'invalid' or has_code_conflict(base):
        return 'unknown'
    state = task.get('state') if validated_state is None else validated_state
    if state == 'failed':
        return 'failed'
    scenarios = task.get('scenarios')
    if isinstance(scenarios, list) and 'code' in scenarios and (
            any(c.get('status') == 'error' for c in base['checks'].values()) or missing_required_cases(base)):
        return 'failed'
    if state != 'passed':
        return 'unknown'
    if acceptance.compare_snapshots(base.get('acceptance'))['state'] == 'failed':
        return 'failed'
    missing = set(missing_fields(base))
    if missing.intersection({'task_completed', 'code_start', 'coverage', 'test_targets', 'test_results',
                             'test_ids', 'unparsed', 'acceptance_checks', 'unconfirmed_recovery'}):
        return 'unknown'
    return 'passed'
