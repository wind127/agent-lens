"""Keep reported charges separate from the evidence needed to compare them."""
import re
from decimal import Decimal, localcontext
from math import isfinite
from statistics import median

from .accounting import MONEY, _charge, _charge_total, bi, valid_counters


def _bill(event):
    amount = _charge(event)
    if amount is not None:
        bill = event.metadata['billing']
        return amount, (bill['model'], bill['rate_version'], bill['currency'], bill['cache_relation'])


def _same_bill(original, replay):
    bill = _bill(replay)
    return bill is not None and bill == _bill(original)


def snapshot(events, selected, metrics, fingerprint, replicas=None):
    # A tool invocation is not necessarily a billable model request. The
    # denominator must come from the export, independently of the observed rows.
    usage = set(metrics['evidence']['tokens'])
    declarations, amounts, terms = [], [], set()
    uncertain = bool(metrics['evidence'].get('usage_updates'))
    replicas = replicas or {}
    # Turn indices omit duplicate tool events. Check those copies against the
    # original in this scope without counting their charges a second time.
    for copy, original in replicas.items():
        if original in selected and 'billing' in events[copy].metadata:
            uncertain |= original not in usage or not _same_bill(events[original], events[copy])
    for i in selected:
        if i in replicas:
            continue
        meta = events[i].metadata
        uncertain |= bool(meta.get('billing_conflict')) or not valid_counters(events[i])
        if 'billing_expected_records' in meta:
            declarations.append(meta['billing_expected_records'])
        basis = meta.get('usage_basis', 'record')
        if basis == 'replay' and i in usage:
            # The token increment belongs to a previous response. Keep its original
            # charge in the subtotal, but do not certify an evolving bill for comparison.
            usage.remove(i)
            uncertain = True
            continue
        if i not in usage:
            # Cache-only activity or a lost counter can be absent from the
            # additive token rows. A zero-token replay can still contradict a bill.
            if basis == 'replay' and 'billing' in meta:
                uncertain |= meta.get('billing_replay_checked') is not True
            elif basis not in ('replay', 'superseded'):
                uncertain |= ('billing' in meta or basis == 'older_or_reset' or
                              any(meta.get(k) for k in ('usage_missing', 'cache_read_tokens',
                                                        'cached_input_tokens', 'cache_write_tokens')))
            continue
        uncertain |= (basis not in ('record', 'response')
                      or bool(meta.get('usage_missing')) or meta.get('usage_role') == 'CHECKPOINT')
        bill = _bill(events[i])
        if bill is not None:
            amounts.append(bill[0])
            terms.add(bill[1])

    expected = None
    if declarations and all(type(n) is int and n > 0 and n == declarations[0] for n in declarations):
        expected = declarations[0]
    if not usage:
        state = 'missing'
    elif len(amounts) != len(usage) or (expected is not None and expected != len(usage)):
        state = 'partial'
    elif len(terms) != 1:
        state = 'mixed'
    elif expected is None or uncertain:
        state = 'unknown'
    else:
        state = 'complete'
    return dict(state=state, expected_records=expected, usage_records=len(usage), billed_records=len(amounts),
                subtotal=format(_charge_total(amounts), 'f') if amounts else None,
                basis=fingerprint(terms.pop()) if state == 'complete' else None)


def _validated(base):
    """Saved browser baselines may predate the ledger or contain inconsistent totals."""
    bill = base.get('billing')
    if not isinstance(bill, dict) or bill.get('state') != 'complete':
        return None
    evidence = base['evidence']
    usage = evidence.get('tokens')
    measured = base.get('measured')
    if (not isinstance(usage, list) or not usage or usage != evidence.get('cost') or evidence.get('usage_updates')
            or not isinstance(measured, dict) or measured.get('scope') != base.get('scope')
            or type(measured.get('usage')) is not int or measured['usage'] != len(usage)
            or not all(type(i) is int and i >= 0 for i in usage) or len(set(usage)) != len(usage)):
        return None
    for key in ('expected_records', 'usage_records', 'billed_records'):
        if type(bill.get(key)) is not int or bill[key] != len(usage):
            return None
    basis, total = bill.get('basis'), bill.get('subtotal')
    if (not isinstance(basis, str) or not re.fullmatch('[0-9a-f]{64}', basis)
            or not isinstance(total, str) or not re.fullmatch(r'[0-9]{1,19}(?:\.[0-9]{1,324})?', total)
            or float(total) != base['metrics'].get('cost')):
        return None
    return Decimal(total)


def _coverage(base):
    bill = base.get('billing')
    if not isinstance(bill, dict):
        return '?'
    counts = (bill.get(k) for k in ('billed_records', 'usage_records', 'expected_records'))
    return '/'.join(str(n) if type(n) is int and 0 <= n <= 1e18 else '?' for n in counts)


def distribution(charges, expected):
    """Never infer a total for an unobserved or incomparable part of a cohort."""
    with localcontext(MONEY):
        deltas = [a-b for a, b in charges]
        complete = bool(charges) and len(charges) == expected
        return dict(n=len(charges), subset=not complete,
                    median=float(median(deltas)) if deltas else None,
                    min=float(min(deltas)) if deltas else None, max=float(max(deltas)) if deltas else None,
                    total_before=float(sum(a for a,b in charges)) if complete else None,
                    total_after=float(sum(b for a,b in charges)) if complete else None,
                    total_reduction=float(sum(deltas)) if complete else None)


def effect_distribution(rows, expected):
    """Use decimal subtotals for group, time window and recommendation alike."""
    charges = []
    for row in rows:
        cost = row['resources']['cost']
        if row['reduction'] is not None and cost['delta'] is not None:
            charges.append((Decimal(cost['before_decimal']), Decimal(cost['after_decimal'])))
    return distribution(charges, expected)


def compare(before, after, mode):
    a, b = _validated(before), _validated(after)
    if (mode != 'rerun' or before['scope'] != after['scope']
            or not all(s['single'] is True for s in (before, after))):
        return None, None, bi('Need independent runs of the same scope.', '需同一范围的独立复测。')
    if a is None or b is None:
        counts = _coverage(before) + ' → ' + _coverage(after)
        return None, None, bi('Incomplete or mixed billing. Billed/usage/expected ' + counts,
                              '计费证据不全或口径混杂。账单/用量/应计记录 ' + counts)
    if (before['billing']['basis'] != after['billing']['basis'] or
            any(not before['conditions'].get(key) or before['conditions'][key] != after['conditions'].get(key)
                for key in ('cache_state', 'model'))):
        return None, None, bi('Model, rate, currency or cache conditions differ.',
                              '模型、费率、币种或缓存条件不同。')
    with localcontext(MONEY):
        delta = a - b
        percent = float(round(100 * delta / a, 2)) if a else None
    counts = ' → '.join(str(s['billing']['billed_records']) for s in (before, after))
    return (float(delta), percent if percent is not None and isfinite(percent) else None,
            bi('All expected charges present ' + counts, '应计记录均已核实 ' + counts))
