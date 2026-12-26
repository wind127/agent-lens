"""Content-free review of synthetic logs, including mid-turn replies."""
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from agent_lens.analyze import analyze
from agent_lens.cli import main
from agent_lens.preflight import inspect_run, preflight, render
from agent_lens.schema import read_events

EXAMPLES = Path(__file__).resolve().parents[1] / 'examples'


def events(rows):
    data = '\n'.join(map(json.dumps, rows))
    return read_events(io.StringIO(data), Path('sample.jsonl'))


def marker(kind, tid):
    return {'type': 'event_msg', 'payload': {'type': kind, 'turn_id': tid}}


def prompt(text):
    return {'type': 'response_item', 'payload': {'type': 'message', 'role': 'user', 'content': text}}


def tool(call_id, text):
    return [
        {'type': 'response_item', 'payload': {'type': 'function_call', 'name': 'exec_command',
          'arguments': {'cmd': 'cat hidden.py'}, 'call_id': call_id}},
        {'type': 'response_item', 'payload': {'type': 'function_call_output', 'call_id': call_id,
          'output': [{'type': 'input_text', 'text': text}]}}
    ]


class BehaviorProjectionTests(unittest.TestCase):
    def test_safe_behavior_counts_and_zero_denominators(self):
        public, _ = inspect_run(events([
            dict(id='hidden-request', kind='prompt', input='Inspect hidden-file.md',
                 metadata=dict(kind='task', target='hidden-file.md')),
            dict(kind='file_read', path='hidden-file.md', status='ok', output='private content',
                 metadata=dict(trigger={'kind': 'task', 'event_id': 'hidden-request'})),
            dict(kind='file_read', path='other.md', status='ok', output='private content'),
            dict(kind='shell', status='cancelled', metadata=dict(cancelled_before_dispatch=True))
        ]))
        counts = public['behavior']
        self.assertEqual((3, 2, 1, 0.5), tuple(counts[k] for k in ('attempts','eligible','confirmed','rate')))
        self.assertEqual(1, counts['by_reason']['task'])
        self.assertEqual(1, counts['by_reason']['unknown'])
        self.assertIsNone(counts['recovery_window']['rate'])
        for marker in ('hidden', 'other.md', 'private content'):
            self.assertNotIn(marker, json.dumps(public))
        empty, _ = inspect_run(events([dict(kind='prompt', input='No tools')]))
        self.assertIsNone(empty['behavior']['rate'])


class PreflightTests(unittest.TestCase):
    def test_comparable_is_not_verified(self):
        before = EXAMPLES/'writing-before.jsonl'
        with tempfile.TemporaryDirectory() as temp:
            after = Path(temp)/'independent.jsonl'
            rows = [json.loads(line) for line in before.read_text(encoding='utf8').splitlines()]
            for row in rows:
                row['session_id'] = 'private-retest'
                row['ts'] = row['ts'].replace('T09:', 'T10:')
            after.write_text('\n'.join(map(json.dumps, rows)), encoding='utf8')
            with redirect_stdout(io.StringIO()) as buf:
                self.assertEqual(0, main(['preflight', '--before', str(before), '--after', str(after),
                                          '--json', '--require-comparable']))
            data = json.loads(buf.getvalue())
            with redirect_stdout(io.StringIO()):
                self.assertEqual(1, main(['compare', str(before), str(after), '--require-verified']))
        self.assertEqual((1, 0, 0), (data['comparable'], data['verified'], data['median_reduction']))
        self.assertEqual((0, 1), (data['matched_checks'], data['matched_acceptance']))
        self.assertTrue(data['samples'][0]['quality']['scenario_matches'])
        for token in ('private-', 'draft-v1', 'claim-and-source', 'fingerprint', 'review-01'):
            self.assertNotIn(token, buf.getvalue())

    def test_excluded_groups_keep_denominators_and_safe_reasons(self):
        result = preflight([EXAMPLES/'writing-before.jsonl', EXAMPLES/'experiment-before.jsonl'],
                           [EXAMPLES/'writing-omitted.jsonl', EXAMPLES/'experiment-drift.jsonl'])
        self.assertIsNone(result['median_reduction'])
        self.assertEqual(0, result['matched_acceptance'])
        self.assertEqual(2, len(result['groups']))
        for i, group in enumerate(result['groups'], 1):
            self.assertEqual(([i], [], 1, 0), tuple(
                group[k] for k in ('all_pairs', 'pairs', 'total_pairs', 'valid_pairs')))
            self.assertIsNone(group['median_reduction'])
            self.assertEqual(result['samples'][i-1]['reasons'], group['excluded'][0]['reasons'])
        for lang in ('zh', 'en'):
            with redirect_stdout(io.StringIO()) as output:
                render(result, lang)
            self.assertNotIn('None', output.getvalue())
            self.assertIn('0/1', output.getvalue())
        for token in ('draft-v1', 'example-data-v1', 'fingerprint', 'review-01', 'claim-and-source'):
            self.assertNotIn(token, json.dumps(result))

    def test_experiment_preflight_reports_milliseconds_without_code_fields(self):
        data = preflight([EXAMPLES/'experiment-before.jsonl'], [EXAMPLES/'experiment-after.jsonl'])
        self.assertEqual(0, data['code_pairs'])
        with redirect_stdout(io.StringIO()) as output:
            render(data, 'zh')
        self.assertNotIn('代码测试目标匹配', output.getvalue())
        self.assertEqual((1,300), (data['verified'], data['median_reduction']))
        sample = data['samples'][0]
        self.assertEqual(('ms', 'activity_ms'), (sample['unit'], sample['primary_metric']))
        self.assertEqual([], sample['after']['missing'])
        self.assertEqual([], sample['differences'])
        self.assertEqual('ms',data['groups'][0]['unit'])
        self.assertNotIn('example-data-v1',json.dumps(data))

    def test_quality_parity(self):
        from agent_lens.schema import load_events
        from agent_lens.verification import verify
        for name, side in [('writing','after'), ('writing','omitted'), ('retest','after'), ('retest','swapped')]:
            left, right = [EXAMPLES / f'{name}-{s}.jsonl' for s in ('before',side)]
            sample = preflight([left],[right])['samples'][0]
            result = verify(*(inspect_run(load_events(path))[1] for path in (left,right)))
            self.assertEqual(result['comparable'],sample['comparable'])
            self.assertEqual(result['verified'],sample['verified'])
            self.assertEqual(result['strict_reduction'],sample['reduction'])
            self.assertEqual('call',sample['unit'])

    def test_codex_pre_dispatch_abort_is_an_attempt_only(self):
        for name in ('function_call', 'custom_tool_call'):
            rows = tool('one', 'placeholder')
            rows[0]['payload']['type'] = name
            rows[1]['payload'].update(type=name+'_output', output='aborted before dispatch')
            data = events([prompt('task'), *rows, *tool('two', 'successful result')])
            result, base = inspect_run(data)
            self.assertEqual((2, 2, 1, 0), tuple(result[k] for k in ('calls','paired','reads','rereads')))
            self.assertEqual(1, result['cancelled_before_dispatch'])
            self.assertFalse(result['failures'])
            self.assertEqual(0, base['outstanding'])
            self.assertEqual('cancelled', analyze(data)['calls'][0]['status'])
            self.assertEqual([], next(e for e in data if e.parent_id == 'one').metadata['read_paths'])

    def test_codex_pre_dispatch_marker_must_be_exact_and_unwrapped(self):
        for output in ('Output: aborted before dispatch', 'aborted before dispatch\nmore',
                       [{'type': 'input_text', 'text': 'aborted before dispatch'}]):
            rows = tool('one', 'placeholder')
            rows[1]['payload']['output'] = output
            result, _ = inspect_run(events([prompt('task'), *rows]))
            self.assertEqual((1, 0), (result['reads'], result['cancelled_before_dispatch']))

    def test_cancelled_dispatch_is_neither_a_test_nor_a_write(self):
        rows = tool('aborted', 'placeholder')
        rows[0]['payload']['arguments']['cmd'] = 'echo abc > hidden.py; pytest tests'
        rows[1]['payload']['output'] = 'aborted before dispatch'
        data = events([prompt('task'), *tool('one', 'original'), *rows, *tool('two', 'original')])
        result, _ = inspect_run(data)
        self.assertEqual(0, result['test_targets'])
        self.assertEqual(1, result['candidates'])

    def test_no_content_from_native_context_or_wrapper(self):
        data = events([
            {'type': 'session_meta', 'payload': {'id': 'private-session', 'git': {'commit_hash': 'a'*40}}},
            marker('task_started', 'private-turn'),
            {'type': 'turn_context', 'payload': {'turn_id': 'private-turn', 'sandbox_policy': {'root': 'hidden-path'},
                                                'model': 'private-model', 'approval_policy': 'private-policy'}},
            prompt('private-question'),
            *tool('private-id-a', 'Script failed\nWall time: 1s\nError: private-diagnostic'),
            *tool('private-id-b', 'Script completed\nOutput:\nError: private-output'),
            *tool('private-id-c', 'Process exited with code 1\nprivate-output'),
            marker('task_complete', 'private-turn')])
        result, base = inspect_run(data)
        self.assertEqual({'wrapper_failed': 1, 'wrapper_completed': 1, 'explicit_error': 1}, result['failures'])
        self.assertTrue(result['native']['head_recorded'])
        self.assertEqual(1, result['native']['policy_records'])
        self.assertEqual(3, result['paired'])
        self.assertIsNone(base['completed'])
        self.assertTrue({'code_start', 'permissions', 'task_completed'}.issubset(result['missing']))
        for word in ('private-', 'hidden', 'a'*40, base['log'], 'cat '):
            self.assertNotIn(word, json.dumps(result))

    def test_matched_native_windows_keep_same_turn_and_context(self):
        def turn(key, response):
            return [marker('task_started', key),
                    {'type': 'turn_context', 'payload': {'turn_id': key, 'model': 'model-' + key}},
                    prompt('task'), *tool(key+'1', 'alpha'),
                    prompt('<send_user_message_question_reply>'+response+'</send_user_message_question_reply>'),
                    *tool(key+'2', 'beta'), marker('task_complete', key)]
        def view(reply):
            trace = events(turn('a', reply) + turn('b', 'same'))
            return analyze(trace, include_context=True)['context']['insights']['turns']
        turns = view('first')
        self.assertEqual([2, 2], [t['metrics']['calls'] for t in turns])
        self.assertTrue(all(not t['fragment'] for t in turns))
        first, second = (t['baseline']['conditions'] for t in turns)
        self.assertNotEqual(first['model'], second['model'])
        self.assertNotEqual(first['goal'], view('other')[0]['baseline']['conditions']['goal'])

    def test_missing_or_conflicting_boundaries_keep_prompt_split(self):
        for end in ([], [marker('task_complete', 'other')]):
            data = events([marker('task_started', 'a'), prompt('one'), *tool('call', 'ok'), prompt('two')] + end)
            self.assertEqual(2, len(analyze(data)['turns']))

    def test_ambiguous_rereads_are_partitioned_without_filenames(self):
        data = events([dict(kind='shell', status='ok', input={'cmd': text}, output='payload')
                       for text in ('cat a.py b.py', 'cat a.py', 'cat a.py; echo ready', 'cat a.py')])
        result, _ = inspect_run(data)
        self.assertEqual(3, result['rereads'])
        self.assertEqual({'multiple_reads': 1, 'compound_command': 2}, result['blockers'])
        self.assertEqual(0, result['candidates'])

    def test_one_sample_cannot_establish_change(self):
        result = preflight([EXAMPLES/'retest-before.jsonl'])
        self.assertEqual(0, result['pairs'])
        self.assertEqual(0, result['verified'])
        self.assertIsNone(result['median_reduction'])
        self.assertNotIn('comparable', result['samples'][0])
        self.assertEqual(2, result['samples'][0]['before']['complete_lists'])

    def test_duplicate_incomplete_and_nonexistent_inputs(self):
        sample = EXAMPLES/'retest-before.jsonl'
        with self.assertRaises(ValueError):
            preflight([sample], [sample])
        with self.assertRaises(ValueError):
            preflight([sample], [sample, sample])
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/'private-name.jsonl'
            with self.assertRaises(ValueError) as exc:
                preflight([path])
            self.assertNotIn('private-name', str(exc.exception))
            path.write_text('not json\n', encoding='utf8')
            self.assertIn('unparsed', preflight([path])['samples'][0]['before']['missing'])

    def test_cli_distinguishes_comparable_from_verified(self):
        for first, last, rc, ok in [('before', 'after', 0, True), ('after', 'before', 0, False),
                                    ('before', 'swapped', 1, False)]:
            args = ['preflight', '--before', str(EXAMPLES/f'retest-{first}.jsonl'),
                    '--after', str(EXAMPLES/f'retest-{last}.jsonl'), '--json', '--require-comparable']
            with redirect_stdout(io.StringIO()) as buf:
                self.assertEqual(rc, main(args))
            self.assertEqual(int(ok), json.loads(buf.getvalue())['verified'])
            for value in ('test_config', 'src/config', 'sample-value', 'example-model', 'jsonl'):
                self.assertNotIn(value, buf.getvalue())
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            main(['preflight', '--before', str(EXAMPLES/'retest-before.jsonl'), '--require-comparable'])

    def test_truncated_tail_prevents_both_strict_checks(self):
        with tempfile.TemporaryDirectory() as temp:
            old = str(EXAMPLES/'retest-before.jsonl')
            new = Path(temp)/'demo-after.jsonl'
            trace = (EXAMPLES/'retest-after.jsonl').read_text(encoding='utf8')
            new.write_text(trace.rstrip() + '\n{"kind":"shell"', encoding='utf8')
            sample = preflight([old], [new])['samples'][0]
            self.assertFalse(sample['comparable'])
            self.assertIn('unparsed', sample['after']['missing'])
            with redirect_stdout(io.StringIO()) as buf:
                self.assertEqual(1, main(['compare', old, str(new), '--require-verified']))
            self.assertIn('unparsed', buf.getvalue())

    def test_ineligible_pair_does_not_contribute_to_median(self):
        with tempfile.TemporaryDirectory() as temp:
            def copy(name):
                rows = [json.loads(line) for line in (EXAMPLES/f'retest-{name}.jsonl').read_text(encoding='utf8').splitlines()]
                for row in rows:
                    row['session_id'] += '-other'
                    row['ts'] = row['ts'].replace('09:', '10:')
                file = Path(temp)/f'{name}.jsonl'
                file.write_text('\n'.join(map(json.dumps, rows)), encoding='utf8')
                return file
            result = preflight([EXAMPLES/'retest-before.jsonl', copy('before')],
                               [EXAMPLES/'retest-after.jsonl', copy('swapped')])
        self.assertEqual((2, 1, 1, 2), tuple(result[k] for k in ('pairs', 'comparable', 'verified', 'median_reduction')))
