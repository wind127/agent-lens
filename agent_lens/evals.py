from __future__ import annotations

import json
from pathlib import Path
from .analyze import analyze, compare
from .schema import load_events


def _verification_check(pair, expected):
    actual = dict(verified=pair['verified'], comparable=pair['comparable'],
                  cases=[c['cases']['state'] for c in pair['checks']])
    if isinstance(expected, dict):
        if 'strict_reduction' in expected:
            actual['strict_reduction'] = pair['strict_reduction']
        for key in ('quality', 'acceptance', 'metric'):
            fields = expected.get(key)
            if not isinstance(fields, dict) or not fields:
                continue
            if key == 'metric':
                values = next((row for row in pair['metrics'] if row['id'] == pair['focus']), {})
            else:
                values = pair[key]
            actual[key] = {field: values[field] for field in fields if field in values}
    # Compare the whole expectation, including unknown keys and JSON boolean types.
    ok = json.dumps(actual, sort_keys=True) == json.dumps(expected, sort_keys=True)
    return dict(key='verification', expected=expected, actual=actual, ok=ok)


def _study_check(root, case):
    from .pairing import load_plan
    from .preflight import preflight
    spec = case['study']
    result = preflight([root / f for f in spec['before']], [root / f for f in spec['after']],
                       pair_plan=load_plan(root / spec['selection']),
                       effect_plan=load_plan(root / spec['plan'], effects=True))['effects']
    actual = dict(planned=result['planned'], comparable=result['resource_pairs'])
    if len(result['groups']) == 1:
        group = result['groups'][0]
        decision = result['recommendations'][0]
        actual.update(linked=group['linked'], preserved=group['preserved'], metric=decision['metric'],
                      statistic=decision['statistic'], difference=decision['difference'], decision=decision['decision'])
    expected = case['expect']
    return dict(key='study', expected=expected, actual=actual,
                ok=json.dumps(actual, sort_keys=True) == json.dumps(expected, sort_keys=True))


def run_evaluation(cases_path: Path) -> dict:
    cases = json.loads(cases_path.read_text(encoding='utf-8'))
    results = []
    for case in cases:
        if 'study' in case:
            check = _study_check(cases_path.parent.parent, case)
            results.append(dict(name=case['name'], passed=check['ok'], checks=[check]))
            continue
        if case.get('compare'):
            spec = case['compare']
            root = cases_path.parent.parent
            before_events = load_events(root / spec['before_trace'], spec.get('before_source', 'auto'))
            after_events = load_events(root / spec['after_trace'], spec.get('after_source', 'auto'))
            verify = 'verification' in case
            before = analyze(before_events, root / spec.get('before_project', 'examples/project'), include_context=verify)
            after = analyze(after_events, root / spec.get('after_project', 'examples/project'), include_context=verify)
            comparison = compare(before, after)
            checks = []
            if verify:
                checks.append(_verification_check(comparison['verification'], case['verification']))
            for key, expected in case.get('expect', {}).items():
                actual = comparison['agents_md']['delta'] if key == 'agents_md' else comparison['delta'].get(key)
                ok = actual == expected if not isinstance(expected, dict) else all(actual.get(k) == v for k, v in expected.items())
                checks.append({'key': key, 'expected': expected, 'actual': actual, 'ok': ok})
            passed = all(c['ok'] for c in checks)
            results.append({'name': case['name'], 'passed': passed, 'checks': checks})
            continue
        events = load_events(cases_path.parent.parent / case['trace'])
        project = cases_path.parent.parent / case.get('project', 'examples/project')
        summary = analyze(events, project, include_context='context' in case)
        checks = []
        if 'context' in case:
            review = summary['context']
            observations = {**review, 'codes': [f['code'] for f in review['findings']]}
            for key, expected in case['context'].items():
                actual = observations.get(key)
                checks.append({'key': 'context.' + key, 'expected': expected, 'actual': actual,
                               'ok': actual == expected})
        for key, expected in case.get('expect', {}).items():
            actual = summary.get(key)
            ok = actual == expected if not isinstance(expected, dict) else all(actual.get(k) == v for k,v in expected.items())
            checks.append({'key': key, 'expected': expected, 'actual': actual, 'ok': ok})
        passed = all(c['ok'] for c in checks)
        results.append({'name': case['name'], 'passed': passed, 'checks': checks})
    return {'suite': 'agent-lens deterministic evaluation', 'passed': all(r['passed'] for r in results), 'cases': results}
