"""Recommendations respect predeclared goals, scope and measured quality."""
import json
import unittest
from copy import deepcopy

from agent_lens import effects, recommendations
from agent_lens.effect_view import sections
from agent_lens.verification import cohort
from test_effects import pair, skipped, study


def bill(rows, *amounts):
    rows[0].metadata.update(billing_expected_records=len(amounts))
    for event, amount in zip(rows[1:], amounts):
        event.tokens_in = 12
        event.metadata.update(model='example-model', cache_relation='included', billing=dict(
            amount=amount, model='example-model', cache_relation='included', currency='USD', rate_version='v1'))


def paid(plan, i, a=2, b=1, *, after=None, before=None, missing=False):
    def one(rows, fee, extra):
        bill(rows, *(fee if isinstance(fee, tuple) else (fee,)))
        if extra:
            extra(rows)
    return pair(plan, i, change_before=lambda r: one(r, a, before),
                change_after=lambda r: one(r, b, after), missing=missing)


def assess(plan, observations):
    result = effects.summarize(plan, observations)
    advice = result['recommendations'][0]
    assert advice == recommendations.review(result['groups'][0], result)
    return advice, result


class RecommendationTests(unittest.TestCase):
    def test_lower_calls_higher_bill(self):
        for metric in ('cost', 'candidate_calls'):
            plan = study(metric=metric)
            advice, result = assess(plan, [paid(plan, i, .40, .55) for i in range(2)])
            first = result['pairs'][0]
            self.assertEqual((3, 1, 2), tuple(first['resources']['candidate_calls'][k] for k in ('before','after','delta')))
            self.assertEqual(-.15, first['resources']['cost']['delta'])
            self.assertFalse(advice['cheaper'])
            self.assertTrue(advice['total_cost_increased'])
            self.assertEqual(-.30, advice['cost']['total_reduction'])
            self.assertEqual('unproven' if metric == 'cost' else 'keep', advice['decision'])
            self.assertEqual(-.15 if metric == 'cost' else 2, advice['target']['median'])
            self.assertEqual(metric, advice['metric'])
            self.assertIn('总费用上升', json.dumps(sections(result, 'zh'), ensure_ascii=False))

    def test_missing_cost_or_quality(self):
        plan = study(metric='cost', statistic='total')
        for remove in (lambda r: r[1].metadata.pop('billing'), lambda r: r[0].metadata.pop('billing_expected_records'),
                       lambda r: r[1].metadata['billing'].update(rate_version='different')):
            advice, result = assess(plan, [paid(plan, 0), paid(plan, 1, after=remove)])
            row = result['pairs'][1]
            self.assertEqual(2, row['resources']['candidate_calls']['delta'])
            self.assertIsNone(row['reduction'])
            self.assertIsNone(advice['cheaper'])
            self.assertEqual('collect_evidence', advice['decision'])
            self.assertEqual(1, advice['target']['n'])
            self.assertTrue(advice['cost']['subset'])
            self.assertIsNone(advice['cost']['total_reduction'])
            self.assertIn('measurement', advice['reasons'])
        plan['changes'][0].pop('quality_metric')
        advice, result = assess(plan, [paid(plan, 0), paid(plan, 1)])
        self.assertEqual(2, result['resource_pairs'])
        self.assertEqual('collect_evidence', advice['decision'])
        self.assertIn('quality_missing', advice['reasons'])
        self.assertIsNone(advice['quality_preserved'])

    def test_total_vs_median(self):
        for statistic in ('total', 'median'):
            plan = study(3, metric='cost', statistic=statistic)
            observations = [paid(plan, i, 2, value) for i, value in enumerate((1, 1, 5))]
            advice, data = assess(plan, observations)
            keys = ('total_before', 'total_after', 'total_reduction', 'median', 'min', 'max')
            self.assertEqual((6, 7, -1, 1, -3, 1), tuple(advice['target'][key] for key in keys))
            self.assertEqual('unproven' if statistic == 'total' else 'keep', advice['decision'])
            self.assertFalse(advice['cheaper'])
            self.assertEqual(statistic, advice['statistic'])
            self.assertTrue(advice['total_cost_increased'])
            self.assertIn('Total spending rose', json.dumps(sections(data,'en')))
            for partial in ([*observations[:2], paid(plan, 2, missing=True)], observations[:2],
                            [*observations[:2], paid(plan, 2, before=lambda r:r[1].metadata.pop('billing'))]):
                incomplete = effects.summarize(plan, partial)
                for decision in incomplete['recommendations']:
                    self.assertTrue(decision['target']['subset'])
                    self.assertIsNone(decision['target']['total_reduction'])
                    self.assertNotEqual('keep', decision['decision'])

    def test_a_completed_batch_is_not_a_supported_individual_citation(self):
        plan = study(metric='cost')
        def grade(count):
            return lambda rows: rows[-2].metadata['review'].update(rate=dict(
                count=count, total=100, population='fixed-citations'))
        for metric in ('citation_accuracy', 'citation_coverage'):
            plan['changes'][0]['quality_metric'].update(id=metric, tolerance=.02)
            pairs = [paid(plan, i, before=grade(98), after=grade(95)) for i in range(2)]
            advice, data = assess(plan, pairs)
            self.assertEqual('collect_evidence', advice['decision'])
            self.assertIsNone(advice['quality_preserved'])
            self.assertIsNone(data['pairs'][0]['after']['quality'])
            for observation in pairs:
                value = observation['after'].metrics['writing'][metric]
                self.assertIsNone(value['value'])
                self.assertEqual('aggregate_review', value['missing_reason'])

    def test_guardrails_override_savings(self):
        plan = study(metric='cost')
        plan['changes'][0]['quality_metric'] = dict(scenario='writing', id='review_rate', direction='higher',
                                                    tolerance=.02, requirement_id='cite', required=100,
                                                    population='fixed-citations')
        def grade(count, total=100, population='fixed-citations'):
            return lambda rows: rows[-2].metadata['review'].update(rate=dict(
                count=count, total=total, population=population))
        first = paid(plan, 0, before=grade(99), after=grade(97))
        for change, expected in ((grade(97), 'keep'), (grade(96), 'restore'), (grade(96, 98), 'collect_evidence'),
                                 (grade(99, population='other'), 'collect_evidence')):
            advice, data = assess(plan, [first, paid(plan, 1, before=grade(99), after=change)])
            self.assertEqual(expected, advice['decision'])
            self.assertTrue(data['pairs'][0]['quality_preserved'])
            self.assertEqual(-.02, data['pairs'][0]['quality_delta'])
            self.assertEqual(2, advice['cost']['total_reduction'])
            if expected == 'restore':
                self.assertEqual(-.03, data['pairs'][1]['quality_delta'])
                self.assertFalse(advice['quality_preserved'])
                self.assertIn('quality_regression', advice['reasons'])
            if expected == 'collect_evidence':
                self.assertIsNone(data['pairs'][1]['quality_delta'])
            self.assertNotIn('fixed-citations', json.dumps(data))
        plan['changes'][0]['quality_metric']['direction'] = 'lower'
        lower, _ = assess(plan, [paid(plan, i, before=grade(2), after=grade(5)) for i in range(2)])
        self.assertEqual('restore', lower['decision'])

    def test_conflicting_citation_details_do_not_support_a_recommendation(self):
        plan = study()
        for field, value in [('kind','format'), ('supported', False), ('supported', 1)]:
            with self.subTest(field=field, value=value):
                def conflict(rows):
                    rows[-2].metadata['review'][field] = value
                advice, data = assess(plan, [pair(plan, i, change_after=conflict) for i in range(2)])
                self.assertEqual('unknown', data['pairs'][0]['after']['state'])
                self.assertIsNone(data['pairs'][0]['after']['quality'])
                self.assertEqual('collect_evidence', advice['decision'])
                self.assertIsNone(advice['quality_preserved'])
        def corroborated(rows):
            rows[-2].metadata['review'].update(kind='citation', supported=True)
        self.assertEqual('keep', assess(plan, [pair(plan, i, change_after=corroborated) for i in range(2)])[0]['decision'])

    def test_unlinked_rejection_is_observed_but_cannot_justify_rollback(self):
        plan = study()
        def unrelated(rows):
            skipped(rows)
            rows[0].metadata['effect']['workflow_revision'] = 'another-workflow'
        advice, data = assess(plan, [pair(plan, 0, change_after=unrelated), pair(plan, 1)])
        self.assertEqual(1, data['quality_transitions']['passed_to_failed'])
        self.assertFalse(data['pairs'][0]['linked'])
        self.assertEqual('collect_evidence', advice['decision'])
        self.assertIn('change_record', advice['reasons'])
        self.assertIsNone(advice['quality_preserved'])
        # A correct recorded version alone cannot establish the trigger.
        def after_without_trace(rows):
            skipped(rows)
            rows[-1].metadata.pop('effect_trace')
        advice, _ = assess(plan, [pair(plan, 0, change_after=after_without_trace), pair(plan, 1)])
        self.assertEqual('collect_evidence', advice['decision'])
        self.assertIn('step', advice['reasons'])

    def test_failed_acceptance_overrides_a_smaller_bill_and_missing_evidence(self):
        plan = study(metric='cost')
        advice, data = assess(plan, [paid(plan, 0, after=skipped), paid(plan, 1, missing=True)])
        self.assertEqual('restore', advice['decision'])
        self.assertIn('acceptance_failed', advice['reasons'])
        self.assertIsNone(advice['cost']['total_reduction'])
        self.assertEqual(1, data['quality_transitions']['passed_to_failed'])

    def test_one_pair_repetition_trigger_and_execution_order(self):
        plan = study(1, kind='rule')
        advice, _ = assess(plan, [pair(plan)])
        self.assertEqual('observe', advice['decision'])
        self.assertEqual(1, advice['evidence'][0]['rule_line'])
        self.assertEqual([2,3,4,5], advice['evidence'][0]['calls'])
        plan = study()
        plan['changes'][0]['min_pairs'] = 3
        self.assertEqual('observe', assess(plan,[pair(plan),pair(plan,1)])[0]['decision'])
        plan = study()
        def later(rows):
            for event in rows:
                event.ts = event.ts.replace('00:05:', '00:07:')
        for fn, expected in ((None,'keep'), (later,'observe'),
                             (lambda r:r[-1].metadata.pop('effect_trace'), 'collect_evidence')):
            observations = [pair(plan),pair(plan,1,change_after=fn)]
            before = deepcopy(plan)
            advice, data = assess(plan, observations)
            self.assertEqual(expected, advice['decision'])
            self.assertEqual(before, plan)
            self.assertNotIn('private-', json.dumps(data))
            self.assertEqual([1,2], advice['pairs'])
            self.assertEqual(1, advice['evidence'][0]['step_id'])
            for field in ('adjustment','scope','required_reviews','expected','guardrail','rollback','evidence'):
                self.assertTrue(advice[field], field)

    def test_subcent_totals_use_unrounded_ledger(self):
        plan = study(metric='cost', statistic='total')
        pairs = [paid(plan, 0, (10, 1e-16), 0), paid(plan, 1, 0, 10)]
        result, effects_result = assess(plan, pairs)
        self.assertEqual(1e-16, result['target']['total_reduction'])
        self.assertEqual(5e-17, result['cost']['median'])
        self.assertTrue(result['cheaper'])
        self.assertEqual('keep', result['decision'])
        self.assertEqual(5e-17, result['target']['median'])
        ordinary = cohort([p['before'].base for p in pairs], [p['after'].base for p in pairs])
        self.assertEqual(5e-17, ordinary['median_reduction'])
        self.assertEqual(5e-17, effects_result['groups'][0]['median'])
        self.assertEqual(5e-17, effects_result['trend'][0]['groups'][0]['median'])

    def test_advice_contains_one_concrete_reversible_action_and_scope(self):
        for kind in ('rule', 'workflow'):
            plan = study(kind=kind)
            advice, data = assess(plan,[pair(plan),pair(plan,1)])
            self.assertEqual(1, advice['adjustment']['before_ref'])
            self.assertEqual(None if kind == 'rule' else 2, advice['adjustment']['after_ref'])
            self.assertEqual(1, advice['required_reviews']['affected'])
            self.assertEqual(2, advice['scope']['planned'])
            self.assertEqual('keep', advice['decision'])
            text = next(d for d in sections(data,'zh') if d['kind']=='decision')
            self.assertIn('移除规则行 1' if kind == 'rule' else '步骤 1 改为步骤 2', ' '.join(text['lines']))

    def test_minimum_means_observed_in_both_orders_and_one_design_only(self):
        plan = study()
        def changed(rows):
            rows[0].metadata['effect']['changed_targets'].append('more')
        advice, data = assess(plan,[pair(plan),pair(plan,1,change_after=changed)])
        self.assertEqual('collect_evidence', advice['decision'])
        self.assertEqual(1, data['groups'][0]['linked'])
        self.assertIn('change_record', advice['reasons'])

    def test_unknown_quality_cannot_be_reconstructed_from_a_skipped_source(self):
        plan = study()
        plan['changes'][0]['quality_metric']['id'] = 'citation_coverage'
        advice, data = assess(plan,[pair(plan,0,change_before=skipped),pair(plan,1)])
        self.assertIsNone(data['pairs'][0]['quality_delta'])
        self.assertIsNone(advice['quality_preserved'])
        self.assertNotEqual('keep', advice['decision'])
