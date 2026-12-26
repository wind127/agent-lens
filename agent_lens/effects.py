"""Separate planned outcomes, comparable observations and change-specific evidence."""
from __future__ import annotations

from collections import Counter, defaultdict
from fractions import Fraction
from statistics import median

from . import billing, quality
from .accounting import METRICS
from .effect_evidence import evidence, observe
from .effect_plan import validate
from .verification import fingerprint, group_key, verify


class Study:
    """Ephemeral join between selected logs and their plan. Raw observations stay local."""
    def __init__(self, plan, labels):
        validate(plan)
        self.plan = plan
        self.labels = labels
        assignments = {p['id']: (p['change'], fingerprint(p['conditions'])) for p in plan['pairs']}
        if set(labels) - assignments.keys():
            raise ValueError('Unknown label in the selected pair plan.')
        self.strata = [assignments[label] for label in labels]
        self.planned = Counter(assignments.values())
        self.runs = {}

    def capture(self, events, summary):
        run = observe(events, summary)
        self.runs[run.base['identity']] = run

    def evaluate(self, before, after):
        def lookup(base):
            return self.runs[base['identity']] if base else None
        return summarize(self.plan, [dict(id=label, before=lookup(a), after=lookup(b))
                                     for label, a, b in zip(self.labels, before, after)])


def _selections(plan, pairs):
    accepted = {p['id'] for p in plan['pairs']}
    selected, identities, logs = {}, set(), set()
    for i, entry in enumerate(pairs, 1):
        key = entry.get('id')
        if (not isinstance(key, str) or key not in accepted or key in selected
                or entry.get('before') is None):
            raise ValueError('Select one baseline per registered effect plan label.')
        for run in (entry['before'], entry.get('after')):
            if run is None:
                continue
            for event in run.events:
                registration = event.metadata.get('effect')
                if isinstance(registration, dict) and registration.get('pair_id', key) != key:
                    raise ValueError('A logged pair label differs from the selected file label.')
            sid, log = run.base['identity'], run.base['log']
            if sid in identities or log in logs:
                raise ValueError('Duplicate session or copied log in effect plan.')
            identities.add(sid)
            logs.add(log)
        selected[key] = (i, entry)
    return selected


def _rate(measurement):
    return Fraction(measurement['numerator'], measurement['denominator'])


def _resources(a, b, check):
    """Keep each observed direction, supporting steps and exact charges separate."""
    metrics = {r['id']: r for r in check['metrics']} if check else {}
    result = {}
    for key in ('candidate_calls', 'activity_ms', 'tokens', 'cost'):
        measurement = metrics.get(key, {})
        record = dict(unit=METRICS[key][0], delta=measurement.get('delta'),
                      coverage=measurement.get('coverage'))
        for side, run in (('before', a), ('after', b)):
            record[side] = run.base['metrics'].get(key) if run else None
            record[side+'_steps'] = run.base['evidence'].get(key, []) if run else []
            if key == 'cost':
                amount = billing._validated(run.base) if run else None
                record[side+'_decimal'] = format(amount, 'f') if amount is not None else None
        result[key] = record
    return result


def _pair(number, selected, plan_id, item, change, window):
    selection, entry = selected.get(item['id'], (None, {}))
    a, b = entry.get('before'), entry.get('after')
    check = verify(a.base, b.base) if b else None
    conditions = []
    if not a:
        conditions.append('missing_baseline')
    elif not b:
        conditions.append('missing_retest')
    elif (check['mode'] != 'rerun' or not check['quality']['scenario_matches']
          or a.base['task'].get('fingerprint') != b.base['task'].get('fingerprint')
          or a.base['conditions'] != b.base['conditions']
          or any(run.base.get('unparsed') or run.base.get('multiple_tasks') for run in (a, b))):
        conditions.append('comparison')
    evidence_issues = []
    sides, periods = {}, {}
    for side, run in (('before', a), ('after', b)):
        state = (check['quality'][side + '_state'] if check else
                 quality.acceptance_state(run.base) if run else 'unknown')
        data, issues, times = evidence(run, state, plan_id, item, change, window, side)
        sides[side] = data
        periods[side] = times
        for code in issues:
            (conditions if code in ('task_scope', 'conditions', 'window') else evidence_issues).append(code)
    left, right = sides['before'], sides['after']
    order = None
    if all(periods.values()):
        if periods['before'][1] <= periods['after'][0]:
            order = 'before_first'
        elif periods['after'][1] <= periods['before'][0]:
            order = 'after_first'
        else:
            evidence_issues.append('overlap')
    linked = not conditions and not evidence_issues
    states = left['state'], right['state']
    transition = 'unknown' if 'unknown' in states else '_to_'.join(states)
    guard = change.get('quality_metric')
    old, new = left['quality'], right['quality']
    delta = preserved = None
    if (not conditions and guard and old and new and old['denominator'] == new['denominator']
            and 'review_scope' not in evidence_issues and 'change_record' not in evidence_issues):
        diff = _rate(new) - _rate(old)
        delta = float(diff)
        if transition == 'passed_to_passed':
            improvement = diff if guard['direction'] == 'higher' else -diff
            preserved = improvement >= -Fraction(str(guard['tolerance']))
    metric = change['resource']['metric']
    measurement = next((m for m in check['metrics'] if m['id'] == metric), None) if check else None
    reduction = check['strict_reduction'] if not conditions and check['focus'] == metric else None
    reasons = [*conditions, *evidence_issues]
    if b and transition != 'passed_to_passed':
        reasons.append('acceptance')
    elif b and reduction is None:
        reasons.append('measurement')
    if preserved is None:
        reasons.append('quality_missing')
    elif not preserved:
        reasons.append('quality_regression')
    return dict(pair=number, selection=selection, **sides, transition=transition, linked=linked, order=order,
                resources=_resources(a, b, check),
                quality_delta=delta, quality_preserved=preserved, reduction=reduction,
                metric=metric, unit=METRICS[metric][0],
                resource_before=a.base['metrics'].get(metric) if a else None,
                resource_after=b.base['metrics'].get(metric) if b else None,
                coverage=measurement['coverage'] if measurement else None, reasons=list(dict.fromkeys(reasons)))


def _transitions(rows):
    counts = Counter(r['transition'] for r in rows)
    return {k: counts[k] for k in ('passed_to_passed', 'failed_to_passed', 'passed_to_failed',
                                   'failed_to_failed', 'unknown')}


def _summary(rows):
    values = [r['reduction'] for r in rows if r['reduction'] is not None]
    changes = [r['quality_delta'] for r in rows if r['quality_delta'] is not None]
    typical = None
    if values:
        typical = (billing.effect_distribution(rows, len(rows))['median']
                   if rows[0]['metric'] == 'cost' else median(values))
    return dict(pairs=[r['pair'] for r in rows], planned=len(rows),
                observed=sum(r['selection'] is not None and 'missing_retest' not in r['reasons'] for r in rows),
                resource_pairs=len(values), linked=sum(r['linked'] for r in rows),
                quality_transitions=_transitions(rows), preserved=sum(r['quality_preserved'] is True for r in rows),
                regressions=sum(r['quality_preserved'] is False for r in rows),
                quality_pairs=len(changes), median_quality_delta=median(changes) if changes else None,
                median=typical, min=min(values, default=None), max=max(values, default=None))


def _timeline(plan, rows, groups):
    by_window = defaultdict(lambda: defaultdict(list))
    for row in rows:
        by_window[row['window']][row['group']].append(row)
    last, versions, result = {}, {}, []
    for i, _ in enumerate(plan['windows'], 1):
        current, parts = defaultdict(set), []
        for group_id, items in sorted(by_window[i].items()):
            group = groups[group_id-1]
            current[group['target']].add(tuple(group['versions']))
            parts.append(dict(group=group_id, **_summary(items)))
        changed = any(key in versions and versions[key] != v for key, v in current.items())
        size = sum(part['planned'] for part in parts)
        mix = {part['group']: Fraction(part['planned'], size) for part in parts}
        result.append(dict(window=i, groups=parts, version_break=changed,
                           mix_changed=bool(mix and last and not changed and mix != last)))
        if mix:
            last = mix
        versions.update(current)
    return result


def summarize(plan: dict | None, pairs: list[dict]) -> dict:
    """Join by private labels, publish only ordinals. Selection order can differ from plan order."""
    if plan is None:
        return dict(observed=sum(p.get('after') is not None for p in pairs), planned=None)
    plan_id = validate(plan)
    selected = _selections(plan, pairs)
    changes = {c['id']: (i, c) for i, c in enumerate(plan['changes'], 1)}
    windows = {w['id']: (i, w) for i, w in enumerate(plan['windows'], 1)}
    rows, buckets, targets, versions = [], defaultdict(list), {}, {}
    for n, item in enumerate(plan['pairs'], 1):
        change_id, change = changes[item['change']]
        window_id, window = windows[item['window']]
        row = _pair(n, selected, plan_id, item, change, window)
        row.update(window=window_id, change=change_id)
        rows.append(row)
        base = selected[item['id']][1]['before'].base if row['selection'] else None
        key = (change_id, fingerprint(item['conditions']), group_key(base) if base else None)
        buckets[key].append(row)
    groups = []
    strata = Counter((p['change'], fingerprint(p['conditions'])) for p in plan['pairs'])
    for group_id, ((change_id, conditions, _), items) in enumerate(buckets.items(), 1):
        change = plan['changes'][change_id-1]
        kind = change['change_kind']
        target = targets.setdefault((kind, change['target']), len(targets) + 1)
        revision = kind + '_revision'
        reference = 'rule_line' if kind == 'rule' else 'step_id'
        refs = [versions.setdefault((target, change[s][revision]), len(versions)+1) for s in ('before', 'after')]
        for row in items:
            row['group'] = group_id
        observed = _summary(items)
        status = ('single_pair' if observed['observed'] == 1 else
                  'repeated' if observed['linked'] >= change['min_pairs'] else 'incomplete')
        guard = change.get('quality_metric')
        groups.append(dict(group=group_id, change=change_id, change_kind=kind, target=target, versions=refs,
                           before_ref=change['before'].get(reference), after_ref=change['after'].get(reference),
                           expected_pairs=strata[change['id'], conditions],
                           required_reviews=len(change['requirements']),
                           scenarios=change['scenarios'], status=status, min_pairs=change['min_pairs'],
                           metric=items[0]['metric'], unit=items[0]['unit'], statistic=change['resource']['statistic'],
                           quality_metric={k: guard[k] for k in ('id', 'direction', 'tolerance')} if guard else None,
                           **observed))
    excluded = [dict(pair=r['pair'], reasons=r['reasons']) for r in rows if r['reduction'] is None]
    result = dict(planned=len(rows), observed=sum(g['observed'] for g in groups), pairs=rows, groups=groups,
                  quality_transitions=_transitions(rows), resource_pairs=len(rows)-len(excluded),
                  excluded=excluded, trend=_timeline(plan, rows, groups))
    from .recommendations import review
    result['recommendations'] = [review(group, result) for group in groups]
    return result
