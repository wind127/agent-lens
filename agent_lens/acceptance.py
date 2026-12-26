"""Compare explicit acceptance checklists without exposing their contents."""
from __future__ import annotations

import re
from hashlib import sha256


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


def _checklist(events):
    """Never combine a completion flag and a checklist from different events."""
    records = [e for e in events if isinstance(e.metadata, dict)
               and ('task_completed' in e.metadata or 'acceptance_checks' in e.metadata)]
    if not any('acceptance_checks' in e.metadata for e in records):
        return 'unknown', None
    if (len(records) != 1 or records[0].kind != 'assistant'
            or records[0].status not in ('', 'ok', 'completed', 'success')):
        return 'invalid', None
    meta = records[0].metadata
    items = meta['acceptance_checks']
    if meta.get('task_completed') is not True or not isinstance(items, list) or not items:
        return 'invalid', None
    checks = {}
    for item in items:
        if not isinstance(item, dict) or type(item.get('passed')) is not bool:
            return 'invalid', None
        name = item.get('id')
        if (not isinstance(name, str) or not recorded(name) or not name.isprintable()
                or name != name.strip()):
            return 'invalid', None
        key = sha256(name.encode('utf8')).hexdigest()
        if key in checks:
            return 'invalid', None
        checks[key] = item['passed']
    return ('recorded' if all(checks.values()) else 'failed'), checks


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
