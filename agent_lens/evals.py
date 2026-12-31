from __future__ import annotations

import json
from contextlib import ExitStack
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


def _bundled_projects(root, stack):
    """Some wheel installers hardlink examples. Never relax the project scanner."""
    from base64 import urlsafe_b64encode
    from hashlib import sha256
    from importlib.metadata import PackageNotFoundError, files
    from stat import S_ISREG
    from tempfile import TemporaryDirectory
    from .instructions import is_link

    try:
        manifest = files('agent-lens-replay') or ()
    except PackageNotFoundError:
        return {}
    projects = {}
    # Only the four fixed, single-file fixture projects in the installed suite.
    for name in ('project', 'context-project', 'revisions/before-project', 'revisions/after-project'):
        project = root / 'examples' / name
        rules = project / 'AGENTS.md'
        try:
            info = rules.lstat()
            if info.st_nlink <= 1 or is_link(info) or not S_ISREG(info.st_mode) or rules.resolve() != rules:
                continue
            record = next((f for f in manifest if f.name == 'AGENTS.md' and f.locate() == rules), None)
            if (not record or not record.hash or record.hash.mode != 'sha256'
                    or info.st_size != record.size or info.st_size > 64 * 1024):
                continue
            with rules.open('rb') as stream:
                data = stream.read(info.st_size + 1)
            digest = urlsafe_b64encode(sha256(data).digest()).decode().rstrip('=')
            if digest != record.hash.value:
                continue
        except (OSError, RuntimeError):
            continue
        copy = Path(stack.enter_context(TemporaryDirectory()))
        (copy / 'AGENTS.md').write_bytes(data)
        projects[project] = copy
    return projects


def run_evaluation(cases_path: Path) -> dict:
    bundled = Path(__file__).resolve().parent / '_data'
    with ExitStack() as stack:
        projects = _bundled_projects(bundled, stack) if cases_path == bundled / 'evals/cases.json' else {}
        return _evaluate(cases_path, projects)


def _evaluate(cases_path, projects):
    root = cases_path.parent.parent

    def project(name):
        path = root / name
        return projects.get(path, path)

    cases = json.loads(cases_path.read_text(encoding='utf-8'))
    results = []
    for case in cases:
        if 'study' in case:
            check = _study_check(root, case)
            results.append(dict(name=case['name'], passed=check['ok'], checks=[check]))
            continue
        if case.get('compare'):
            spec = case['compare']
            before_events = load_events(root / spec['before_trace'], spec.get('before_source', 'auto'))
            after_events = load_events(root / spec['after_trace'], spec.get('after_source', 'auto'))
            verify = 'verification' in case
            before = analyze(before_events, project(spec.get('before_project', 'examples/project')), include_context=verify)
            after = analyze(after_events, project(spec.get('after_project', 'examples/project')), include_context=verify)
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
        events = load_events(root / case['trace'])
        summary = analyze(events, project(case.get('project', 'examples/project')), include_context='context' in case)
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
