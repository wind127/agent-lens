import io
import json
import unittest
from copy import deepcopy
from pathlib import Path

from agent_lens.analyze import analyze
from agent_lens.schema import load_events, normalize, read_events
from agent_lens.verification import cohort, verify


def trace(side, *amounts):
    events = load_events(Path(__file__).resolve().parents[1] / 'examples' / f'retest-{side}.jsonl')
    events[0].metadata.update(model='synthetic-model', billing_expected_records=len(amounts))
    for event, amount in zip(events[1:], amounts):
        event.tokens_in = 10
        event.metadata.update(model='synthetic-model', billing=dict(
            model='synthetic-model', rate_version='synthetic-price', currency='USD',
            cache_relation='included', amount=amount))
    return events


def saved(events):
    base = analyze(events, include_context=True)['context']['insights']['baseline']
    return json.loads(json.dumps(base, allow_nan=False))


def cost_row(pair):
    return next(row for row in pair['metrics'] if row['id'] == 'cost')


class BillingBasisTests(unittest.TestCase):
    def setUp(self):
        self.before = saved(trace('before', 0.1, 0.2))
        self.after = trace('after', 0.45)

    def metered(self, side, metric, tokens, amount=None):
        events = load_events(Path(__file__).resolve().parents[1] / 'examples' / f'writing-{side}.jsonl')
        events[0].metadata['evaluation']['primary_metric'] = metric
        events[0].metadata['usage_expected_records'] = 1
        events[1].tokens_in = tokens
        events[1].metadata.update(model='example-model', cache_relation='included', cached_input_tokens=5)
        if amount is not None:
            events[0].metadata.update(billing_expected_records=1)
            events[1].metadata.update(billing=dict(amount=amount, model='example-model', rate_version='v1',
                                                   currency='USD', cache_relation='included'))
        return events

    def test_response_fragments_keep_invalid_raw_cache_and_unsplit_evidence(self):
        def parse(rows):
            rows[1].metadata['response_id'] = 'one-response'
            stream = io.StringIO('\n'.join(json.dumps(vars(event)) for event in rows))
            return saved(read_events(stream, Path('meter.jsonl')))
        for metric in ('tokens', 'cost'):
            before = parse(self.metered('before', metric, 100, .2))
            for key, bad in [('unsplit_tokens', 'bad'), ('cache_write_tokens', -4),
                             ('cache_read_tokens', True), ('cached_input_tokens', 1.5)]:
                with self.subTest(key=key, metric=metric):
                    after = self.metered('after', metric, 80, .1)
                    after[1].metadata[key] = bad
                    result = verify(before, parse(after))
                    self.assertIsNone(result['strict_reduction'])
                    self.assertFalse(result['verified'])

    def test_invalid_raw_counters_are_not_evidence_of_usage_or_charges(self):
        for metric in ('tokens', 'cost'):
            for value in (True, 1.5, 'bad', -1):
                with self.subTest(metric=metric, counter=value):
                    a = self.metered('before', metric, 20, 0.25)
                    b = self.metered('after', metric, 10, 0.15)
                    b[1] = normalize(dict(vars(b[1]), tokens_out=value), 1)[0]
                    check = verify(saved(a), saved(b))
                    self.assertIsNone(check['strict_reduction'])
                    self.assertFalse(check['verified'])

    def test_preselected_cost_remains_primary_when_coverage_is_unknown(self):
        from agent_lens.quality import missing_fields
        left = saved(self.metered('before', 'cost', 100, .4))
        right = saved(self.metered('after', 'cost', 50, .55))
        valid = verify(left, right)
        self.assertEqual(('cost', -.15, False), (valid['focus'], valid['strict_reduction'], valid['verified']))
        self.assertEqual(50, next(r['delta'] for r in valid['metrics'] if r['id']=='tokens'))
        self.assertEqual('USD', cohort([left], [right])['groups'][0]['unit'])
        for key in ('basis','expected_records','usage_records','billed_records','subtotal','state'):
            damaged = deepcopy(right)
            del damaged['billing'][key]
            result = verify(left, damaged)
            self.assertEqual('cost', result['focus'])
            self.assertIsNone(result['strict_reduction'])
            self.assertEqual('passed', result['quality']['after_state'])
            self.assertIn('cost', missing_fields(damaged))
        for mutate in (lambda r:r[0].metadata.pop('billing_expected_records'),
                       lambda r:r[1].metadata['billing'].update(rate_version='changed'),
                       lambda r:r[1].metadata['billing'].update(cache_relation='none'),
                       lambda r:r[1].metadata.update(usage_missing=['output_tokens']),
                       lambda r:setattr(r[1],'tokens_out',-1)):
            events = self.metered('after', 'cost', 50, .1)
            mutate(events)
            result = verify(left,saved(events))
            self.assertIsNone(result['strict_reduction'])
            self.assertFalse(result['verified'])
            self.assertTrue(any('bill' in why['en'].lower() or 'rate' in why['en'].lower()
                                for why in result['reasons']))

    def test_preselected_token_coverage_and_cache_accounting_are_independent(self):
        from agent_lens.quality import missing_fields
        left = saved(self.metered('before','tokens',100))
        events = self.metered('after','tokens',80)
        events[1].tokens_out = 5
        right = saved(events)
        valid = verify(left, right)
        self.assertEqual(('tokens', 15, True), (valid['focus'], valid['strict_reduction'], valid['verified']))
        self.assertIsNone(cost_row(valid)['delta'])
        self.assertEqual('token', cohort([left], [right])['groups'][0]['unit'])
        for mutate in (lambda r:r[0].metadata.pop('usage_expected_records'),
                       lambda r:r[-1].metadata.update(usage_expected_records=2),
                       lambda r:r[1].metadata.update(usage_missing=['output_tokens']),
                       lambda r:r[1].metadata.update(usage_basis='snapshot'),
                       lambda r:r[1].metadata.update(cached_input_tokens=200),
                       lambda r:setattr(r[1],'tokens_out',-1),
                       lambda r:r[1].metadata.pop('cache_relation')):
            changed = deepcopy(events)
            mutate(changed)
            run = saved(changed)
            result = verify(left,run)
            self.assertEqual('tokens', result['focus'])
            self.assertIsNone(result['strict_reduction'])
            self.assertIn('tokens', missing_fields(run))
        other = deepcopy(events)
        other[1].metadata.update(cache_relation='separate')
        self.assertIsNone(verify(left,saved(other))['strict_reduction'])
        other[0].metadata['evaluation']['primary_metric'] = 'activity_ms'
        self.assertIsNone(verify(left,saved(other))['strict_reduction'])
        for key in ('expected_records','usage_records','basis','total'):
            stale = deepcopy(right)
            stale['usage'].pop(key)
            self.assertIsNone(verify(left,stale)['strict_reduction'])
        old = dict(left, definition='agent-lens/attributed-9')
        self.assertEqual('reanalysis', verify(old, right)['mode'])

    def assert_no_cost_delta(self, before, after, *, verified=True):
        pair = verify(before, after)
        self.assertEqual(verified, pair['verified'])
        row = cost_row(pair)
        self.assertIsNone(row['delta'])
        self.assertIsNone(row['percent'])
        self.assertTrue(row['coverage']['zh'])
        self.assertTrue(row['coverage']['en'])
        return row

    def test_same_terms_different_request_counts_and_higher_bill(self):
        current = saved(self.after)
        pair = verify(self.before, current)
        self.assertTrue(pair['verified'])
        row = cost_row(pair)
        self.assertEqual((0.3, 0.45, -0.15, -50), tuple(
            row[k] for k in ('before', 'after', 'delta', 'percent')))
        self.assertEqual('0.3', self.before['billing']['subtotal'])
        self.assertEqual(self.before['billing']['basis'], current['billing']['basis'])
        self.assertRegex(self.before['billing']['basis'], r'^[0-9a-f]{64}$')
        for private in ('synthetic-model', 'synthetic-price'):
            self.assertNotIn(private, json.dumps(self.before))

    def test_subcent_difference_survives_serialization_and_zero_has_no_percent(self):
        row = cost_row(verify(saved(trace('before', 1e12, 1e-19)), saved(trace('after', 1e12))))
        self.assertEqual(1e-19, row['delta'])
        row = cost_row(verify(saved(trace('before', 0)), saved(self.after)))
        self.assertEqual(-0.45, row['delta'])
        self.assertIsNone(row['percent'])
        tiny = cost_row(verify(saved(trace('before', 5e-324)), saved(self.after)))
        self.assertIsNone(tiny['percent'])
        json.dumps(tiny, allow_nan=False)

    def test_changed_terms_keep_both_amounts(self):
        for key, value in [('rate_version', 'v2'), ('cache_relation', 'separate')]:
            with self.subTest(key=key):
                events = deepcopy(self.after)
                events[1].metadata['billing'][key] = value
                row = self.assert_no_cost_delta(self.before, saved(events))
                self.assertEqual((0.3, 0.45), (row['before'], row['after']))

    def test_absent_cache_conditions_do_not_establish_compatibility(self):
        current = saved(self.after)
        for snapshot in (self.before, current):
            del snapshot['conditions']['cache_state']
        self.assert_no_cost_delta(self.before, current, verified=False)

    @staticmethod
    def batch(before, after):
        def snapshots(side, amounts):
            runs = []
            for i, values in enumerate(amounts):
                events = trace(side, *values)
                for event in events:
                    event.session_id += '-' + str(i)
                    event.ts = event.ts.replace('T09:', f'T{10+i}:')
                runs.append(saved(events))
            return runs
        return cost_row(cohort(snapshots('before', before), snapshots('after', after)))

    def test_batch_separates_typical_from_total_change(self):
        row = self.batch([(2,), (2,), (2,)], [(1,), (1,), (5,)])
        self.assertEqual((6, 7, -1, 1, -3, 1), tuple(row[k] for k in
            ('total_before', 'total_after', 'total_reduction', 'median', 'min', 'max')))
        incomplete = self.batch([(2,), (2,)], [(1,), ()])
        self.assertEqual(1, incomplete['n'])
        for key in ('total_before', 'total_after', 'total_reduction'):
            self.assertIsNone(incomplete[key])

    def test_batch_uses_decimal_subtotals_before_rounding(self):
        row = self.batch([(10, 1e-16), (0,)], [(0,), (10,)])
        self.assertEqual((1e-16, 5e-17), (row['total_reduction'], row['median']))

    def test_mixed_terms_do_not_establish_a_shared_rate(self):
        for key, value in [('rate_version', 'v2'), ('cache_relation', 'none')]:
            left, right = trace('before', 0.1, 0.2), trace('after', 0.1, 0.1)
            for events in (left, right):
                events[1].metadata['billing'][key] = value
            base = saved(left)
            self.assertEqual('mixed', base['billing']['state'])
            self.assertIsNone(base['billing']['basis'])
            row = self.assert_no_cost_delta(base, saved(right))
            self.assertEqual((0.3, 0.2), (row['before'], row['after']))

    def test_missing_invalid_or_non_usd_items_only_report_subtotal(self):
        for patch in (None, {'currency': 'EUR'}, {'amount': True}, {'rate_version': ' '},
                      {'model': 'mismatch'}, {'amount': float('nan')}):
            with self.subTest(patch=patch):
                events = trace('after', 0.45, 0.1)
                if patch is None:
                    events[2].metadata.pop('billing')
                else:
                    events[2].metadata['billing'].update(patch)
                current = saved(events)
                row = self.assert_no_cost_delta(self.before, current)
                self.assertIsNone(row['after'])
                bill = current['billing']
                self.assertEqual(('partial', 2, 2, 1, '0.45'), tuple(bill[k] for k in
                                 ('state', 'expected_records', 'usage_records', 'billed_records', 'subtotal')))

    def test_unknown_or_incomplete_scope_cannot_be_inferred_from_tool_count(self):
        for count in (None, True, '1', 0, 2):
            with self.subTest(count=count):
                events = deepcopy(self.after)
                if count is None:
                    events[0].metadata.pop('billing_expected_records')
                else:
                    events[0].metadata['billing_expected_records'] = count
                current = saved(events)
                row = self.assert_no_cost_delta(self.before, current)
                self.assertEqual(0.45, row['after'])
                self.assertIsNone(current['billing']['basis'])
        self.after[-1].metadata['billing_expected_records'] = 2
        self.assert_no_cost_delta(self.before, saved(self.after))

    def test_legacy_or_inconsistent_saved_evidence_cannot_supply_a_delta(self):
        current = saved(self.after)
        for key in ('billing', 'basis', 'expected_records', 'billed_records', 'usage_records',
                    'subtotal', 'state'):
            with self.subTest(key=key):
                old = deepcopy(self.before)
                (old if key == 'billing' else old['billing']).pop(key)
                self.assert_no_cost_delta(old, current)
        for key, value in [('subtotal', '0.9'), ('subtotal', 'NaN'), ('basis', []),
                           ('usage_records', True), ('billed_records', 1)]:
            old = deepcopy(self.before)
            old['billing'][key] = value
            self.assert_no_cost_delta(old, current)

    def test_unknown_request_scope_and_cache_conflict(self):
        for patch in ({'usage_basis': 'snapshot'}, {'usage_missing': ['input_tokens']},
                      {'cache_relation': 'separate'}):
            events = deepcopy(self.after)
            events[1].metadata.update(patch)
            self.assert_no_cost_delta(self.before, saved(events))
        current = saved(self.after)
        self.assert_no_cost_delta(self.before, dict(current, scope='turn'), verified=False)
        self.assert_no_cost_delta(self.before, self.before, verified=False)

    def test_unsettled_usage_outside_the_billed_records_blocks_comparison(self):
        for patch in ({'cache_read_tokens': 7}, {'usage_missing': ['input_tokens']},
                      {'usage_basis': 'older_or_reset'}, {'billing': {}}):
            with self.subTest(patch=patch):
                events = deepcopy(self.after)
                events[2].metadata.update(patch)
                self.assert_no_cost_delta(self.before, saved(events))

    def test_turn_has_its_own_billing_coverage(self):
        later = trace('after', 0.2)
        later[0].metadata.pop('billing_expected_records')
        info = analyze(self.after + later, include_context=True)['context']['insights']
        first, second = (turn['baseline']['billing'] for turn in info['turns'])
        self.assertEqual(('complete', '0.45'), (first['state'], first['subtotal']))
        self.assertEqual(('unknown', '0.2'), (second['state'], second['subtotal']))
        self.assertEqual('partial', info['baseline']['billing']['state'])

    def test_replayed_bills_must_match_their_own_original(self):
        from io import StringIO
        from agent_lens.schema import read_events

        for key in ('response_id', 'parent_id'):
            for change in ({}, {'amount': 0.2}, {'rate_version': 'other'}):
                with self.subTest(key=key, change=change):
                    rows = [e.to_dict() for e in trace('after', 0.45, 0.2)]
                    for i in (1, 2):
                        rows[i][key] = f'private-request-{i}'
                    replay = deepcopy(rows[1])
                    # The other response really does cost 0.2. A matching amount
                    # anywhere in the session cannot validate this replay.
                    replay['metadata'].update(raw_index=2, billing_replay_checked=True)
                    replay['metadata']['billing'].update(change)
                    rows.insert(3, replay)
                    log = StringIO('\n'.join(map(json.dumps, rows)))
                    events = read_events(log, Path('replayed.jsonl'))
                    report = analyze(events, include_context=True)
                    self.assertEqual({3: 1} if key == 'parent_id' else {}, report['replicas'])
                    info = report['context']['insights']
                    for scope in (info, info['turns'][0]):
                        base = scope['baseline']
                        bill = base['billing']
                        self.assertNotIn('private-request-', json.dumps(base))
                        self.assertEqual((2, '0.65'), (bill['billed_records'], bill['subtotal']))
                        if change:
                            self.assertEqual('unknown', bill['state'])
                            self.assertIsNone(bill['basis'])
                        else:
                            self.assertEqual('complete', bill['state'])
                    if change:
                        self.assert_no_cost_delta(self.before, info['baseline'])
                    else:
                        self.assertEqual(-0.35, cost_row(verify(self.before, info['baseline']))['delta'])

    def test_later_replay_conflict_also_invalidates_the_original_turn(self):
        from io import StringIO
        from agent_lens.schema import read_events

        for amount, state in ((1, 'complete'), (9, 'unknown')):
            with self.subTest(amount=amount):
                first = [e.to_dict() for e in trace('after', 1)]
                second = [e.to_dict() for e in trace('after', 2)]
                first[1]['response_id'] = 'first'
                second[1]['response_id'] = 'second'
                replay = deepcopy(first[1])
                replay['metadata']['billing']['amount'] = amount
                second.insert(2, replay)
                log = StringIO('\n'.join(map(json.dumps, first + second)))
                events = read_events(log, Path('later-replay.jsonl'))
                info = analyze(events, include_context=True)['context']['insights']
                self.assertEqual([state, state], [t['baseline']['billing']['state'] for t in info['turns']])


if __name__ == '__main__':
    unittest.main()
