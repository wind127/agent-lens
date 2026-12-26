"""Compare explicit acceptance checklists without exposing their contents."""
from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from hashlib import sha256

from .boundaries import CALLS, correlate, scope, user_request
from .evidence import outcome
from .replay import _timestamp_ms
from .schema import execution_failed


def recorded(value):
    """Matching placeholders cannot establish a shared experiment condition."""
    if isinstance(value, str):
        return value.strip().casefold() not in {
            '', 'unknown', 'n/a', 'redacted', '[redacted]', '<redacted>', '未知', '已脱敏'
        }
    if isinstance(value, (list, dict)):
        parts = value.values() if isinstance(value, dict) else value
        return bool(value) and all(recorded(part) for part in parts)
    return value is not None


def _label(value):
    return (isinstance(value, str) and recorded(value)
            and value.isprintable() and value == value.strip())


def requirement_fingerprints(requirements) -> dict[str, str] | None:
    """Keep stable checklist IDs separate from the full declared standard."""
    if not isinstance(requirements, list):
        return None
    required = ('id', 'scenario', 'artifact', 'scope', 'criterion')
    definitions = {}
    for item in requirements:
        if not isinstance(item, dict) or not all(_label(item.get(key)) for key in required):
            return None
        identity = sha256(item['id'].encode('utf8')).hexdigest()
        if identity in definitions:
            return None
        standard = {k: v for k, v in item.items() if k != 'id'}
        try:
            payload = json.dumps(standard, sort_keys=True, separators=(',', ':'), allow_nan=False)
        except (ValueError, TypeError, RecursionError):
            return None
        definitions[identity] = sha256(payload.encode('utf8')).hexdigest()
    return definitions


def ordered_turn(*events):
    """Check session, branch, explicit turn IDs and any recorded timestamps."""
    turns = {str(e.metadata['turn_id']) for e in events if e.metadata.get('turn_id') not in (None, '')}
    times = [t for e in events if (t := _timestamp_ms(e.ts)) is not None]
    return (len(turns) <= 1 and times == sorted(times)
            and all(scope(e) == scope(events[0]) for e in events))


def paired_results(events) -> dict[int, int]:
    """Map result indices to unambiguous calls. The caller checks execution status."""
    events = list(events)
    if any(not isinstance(e.metadata, dict) or not isinstance(e.parent_id, str) for e in events):
        return {}
    pairs, _ = correlate(events)
    # Replay copies may be merged for accounting, but make a review ambiguous.
    counts = Counter((scope(e), e.parent_id) for e in events
                     if e.kind in CALLS or e.kind in ('tool_result', 'error'))
    results = {}
    for start, end in pairs.items():
        call, reply = events[start], events[end]
        if (reply.kind == 'tool_result' and _label(call.parent_id)
                and counts[scope(call), call.parent_id] == 2 and ordered_turn(call, reply)
                and (not reply.tool or not call.tool or reply.tool == call.tool)):
            results[end] = start
    return results


def is_completion(event) -> bool:
    """Require an explicit successful assistant completion, even without a checklist."""
    return (event.kind == 'assistant' and event.status in ('', 'ok', 'completed', 'success')
            and isinstance(event.metadata, dict) and event.metadata.get('task_completed') is True
            and not any(event.metadata.get(k) for k in ('truncated', 'notification', 'cancelled_before_dispatch'))
            and event.metadata.get('exit_code', 0) in (0, '0'))


def _completion(events):
    """Never combine a completion flag and a checklist from different events."""
    records = [(i, e) for i, e in enumerate(events) if isinstance(e.metadata, dict)
               and ('task_completed' in e.metadata or 'acceptance_checks' in e.metadata)]
    if not any('acceptance_checks' in e.metadata for _, e in records):
        return 'unknown', None
    if len(records) != 1:
        return 'invalid', None
    index, event = records[0]
    items = event.metadata['acceptance_checks']
    if not is_completion(event) or not isinstance(items, list) or not items:
        return 'invalid', None
    return 'recorded', (index, event)


def _checklist(events):
    state, completion = _completion(events)
    if completion is None:
        return state, None
    _, event = completion
    checks = {}
    for item in event.metadata['acceptance_checks']:
        if not isinstance(item, dict) or type(item.get('passed')) is not bool:
            return 'invalid', None
        name = item.get('id')
        if not _label(name):
            return 'invalid', None
        key = sha256(name.encode('utf8')).hexdigest()
        if key in checks:
            return 'invalid', None
        checks[key] = item['passed']
    return ('recorded' if all(checks.values()) else 'failed'), checks


def _unknown(reason):
    return dict(state='unknown', reason=reason, index=None)


def _review_completed(call, reply):
    if call.kind not in ('tool_call', 'shell'):
        return False
    for event in (call, reply):
        if (event.status in ('error', 'failed', 'failure', 'cancelled', 'canceled')
                or event.metadata.get('exit_code', 0) not in (0, '0')
                or any(event.metadata.get(k) for k in
                       ('launch', 'truncated', 'notification', 'cancelled_before_dispatch'))):
            return False
    return outcome(reply, execution_failed(reply.output)) == 'ok'


def _review_key(review):
    return tuple(review.get(k) for k in ('requirement_id', 'artifact', 'scope', 'digest'))


def _review_index(events, end):
    by_id, proofs, latest = defaultdict(list), {}, {}
    start = -1
    for i, event in enumerate(events):
        if i < end and isinstance(event.metadata, dict) and user_request(event):
            start = i
        if _label(event.id):
            by_id[event.id].append(i)
    declaration = [events[start]] if start >= 0 else []
    for index, request in paired_results(events).items():
        if not start < request < index < end:
            continue
        call, reply = events[request], events[index]
        review = reply.metadata.get('review')
        if not isinstance(review, dict) or not _review_completed(call, reply):
            continue
        if not ordered_turn(*declaration, call, reply, events[end]):
            continue
        proofs[index] = review
        key = _review_key(review)
        if all(map(_label, key)) and review.get('source') in ('human', 'tool'):
            # Only a predeclared source can exclude other review methods.
            latest[key, None] = latest[key, review['source']] = (index, review)
    return by_id, proofs, latest


def _matches_decision(review, passed, skipped):
    if type(passed) is not bool or type(skipped) is not bool or review.get('skipped', False) is not skipped:
        return False
    if skipped:
        return not passed and review.get('passed', False) is False
    return review.get('passed') is passed


def _matches_requirement(item, review):
    if any(k in review and review[k] != item.get(k) for k in ('scenario', 'criterion', 'kind')):
        return False
    if (item['scenario'] == 'writing' and item.get('kind') == 'citation'
            and 'supported' in review and not review.get('skipped')):
        return type(review['supported']) is bool and review['supported'] is review.get('passed')
    return True


def _review_verdict(item, check, review, deliveries, index, latest, require_latest):
    source = review.get('source')
    passed, skipped = check.get('passed'), review.get('skipped', False)
    if (source not in ('human', 'tool') or check.get('source') != source
            or item.get('source', source) != source or review.get('requirement_id') != item['id']
            or not _matches_requirement(item, review)
            or check.get('skipped', skipped) is not skipped
            or not _matches_decision(review, passed, skipped)):
        return _unknown('review_conflict')
    if len(deliveries) != 1:
        return _unknown('deliverable_missing')
    final = deliveries[0]
    # The collector's digest covers the declared scope AND its dependencies.
    # An unrelated revision change is safe only when this fingerprint survives.
    if (any(review.get(k) != item[k] for k in ('artifact', 'scope'))
            or not all(_label(row.get(k)) for row in (review, final) for k in ('revision', 'digest'))
            or review['digest'] != final['digest']):
        return _unknown('review_stale')
    # A completion cannot select an older favorable verdict over a later rejection.
    last, decision = latest[_review_key(review), item.get('source')]
    if ((require_latest and index != last) or not _matches_requirement(item, decision)
            or not _matches_decision(decision, passed, skipped)):
        return _unknown('review_conflict')
    if skipped:
        return dict(state='failed', reason='review_skipped', index=index, skipped=True)
    if passed:
        return dict(state='passed', reason='review_passed', index=index)
    return dict(state='failed', reason='review_failed', index=index)


def _deliveries(event):
    targets, revisions = defaultdict(list), {}
    items = event.metadata.get('deliverables') if isinstance(event.metadata, dict) else None
    if event.kind == 'assistant' and isinstance(items, list):
        for row in items:
            if not isinstance(row, dict) or not _label(row.get('artifact')):
                continue
            # An artifact can change even when the collector omits its scopes.
            artifact, revision = row['artifact'], row.get('revision')
            if not _label(revision) or revisions.setdefault(artifact, revision) != revision:
                revisions[artifact] = None
            if _label(row.get('scope')):
                targets[artifact, row['scope']].append(row)
    return targets, revisions


def _delivery_history(events, end):
    """Later deliveries may invalidate an earlier completion, never fill its gaps."""
    deliveries, versions = _deliveries(events[end])
    changed = {key for key in deliveries if versions[key[0]] is None}
    for event in events[end + 1:]:
        updates, revisions = _deliveries(event)
        if not revisions:
            continue
        for key, original in deliveries.items():
            artifact = key[0]
            if artifact not in revisions or (key not in updates and revisions[artifact] == versions[artifact]):
                continue
            rows = updates[key]
            if (revisions[artifact] is None or len(rows) != 1
                    or rows[0].get('digest') != original[0].get('digest')):
                changed.add(key)
        versions.update(revisions)
    return deliveries, changed


def review_evidence(events, requirements, *, require_latest=()) -> list[dict]:
    """Resolve declared checks in one turn. Human reviews are recorded judgments only."""
    if not isinstance(requirements, list) or not requirements:
        return []
    if requirement_fingerprints(requirements) is None:
        return [_unknown('requirement_invalid') for _ in requirements]
    events = list(events)
    _, completion = _completion(events)
    if completion is None:
        return [_unknown('checklist_missing') for _ in requirements]
    end, final = completion
    deliveries, changed = _delivery_history(events, end)
    by_id, proofs, latest = _review_index(events, end)
    checks = defaultdict(list)
    refs = Counter()
    for check in final.metadata['acceptance_checks']:
        if isinstance(check, dict):
            if _label(check.get('id')):
                checks[check['id']].append(check)
            if _label(check.get('evidence_ref')):
                refs[check['evidence_ref']] += 1

    def resolve(item):
        matches = checks[item['id']]
        if not matches:
            return _unknown('checklist_missing')
        if len(matches) != 1:
            return _unknown('review_ambiguous')
        check = matches[0]
        ref = check.get('evidence_ref')
        if not _label(ref) or not by_id[ref]:
            return _unknown('review_missing')
        if refs[ref] != 1 or len(by_id[ref]) != 1:
            return _unknown('review_ambiguous')
        index = by_id[ref][0]
        if index not in proofs:
            meta = events[index].metadata
            if not isinstance(meta, dict) or not isinstance(meta.get('review'), dict):
                return _unknown('review_missing')
            return _unknown('review_unpaired')
        target = item['artifact'], item['scope']
        if target in changed:
            return _unknown('review_stale')
        return _review_verdict(item, check, proofs[index], deliveries[target], index, latest,
                               item['id'] in require_latest)

    return [resolve(item) for item in requirements]


def compare_acceptance(before_events, after_events=None):
    """Report checklist retention only. Test evidence and improvement are separate."""
    return compare_snapshots(snapshot(before_events), None if after_events is None else snapshot(after_events))


def snapshot(events):
    state, checks = _checklist(events)
    return dict(state=state, checks=checks)


def _validated(data):
    """Reject inconsistent saved snapshots and keep arbitrary labels out of reports."""
    if isinstance(data, dict):
        state, checks = data.get('state'), data.get('checks')
        if state == 'unknown' and checks is None:
            return 'unknown', None
        if (isinstance(checks, dict) and checks and all(
                isinstance(k, str) and re.fullmatch('[0-9a-f]{64}', k) and type(v) is bool
                for k, v in checks.items())):
            if state == ('recorded' if all(checks.values()) else 'failed'):
                return state, checks
    return 'invalid', None


def compare_snapshots(first, second=None):
    left, before = _validated(first)
    right, after = ('unknown', None) if second is None else _validated(second)
    result = dict(state=left, before_state=left, after_state=right,
                  before_count=len(before) if before is not None else None,
                  after_count=len(after) if after is not None else None,
                  before_failed=sum(not ok for ok in before.values()) if before is not None else None,
                  after_failed=sum(not ok for ok in after.values()) if after is not None else None,
                  retained=None, removed=None, added=None)
    if second is None:
        return result
    if before is None or after is None:
        result['state'] = 'invalid' if 'invalid' in (left, right) else 'unknown'
        return result
    retained = len(before.keys() & after.keys())
    result.update(retained=retained, removed=len(before)-retained, added=len(after)-retained)
    if result['removed']:
        result['state'] = 'changed'
    elif 'failed' in (left, right):
        result['state'] = 'failed'
    else:
        result['state'] = 'expanded' if result['added'] else 'same'
    return result
