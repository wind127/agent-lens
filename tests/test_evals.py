"""Controlled cross-scenario comparisons and expectations in the deterministic suite."""
import base64
import hashlib
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from importlib.metadata import Distribution
from pathlib import Path
from unittest.mock import Mock, patch

from agent_lens.cli import main
from agent_lens.evals import run_evaluation
from agent_lens.instructions import read_instructions
from agent_lens.preflight import inspect_run
from agent_lens.schema import load_events
from agent_lens.verification import verify


ROOT = Path(__file__).resolve().parents[1]
CASES = ROOT / 'evals' / 'cases.json'
SCENARIOS = ('analysis', 'literature', 'office')


class EvaluationTests(unittest.TestCase):
    def test_only_installed_examples_can_use_verified_hardlinked_rules(self):
        with tempfile.TemporaryDirectory() as tmp:
            site = Path(tmp).resolve()
            package = site / 'agent_lens'
            root = package / '_data'
            cases = root / 'evals' / 'cases.json'
            cases.parent.mkdir(parents=True)
            case = next(c for c in json.loads(CASES.read_text(encoding='utf8'))
                        if c.get('project') == 'examples/context-project')
            cases.write_text(json.dumps([case]), encoding='utf8')
            rules = root / case['project'] / 'AGENTS.md'
            rules.parent.mkdir(parents=True)
            (root / case['trace']).write_bytes((ROOT / case['trace']).read_bytes())
            data = (ROOT / case['project'] / 'AGENTS.md').read_bytes()
            cache = site / 'cached-example'
            cache.write_bytes(data)
            rules.hardlink_to(cache)
            info = site / 'agent_lens_replay-1.dist-info'
            info.mkdir()
            digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).decode().rstrip('=')
            (info / 'RECORD').write_text(
                f'{rules.relative_to(site).as_posix()},sha256={digest},{len(data)}\n', encoding='utf8')
            with patch('agent_lens.evals.__file__', str(package / 'evals.py')), \
                    patch('importlib.metadata.files', return_value=Distribution.at(info).files):
                self.assertTrue(run_evaluation(cases)['passed'])
                self.assertTrue(read_instructions(rules.parent).partial)
                custom = cases.with_name('custom.json')
                custom.write_bytes(cases.read_bytes())
                self.assertFalse(run_evaluation(custom)['passed'])
                cache.write_bytes(data[:-1] + b'!')
                self.assertFalse(run_evaluation(cases)['passed'])

    def test_packaged_studies_replay_the_registered_decisions(self):
        suite = run_evaluation(CASES)
        results = [check for case in suite['cases'] for check in case['checks'] if check['key']=='study']
        self.assertEqual(3, len(results))
        self.assertTrue(all(row['ok'] for row in results), results)
        self.assertEqual(['keep', 'unproven', 'restore'], [row['actual']['decision'] for row in results])
        self.assertEqual([400, -1, 3], [row['actual']['difference'] for row in results])
        case = next(c for c in json.loads(CASES.read_text(encoding='utf8')) if 'study' in c)
        case['expect']['decision'] = 'restore'
        data = Mock()
        data.parent = CASES.parent
        data.read_text.return_value = json.dumps([case])
        self.assertFalse(run_evaluation(data)['passed'])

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

    def test_baseline_target_without_a_retest_record_is_not_a_pass(self):
        before, after = (inspect_run(load_events(ROOT / 'examples' / f'retest-{side}.jsonl'))[1]
                         for side in ('before', 'missing'))
        pair = verify(before, after)
        self.assertEqual('passed', pair['quality']['before_state'])
        self.assertEqual('unknown', pair['quality']['after_state'])
        self.assertFalse(pair['quality']['acceptance_matched'])
        self.assertIsNone(pair['strict_reduction'])

    def test_controlled_pairs(self):
        definitions = json.loads(CASES.read_text(encoding='utf8'))
        suite = run_evaluation(CASES)
        by_trace = {case['compare']['after_trace']: result for case, result in zip(definitions, suite['cases'])
                    if 'compare' in case}
        traces = ['writing-after', 'writing-replaced', 'experiment-after', 'experiment-loosened', 'mixed-omitted']
        traces.extend(f'{name}-{side}' for name in SCENARIOS for side in ('after', 'omitted'))
        for trace in traces:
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

    def test_faster_retests_require_all_checks_to_verify(self):
        for scenario in SCENARIOS:
            paths = {side: ROOT / 'examples' / f'{scenario}-{side}.jsonl'
                     for side in ('before', 'after', 'omitted')}
            starts = [load_events(path)[0] for path in paths.values()]
            self.assertEqual(3, len({e.session_id for e in starts}))
            self.assertEqual(3, len({e.ts for e in starts}))
            for start in starts[1:]:
                self.assertEqual(starts[0].input, start.input)
                self.assertEqual(starts[0].metadata, start.metadata)
            for side, expected_exit in [('after', 0), ('omitted', 1)]:
                with self.subTest(scenario=scenario, side=side), redirect_stdout(io.StringIO()) as output:
                    code = main(['compare', str(paths['before']), str(paths[side]), '--json', '--require-verified'])
                    pair = json.loads(output.getvalue())['verification']
                    self.assertEqual(expected_exit, code)
                    self.assertEqual('activity_ms', pair['focus'])
                    times = next(row for row in pair['metrics'] if row['id'] == pair['focus'])
                    reduction = times['before'] - times['after']
                    self.assertGreater(reduction, 0)
                    self.assertEqual(reduction if side == 'after' else None, pair['strict_reduction'])
                    self.assertEqual('passed' if side == 'after' else 'failed', pair['quality']['after_state'])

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
