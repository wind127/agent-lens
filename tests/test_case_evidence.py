"""A green summary is not a list of executed tests."""
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from copy import deepcopy
from pathlib import Path

from agent_lens.analyze import analyze, compare
from agent_lens.cli import main
from agent_lens.report import export_report
from agent_lens.schema import load_events
from agent_lens.series import review_series
from agent_lens.verification import verify

ROOT = Path(__file__).resolve().parents[1]


def run(name):
    return load_events(ROOT / 'examples' / f'retest-{name}.jsonl')


def baseline(events):
    return analyze(events, include_context=True)['context']['insights']['baseline']


def verbose(event, cases, runner='pytest'):
    event.metadata.pop('test_ids', None)
    if runner == 'unittest':
        event.input = {'cmd': 'python -m unittest discover -v'}
        event.metadata.pop('operations', None)
        event.output = ''.join(f'{case} (example.TestConfig) ... ok\n' for case in cases)
        event.output += f'\nRan {len(cases)} tests in 0.02s\n\nOK'
    else:
        event.output = ''.join(f'tests/test_config.py::{case} PASSED [100%]\n' for case in cases)
        event.output += f'=== {len(cases)} passed in 0.1s ==='


class CaseEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.before, self.after = run('before'), run('after')

    def pair(self):
        return verify(baseline(self.before), baseline(self.after))

    def test_same_count_replacement_is_not_a_gain(self):
        for runner in ('pytest', 'unittest'):
            with self.subTest(runner=runner):
                verbose(self.before[4], ['test_one', 'test_two', 'test_private'], runner)
                verbose(self.after[2], ['test_two', 'test_one', 'test_new'], runner)
                old, new = baseline(self.before), baseline(self.after)
                for issue in (None, next(iter(old['issues']))):
                    pair = verify(old, new, issue)
                    self.assertFalse(pair['verified'])
                    self.assertFalse(pair['comparable'])
                    detail = pair['checks'][0]['cases']
                    self.assertEqual(('changed', 2, 1, 1), tuple(detail[k] for k in
                                     ('state', 'retained', 'removed', 'added')))
                    self.assertIn('缺少 1', pair['reasons'][0]['zh'])
                    self.assertNotIn('test_private', json.dumps([old, new, pair]))

    def test_reordered_and_extended_sets_preserve_all_tests(self):
        for ids, state in [(['test_b[2]', 'test_a[1]'], 'same'),
                           (['test_b[2]', 'test_c[3]', 'test_a[1]'], 'expanded')]:
            verbose(self.before[4], ['test_a[1]', 'test_b[2]'])
            verbose(self.after[2], ids)
            pair = self.pair()
            self.assertTrue(pair['verified'], pair['reasons'])
            self.assertEqual(state, pair['checks'][0]['cases']['state'])

    def test_no_inference_from_counts_or_incomplete_lists(self):
        for e in (self.before[4], self.after[2]):
            e.metadata.pop('test_ids', None)
            e.output = '3 passed'
        self.assertFalse(self.pair()['verified'])
        self.assertEqual('missing', self.pair()['checks'][0]['cases']['state'])
        self.before[4].metadata['test_ids'] = ['a', 'b', 'c']
        for bad in (None, '', ['a', 'b'], ['a', 'b', 'a'], ['a', ' ', 'c'], ['a', 1, 'c'], {}):
            self.after[2].metadata['test_ids'] = bad
            self.assertFalse(self.pair()['comparable'], bad)
        self.after[2].metadata['test_ids'] = ['b', 'c', 'a']
        self.assertTrue(self.pair()['verified'])
        self.after[2].output = 'tests/test_config.py::other PASSED\n3 passed'
        self.assertFalse(self.pair()['comparable'])

    def test_identity_changes_within_one_run(self):
        earlier = deepcopy(self.after[2])
        earlier.id = 'earlier'
        verbose(earlier, ['test_a', 'test_b', 'test_lost'])
        verbose(self.before[4], ['test_a', 'test_b', 'test_c'])
        verbose(self.after[2], ['test_a', 'test_b', 'test_c'])
        self.after.insert(2, earlier)
        self.assertFalse(self.pair()['verified'])

    def test_early_unknown_or_inconsistent_summary(self):
        for suffix in ('\n1 failed', '\n3 passed', '\n1 skipped', '\n1 failed, 1 warning in 0.12s',
                       '\nno tests ran in 0.10s', '\n1 passed, 1 deselected in 0.10s'):
            verbose(self.after[2], ['test_a', 'test_b', 'test_c'])
            verbose(self.before[4], ['test_a', 'test_b', 'test_c'])
            self.after[2].output += suffix
            self.assertFalse(self.pair()['verified'], suffix)

    def test_ambiguous_dynamic_command_has_no_proven_target(self):
        test = self.after[2]
        test.tool = 'exec'
        test.metadata.pop('operations', None)
        test.input = ('await tools.exec_command({cmd: "pytest -q tests/test_config.py"}); '
                      'await tools.exec_command({cmd: build(args)})')
        self.assertFalse(self.pair()['verified'])

    def test_runner_outcomes_and_ancillary_counts(self):
        test = self.after[2]
        test.output = '=== 3 passed, 2 warnings, 4 deselected in 0.02s ==='
        self.assertTrue(self.pair()['verified'])
        for summary in ('3 FAILED', '2 passed, 1 SKIPPED', '2 passed, 1 xpassed', '2 passed, 1 xfailed'):
            test.output = summary
            self.assertFalse(self.pair()['verified'], summary)
        for event in (self.before[4], test):
            verbose(event, ['test_first'], 'unittest')
        test.output += ' (expected failures=1)'
        self.assertFalse(self.pair()['verified'])

    def test_parallel_and_docstring_results_must_agree_with_metadata(self):
        for runner, text, name in [
            ('pytest', '[gw0] [100%] PASSED tests/test_config.py::test_one\n1 passed',
             'tests/test_config.py::test_one'),
            ('unittest', 'test_one (example.TestConfig.test_one)\nCheck one ... ok\nRan 1 test\n\nOK',
             'example.TestConfig.test_one'),
        ]:
            old, new = self.before[4], self.after[2]
            verbose(old, ['test_one'], runner)
            verbose(new, ['test_one'], runner)
            new.output = text
            self.assertTrue(self.pair()['verified'], runner)
            new.metadata['test_ids'] = [name + '_different']
            self.assertFalse(self.pair()['verified'], runner)

    def test_node_counts_must_support_every_reported_pass(self):
        for event in (self.before[4], self.after[2]):
            event.input = {'cmd': 'node --test tests/config.test.js'}
            event.metadata.pop('operations', None)
            event.metadata['test_ids'] = ['blank', 'override', 'fallback']
            event.output = '# tests 3\n# suites 0\n# pass 3\n# fail 0\n# skipped 0\n'
        self.assertTrue(self.pair()['verified'])
        test = self.after[2]
        test.output = 'ℹ tests 3\r\nℹ pass 3\r\nℹ fail 0\r\nℹ cancelled 0\r\nℹ todo 0'
        self.assertTrue(self.pair()['verified'])
        for counts in (
            'pass 2\n# fail 0', 'pass 4\n# fail 0', 'fail 0',
            'pass 3\n# pass 3\n# fail 0', 'pass 3\n# fail 0\n# fail 1',
            'pass 3\n# fail 0\n# skipped 1', 'pass 3\n# fail 0\n# cancelled 1',
            'pass 3\n# fail 0\n# todo 1', 'tests 3\n# pass 3\n# fail 0',
        ):
            with self.subTest(counts=counts):
                test.output = '# tests 3\n# ' + counts
                pair = self.pair()
                self.assertFalse(pair['verified'])
                self.assertFalse(pair['comparable'])
                self.assertIsNone(pair['strict_reduction'])
                expected = 'error' if 'fail 1' in counts else 'unknown'
                self.assertEqual(expected, pair['checks'][0]['after'])

    def test_node_fixture_requires_complete_results_to_credit_the_saved_read(self):
        before, after = (load_events(ROOT / 'tests' / 'fixtures' / f'node-counts-{side}.jsonl')
                         for side in ('before', 'partial'))
        self.assertNotEqual(before[0].session_id, after[0].session_id)
        first = baseline(before)
        self.assertIsNone(verify(first, baseline(after))['strict_reduction'])
        after[-2].output = before[-2].output
        completed = verify(first, baseline(after))
        self.assertTrue(completed['verified'])
        self.assertEqual(1, completed['strict_reduction'])

    def test_final_complete_run_can_restore_a_dropped_case(self):
        test = self.after[2]
        verbose(self.before[4], ['test_a', 'test_b'])
        verbose(test, ['test_b', 'test_a'])
        first, second = deepcopy(test), deepcopy(test)
        first.id, second.id = 'first', 'second'
        verbose(second, ['test_a'])
        self.after[2:2] = [first, second]
        self.assertTrue(self.pair()['verified'])
        first.output = '2 passed'
        self.assertFalse(self.pair()['verified'])

    def test_separate_tool_result_holds_the_case_list(self):
        test = self.after[2]
        result = deepcopy(test)
        result.kind, result.id = 'tool_result', 'result'
        result.parent_id = test.parent_id = 'pair-output'
        result.input = ''
        test.output = ''
        test.metadata.pop('test_ids', None)
        self.after.insert(3, result)
        out = self.pair()
        self.assertTrue(out['verified'], out['reasons'])
        self.assertEqual([2, 3], out['checks'][0]['after_indices'])

    def test_control_and_negative_example_have_equal_counts_and_coverage(self):
        self.after = run('swapped')
        pair = self.pair()
        self.assertFalse(pair['verified'])
        self.assertEqual((3, 3), tuple(pair['checks'][0][k] for k in ('before_count', 'after_count')))
        self.assertEqual((92, 92), (pair['before_coverage'], pair['after_coverage']))
        self.assertEqual('same', pair['checks'][1]['cases']['state'])
        self.assertEqual('candidate_calls', pair['focus'])
        self.assertIn('第 3 项', pair['checks'][0]['cases']['label']['zh'])

    def test_cohort_does_not_treat_target_match_as_comparability(self):
        def distinct(events):
            for e in events:
                e.session_id += '-second'
                e.ts = e.ts.replace('09:', '10:')
            return events
        evaluation = review_series([self.before, distinct(run('before'))],
                                   [self.after, distinct(run('swapped'))], ROOT)['evaluation']
        self.assertEqual(2, evaluation['matched_checks'])
        self.assertEqual([True, False], [p['verified'] for p in evaluation['pairs']])
        self.assertFalse(evaluation['comparable'])
        self.assertEqual(1, evaluation['verification']['valid_pairs'])
        self.assertTrue(all(m['n'] == 1 for m in evaluation['verification']['metrics']))

    def test_prompt_rules_do_not_change_the_actual_goal(self):
        for rows, text in [(self.before, 'Read all files'), (self.after, 'Read selected files')]:
            rule = deepcopy(rows[0])
            rule.id += '-instructions'
            rule.input = '# AGENTS.md instructions\n' + text
            rows.insert(0, rule)
        self.assertTrue(self.pair()['verified'])
        self.after[1].input = 'A genuinely different request'
        self.assertFalse(self.pair()['verified'])

    def test_placeholders_do_not_establish_shared_conditions(self):
        for value in ('  ', 'unknown', '[REDACTED]', {}, [], {'revision': ' '}, [None]):
            with self.subTest(value=value):
                for events in (self.before, self.after):
                    events[0].metadata['code_start'] = value
                self.assertFalse(self.pair()['comparable'])

    def test_same_size_instruction_change_and_partial_scan(self):
        with tempfile.TemporaryDirectory() as tmp:
            rules = Path(tmp) / 'AGENTS.md'
            rules.write_text('Read all files.', encoding='utf8')
            old = analyze(self.before, tmp)
            same = compare(old, analyze(self.after, tmp))['agents_md']
            self.assertEqual('same', same['snapshots']['state'])
            rules.write_text('Read new files.', encoding='utf8')
            new = analyze(self.after, tmp)
            observed = compare(old, new)['agents_md']
            self.assertEqual(0, observed['delta']['bytes'])
            self.assertEqual(1, observed['snapshots']['modified'])
            for state in ('partial', 'not_selected'):
                new['rule_scan'] = state
                self.assertEqual('unknown', compare(old, new)['agents_md']['snapshots']['state'])

    def test_cli_opt_in_exit_and_bilingual_report(self):
        args = ['compare', str(ROOT / 'examples/retest-before.jsonl')]
        for name, flags, expected in [('after', ['--require-verified'], 0), ('swapped', [], 0),
                                      ('swapped', ['--require-verified'], 1)]:
            with redirect_stdout(io.StringIO()) as output:
                code = main(args + [str(ROOT / f'examples/retest-{name}.jsonl'), '--lang', 'zh'] + flags)
            self.assertEqual(expected, code)
            self.assertIn('缺少 1 个' if name == 'swapped' else '本次复测已验证', output.getvalue())
            self.assertIn('覆盖率 92% → 92%', output.getvalue())
            self.assertNotIn('None', output.getvalue())
        events = run('swapped')
        summary = analyze(events, include_context=True)
        pair = compare(analyze(self.before, include_context=True), summary)
        with tempfile.TemporaryDirectory() as tmp:
            path = export_report(Path(tmp) / 'pair.html', events, summary, pair)
            text = path.read_text(encoding='utf8')
        self.assertIn('1 missing', text)
        self.assertIn('基线清单第 3 项', text)
        self.assertIn('尚不能确认优化有效', text)
        self.assertNotIn('AGENTS lines', text)
        self.assertNotIn('本次复测已验证', text)
