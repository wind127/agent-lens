"""Resolve an effect plan against an in-memory run. Never serialize raw observations."""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass

from . import acceptance
from .accounting import Accountant
from .evidence import returned_before
from .attribution import _complete, recorded_rule_matches
from .effect_plan import REVISIONS, labels, timestamp
from .verification import fingerprint


@dataclass
class Observation:
    events: list
    summary: dict
    base: dict
    metrics: dict


def observe(events, summary):
    info = summary['context']['insights']
    return Observation(events, summary, info['baseline'], info['scenario_metrics'])


def _quality(run, guard, requirements, reviews):
    if not guard:
        return None
    key = guard['id']
    if key == 'review_rate':
        name = guard['requirement_id']
        proof = reviews.get(name, {})
        index = proof.get('index')
        if (index is None or proof.get('skipped') or proof.get('state') == 'unknown'
                or requirements[name]['scenario'] != guard['scenario']):
            return None
        rate = run.events[index].metadata['review'].get('rate')
        if (not isinstance(rate, dict) or rate.get('population') != guard['population']
                or type(rate.get('total')) is not int or rate['total'] != guard['required']
                or type(rate.get('count')) is not int or not 0 <= rate['count'] <= rate['total']):
            return None
        return dict(numerator=rate['count'], denominator=rate['total'], value=rate['count']/rate['total'],
                    indices=[index])
    metric = run.metrics.get(guard['scenario'], {}).get(key)
    if (not metric or metric['missing_reason'] or not metric['required']
            or metric['observed'] != metric['required'] or not metric['denominator']):
        return None
    return {k: metric[k] for k in ('value', 'numerator', 'denominator', 'indices')}


def _line(run, trigger, call, version, target, ids, accesses):
    """Check the returned line in the log. Do not use today's project as yesterday's rule."""
    ref = trigger.get('rule_ref')
    line = version.get('rule_line')
    origin = trigger.get('event_id')
    if (not isinstance(ref, dict) or ref.get('file') != target or type(ref.get('line')) is not int
            or not line or ref['line'] != line or not isinstance(origin, str) or origin not in ids):
        return None
    events = run.events
    index = ids[origin]
    reads = [r for r in accesses[index] if _complete(r) and r['path'] == target]
    if len(reads) != 1:
        return None
    end = reads[0]['end']
    content = events[end].output
    lines = content.splitlines() if isinstance(content, str) else []
    if (end >= call or not returned_before(events, index, end, call)
            or not acceptance.ordered_turn(events[index], events[end], events[call])
            or events[index].metadata.get('rule_revision') != version['rule_revision']
            or len(lines) < line
            or not recorded_rule_matches(events[call], accesses[call], target, line, lines[line-1])):
        return None
    return index


def _triggers(run, trace, change, version, result, start, end, reviews):
    """Cross-check the declared call list against actual calls, not result rows or arbitrary IDs."""
    refs = trace.get('call_refs')
    if (set(trace) != {'target', 'triggered', 'call_refs', 'requirement_ids'}
            or trace.get('target') != change['target'] or trace.get('triggered') is not version['triggered']
            or not labels(refs, empty=True) or bool(refs) != version['triggered']
            or not labels(trace.get('requirement_ids'), empty=True)
            or set(trace['requirement_ids']) != set(change['requirements'])):
        return False
    events = run.events
    # Every declared requirement has its own review. A later lookup cannot
    # supply an earlier check, even when both precede the final delivery.
    starts = acceptance.paired_results(events)
    checks = {name: starts.get(proof['index']) for name, proof in reviews.items()}
    def supports(i, j, name):
        check = checks.get(name)
        return check is not None and (i == check or returned_before(events, i, j, check))

    # A conflicting result, duplicate or out-of-scope record cannot be dropped
    # just because the selected call also carries a convenient positive signal.
    call_indices = {c['index'] for c in run.summary['calls']}
    for i, event in enumerate(events):
        meta = event.metadata
        if (any(k in meta and meta[k] != version[k] for k in REVISIONS)
                or meta.get('steps_complete', True) is not True):
            return False
        if i not in call_indices:
            if change['change_kind'] == 'workflow' and meta.get('step_id') == version['step_id']:
                return False
            if change['change_kind'] == 'rule' and 'trigger' in meta:
                return False
    counts = Counter(e.id for e in events)
    ids = {e.id: i for i, e in enumerate(events) if counts[e.id] == 1}
    if not all(ref in ids for ref in refs):
        return False
    selected = {ids[ref] for ref in refs}
    accesses = defaultdict(list)
    if change['change_kind'] == 'rule':
        for access in run.summary['accesses']:
            if access['counted']:
                accesses[access['index']].append(access)
    matched, requirements, origins = set(), set(), set()
    for call in run.summary['calls']:
        i, j = call['index'], call['end']
        meta = events[i].metadata
        if change['change_kind'] == 'workflow':
            if meta.get('step_id') != version['step_id']:
                continue
            if (type(meta['step_id']) is not int or meta.get('workflow_revision') != version['workflow_revision']
                    or not labels(meta.get('requirement_ids'), empty=True)):
                return False
            if not all(supports(i, j, name) for name in meta['requirement_ids']):
                return False
            requirements.update(meta['requirement_ids'])
        else:
            trigger = meta.get('trigger')
            triggers = trigger if isinstance(trigger, list) else [trigger]
            rule = [t for t in triggers if isinstance(t, dict) and t.get('kind') == 'rule']
            if not rule:
                continue
            if (len(triggers) != 1 or not isinstance(rule[0].get('rule_ref'), dict)):
                return False
            if rule[0]['rule_ref'].get('file') != change['target']:
                continue
            origin = _line(run, rule[0], i, version, change['target'], ids, accesses)
            if origin is None or not start < origin:
                return False
            supported = {name for name in change['requirements'] if supports(i, j, name)}
            if change['requirements'] and not supported:
                return False
            requirements.update(supported)
            origins.add(origin)
        if (not start < i <= j < end or call['status'] != 'ok' or call.get('cancelled_before_dispatch')
                or not returned_before(events, i, j, end)
                or any(events[k].metadata.get('truncated') for k in (i, j))
                or not acceptance.ordered_turn(events[start], events[i], events[j], events[end])):
            return False
        matched.add(i)
    if selected != matched or (version['triggered'] and requirements != set(change['requirements'])):
        return False
    result.update(triggered=version['triggered'], calls=sorted(matched), rule_reads=sorted(origins))
    if matched:
        measured = Accountant(events, run.summary).metrics(matched, 'issue')
        if measured['evidence']['activity_ms'] == sorted(matched):
            result['activity_ms'] = measured['activity_ms']
    return True


def evidence(run, state, plan_id, item, change, window, side):
    version = change[side]
    result = dict(state=state, calls=[], reviews=[], rule_reads=[], quality=None, activity_ms=None,
                  triggered=None, step_id=version.get('step_id'), rule_line=version.get('rule_line'))
    if run is None:
        return result, [], None
    events, base = run.events, run.base
    issues = []
    starts = [i for i, e in enumerate(events) if 'effect' in e.metadata]
    ends = [i for i, e in enumerate(events) if 'effect_trace' in e.metadata]
    prompts = [i for i, e in enumerate(events) if 'evaluation' in e.metadata]
    completed = [i for i, e in enumerate(events) if 'task_completed' in e.metadata]
    if len(prompts) != 1 or base['task'].get('mode') != 'declared':
        return result, ['task_scope'], None
    start = prompts[0]
    spec = events[start].metadata['evaluation']
    requirements = {r['id']: r for r in spec.get('requirements', [])}
    proofs = acceptance.review_evidence(events, list(requirements.values()), require_latest=requirements)
    reviews = dict(zip(requirements, proofs))
    affected = change['requirements']
    result['reviews'] = sorted(reviews[k]['index'] for k in affected
                               if k in reviews and reviews[k]['index'] is not None)
    result['quality'] = _quality(run, change.get('quality_metric'), requirements, reviews)
    if (set(base['task']['scenarios']) != set(change['scenarios'])
            or base['task']['primary_metric'] != change['resource']['metric']
            or not set(affected) <= requirements.keys()):
        issues.append('task_scope')
    if len(result['reviews']) != len(affected):
        issues.append('review_scope')
    if any(base['conditions'].get(k) != fingerprint(fingerprint(v)) for k, v in item['conditions'].items()):
        issues.append('conditions')
    meta = events[start].metadata.get('effect')
    expected = dict(plan_digest=plan_id, pair_id=item['id'], change_id=change['id'], side=side,
                    task_id=change['task_id'], changed_targets=[change['target']],
                    **{k: version[k] for k in REVISIONS})
    if starts != [start] or meta != expected:
        issues.append('change_record')
    if len(completed) != 1 or completed[0] <= start:
        return result, [*issues, 'task_scope'], None
    end = completed[0]
    times = timestamp(events[start].ts), timestamp(events[end].ts)
    if (None in times or not timestamp(window['start']) <= times[0] <= times[1] < timestamp(window['end'])):
        issues.append('window')
        times = None
    trace = events[end].metadata.get('effect_trace')
    if (ends != [end] or not isinstance(trace, dict) or not acceptance.is_completion(events[end])
            or not _triggers(run, trace, change, version, result, start, end, reviews)):
        issues.append('trigger' if change['change_kind'] == 'rule' else 'step')
    return result, issues, times
