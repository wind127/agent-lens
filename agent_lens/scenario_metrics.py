"""Task-scoped observations. Only fixed labels, counts and event positions leave this module."""
from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import replace
from fractions import Fraction
from hashlib import sha256
from math import isfinite

from . import acceptance, billing, case_evidence, scenario_reviews
from .analyze import is_failure
from .boundaries import runner_text, scope, user_request
from .evidence import collect, outcome
from .file_access import annotate_file_access


def _label(value):
    return isinstance(value, str) and acceptance.recorded(value) and value.isprintable() and value == value.strip()


def _number(value):
    return type(value) is int or (type(value) is float and isfinite(value))


def _metric(value, unit, direction, indices, observed, required, reason=None, **detail):
    detail.setdefault('numerator', None)
    detail.setdefault('denominator', None)
    return dict(value=value, unit=unit, direction=direction, scope='task', indices=sorted(set(indices)),
                observed=observed, required=required, missing_reason=reason, **detail)


def _rate(n, d, indices, observed, required, reason=None, **detail):
    if not d:
        reason = reason or 'missing_denominator'
    elif observed < required:
        reason = reason or 'partial_evidence'
    return _metric(n / d if d and observed else None, 'ratio', 'higher', indices, observed, required,
                   reason, numerator=n, denominator=d, **detail)


def _case_states(text, test):
    """Do not distribute aggregate errors across named cases without per-case evidence."""
    n = test['count']
    if test['status'] == 'ok':
        return ['passed'] * n
    labels = {'PASSED': 'passed', 'FAILED': 'failed', 'ERROR': 'failed', 'SKIPPED': 'skipped',
              'ok': 'passed', 'FAIL': 'failed', 'skipped': 'skipped'}
    states = []
    for line in map(str.strip, text.splitlines()):
        if test['runner'] == 'pytest':
            pattern = case_evidence._XDIST if line.startswith('[gw') else case_evidence._PYTEST
            if (match := pattern.fullmatch(line)):
                states.append(labels.get(match['status'], 'unknown'))
        elif test['runner'] == 'unittest' and (match := case_evidence._UNIT.fullmatch(line)):
            states.append(labels.get((match[3] or '').partition(' ')[0], 'unknown'))
    if len(states) == n:
        return states
    if n == 1:
        if test['status'] == 'error':
            return ['failed']
        if re.search(r'\b1 skipped\b|\bskipped=1\b', text):
            return ['skipped']
    return ['unknown'] * n


def _tests(spec, events):
    """Only named cases from a runner result can match the fixed required set."""
    ids = spec.get('test_ids')
    if not isinstance(ids, list) or not all(map(_label, ids)) or len(ids) != len(set(ids)) or not ids:
        return _rate(None, None, [], 0, None, 'missing_required_tests')
    required = {sha256(name.encode('utf8')).hexdigest() for name in ids}
    if any(e.kind in ('shell', 'tool_call') and 'operations' not in e.metadata for e in events):
        events = [replace(e, metadata=e.metadata.copy()) for e in events]
        annotate_file_access(events)
    ledger = collect(events, {i for i, event in enumerate(events) if is_failure(event)})
    latest = {}
    for test in ledger['tests']:
        latest[test['runner'], test['target']] = test
    final = {}
    for test in sorted(latest.values(), key=lambda t: t['end']):
        idx = test['end']
        result = events[idx]
        cases, problem = case_evidence.case_fingerprints(result, test)
        if problem or not test['target']:
            continue
        states = _case_states(runner_text(result.output), test)
        final.update((case, (idx, state)) for case, state in zip(cases, states) if case in required)
    counts = Counter(state for _, state in final.values())
    return _rate(counts['passed'], len(required), [idx for idx, _ in final.values()],
                 len(final) - counts['unknown'], len(required), failed=counts['failed'],
                 skipped=counts['skipped'], unknown=counts['unknown'], missing=len(required) - len(final))


def _code(spec, events):
    defects, batches, reviews = {}, {}, []
    declared = spec.get('requirements')
    requirements = {r['id'] for r in (declared if isinstance(declared, list) else []) if isinstance(r, dict)
                    and r.get('scenario') == 'code' and _label(r.get('id'))}
    for i, call in acceptance.paired_results(events).items():
        result = events[i]
        state = outcome(result, is_failure(result) or is_failure(events[call]))
        rows = result.metadata.get('defects')
        if (isinstance(rows, list) and (state == 'ok' or (state == 'error' and rows))
                and all(isinstance(row, dict) and _label(row.get('id')) for row in rows)):
            reviews.append(i)
            defects.update((row['id'], row) for row in rows)
        change = result.metadata.get('rework')
        if (state == 'ok' and isinstance(change, dict) and _label(change.get('batch_id'))
                and ((_label(change.get('defect_id')) and change['defect_id'] in defects)
                     or (_label(change.get('requirement_id')) and change['requirement_id'] in requirements))):
            batches[change['batch_id']] = i

    def counts(field, labels):
        return dict(Counter(row[field] if row.get(field) in labels else 'unknown' for row in defects.values()))

    return dict(test_pass_rate=_tests(spec, events),
                defects=_metric(len(defects) if reviews else None, 'defect', 'lower', reviews, len(reviews), None,
                                None if reviews else 'missing_defect_review',
                                severity=counts('severity', ('critical', 'high', 'medium', 'low')),
                                status=counts('status', ('new', 'unresolved', 'reopened', 'resolved'))),
                rework_batches=_metric(len(batches) or None, 'batch', 'lower', batches.values(), len(batches),
                                       None, None if batches else 'missing_rework'))


def _writing(spec, events):
    requirements = spec.get('requirements', [])
    if acceptance.requirement_fingerprints(requirements) is None:
        requirements = []
    evidence = acceptance.review_evidence(events, requirements)
    items = [(r, v) for r, v in zip(requirements, evidence) if r['scenario'] == 'writing']
    citations = [v for r, v in items if r.get('kind') == 'citation']
    checked = [v for v in citations if v['state'] != 'unknown' and not v.get('skipped')]
    # A review of a batch proves that the review took place. It says nothing
    # about the support for a particular citation without item-level evidence.
    batches = [v['index'] for v in checked if 'rate' in events[v['index']].metadata['review']]
    supported = sum(v['state'] == 'passed' for v in checked)
    indices = [v['index'] for v in checked]
    skipped = [v['index'] for v in citations if v.get('skipped')]
    n, total = len(checked), len(citations)
    known = [v for _, v in items if v['state'] != 'unknown']
    omitted = sum(bool(v.get('skipped')) for v in known)
    unknown = len(items) - len(known)

    artifacts = {r['artifact'] for r, _ in items}
    versions = {}
    for i, event in enumerate(events):
        delivered = event.metadata.get('deliverables')
        if event.kind != 'assistant' or is_failure(event) or not isinstance(delivered, list):
            continue
        for row in delivered:
            if (isinstance(row, dict) and _label(row.get('revision')) and _label(row.get('artifact'))
                    and row['artifact'] in artifacts):
                versions[row['artifact'], row['revision']] = i, row.get('revision_kind')
    coverage = _rate(n, total, indices + skipped, n, total)
    if skipped and len(skipped) == total:
        coverage.update(value=0, missing_reason=None)
    accuracy = _rate(supported, n, indices, n, total,
                     unknown=total - n - len(skipped), skipped=len(skipped))
    if batches:
        for metric in (accuracy, coverage):
            metric.update(value=None, numerator=None, denominator=None, missing_reason='aggregate_review',
                          observed=n-len(batches), required=None)
    return dict(citation_accuracy=accuracy,
                citation_coverage=coverage,
                omitted_requirements=_metric(omitted if known and (omitted or not unknown) else None,
                                             'requirement', 'lower',
                                             [v['index'] for v in known], len(known), len(items),
                                             'missing_review' if unknown or not items else None, unknown=unknown),
                revision_rounds=_metric(len(versions) or None, 'revision', 'descriptive',
                                        [i for i, _ in versions.values()], len(versions), None,
                                        None if versions else 'missing_delivery',
                                        planned=sum(k == 'planned' for _, k in versions.values()),
                                        correction=sum(k == 'correction' for _, k in versions.values())))


def _protocol_key(protocol):
    # Python dict equality equates False with 0, including in nested seed records.
    try:
        return json.dumps(protocol, sort_keys=True, separators=(',', ':'), allow_nan=False)
    except (ValueError, TypeError, RecursionError):
        return None


def valid_protocol(protocol) -> bool:
    if not isinstance(protocol, dict) or _protocol_key(protocol) is None:
        return False
    return (all(_label(protocol.get(key)) for key in ('dataset_revision', 'metric', 'unit'))
            and all(isinstance(protocol.get(key), (str, dict)) and acceptance.recorded(protocol[key])
                    for key in ('parameters', 'environment', 'randomness'))
            and _number(protocol.get('target')) and _number(protocol.get('abs_tol')) and protocol['abs_tol'] >= 0
            and type(protocol.get('repetitions')) is int and protocol['repetitions'] > 0)


def _runs(events, protocol):
    """Accept a single measurement per uniquely paired invocation. Never select the best N."""
    if not valid_protocol(protocol):
        return dict(state='unknown', required=0, passed=0, missing=0, reason_codes=['invalid_protocol']), {}
    required = protocol['repetitions']
    protocol_key = _protocol_key(protocol)
    pairs = acceptance.paired_results(events)
    prompts = [i for i, e in enumerate(events) if user_request(e)]
    completions = [i for i, e in enumerate(events) if 'task_completed' in e.metadata]
    end = completions[0] if completions else len(events)
    start = prompts[0] if prompts else -1
    records, duplicate, issues = {}, set(), set()
    target, tolerance = (Fraction(str(protocol[k])) for k in ('target', 'abs_tol'))
    for i, event in enumerate(events):
        if 'measurements' not in event.metadata:
            continue
        items = event.metadata['measurements']
        if (i not in pairs or len(prompts) > 1 or len(completions) > 1
                or (completions and not acceptance.is_completion(events[end]))
                or not start < pairs[i] < i < end
                or scope(event) != scope(events[max(start, 0)])
                or not isinstance(items, list) or len(items) != 1 or not isinstance(items[0], dict)):
            issues.add('invalid_measurement')
            continue
        call, item = events[pairs[i]], items[0]
        key = item.get('run_id')
        if not _label(key):
            issues.add('invalid_measurement')
            continue
        if key in records:
            duplicate.add(key)
            issues.add('duplicate_run')
            continue
        status = outcome(event, is_failure(event) or is_failure(call))
        order = [events[k] for k in (*prompts, pairs[i], i, *completions)]
        if (call.kind not in ('tool_call', 'shell') or not acceptance.ordered_turn(*order)
                or status not in ('ok', 'error') or call.status in ('canceled', 'cancelled')
                or any(e.metadata.get('truncated') or e.metadata.get('launch')
                       or e.metadata.get('notification') or e.metadata.get('cancelled_before_dispatch')
                       for e in (call, event))
                or any(m.get('run_id', key) != key or ('protocol' in m and _protocol_key(m['protocol']) != protocol_key)
                       for m in (call.metadata, event.metadata, item))):
            issues.add('invalid_measurement')
        elif status == 'error' or any(e.metadata.get('exit_code', 0) not in (0, '0') for e in (call, event)):
            records[key] = i, 'run_failed'
        elif (item.get('metric') != protocol['metric'] or item.get('unit') != protocol['unit']
              or not _number(item.get('value'))):
            issues.add('invalid_measurement')
        else:
            # Compare the recorded decimal numbers, including both exact tolerance boundaries.
            within = abs(Fraction(str(item['value'])) - target) <= tolerance
            records[key] = i, 'passed' if within else 'outside_tolerance'

    runs = {i: verdict for key, (i, verdict) in records.items() if key not in duplicate}
    if len(runs) > required or (len(runs) == required and issues):
        issues.add('extra_run')
        runs.clear()
    elif len(runs) < required:
        issues.add('missing_measurement')
    passed = sum(v == 'passed' for v in runs.values())
    issues.update(v for v in runs.values() if v != 'passed')
    state = 'failed' if passed < len(runs) else 'unknown' if issues else 'passed'
    return dict(state=state, required=required, passed=passed, missing=required - len(runs),
                reason_codes=sorted(issues)), runs


def experiment_evidence(events, protocol) -> dict:
    return _runs(list(events), protocol)[0]


def _experiment(spec, events):
    from .verification import fingerprint

    report, runs = _runs(events, spec.get('protocol'))
    n, total = len(runs), report['required']
    reason = report['reason_codes'][0] if report['state'] == 'unknown' else None
    successes = sum(v != 'run_failed' for v in runs.values())
    result = dict(run_success_rate=_rate(successes, total, runs, n, total, reason,
                                         failed=n - successes, missing=report['missing']),
                  reproducibility=_rate(report['passed'], total, runs, n, total, reason))
    for key in ('wall_ms', 'cpu_ms', 'gpu_ms', 'peak_memory_bytes'):
        measured = {}
        for i in runs:
            resources = events[i].metadata.get('resources')
            value = resources.get(key) if isinstance(resources, dict) else None
            if _number(value) and 0 <= value <= 1e18:
                measured[i] = value
        peak = key == 'peak_memory_bytes'
        value = (max if peak else sum)(measured.values()) if len(measured) == total and total else None
        result[key] = _metric(value, 'byte' if peak else 'ms', 'lower', measured, len(measured), total,
                              'missing_resource' if value is None else None)
    # A model bill is usable only with explicit per-run usage and the normal ledger checks.
    usage = [i for i in runs if events[i].tokens_in or events[i].tokens_out]
    bills = billing.snapshot(events, runs, {'evidence': {'tokens': usage}}, fingerprint)
    cost = float(bills['subtotal']) if bills['state'] == 'complete' and len(usage) == total else None
    result['cost'] = _metric(cost, 'USD', 'lower', usage, bills['billed_records'], total,
                             'missing_bill' if cost is None else None)
    return result


def _review_metrics(scenario, spec, events):
    """Measure the exact same scoped reviews used by the acceptance verdict."""
    from .quality import task_and_reviews
    from .workflow_activity import activity_metric

    declared = next((e.metadata['evaluation'] for e in events if 'evaluation' in e.metadata), None)
    if declared != spec:
        return {}
    task, reviews = task_and_reviews(events)
    if task['mode'] != 'declared' or scenario not in task['methods'].get(scenario, ()):
        return {}
    items = [r for r in declared['requirements'] if r['scenario'] == scenario]

    groups = {kind: [] for kind in scenario_reviews.KINDS[scenario]}
    sources = {}
    for item, record in zip(items, reviews[scenario]):
        kind = item['kind']
        if kind == 'custom':
            continue
        groups[kind].append(record)
        if kind == 'source':
            sources.setdefault(item['database'], []).append(record)

    def counts(records):
        totals = Counter(r['state'] for r in records)
        return dict(passed=totals['passed'], failed=totals['failed'], unknown=totals['unknown'])

    def rate(kind, *, checked_only=False):
        records = groups[kind]
        ids = [r['index'] for r in records if r['index'] is not None]
        if kind == 'source':
            # A database with several mandatory topics earns one covered source.
            records = []
            for checks in sources.values():
                states = {r['state'] for r in checks}
                state = 'failed' if 'failed' in states else 'unknown' if 'unknown' in states else 'passed'
                records.append(dict(state=state))
        detail = counts(records)
        total = len(records)
        observed = total - detail['unknown']
        if checked_only:
            skipped = sum(r['state'] == 'failed' and bool(r.get('skipped')) for r in records)
            observed -= skipped
            detail['failed'] -= skipped
            detail['skipped'] = skipped
        return _rate(detail['passed'], observed if checked_only else total, ids, observed, total, **detail)

    activity = activity_metric(scenario, spec, events)
    if scenario == 'analysis':
        return dict(data_accuracy=rate('value', checked_only=True),
                    duplicate_computations=activity, analysis_completeness=rate('question'))
    if scenario == 'literature':
        claims = groups['claim']
        totals = counts(claims)
        known = len(claims) - totals['unknown']
        evidence = _metric(totals['passed'] if known else None, 'check', 'higher',
                           [r['index'] for r in claims if r['index'] is not None], known, len(claims),
                           'partial_evidence' if totals['unknown'] else None, **totals)
        return dict(source_coverage=rate('source'), duplicate_searches=activity, evidence_quality=evidence)
    return dict(task_completion=rate('delivery'), format_compliance=rate('format'), rework_batches=activity)


def measure(scenario: str, spec: dict, events) -> dict:
    if scenario in scenario_reviews.KINDS:
        return _review_metrics(scenario, spec, list(events))
    handler = {'experiment': _experiment, 'writing': _writing, 'code': _code}.get(scenario)
    return handler(spec, list(events)) if handler else {}
