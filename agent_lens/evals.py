from __future__ import annotations

import json
from pathlib import Path
from .analyze import analyze, compare
from .schema import load_events


def run_evaluation(cases_path: Path) -> dict:
    cases = json.loads(cases_path.read_text(encoding='utf-8'))
    results = []
    for case in cases:
        if case.get('compare'):
            spec = case['compare']
            root = cases_path.parent.parent
            before_events = load_events(root / spec['before_trace'], spec.get('before_source', 'auto'))
            after_events = load_events(root / spec['after_trace'], spec.get('after_source', 'auto'))
            before = analyze(before_events, root / spec.get('before_project', 'examples/project'))
            after = analyze(after_events, root / spec.get('after_project', 'examples/project'))
            comparison = compare(before, after)
            checks = []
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
