"""Task-scoped repeated work. Only fixed labels, counts and positions leave this module."""
from __future__ import annotations

import re

from . import acceptance
from .analyze import is_failure
from .boundaries import user_request
from .evidence import returned_before
from .scenario_metrics import _label, _metric


_COMPUTE = ('input_revision', 'logic', 'parameters', 'environment')
_SEARCH = ('database', 'filters', 'window', 'cutoff')
_FIELDS = {'analysis': 'computation', 'literature': 'search', 'office': 'redelivery'}


def _cache_flags(row):
    return type(row.get('valid')) is bool and type(row.get('invalidated', False)) is bool


def valid_search(record) -> bool:
    """Validate the record itself. A correctly recorded expired result is still unusable."""
    return (isinstance(record, dict) and _cache_flags(record)
            and all(_label(record.get(k)) for k in (*_SEARCH, 'topic'))
            and isinstance(record.get('query'), str) and _label(record['query'].strip())
            and type(record.get('page')) is int and record['page'] > 0
            and type(record.get('results')) is int and record['results'] >= 0
            and record.get('purpose') in ('normal', 'update', 'expand'))


def _valid_row(scenario, row, spec, templates):
    if not isinstance(row, dict):
        return False
    if scenario == 'literature':
        return valid_search(row)
    if scenario == 'analysis':
        return (_cache_flags(row) and all(_label(row.get(k)) for k in _COMPUTE)
                and row['input_revision'] == spec.get('input_revision')
                and row.get('purpose') in ('normal', 'review', 'reproduce', 'sample'))
    return (all(_label(row.get(k)) for k in ('batch_id', 'template', 'reason'))
            and (row.get('kind') in ('autosave', 'new_request', 'new_template')
                 or (row.get('kind') == 'return' and row['template'] in templates)))


def _identity(scenario, row):
    if scenario == 'analysis':
        return tuple(row[k] for k in _COMPUTE)
    # Preserve quoted phrases verbatim, including their internal spacing.
    parts = re.split(r'("(?:[^"\\]|\\.)*")', row['query'].strip())
    query = ''.join(part if i % 2 else re.sub(r'\s+', ' ', part.casefold())
                    for i, part in enumerate(parts))
    return tuple(row[k] for k in _SEARCH) + (query, row['page'])


def _repeats(scenario, events, pairs, rows):
    """Look up the cache at dispatch, only populating it when a result has returned."""
    starts = {pairs[i]: i for i in rows}
    identities = {i: _identity(scenario, row) for i, row in rows.items()}
    cache, seen = {}, set()
    repeats = pages = 0
    for pos in sorted((*starts, *rows)):
        result = starts.get(pos, pos)
        row, key = rows[result], identities[result]
        if pos in starts:
            if row.get('invalidated'):
                cache.pop(key, None)
            if row['purpose'] == 'normal' and row['valid']:
                if scenario == 'literature' and row['page'] > 1 and key not in seen:
                    pages += 1
                previous = cache.get(key)
                if previous is not None and returned_before(events, pairs[previous], previous, pos):
                    repeats += 1
            if row['valid']:
                seen.add(key)
        elif not row['valid']:
            cache.pop(key, None)
        elif row['purpose'] in ('normal', 'update', 'expand'):
            cache.setdefault(key, pos)
    return repeats, pages


def activity_metric(scenario, spec, events):
    field, office = _FIELDS[scenario], scenario == 'office'
    events = list(events)
    pairs = acceptance.paired_results(events)
    prompts = [i for i, e in enumerate(events) if user_request(e)]
    finals = [i for i, e in enumerate(events) if 'task_completed' in e.metadata]
    start, end = prompts[0] if prompts else -1, finals[0] if finals else len(events)
    candidates = [i for i, e in enumerate(events) if field in e.metadata]
    # A missing reply may conceal an activity record. Single file events need no reply.
    completed = {call for reply, call in pairs.items() if reply < end}
    missing = sum(e.kind in ('tool_call', 'shell') and i not in completed
                  for i, e in enumerate(events) if start < i < end)
    required = len(candidates) + missing + int(office)
    declared = spec.get('requirements')
    templates = {r['template'] for r in (declared if isinstance(declared, list) else [])
                 if isinstance(r, dict) and r.get('scenario') == 'office' and _label(r.get('template'))}

    rows = {}
    for i in candidates:
        if i not in pairs or not start < pairs[i] < i < end:
            continue
        call, result = events[pairs[i]], events[i]
        row = result.metadata[field]
        if (acceptance._review_completed(call, result) and not is_failure(call) and not is_failure(result)
                and _valid_row(scenario, row, spec, templates)):
            rows[i] = row

    # A completion can prove zero returns only if it explicitly closes the return log.
    indices = list(rows)
    if office and templates and finals and events[end].metadata.get('redelivery_log_complete') is True:
        indices.append(end)
    positions = sorted([*prompts, *finals, *rows, *(pairs[i] for i in rows)])
    if (len(prompts) != 1 or len(finals) != 1 or start >= end or not acceptance.is_completion(events[end])
            or events[start].metadata.get('truncated')
            or not acceptance.ordered_turn(*(events[i] for i in positions))):
        indices = []

    reason = 'missing_activity' if not indices else 'partial_evidence' if len(indices) < required else None
    value = pages = None
    detail = {}
    if office:
        def batches(kind):
            return None if reason else len({r['batch_id'] for r in rows.values() if r['kind'] == kind})

        value = batches('return')
        detail = dict(new_requests=batches('new_request'), new_templates=batches('new_template'))
    elif reason is None:
        value, pages = _repeats(scenario, events, pairs, rows)
    if scenario == 'literature':
        detail = dict(pagination=pages,
                      updates=sum(r['purpose'] == 'update' for r in rows.values()) if not reason else None,
                      expansions=sum(r['purpose'] == 'expand' for r in rows.values()) if not reason else None)
    return _metric(value, 'batch' if office else 'call', 'lower', indices, len(indices),
                   required or None, reason, **detail)
