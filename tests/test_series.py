import json
from pathlib import Path
import unittest

from agent_lens.schema import load_events
from agent_lens.advisor import evidence, prompt
from agent_lens.preflight import inspect_run
from agent_lens.series import review_series
from agent_lens.verification import cohort, verify


class ProjectTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(__file__).resolve().parents[1] / 'examples'
        self.before, self.after = [[load_events(self.root / f'series-{stage}-{n}.jsonl') for n in (1,2)]
                                   for stage in ('before','after')]

    def test_paired_review(self):
        report = review_series(self.before, self.after, self.root/'context-project')
        self.assertEqual({g['code'] for g in report['groups']},{'failed_retry','redundant_read'})
        self.assertEqual(report['evaluation']['matched_checks'],2)
        self.assertEqual(report['evaluation']['delta']['same_text'], -2)
        self.assertEqual(report['evaluation']['delta']['retries'], -2)
        self.assertTrue(all(g['after_sessions']==0 and len(g['evidence'])==2 for g in report['groups']))
        self.assertIn('router.py',json.dumps(report['groups']))
        packet = prompt(evidence(report['review']))
        self.assertIn('sessions',packet)
        for secret in ('router.py','demo-before','pytest -q','Check route','return user'):
            self.assertNotIn(secret,packet)
        self.assertEqual({'planned': None, 'observed': 2}, report['evaluation']['verification']['effects'])

    def test_distinct_changes_never_share_a_median_or_an_advisor_payload(self):
        from copy import deepcopy
        from test_effects import study, trace
        design = study()
        change = deepcopy(design['changes'][0])
        change['id'] += '-second'
        change['after']['workflow_revision'] = 'private-next'
        design['changes'].append(change)
        design['pairs'][1]['change'] = change['id']
        files = {side: [trace(design, i, side) for i in range(2)] for side in ('before','after')}
        ids = [entry['id'] for entry in design['pairs']]
        result = review_series(**files, project=self.root, pair_plan=dict(before=ids, after=ids), effect_plan=design)
        verification = result['evaluation']['verification']
        self.assertIsNone(verification['median_reduction'])
        self.assertEqual(2, len(verification['effects']['groups']))
        self.assertEqual([True, True], [p['quality_preserved'] for p in verification['pairs']])
        self.assertNotIn('private-', json.dumps(verification))
        self.assertNotIn('effects', json.dumps(result['review']))

    def test_zero_call_failure_stays_in_the_planned_cohort(self):
        from test_effects import study, trace
        plan = study()
        files = {side: [trace(plan, i, side) for i in range(2)] for side in ('before','after')}
        failed = files['after'][0]
        failed[-1].metadata = {'task_completed': False}
        files['after'][0] = [failed[0], failed[-1]]
        ids = [p['id'] for p in plan['pairs']]
        data = review_series(**files, project=self.root, pair_plan=dict(before=ids, after=ids),
                             effect_plan=plan)['evaluation']['verification']
        self.assertEqual(1, data['valid_pairs'])
        result = data['effects']
        self.assertEqual((2, 2), (result['planned'], result['observed']))
        self.assertEqual(1, result['quality_transitions']['passed_to_failed'])
        self.assertEqual(1, result['quality_transitions']['passed_to_passed'])
        self.assertEqual('collect_evidence', result['recommendations'][0]['decision'])

    def test_missing_planned_baseline_never_looks_like_a_complete_total(self):
        from agent_lens.pairing import load_plan
        folder = self.root/'effects'
        supplied = {side: [load_events(folder/f'rule-{side}-{i}.jsonl') for i in (1, 2)]
                    for side in ('before', 'after')}
        labels = ['run-1', 'run-2']
        design = load_plan(folder/'rule-plan.json', effects=True)
        result = review_series(**supplied, project=self.root, pair_plan=dict(before=labels, after=labels),
                               effect_plan=design)['evaluation']
        self.assertFalse(result['comparable'])
        self.assertIsNone(result['delta'])
        group = result['verification']['groups'][0]
        charge = next(row for row in group['metrics'] if row['id']=='cost')
        self.assertEqual(1, charge['median'])
        self.assertIsNone(charge['total_reduction'])
        self.assertEqual(3, result['verification']['effects']['planned'])

    def test_missing_checks_and_mirror(self):
        with self.assertRaises(ValueError):
            review_series([self.before[0],self.before[0]],[],self.root)
        with self.assertRaises(ValueError):
            review_series(self.before,self.before,self.root)
        self.after[0].pop()
        report = review_series(self.before,self.after,self.root)
        self.assertEqual(report['evaluation']['matched_checks'],1)
        self.assertFalse(report['evaluation']['comparable'])

    def test_cross_project_and_edit_guards(self):
        self.before[0][1].path = '/elsewhere/router.py'
        self.before[0][1].metadata.clear()
        self.before[0][2].path = '/elsewhere/router.py'
        self.before[0][2].metadata.clear()
        report = review_series(self.before,[],self.root)
        self.assertEqual([g['code'] for g in report['groups']],['failed_retry'])

    def writing(self, stage, hour=9, scenario='writing'):
        rows = load_events(self.root / f'writing-{stage}.jsonl')
        for event in rows:
            event.session_id += f'-{hour}'
            event.ts = event.ts.replace('T09:', f'T{hour:02}:')
        if scenario != 'writing':
            task = rows[0].metadata['evaluation']
            task.update(scenarios=[scenario], profiles={scenario: ['custom']})
            task['requirements'][0]['scenario'] = scenario
        return rows

    def test_separate_incompatible_cohorts(self):
        before = [self.writing('before'), self.writing('before', 10), self.writing('after', 11),
                  load_events(self.root/'experiment-before.jsonl')]
        after = [self.writing('after'), self.writing('omitted', 10), self.writing('before', 11),
                 load_events(self.root/'experiment-after.jsonl')]
        report = review_series(before, after, self.root/'context-project')['evaluation']
        self.assertEqual((0, 3), (report['matched_checks'], report['matched_acceptance']))
        self.assertEqual([True, False, True, True], [p['acceptance_matched'] for p in report['pairs']])
        result = report['verification']
        self.assertEqual(0, result['code_pairs'])
        self.assertEqual([], result['metrics'])
        calls, timing = result['groups']
        self.assertEqual(([1,2,3], [1,3], 3, 2),
                         tuple(calls[k] for k in ('all_pairs','pairs','total_pairs','valid_pairs')))
        self.assertEqual(('candidate_calls', 'call', -2, 0, 2), tuple(
            calls[k] for k in ('primary_metric','unit','min_reduction','median_reduction','max_reduction')))
        self.assertEqual([dict(pair=2, reasons=result['pairs'][1]['reasons'])], calls['excluded'])
        self.assertEqual(('activity_ms', 'ms', [4], 300), tuple(
            timing[k] for k in ('primary_metric','unit','pairs','median_reduction')))
        mirror = self.writing('before')
        for event in mirror:
            event.session_id = 'renamed-copy'
        with self.assertRaisesRegex(ValueError, 'Duplicate'):
            review_series(before, [mirror, *after[1:]], self.root)

    def test_same_custom_checklist_different_scenarios(self):
        def traces(stage):
            return [self.writing(stage, 10, 'literature'), self.writing(stage, 11, 'office')]
        report = review_series(traces('before'), traces('after'), self.root)['evaluation']
        groups = report['verification']['groups']
        self.assertEqual([(['literature'], [1]), (['office'], [2])],
                         [(g['scenarios'], g['pairs']) for g in groups])
        self.assertEqual(2, report['matched_acceptance'])
        pair = verify(inspect_run(traces('before')[0])[1], inspect_run(traces('after')[1])[1])
        self.assertFalse(pair['quality']['scenario_matches'])
        self.assertFalse(pair['quality']['acceptance_matched'])

    def test_same_task_separates_material_standard_metric_and_billing(self):
        def snapshots(stage):
            snapshots = []
            for hour in range(9,16):
                events = self.writing(stage, hour)
                spec = events[0].metadata['evaluation']
                if hour == 10:
                    spec['input_revision'] = 'private-revision'
                elif hour == 11:
                    spec['requirements'][0]['criterion'] = 'private-standard'
                elif hour == 12:
                    spec['primary_metric'] = 'activity_ms'
                events[0].metadata['billing_expected_records'] = 1
                events[1].tokens_in = 10
                events[1].metadata.update(model='example-model', billing=dict(
                    model='example-model', currency='USD', amount=2 if stage == 'before' else 1,
                    rate_version='private-rate' if hour == 13 else 'v1',
                    cache_relation='included' if hour == 14 else 'separate'))
                snapshots.append(inspect_run(events)[1])
            return snapshots
        before, after = snapshots('before'), snapshots('after')
        for last in (None, inspect_run(self.writing('omitted', 15))[1]):
            result = cohort(before, [*after[:-1], last])
            groups = result['groups']
            self.assertEqual([[1,7], [2], [3], [4], [5], [6]], [g['all_pairs'] for g in groups])
            self.assertEqual(6, result['valid_pairs'])
            self.assertIsNone(result['median_reduction'])
            cost = next(row for row in groups[0]['metrics'] if row['id'] == 'cost')
            self.assertEqual((1, 1, None), (cost['n'], cost['median'], cost['total_reduction']))
            self.assertNotIn('private-', json.dumps(groups))

    def test_no_eligible_pairs(self):
        before = [inspect_run(self.writing('before', n))[1] for n in (9,10)]
        result = cohort(before, [inspect_run(self.writing('omitted'))[1], None])
        self.assertEqual(0, result['valid_pairs'])
        group, = result['groups']
        self.assertEqual([1, 2], group['all_pairs'])
        self.assertEqual([1, 2], [item['pair'] for item in group['excluded']])
        self.assertEqual([], group['pairs'])
        self.assertEqual([], group['metrics'])
        for key in ('min_reduction','median_reduction','max_reduction'):
            self.assertIsNone(group[key])
        self.assertEqual('unknown', result['pairs'][1]['quality']['after_state'])
        self.assertEqual([], cohort(before, [])['groups'])

    def test_saved_scenarios_only_use_fixed_names(self):
        before, after = (inspect_run(self.writing(stage))[1] for stage in ('before','after'))
        for bad in (None, dict(scenarios=['private-scenario']), dict(scenarios=[{}])):
            before['task'] = bad
            result = verify(before, after)
            self.assertEqual(['unknown'], result['quality']['before_scenarios'])
            self.assertEqual(['writing'], result['quality']['after_scenarios'])
            self.assertFalse(result['quality']['scenario_matches'])
            self.assertFalse(result['quality']['acceptance_matched'])
            self.assertNotIn('private-scenario', json.dumps(result))
