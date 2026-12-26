"""Compute measured lower bounds once per attributed call, never from adjacent gaps."""
from collections import Counter, defaultdict
from decimal import Context, Decimal, localcontext
from math import isfinite
import re

from .acceptance import recorded
from .activity import inline_start
from .replay import _timestamp_ms


def bi(en, zh):
    return {'en': en, 'zh': zh}


METRICS = {
    'candidate_calls': ('call', bi('Potentially reusable calls', '可能减少的调用')),
    'candidate_bytes': ('byte', bi('Reusable returns', '可能复用的内容')),
    'duplicate_bytes': ('byte', bi('Confirmed identical bytes', '已确认重复的字节')),
    'calls': ('call', bi('Tool calls', '工具调用')),
    'failed_calls': ('call', bi('Failed calls', '失败调用')),
    'reads': ('call', bi('File reads', '读取次数')),
    'paths': ('path', bi('Distinct files read', '读取路径')),
    'read_steps': ('call', bi('Steps with reads', '读取步骤')),
    'rereads': ('call', bi('Rereads', '重读次数')),
    'tool_ms': ('ms', bi('Sum of tool durations', '工具用时之和')),
    'activity_ms': ('ms', bi('Union of tool intervals', '工具活动区间并集')),
    'untimed': ('call', bi('Untimed calls', '缺少计时的调用')),
    'tokens': ('token', bi('Reported usage', '已记录用量')),
    'cost': ('USD', bi('Reported charge', '已记录费用')),
    'duplicate_tokens': ('token', bi('Estimated text tokens', '重复文本估算 Token')),
    'savable_ms': ('ms', bi('Potential time saving', '可能节省时间')),
    'savable_tokens': ('token', bi('Potential usage saving', '可能节省 Token')),
    'savable_cost': ('USD', bi('Potential fee saving', '可能节省费用')),
}

MISSING = {
    'tokens': bi('No attributable usage. Session totals cannot be split by read count.',
                 '缺少可归因的用量，不能把会话 Token 按读取次数分配。'),
    'cost': bi('Need a charge for each usage record, matching model, rate version, cache basis and USD currency.',
               '需逐项提供匹配模型的账单金额、费率版本、缓存口径和美元币种。'),
    'tool_ms': bi('No measured durations or paired timestamps.', '没有实测时长或配对时间。'),
    'activity_ms': bi('No tool intervals with both boundaries.', '没有可确定起止的工具区间。'),
    'duplicate_tokens': bi('No matching tokenizer. Use confirmed UTF-8 bytes.', '没有匹配的分词器，可核对相同内容的 UTF-8 字节数。'),
    'duplicate_bytes': bi('Comparable, complete returns are missing.', '缺少可比较的完整返回内容。'),
    'candidate_bytes': bi('No measurable reusable fragment. Capture the range and complete output.', '无法核算可复用片段，请保留读取范围和完整输出。'),
    'savable_ms': bi('Parallel work and waits may overlap. Rerun with comparable timings.', '工具可能并行或等待，请在相同条件下复测计时。'),
    'savable_tokens': bi('Need usage from a matched rerun. Repeated bytes are not billed tokens.', '需配对复测用量，重复字节不能直接换算成计费 Token。'),
    'savable_cost': bi('Need matched, itemized bills for both runs.', '需两次可比执行的分项账单。'),
}


def read_stats(rows):
    reads = [a for a in rows if a['mode']=='read' and a['counted']]
    repeated = [a for a in reads if a['reason'] != 'first']
    examples = defaultdict(list)
    for a in repeated:
        examples[a['reason']].append(a['index'])
    return dict(reads=len(reads), paths=len({a['path'] for a in reads}),
                steps=len({a['index'] for a in repeated}), rereads=len(repeated),
                reasons=dict(Counter(a['reason'] for a in repeated)), examples=dict(examples),
                candidates=len({a['index'] for a in repeated if a.get('candidate')}),
                sources=dict(Counter(a['source'] for a in reads if 'source' in a)))


def _charge(event):
    m = event.metadata
    bill = m.get('billing')
    # A replay fragment can carry a cache increment without another input
    # increment. Validate complete counters in the ledgers, not per fragment.
    if not isinstance(bill, dict):
        return None
    amount = bill.get('amount')
    cache = any(m.get(k) for k in ('cache_read_tokens','cached_input_tokens','cache_write_tokens'))
    basis = m.get('cache_relation') or {'codex':'included', 'claude_code':'separate'}.get(event.source)
    if 'cache_relation' in m and bill.get('cache_relation') != m['cache_relation']:
        return None
    if cache and (basis not in ('included', 'separate') or bill.get('cache_relation') != basis):
        return None
    if (bill.get('currency') == 'USD' and isinstance(bill.get('rate_version'), str) and recorded(bill['rate_version'])
            and isinstance(bill.get('model'), str) and recorded(bill['model'])
            and bill.get('model') == m.get('model') and bill.get('cache_relation') in ('included', 'separate', 'none')
            and type(amount) in (float, int) and 0 <= amount <= 1e12 and isfinite(amount)):
        return Decimal(str(amount))


def valid_counters(event):
    m = event.metadata
    cache = [m.get(k, 0) for k in ('cache_read_tokens', 'cached_input_tokens', 'cache_write_tokens')]
    if any(type(n) is not int or n < 0 for n in (event.tokens_in, event.tokens_out,
                                                m.get('unsplit_tokens', 0), *cache)):
        return False
    if ('cache_read_tokens' in m and 'cached_input_tokens' in m and cache[0] != cache[1]):
        return False
    return m.get('cache_relation') != 'included' or max(cache[:2]) <= event.tokens_in


def usage_snapshot(events, selected, metrics, fingerprint, replicas):
    """Usage coverage is independent of whether a model request has an invoice."""
    refs = set(metrics['evidence']['tokens'])
    bases, counts = set(), []
    uncertain = bool(metrics['evidence'].get('usage_updates'))
    for i in selected:
        event = events[i]
        meta = event.metadata
        if i in replicas:
            continue
        if 'usage_expected_records' in meta:
            counts.append(meta['usage_expected_records'])
        basis = meta.get('usage_basis', 'record')
        if basis == 'superseded' and i not in refs:
            continue
        uncertain |= (not valid_counters(event) or bool(meta.get('usage_missing'))
                      or meta.get('usage_role') == 'CHECKPOINT' or basis in ('older_or_reset', 'reset', 'snapshot'))
        cached = any(meta.get(k) for k in ('cached_input_tokens', 'cache_read_tokens', 'cache_write_tokens'))
        if i not in refs:
            uncertain |= cached
            continue
        relation = meta.get('cache_relation', {'codex': 'included', 'claude_code': 'separate'}.get(event.source))
        if relation is None and not cached:
            relation = 'none'
        if (basis not in ('record', 'response') or relation not in ('none', 'separate', 'included')
                or (cached and relation == 'none') or not recorded(meta.get('model'))):
            uncertain = True
        else:
            bases.add(fingerprint((meta['model'], relation)))
    expected = None
    if counts and all(type(n) is int and n > 0 and n == counts[0] for n in counts):
        expected = counts[0]
    complete = not uncertain and len(bases) == 1 and expected == len(refs)
    return dict(expected_records=expected, usage_records=len(refs), total=metrics['tokens'],
                basis=bases.pop() if complete else None)


def complete_usage(run):
    data = run.get('usage')
    measured = run.get('measured')
    indices = run.get('evidence', {}).get('tokens')
    if (not isinstance(data, dict) or not isinstance(data.get('basis'), str)
            or not re.fullmatch('[0-9a-f]{64}', data['basis'])
            or not isinstance(indices, list) or not indices or run['evidence'].get('usage_updates')
            or not all(type(i) is int and i >= 0 for i in indices) or len(set(indices)) != len(indices)
            or not isinstance(measured, dict) or measured.get('scope') != run.get('scope')):
        return False
    counts = (data.get('expected_records'), data.get('usage_records'), measured.get('usage'))
    return (all(type(n) is int and n == len(indices) for n in counts)
            and type(data.get('total')) is int and data['total'] > 0
            and data['total'] == run['metrics'].get('tokens'))


# The numeric API accepts up to 19 integer digits and floats down to 5e-324.
# Retain the full decimal subtotal until the JSON number is needed.
MONEY = Context(prec=350)


def _charge_total(amounts):
    with localcontext(MONEY):
        return sum(amounts)


def _union(intervals):
    total = 0
    for spans in intervals.values():
        last = None
        for left, right in sorted(spans):
            # A nested or repeated interval adds no time to the covered prefix.
            if right <= left or (last is not None and right <= last):
                continue
            total += right - (max(left, last) if last is not None else left)
            last = right
    return total


class Accountant:
    def __init__(self, events, summary):
        from .billing import _same_bill

        self.events = events
        self.summary = summary
        # Attempt counts include pre-dispatch cancellations, execution metrics
        # do not. Session-level model invoices remain independent of dispatch.
        self.calls = {c['index']: c for c in summary['calls'] if not c.get('cancelled_before_dispatch')}
        self.ends = {c['end']: c['index'] for c in self.calls.values()}
        self.access = defaultdict(list)
        for a in summary['accesses']:
            if a['mode'] == 'read' and a['counted']:
                self.access[a['index']].append(a)
        self.usage = {r['index']: r for r in summary['usage_rows']}
        self.timed = {r['start'] for r in summary['intervals'] if r['kind']=='tool'}
        self.billing_conflicts = {i for i, event in enumerate(events) if event.metadata.get('billing_conflict')}
        self.billing_conflicts.update(original for copy, original in summary.get('replicas', {}).items()
                                      if 'billing' in events[copy].metadata
                                      and not _same_bill(events[original], events[copy]))

    def metrics(self, indices, scope, path=''):
        ids = set(indices)
        starts = {self.ends.get(i, i) for i in ids} & self.calls.keys()
        refs, spans = {}, defaultdict(list)
        measured, timed, failed = [], [], []
        duration = 0
        for i in sorted(starts):
            c = self.calls[i]
            j = c['end']
            ids.add(j)
            if c['status'] == 'error':
                failed.append(i)
            event, result = self.events[i], self.events[j]
            start, end = _timestamp_ms(event.ts), _timestamp_ms(result.ts)
            if i in self.timed and j != i and start is not None and end is not None and end >= start:
                elapsed = end - start
            else:
                elapsed = event.duration_ms or result.duration_ms
                if elapsed <= 0:
                    continue
                # Only a documented start + a duration can locate an interval.
                if j == i and not inline_start(event):
                    start = None
            measured.append(i)
            duration += elapsed
            if start is not None:
                spans[event.session_id].append((start, start + elapsed))
                timed.append(i)
        reads = [a for i in sorted(starts) for a in self.access.get(i, ()) if not path or a['path'] == path]
        repeated = [a for a in reads if a['reason'] != 'first']
        duplicate = [a for a in repeated if a.get('duplicate_bytes') is not None]
        candidates = [a for a in repeated if a.get('candidate')]
        reusable = [a for a in candidates if a.get('duplicate_bytes') is not None]
        def steps(items):
            return sorted({a['index'] for a in items})

        refs.update(calls=sorted(starts), failed_calls=failed, reads=steps(reads), paths=steps(reads),
                    read_steps=steps(reads), rereads=steps(repeated), duplicate_bytes=steps(duplicate),
                    candidate_calls=steps(candidates), candidate_bytes=steps(reusable),
                    tool_ms=measured, activity_ms=timed, untimed=sorted(starts.difference(measured)))
        usage = []
        for i in sorted(ids & self.usage.keys()):
            row = self.usage[i]
            if not row['input'] + row['output'] + row['unsplit']:
                continue
            if scope == 'issue' and (row['basis'] in ('snapshot', 'reset', 'older_or_reset')
                                     or (i not in starts and self.ends.get(i) not in starts)):
                continue
            usage.append(row)
        refs['tokens'] = [r['index'] for r in usage]
        increments = [i for r in usage for i in r.get('increments', ())]
        if increments:
            refs['usage_updates'] = increments
        # A later fragment of a response may add tokens but never a second invoice.
        originals = [r['index'] for r in usage if r['basis'] != 'replay']
        amounts = [_charge(self.events[i]) for i in originals]
        billed = (bool(amounts) and None not in amounts and ids.isdisjoint(self.billing_conflicts)
                  and all(self.events[r['index']].metadata.get('billing_replay_checked') is True
                          for r in usage if r['basis'] == 'replay'))
        refs['cost'] = originals if billed else []
        values = {k: None for k in METRICS}
        values.update(calls=len(starts), failed_calls=len(failed), reads=len(reads),
                      read_steps=len(refs['reads']), paths=len({a['path'] for a in reads}),
                      rereads=len(repeated), candidate_calls=len(refs['candidate_calls']),
                      duplicate_bytes=sum(a['duplicate_bytes'] for a in duplicate) if duplicate or not repeated else None,
                      candidate_bytes=sum(a['duplicate_bytes'] for a in reusable) if reusable or not repeated else None,
                      tool_ms=duration if measured else None, activity_ms=_union(spans) if timed else None,
                      untimed=len(refs['untimed']),
                      tokens=sum(r['input'] + r['output'] + r['unsplit'] for r in usage) if usage else None,
                      cost=float(_charge_total(amounts)) if billed else None)
        reasons = {k: MISSING[k] for k, v in values.items() if v is None}
        for key, count in (('tool_ms', len(measured)), ('activity_ms', len(timed))):
            if count and count < len(starts):
                reasons[key] = bi(f'Measured {count}/{len(starts)} calls.', f'仅测得 {count}/{len(starts)} 次调用。')
        return dict(**values, units={k: v[0] for k,v in METRICS.items()}, evidence=refs, reasons=reasons,
                    coverage=dict(timed=len(timed), measured=len(measured), compared=len(duplicate),
                                  usage=len(usage), estimated=False, scope=scope))
