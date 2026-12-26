"""Controlled cross-scenario comparisons and expectations in the deterministic suite."""
import json
import unittest
from pathlib import Path
from unittest.mock import Mock

from agent_lens.evals import run_evaluation
from agent_lens.preflight import inspect_run
from agent_lens.schema import load_events
from agent_lens.verification import verify


ROOT = Path(__file__).resolve().parents[1]
CASES = ROOT / 'evals' / 'cases.json'


class EvaluationTests(unittest.TestCase):
    def test_mixed_omission_fails_despite_passing_review(self):
        before, after = [load_events(ROOT / 'examples' / f'mixed-{side}.jsonl')
                         for side in ('before', 'omitted')]
        self.assertEqual(before[0].input, after[0].input)
        self.assertEqual(before[0].metadata, after[0].metadata)
        left, right = (inspect_run(events)[1] for events in (before, after))
        for run in (left, right):
            self.assertEqual('passed', run['task']['profiles']['writing']['state'])
        pair = verify(left, right)
        self.assertEqual('same', pair['acceptance']['state'])
        self.assertEqual(['same', 'missing'], [c['cases']['state'] for c in pair['checks']])
        self.assertEqual('passed', pair['quality']['before_state'])
        self.assertEqual('failed', pair['quality']['after_state'])
        self.assertFalse(pair['comparable'])
        self.assertIsNone(pair['strict_reduction'])

    def test_controlled_pairs(self):
        definitions = json.loads(CASES.read_text(encoding='utf8'))
        suite = run_evaluation(CASES)
        by_trace = {case['compare']['after_trace']: result for case, result in zip(definitions, suite['cases'])
                    if 'compare' in case}
        for trace in ('writing-after', 'writing-replaced', 'experiment-after', 'experiment-loosened', 'mixed-omitted'):
            with self.subTest(trace=trace):
                key = f'examples/{trace}.jsonl'
                self.assertIn(key, by_trace)
                result = by_trace[key]
                self.assertTrue(result['passed'], result['checks'])
                actual = result['checks'][0]['actual']
                self.assertTrue({'before_state', 'after_state', 'before_scenarios', 'after_scenarios',
                                 'reason_codes'} <= actual['quality'].keys())
                self.assertIn('strict_reduction', actual)
                self.assertIn('metric', actual)

    def test_fixed_experiment_only_changes_tolerance_in_negative_control(self):
        positive, negative = [load_events(ROOT / 'examples' / f'experiment-{side}.jsonl')
                              for side in ('after', 'loosened')]
        old, new = (run[0].metadata['evaluation']['protocol'].copy() for run in (positive, negative))
        self.assertGreater(new.pop('abs_tol'), old.pop('abs_tol'))
        self.assertEqual(old, new)
        self.assertEqual([e.metadata['measurements'][0]['value'] for e in positive if e.kind == 'tool_result'],
                         [e.metadata['measurements'][0]['value'] for e in negative if e.kind == 'tool_result'])

    def test_optional_verification_fields_are_checked_only_when_declared(self):
        def evaluate(**fields):
            case = dict(name='writing', compare=dict(before_trace='examples/writing-before.jsonl',
                                                     after_trace='examples/writing-after.jsonl'),
                        verification={**dict(verified=True, comparable=True, cases=[]), **fields})
            data = Mock()
            data.parent = CASES.parent
            data.read_text.return_value = json.dumps([case])
            return run_evaluation(data)['cases'][0]

        self.assertTrue(evaluate()['passed'])
        result = evaluate(quality={'before_state': 'passed'})
        self.assertTrue(result['passed'])
        self.assertEqual({'before_state': 'passed'}, result['checks'][0]['actual']['quality'])
        for wrong in [dict(quality={'before_state': 'failed'}), dict(quality={'after_scenarios': ['code']}),
                      dict(quality={'reason_codes': ['spec_changed']}), dict(quality={'reason_code': None}),
                      dict(quality=[]), dict(quality={}), dict(qualty=None), dict(verified=1),
                      dict(metric={'before': 1}), dict(strict_reduction=None)]:
            with self.subTest(wrong=wrong):
                self.assertFalse(evaluate(**wrong)['passed'])
