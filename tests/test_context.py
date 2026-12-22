"""Behavior checks for the context review, using only synthetic or bundled traces."""
import json
import tempfile
import unittest
from pathlib import Path

from agent_lens.analyze import analyze
from agent_lens.advisor import evidence
from agent_lens.context import diagnose
from agent_lens.instructions import read_instructions, rule_samples
from agent_lens.schema import Event, load_events

ROOT = Path(__file__).resolve().parents[1]


def step(kind='file_read', path='app.py', *, sid='s', cmd=None, **kw):
    if cmd is not None:
        kind, path = 'shell', ''
        kw['input'] = {'command': cmd}
    return Event('', sid, '', kind, path=path, **kw)


def codes(report):
    return [f['code'] for f in report['findings']]


class SessionReview(unittest.TestCase):
    def test_ignore_shell_timing_and_compare_only_meaningful_output(self):
        def call(result):
            return step(cmd='cat app.py', output=result, status='ok')

        first = call('Chunk ID: 1\nWall time: 0.4 seconds\nProcess exited with code 0\nOutput:\nhello')
        last = call('Chunk ID: 2\nWall time: 0.8 seconds\nProcess exited with code 0\nOutput:\nhello')
        review = diagnose([first, last])
        self.assertEqual(review['metrics']['repeated_chars'], 5)
        self.assertIn('redundant_read', codes(review))
        for output in ('ok', 'Process exited with code 0', {'exit_code': 0}, ['']):
            self.assertNotIn('redundant_read', codes(diagnose([call(output), call(output)])))
        text = [{'type': 'text', 'text': 'Hello'}]
        self.assertIn('redundant_read', codes(diagnose([step(output=text), step(output=text)])))
        self.assertNotIn('redundant_read', codes(diagnose([step(output=text), step(output=['World'])])))

    def test_broad_exploration_is_informational_and_resets_at_turns(self):
        reads = [step(path=f'file{i}.py') for i in range(12)]
        self.assertNotIn('read_frontload', codes(diagnose(reads[:6] + [step('prompt', '')] + reads[6:])))
        result = diagnose(reads)
        self.assertIn('read_frontload', codes(result))
        self.assertEqual(result['issues'], 0)
        self.assertEqual(len(result['findings'][0]['indices']), 6)

    def test_recovery_is_evidence_for_the_reread(self):
        for file in ['demo.jsonl', 'rollout-auth.jsonl', 'rollout-auth.zh-CN.jsonl']:
            with self.subTest(file=file):
                events = load_events(ROOT / 'examples' / file)
                old = analyze(events)
                review = diagnose(events, ROOT / 'examples/project')
                self.assertEqual(old, analyze(events))
                self.assertIn('verified_recovery', codes(review))
                self.assertNotIn('redundant_read', codes(review))
                self.assertEqual(review['metrics']['rereads'], 1)
                chain = next(f for f in review['findings'] if f['code'] == 'verified_recovery')
                self.assertEqual([events[i].kind for i in chain['indices']][::3], ['shell', 'shell'])
                self.assertEqual([events[i].kind for i in chain['indices']][2], 'file_write')
                self.assertEqual(chain['severity'], 'positive')
                self.assertEqual(review['issues'], 0)

    def test_exact_reuse_requires_comparable_inputs_and_outcomes(self):
        def read(offset=0, result='abc'):
            return step(input={'offset': offset, 'limit': 20}, output=result)
        review = diagnose([read(), read()])
        self.assertEqual(codes(review), ['redundant_read'])
        self.assertEqual(review['findings'][0]['indices'], [0, 1])
        self.assertEqual(review['metrics']['repeated_chars'], 3)
        self.assertEqual(review['metrics']['reads'], 2)
        for events in ([read(0), read(20)], [read(), read(result='changed')],
                       [read(), step('prompt', input='New task'), read()],
                       [read(), step('file_write'), read()],
                       [read(), step(cmd='pytest', status='error'), read()],
                       [step(), step()], [step(status='error'), read()], [read(), step(sid='other', output='abc')]):
            self.assertNotIn('redundant_read', codes(diagnose(events)))
        self.assertIn('unconfirmed_read', codes(diagnose([step(), step(), step()])))

    def test_identical_failures_pair_by_session_and_call_id(self):
        def attempt(call, side='s', command='npm test'):
            return [step(sid=side, cmd=command, parent_id=call),
                    step('tool_result', '', sid=side, parent_id=call, status='error', output='exit 1')]
        interleaved = attempt('1') + attempt('1', 'other') + attempt('2')
        loop = next(f for f in diagnose(interleaved)['findings'] if f['code'] == 'failed_retry')
        self.assertEqual(loop['indices'], [0, 4])
        self.assertEqual(loop['count'], 2)
        self.assertEqual(loop['severity'], 'high')
        for events in (attempt('1') + attempt('2', command='npm test -- parser'),
                       attempt('1') + [step('file_write')] + attempt('2'),
                       attempt('1') + [step('prompt', input='Try again')] + attempt('2'),
                       attempt('1') + attempt('1', 'other')):
            self.assertNotIn('failed_retry', codes(diagnose(events)))

    def test_completed_reread_and_oscillating_calls(self):
        events = [step(output='line'), step(cmd='pytest -q', output='exit 1', status='error'),
                  step(output='line'), step(cmd='pytest -q', output='exit 1', status='error')]
        review = diagnose(events)
        self.assertIn('failed_retry', codes(review))
        self.assertNotIn('redundant_read', codes(review))
        self.assertNotIn('verified_recovery', codes(review))

    def test_empty_and_ambiguous_traces_do_not_invent_success(self):
        self.assertEqual(diagnose([])['session_status'], 'insufficient')
        report = diagnose([step('prompt', '', input='Read every file. pytest failed')])
        self.assertEqual(report['issues'], 0)
        self.assertEqual(report['project_status'], 'not_selected')
        self.assertEqual(report['session_status'], 'insufficient')
        events = [step(cmd='pytest', status='error'), step('file_write'), step(cmd='pytest')]
        self.assertNotIn('verified_recovery', codes(diagnose(events)))


class InstructionReview(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = Path(d.name)

    def rules(self, path, body):
        file = self.root / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(body, encoding='utf8')
        return file

    def test_nested_overrides_and_duplicate_rules_only_on_a_shared_path(self):
        self.rules('AGENTS.md', '# Project\n- Run `pytest -q` after changes.\n- Keep diffs focused.\n')
        self.rules('src/AGENTS.md', '- Never run `pytest -q`.\n- Keep diffs focused.\n')
        self.rules('other/AGENTS.md', '- Never run `pytest -q`.\n')
        report = diagnose([], self.root)
        self.assertEqual(report['project_status'], 'review')
        self.assertEqual(report['session_status'], 'insufficient')
        duplicates = [f for f in report['findings'] if f['code'] == 'duplicate_rule']
        self.assertEqual(len(duplicates), 1)
        self.assertEqual(duplicates[0]['rules'], [{'file': 'AGENTS.md', 'line': 3},
                                                 {'file': 'src/AGENTS.md', 'line': 2}])
        self.assertIn('rule_conflict', codes(report))
        self.assertEqual(report['metrics']['rule_files'], 3)

    def test_cumulative_rule_volume_does_not_mix_siblings(self):
        def lines(prefix, n):
            return ''.join(f'- {prefix} instruction {i}.\n' for i in range(n))

        self.rules('AGENTS.md', lines('Root', 65))
        self.rules('src/AGENTS.md', lines('Module', 56))
        self.rules('src/child/AGENTS.md', lines('Child', 4))
        self.rules('test/AGENTS.md', lines('Other', 50))
        scan = read_instructions(self.root)
        review = diagnose([], scan)
        self.assertEqual(codes(review), ['stacked_rules'])
        self.assertEqual([r['file'] for r in review['findings'][0]['rules']], ['AGENTS.md', 'src/AGENTS.md'])
        samples = rule_samples(scan)
        self.assertEqual(len(samples), 16)
        self.assertEqual(len({s['file'] for s in samples}), 4)
        self.assertEqual(next(s['ancestors'] for s in samples if s['file'] == 'src/child/AGENTS.md'), ['R2', 'R1'])
        self.assertEqual(next(s['ancestors'] for s in samples if s['file'] == 'test/AGENTS.md'), ['R1'])
        self.assertLessEqual(sum(len(s['text']) for s in samples), 1800)

    def test_retries_cannot_crowd_other_evidence_out_of_either_preview(self):
        self.rules('AGENTS.md', 'Read every file before editing.\nRun `pytest`.\n')
        failures = [step(cmd=f'pytest -k task{i}', status='error') for i in range(100) for _ in range(2)]
        report = diagnose(failures + [step(output='data'), step(output='data'), step('file_write')], self.root)
        self.assertEqual(report['issues'], 103)
        self.assertEqual(len(report['findings']), 50)
        self.assertEqual(report['omitted'], 53)
        packet = evidence(report)
        self.assertEqual(len(packet['signals']), 4)
        # All 103 context findings plus 100 execution cards, with overlapping
        # failure and retry references grouped into one intervention.
        self.assertEqual(packet['coverage']['represented'], 203)
        self.assertEqual(packet['coverage']['omitted'], 0)
        self.assertEqual({f['signal'] for f in packet['signals']},
                         {'failed_retry', 'broad_rule', 'verification_gap', 'redundant_read'})
        focus = evidence(report, 'E50')
        self.assertEqual(focus['other_signals'], 202)
        self.assertTrue(set(focus['signals'][0]['steps']).issubset(s['step'] for s in focus['steps']))

    def test_rule_limits_and_opt_out_are_visible(self):
        self.rules('AGENTS.md', '# Header\n- Run `pytest -q` after a change.\n' + 'x' * 530000)
        self.rules('src/AGENTS.md', 'Never run `pytest -q`.\n')
        review = diagnose([step('file_write', 'src/app.py')], self.root)
        self.assertTrue(review['partial'])
        self.assertIn('large_rules', codes(review))
        self.assertIn('rule_conflict', codes(review))
        self.assertNotIn('verification_gap', codes(review))
        self.assertIn('verification_gap', codes(diagnose([step('file_write', 'other/app.py')], self.root)))

    def test_broad_rules_ignore_negations_examples_comments_and_generated_trees(self):
        self.rules('AGENTS.md', '# Rules\n- Never read all files.\n- 不要读取整个仓库。\n'
                   '```md\nRead every file before editing.\n```\n<!-- Read the entire repo. -->\n'
                   '- 每次修改前，必须先读取整个仓库的所有文件。\n')
        for sub in ['.git', '.agent-lens', 'node_modules', '.venv', 'build']:
            self.rules(sub + '/AGENTS.md', '- Read every file before editing.\n')
        report = diagnose([step(path='src/a.py')], self.root)
        self.assertEqual(report['metrics']['rule_files'], 1)
        items = [f for f in report['findings'] if f['code'] == 'broad_rule']
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]['rules'], [{'file': 'AGENTS.md', 'line': 8}])
        self.assertNotIn('missing_read', codes(report))

    def test_project_rule_is_linked_only_to_matching_writes(self):
        self.rules('src/AGENTS.md', 'Run `pytest -q` after changes.\n')
        edit = step('file_write', 'src/app.py')
        verified = step(cmd='python -m pytest -q', status='ok')
        for events in ([step('file_write', 'other/app.py')], [edit, verified], [step()]):
            self.assertNotIn('verification_gap', codes(diagnose(events, self.root)))
        for events in ([edit], [verified, edit], [edit, step(cmd='echo pytest', status='ok')],
                       [edit, step(cmd='pytest -q', status='failed')]):
            gap = next(f for f in diagnose(events, self.root)['findings'] if f['code'] == 'verification_gap')
            self.assertEqual(gap['rules'][0]['line'], 1)
            self.assertIn(events.index(edit), gap['indices'])

    def test_nested_exec_and_masked_exit_codes(self):
        self.rules('AGENTS.md', 'Run `pytest -q` after changes.\n')
        edit = step('file_write', 'app.py')

        def nested(source):
            return step('shell', '', tool='functions.exec', input=source, status='ok')
        test = 'await tools.exec_command({cmd:"python -m pytest -q"})'
        self.assertNotIn('verification_gap', codes(diagnose([edit, nested(test)], self.root)))
        for ambiguous in [step(cmd='pytest || true', status='ok'), nested('// ' + test),
                          nested('text(' + json.dumps(test) + ')'), nested(test + ';' + test),
                          nested('await tools.exec_command({cmd:command})')]:
            self.assertIn('verification_gap', codes(diagnose([edit, ambiguous], self.root)))

    def test_all_bundled_harnesses_provide_file_evidence(self):
        for name in ['codex-real.jsonl', 'claude-real.jsonl', 'antigravity-transcript.jsonl',
                     'cursor-real.jsonl', 'cline-real.json', 'opencode-real.jsonl']:
            with self.subTest(name=name):
                result = diagnose(load_events(ROOT / 'tests/fixtures' / name))
                self.assertGreater(result['metrics']['calls'], 0)
                self.assertGreater(result['metrics']['reads'], 0)
                self.assertEqual(result['project_status'], 'not_selected')

    def test_bundled_before_and_after(self):
        base = ROOT / 'examples/revisions'
        before, after = [diagnose(load_events(base / (name + '.jsonl')), base / (name + '-project'))
                         for name in ['before', 'after']]
        self.assertIn('broad_rule', codes(before))
        self.assertIn('redundant_read', codes(before))
        self.assertEqual(after['issues'], 0)
        self.assertEqual(after['project_status'], 'clear')
        self.assertGreater(before['issues'], after['issues'])
        self.assertNotIn('auth code', json.dumps(before))
