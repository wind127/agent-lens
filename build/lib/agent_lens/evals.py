from __future__ import annotations

import json
from pathlib import Path
from .analyze import analyze
from .schema import load_events


def run_evaluation(cases_path: Path) -> dict:
    cases = json.loads(cases_path.read_text(encoding='utf-8'))
    results = []
    for case in cases:
        events = load_events(cases_path.parent.parent / case['trace'])
        summary = analyze(events, cases_path.parent.parent / case.get('project', 'examples/project'))
        checks = []
        for key, expected in case.get('expect', {}).items():
            actual = summary.get(key)
            ok = actual == expected if not isinstance(expected, dict) else all(actual.get(k) == v for k,v in expected.items())
            checks.append({'key': key, 'expected': expected, 'actual': actual, 'ok': ok})
        passed = all(c['ok'] for c in checks)
        results.append({'name': case['name'], 'passed': passed, 'checks': checks})
    return {'suite': 'agent-lens smoke evaluation', 'passed': all(r['passed'] for r in results), 'cases': results}
