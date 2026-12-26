import io
import json
import unittest
from copy import deepcopy
from pathlib import Path

from agent_lens.analyze import analyze, compare
from agent_lens.schema import load_events, read_events
from agent_lens.series import review_series

ROOT = Path(__file__).resolve().parents[1]


def sample(name):
    return load_events(ROOT / 'examples' / f'retest-{name}.jsonl')


def report(events):
    return analyze(events, include_context=True)['context']['insights']


def usage(*rows):
    stream = io.StringIO('\n'.join(json.dumps(r) for r in rows))
    return read_events(stream, Path('usage.jsonl'))


class VerifiedReview(unittest.TestCase):
    def test_required_rechecks_stay_out_of_every_candidate_total(self):
        trace = sample('before')
        for i in (2, 3):
            trace[i].metadata['required_review'] = True
        summary = analyze(trace, include_context=True)
        info = summary['context']['insights']
        self.assertEqual(0, summary['attribution']['totals']['candidate_calls'])
        for item in (info, info['turns'][0]):
            self.assertEqual(2, item['metrics']['rereads'])
            self.assertEqual(2400, item['metrics']['duplicate_bytes'])
            self.assertEqual(0, item['metrics']['candidate_calls'])
            self.assertEqual(0, item['baseline']['metrics']['candidate_calls'])
        self.assertFalse(any(c['code']=='redundant_read' for c in info['cards']))

    def test_old_candidate_definition_cannot_claim_savings(self):
        from agent_lens.verification import verify
        previous = report(sample('before'))['baseline']
        previous['definition'] = 'agent-lens/attributed-7'
        self.assertIsNone(verify(previous, report(sample('after'))['baseline'])['strict_reduction'])

    def test_legacy_snapshot_requires_reanalysis(self):
        from agent_lens.verification import verify
        older = report(sample('before'))['baseline']
        older['definition'] = 'agent-lens/attributed-6'
        older.pop('task', None)
        result = verify(older, report(sample('after'))['baseline'])
        self.assertEqual('reanalysis', result['mode'])
        self.assertIsNone(result['strict_reduction'])
        self.assertFalse(result['verified'])

    def test_issue_turn_session_and_legacy_unknown(self):
        info = report(sample('before'))
        card = info['cards'][0]
        for section in (info, info['turns'][0], card):
            m = section['metrics']
            self.assertEqual((2, 2400, 2), (m['rereads'], m['candidate_bytes'], m['candidate_calls']))
            self.assertEqual([2, 3], m['evidence']['candidate_calls'])
            for key in ('tokens', 'cost', 'savable_ms', 'savable_tokens', 'savable_cost'):
                self.assertIsNone(m[key])
                self.assertTrue(m['reasons'][key]['zh'])
        self.assertEqual([1, 2, 3], card['indices'])
        self.assertEqual(240, card['metrics']['tool_ms'])
        self.assertEqual(1660, info['metrics']['tool_ms'])
        self.assertEqual(2, sum(info['reads']['reasons'].values()))
        from agent_lens.insights import read_stats
        rows = [dict(index=i+1, previous=i, path='x', counted=True, mode='read',
                     reason='changed' if i < 17 else 'unknown') for i in range(544)]
        counts = read_stats(rows)
        self.assertEqual((544, 17, 527, 0), (counts['rereads'], counts['reasons']['changed'],
                          counts['reasons']['unknown'], counts['candidates']))
        self.assertIsNone(report(sample('unknown'))['metrics']['candidate_bytes'])

    def test_same_operation_shared_by_cards_and_parallel_duration(self):
        events = sample('before')
        for i, start, duration in [(2, 0, 4000), (3, 2, 3000)]:
            events[i].ts = f'2026-01-01T09:01:0{start}Z'
            events[i].duration_ms = duration
        summary = analyze(events)
        from agent_lens.insights import Accountant
        m = Accountant(events, summary).metrics([2, 3] * 2, 'issue')
        # Both returns match, but step 3 started two seconds before step 2 completed.
        self.assertEqual([2], m['evidence']['candidate_calls'])
        self.assertEqual((2, 1, 2400, 7000, 5000, 0), tuple(m[k] for k in
                         ('calls', 'candidate_calls', 'duplicate_bytes', 'tool_ms', 'activity_ms', 'untimed')))
        self.assertIsNone(m['savable_ms'])

    def test_nested_operations_never_shorten_activity_or_create_a_reduction(self):
        from agent_lens.verification import verify
        old = sample('before')
        new = sample('after')
        for events in (old, new):
            for offset, event in enumerate(events[1:-1]):
                event.ts = f'2026-01-01T09:00:01.{offset:01d}00Z'
                event.duration_ms = 100 if offset else 1000
        before, after = (report(events) for events in (old, new))
        self.assertEqual((1000, 1000), (before['metrics']['activity_ms'], after['metrics']['activity_ms']))
        self.assertEqual((1400, 1200), (before['metrics']['tool_ms'], after['metrics']['tool_ms']))
        pair = verify(before['baseline'], after['baseline'])
        self.assertTrue(pair['comparable'])
        self.assertEqual(0, next(r['delta'] for r in pair['metrics'] if r['id'] == 'activity_ms'))

    def test_interval_union_is_monotone_and_separates_sessions(self):
        from agent_lens.accounting import _union
        intervals = {'a': [], 'b': [(0, 1000)]}
        spans = [(0, 1000), (100, 200), (300, 400), (0, 1000), (1000, 1100),
                 (1050, 1200), (1500, 1600), (500, 500), (0, 100)]
        covered = set()
        for start, end in spans:
            intervals['a'].append((start, end))
            covered.update(range(start, end))
            self.assertEqual(1000 + len(covered), _union(intervals))

    def test_snapshot_increments_replay_cache_and_explicit_reset(self):
        def row(n, **extra):
            return dict(type='token_usage_record', payload=dict(thread_token_usage=dict(total_tokens=n), **extra))
        events = usage(row(100), row(100), row(160))
        self.assertEqual(160, analyze(events)['tokens'])
        self.assertEqual([100, 0, 60], [x.metadata.get('unsplit_tokens', 0) for x in events])
        self.assertEqual(180, analyze(usage(row(160), row(20, counter_reset=True)))['tokens'])
        entries = [dict(kind='assistant', tokens_in=50, response_id=i, metadata=dict(cache_read_tokens=20))
                   for i in ('a', 'a', 'b')]
        s = analyze(usage(*entries), include_context=True)
        self.assertEqual((100, 40, 'unverified'), (s['tokens'], s['token_usage']['cache_read_tokens'],
                                                    s['token_usage']['cache_relation']))
        self.assertIsNone(s['context']['insights']['metrics']['cost'])

    def test_billing_requires_complete_matching_scope(self):
        step = sample('before')[1]
        step.tokens_in = 12
        step.metadata.update(model='m', billing=dict(model='m', rate_version='r', currency='USD',
                                                    cache_relation='included', amount=0.02))
        self.assertEqual(0.02, report([step])['metrics']['cost'])
        for key in list(step.metadata['billing']):
            saved = step.metadata['billing'].pop(key)
            self.assertIsNone(report([step])['metrics']['cost'])
            step.metadata['billing'][key] = saved

    def test_retest_conditions_and_checks(self):
        old = analyze(sample('before'), include_context=True)
        new = analyze(sample('after'), include_context=True)
        out = compare(old, new)['verification']
        self.assertTrue(out['verified'], out)
        self.assertEqual(2, out['strict_reduction'])
        self.assertIsNone(out['quality_preserved'])
        self.assertEqual(2, len(out['checks']))
        self.assertEqual(2, next(r for r in out['metrics'] if r['id'] == 'candidate_calls')['delta'])
        self.assertIsNone(next(r for r in out['metrics'] if r['id'] == 'tokens')['percent'])
        from agent_lens.verification import verify
        info = old['context']['insights']
        baseline = info['baseline']
        for private in ('src/config', 'test_config', 'pytest', 'demo-before', 'Check the configuration'):
            self.assertNotIn(private, json.dumps(baseline))
        for name in ('missing', 'unknown', 'before'):
            failed = verify(baseline, report(sample(name))['baseline'], info['cards'][0]['id'])
            self.assertFalse(failed['verified'])
            self.assertIsNone(failed['strict_reduction'])
            self.assertTrue(failed['reasons'])
        after = new['context']['insights']['baseline']
        self.assertEqual('same_log', verify(baseline, baseline)['mode'])
        self.assertEqual('reanalysis', verify(dict(baseline, version='old'), baseline)['mode'])
        self.assertIsNone(next(r for r in verify(after, baseline)['metrics'] if r['id']=='candidate_calls')['percent'])
        for key in ('model', 'cache_state', 'permissions', 'task_scale', 'code_start'):
            traces = sample('after')
            traces[0].metadata[key] = 'different'
            self.assertFalse(verify(baseline, report(traces)['baseline'])['comparable'], key)
        for key, value in [('coverage', 72), ('task_completed', False)]:
            traces = sample('after')
            traces[-1].metadata[key] = value
            self.assertFalse(verify(baseline, report(traces)['baseline'])['verified'])

    def test_cohort_excludes_invalid_and_mirrors(self):
        def distinct(name):
            rows = deepcopy(sample(name))
            for row in rows:
                row.session_id += '-other'
                row.ts = row.ts.replace('09:', '10:')
            return rows
        old = [sample('before'), distinct('before')]
        with self.assertRaises(ValueError):
            review_series([old[0], old[0]], [], ROOT)
        out = review_series(old, [sample('after'), distinct('missing')], ROOT)['evaluation']['verification']
        self.assertEqual((1, 2), (out['valid_pairs'], out['total_pairs']))
        self.assertEqual(2, next(r for r in out['metrics'] if r['id']=='candidate_calls')['median'])

    def test_partial_coverage_never_passes_as_savings(self):
        from agent_lens.verification import verify
        old = report(sample('before'))['baseline']
        for drop in (True, False):
            trace = sample('after')
            if drop:
                trace.pop(1)
            else:
                trace[1].output = ''
            newer = report(trace)['baseline']
            self.assertFalse(verify(old, newer)['verified'])
            self.assertFalse(verify(old, newer, 'E1')['verified'])
        trace = sample('after')
        trace[1].duration_ms = 0
        rows = verify(old, report(trace)['baseline'])['metrics']
        for row in rows:
            if row['id'] in ('tool_ms', 'activity_ms'):
                self.assertIsNone(row['delta'])
                self.assertIsNone(row['percent'])

    def test_cache_billing_conflict(self):
        step = sample('before')[1]
        step.tokens_in = 12
        step.metadata.update(model='m', cache_read_tokens=10, billing=dict(
            model='m', rate_version='r', currency='USD', cache_relation='none', amount=0.02))
        self.assertIsNone(report([step])['metrics']['cost'])

    def test_skips_and_narrower_final_reruns_do_not_establish_quality(self):
        from agent_lens.verification import verify
        baseline = report(sample('before'))['baseline']
        for text in ('2 passed, 1 skipped', '3 skipped', '2 passed'):
            trace = sample('after')
            trace[2].output = text
            self.assertFalse(verify(baseline, report(trace)['baseline'])['verified'], text)
        original = sample('before')
        previous = deepcopy(original[4])
        previous.id = 'previous'
        previous.output = '5 passed'
        original.insert(4, previous)
        self.assertFalse(verify(report(original)['baseline'], report(sample('after'))['baseline'])['verified'])

    def test_alerts_can_coexist_with_successful_checks(self):
        from agent_lens.verification import verify
        trace = sample('after')
        failed = deepcopy(trace[1])
        failed.id, failed.path, failed.status = 'side', 'src/other.py', 'error'
        trace.insert(2, failed)
        self.assertFalse(verify(report(sample('before'))['baseline'], report(trace)['baseline'])['verified'])
