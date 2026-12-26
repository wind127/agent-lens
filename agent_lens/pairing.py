"""Align explicitly selected logs. Labels never become file names or public IDs."""
from __future__ import annotations

import json
from pathlib import Path


def parse_plan(text, *, effects=False):
    from .schema import unique_fields

    try:
        data = json.loads(text, object_pairs_hook=unique_fields)
        if not isinstance(data, dict):
            raise ValueError
    except (ValueError, TypeError, RecursionError):
        if effects:
            raise ValueError('Invalid effect plan. Supply a JSON object with unique keys.') from None
        raise ValueError('Invalid pair plan. Supply before and after label lists.') from None
    if effects:
        from .effect_plan import validate
        validate(data)
    return data


def load_plan(path, *, effects=False):
    if path is None:
        return None
    try:
        text = Path(path).read_text(encoding='utf-8-sig')
    except (OSError, ValueError):
        kind = 'effect' if effects else 'pair'
        raise ValueError(f'Cannot read the selected {kind} plan.') from None
    return parse_plan(text, effects=effects)


def registered_runs(traces, design):
    """Group one mixed selection by predeclared IDs, never by filenames or order."""
    from .effect_plan import registration, validate
    from .quality import _same_task

    digest = validate(design)
    pairs = {p['id']: p for p in design['pairs']}
    changes = {c['id']: c for c in design['changes']}
    selected = {'before': {}, 'after': {}}
    for number, events in enumerate(traces, 1):
        starts = [i for i, e in enumerate(events) if 'effect' in e.metadata]
        if (len(starts) != 1 or starts != [i for i, e in enumerate(events) if 'evaluation' in e.metadata]
                or not _same_task(events, starts[0])):
            raise ValueError(f'Log {number} needs one registration on the initial task request.')
        meta = events[starts[0]].metadata['effect']
        key = meta.get('pair_id') if isinstance(meta, dict) else None
        side = meta.get('side') if isinstance(meta, dict) else None
        if not isinstance(key, str) or key not in pairs or side not in ('before', 'after'):
            raise ValueError(f'Log {number} has an unknown pair or side.')
        item = pairs[key]
        if meta != registration(digest, item, changes[item['change']], side):
            raise ValueError(f'Log {number} does not match its registered plan or version.')
        if key in selected[side]:
            raise ValueError(f'Log {number} duplicates a selected side of a pair.')
        selected[side][key] = events
    if not selected['before'] or selected['after'].keys() - selected['before'].keys():
        raise ValueError('Select a baseline for each registered retest.')
    labels = {side: [key for key in pairs if key in runs] for side, runs in selected.items()}
    return ([selected['before'][k] for k in labels['before']],
            [selected['after'][k] for k in labels['after']], labels)


def study_for(pair_plan, effect_plan):
    if effect_plan is None:
        return None
    if pair_plan is None:
        raise ValueError('An effect plan requires a separate pair plan for the selected files.')
    from .effects import Study
    return Study(effect_plan, pair_plan['before'])


def align(before, after, plan):
    """Return baseline-ordered follow-ups with explicit gaps, or [] for a single cohort."""
    if plan is None:
        if after and len(before) != len(after):
            raise ValueError('Select one follow-up per baseline or supply a pair plan.')
        return list(after)
    if not isinstance(plan, dict) or set(plan) != {'before', 'after'}:
        raise ValueError('The pair plan needs before and after label lists.')
    for side, selected in (('before',before), ('after',after)):
        labels = plan[side]
        if (not isinstance(labels, list) or len(labels) != len(selected)
                or any(not isinstance(k, str) or not k or k.strip() != k or not k.isprintable()
                       for k in labels) or len(set(labels)) != len(labels)):
            raise ValueError('Pair labels must be unique and match the selected files on each side.')
    if not set(plan['after']).issubset(plan['before']):
        raise ValueError('Every retest label must have a baseline.')
    followup = dict(zip(plan['after'], after))
    return [followup.get(k) for k in plan['before']]
