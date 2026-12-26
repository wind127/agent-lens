"""Check scenario-specific facts only after the common final-artifact review resolves."""
from fractions import Fraction
from math import isfinite

from . import acceptance


KINDS = {
    'analysis': {'question', 'value'},
    'literature': {'source', 'claim'},
    'office': {'delivery', 'format'},
}
_FIELDS = {
    'question': ('data_scope', 'method', 'output_kind'),
    'value': ('reference_id', 'unit'),
    'source': ('database', 'topic', 'filters', 'window', 'cutoff'),
    'claim': (),
    'delivery': ('template',),
    'format': ('template', 'rule_type'),
}


def _number(x):
    return type(x) is int or type(x) is float and isfinite(x)


def declaration_error(scenario, methods, items):
    """The full requirements, including these fields, enter the existing fingerprint."""
    kinds = set()
    templates = {}
    for item in items:
        kind = item.get('kind')
        if not isinstance(kind, str) or kind not in KINDS[scenario] | {'custom'}:
            return 'requirement_invalid'
        kinds.add(kind)
        if kind == 'custom':
            if 'custom' not in methods:
                return 'requirement_invalid'
            continue
        if not all(acceptance._label(item.get(key)) for key in _FIELDS[kind]):
            return 'requirement_invalid'
        if kind == 'value' and (not _number(item.get('reference')) or
                                not _number(item.get('abs_tol')) or item['abs_tol'] < 0):
            return 'requirement_invalid'
        if kind == 'format' and item['rule_type'] not in ('required_field', 'table', 'layout', 'export'):
            return 'requirement_invalid'
        if kind == 'delivery':
            if templates.setdefault(item['artifact'], item['template']) != item['template']:
                return 'requirement_invalid'
    if not KINDS[scenario] <= kinds or ('custom' in methods and 'custom' not in kinds):
        return 'requirement_missing'
    if scenario == 'office' and any(templates.get(r['artifact']) != r['template']
                                    for r in items if r['kind'] == 'format'):
        return 'requirement_invalid'
    return None


def check(item, verdict, events):
    """Apply the same evidence rules to strict acceptance and descriptive metrics."""
    kind = item['kind']
    if kind == 'custom' or verdict['state'] == 'unknown':
        return verdict
    metadata = events[verdict['index']].metadata
    review = metadata['review']
    optional = ('kind', *_FIELDS[kind])
    if kind == 'value':
        optional += ('reference', 'abs_tol')
    if any(k in review and (review[k] != item[k] or isinstance(review[k], bool)) for k in optional):
        return dict(verdict, state='unknown', reason='review_scope')
    if verdict.get('skipped'):
        reason = {'question': 'question_omitted', 'source': 'source_omitted'}.get(kind, 'review_skipped')
        return dict(verdict, reason=reason)
    evidence = review
    if kind == 'source':
        from .workflow_activity import valid_search
        evidence = metadata.get('search')
        if not valid_search(evidence) or not evidence['valid']:
            return dict(verdict, state='unknown', reason='search_missing')
    if any(evidence.get(key) != item[key] for key in _FIELDS[kind]):
        return dict(verdict, state='unknown', reason='review_scope')
    if kind == 'value':
        if not _number(review.get('value')):
            return dict(verdict, state='unknown', reason='invalid_measurement')
        # Decimal spelling preserves the inclusive boundary for values like 0.3 − 0.1.
        measured, reference, tolerance = (Fraction(str(n)) for n in
                                           (review['value'], item['reference'], item['abs_tol']))
        if abs(measured - reference) > tolerance:
            return dict(verdict, state='failed', reason='outside_tolerance')
    elif kind in ('delivery', 'claim'):
        fields = ('content_ok', 'delivered') if kind == 'delivery' else (
            'traceable', 'supported', 'limitations', 'conflicts')
        if any(review.get(key) is False for key in fields):
            reason = 'delivery_failed' if kind == 'delivery' else 'claim_failed'
            return dict(verdict, state='failed', reason=reason)
        if not all(review.get(key) is True for key in fields):
            return dict(verdict, state='unknown', reason='review_missing')
    elif kind == 'format' and item['rule_type'] == 'required_field' and verdict['state'] == 'failed':
        return dict(verdict, reason='field_failed')
    return verdict
