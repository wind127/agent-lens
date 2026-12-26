"""Read-only decisions for one registered change in one comparable stratum."""
from __future__ import annotations

from statistics import median

from . import billing


def _target(rows, expected):
    eligible = [r for r in rows if r['reduction'] is not None]
    differences = [r['reduction'] for r in eligible]
    complete = bool(eligible) and len(eligible) == expected
    return dict(n=len(eligible), subset=not complete,
                median=median(differences) if differences else None,
                min=min(differences, default=None), max=max(differences, default=None),
                total_before=sum(r['resource_before'] for r in eligible) if complete else None,
                total_after=sum(r['resource_after'] for r in eligible) if complete else None,
                total_reduction=sum(differences) if complete else None)


def _decide(change, rows, difference):
    # A counterexample must not disappear behind a favorable median.
    if any(r['linked'] and r['after']['state'] == 'failed' for r in rows):
        return 'restore', ['acceptance_failed']
    if any(r['linked'] and r['quality_preserved'] is False for r in rows):
        return 'restore', ['quality_regression']
    gaps = list(dict.fromkeys(k for r in rows for k in r['reasons']))
    if change['expected_pairs'] != len(rows):
        gaps.append('incomplete_group')
    if gaps:
        return 'collect_evidence', gaps
    if len(rows) < change['min_pairs']:
        return 'observe', ['more_pairs']
    if {r['order'] for r in rows} != {'before_first', 'after_first'}:
        return 'observe', ['alternate_order']
    if difference is None or difference <= 0:
        return 'unproven', ['goal_not_met']
    return 'keep', []


def review(change: dict, effects: dict) -> dict:
    """Use the public group number, not a private plan label or untrusted prose."""
    rows = [effects['pairs'][n-1] for n in change['pairs']]
    metric, statistic = change['metric'], change['statistic']
    expected = change['expected_pairs']
    cost = billing.effect_distribution(rows, expected)
    target = cost if metric == 'cost' else _target(rows, expected)
    difference = target['median' if statistic == 'median' else 'total_reduction']
    decision, reasons = _decide(change, rows, difference)
    total = cost['total_reduction']
    saved = total > 0 if total is not None else None
    preserved = (False if decision == 'restore' else True if len(rows) == expected and
                 all(r['quality_preserved'] is True for r in rows) else None)
    evidence = []
    for row in rows:
        before = row['before']
        evidence.append(dict(pair=row['pair'], selection=row['selection'], step_id=before['step_id'],
                             rule_line=before['rule_line'], calls=before['calls'], rule_reads=before['rule_reads'],
                             reviews=before['reviews'], retest_calls=row['after']['calls'],
                             retest_reviews=row['after']['reviews'], linked=row['linked']))
    a, b = change['versions']
    return dict(group=change['group'], change=change['change'], pairs=change['pairs'],
                decision=decision, reasons=reasons, metric=metric, statistic=statistic,
                expected=dict(direction='lower', metric=metric, statistic=statistic, min_pairs=change['min_pairs']),
                scope=dict(group=change['group'], scenarios=change['scenarios'], planned=expected),
                adjustment=dict(kind=change['change_kind'], target=change['target'], before=a, after=b,
                                before_ref=change['before_ref'], after_ref=change['after_ref']),
                rollback=dict(restore_revision=a, target=change['target']),
                required_reviews=dict(affected=change['required_reviews'], retain_all=True),
                evidence=evidence, guardrail=change['quality_metric'], quality_preserved=preserved,
                target=target, difference=difference, cost=cost, cheaper=saved,
                total_cost_increased=total < 0 if total is not None else None)
