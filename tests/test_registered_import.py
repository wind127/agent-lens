"""A mixed selection must be unambiguous without filename or position hints."""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest

from agent_lens.cli import main
from agent_lens.schema import load_events

FIXTURES = Path(__file__).resolve().parents[1] / 'examples' / 'effects'
PLAN = FIXTURES / 'plan.json'
LOGS = [FIXTURES / f'{side}-{n}.jsonl'
        for side, n in [('after', 2), ('before', 2), ('before', 1), ('after', 1)]]


class RegisteredImport(unittest.TestCase):
    def invoke(self, command, logs, expected=0):
        extra = ['--json', '--require-comparable'] if command == 'preflight' else ['--project', str(FIXTURES)]
        args = [command, '--logs', *map(str, logs), '--effect-plan', str(PLAN), *extra]
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(main(args), expected)
        self.assertNotIn('editor-A', out.getvalue())
        return json.loads(out.getvalue())

    def test_shuffled_files_and_unrelated_filenames(self):
        with tempfile.TemporaryDirectory() as folder:
            files = [Path(folder) / f'antigravity-{i}.jsonl' for i in range(len(LOGS))]
            for path, fixture in zip(files, LOGS):
                path.write_bytes(fixture.read_bytes())
            report = self.invoke('preflight', files)
            series = self.invoke('project-review', files[::-1])
        self.assertEqual(report['comparable'], 2)
        self.assertEqual(report['effects'], series['evaluation']['verification']['effects'])
        self.assertEqual([1, 2], [r['selection'] for r in report['effects']['pairs']])
        self.assertEqual('keep', report['effects']['recommendations'][0]['decision'])

    def test_missing_runs_are_retained(self):
        report = self.invoke('preflight', LOGS[:-1], 1)
        self.assertEqual(report['samples'][0]['status'], 'missing_retest')
        self.assertEqual(report['missing_retests'], 1)
        self.assertEqual(self.invoke('preflight', LOGS[1:3], 1)['missing_retests'], 2)
        self.assertEqual(self.invoke('preflight', LOGS[:2], 1)['effects']['planned'], 2)

    def test_repeated_log_options_never_discard_an_earlier_selection(self):
        with redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit):
            self.invoke('preflight', [LOGS[0], '--logs', *LOGS])
        self.assertIn('duplicate', err.getvalue())

    def test_ambiguous_json_or_invalid_rows_cannot_be_silently_ignored(self):
        text = LOGS[0].read_text(encoding='utf8')
        with tempfile.TemporaryDirectory() as folder:
            for suffix, body in [
                ('jsonl', text.replace('"side":', '"side":"private","side":')),
                ('json', '[' + ','.join(text.splitlines()).replace('"pair_id":', '"pair_id":"private","pair_id":') + ']'),
                ('jsonl', text + '\n{'),
                ('jsonl', text.replace('"session_id"', '"no_id"')),
            ]:
                path = Path(folder) / ('private.' + suffix)
                path.write_text(body, encoding='utf8')
                with self.subTest(suffix=suffix), redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit):
                    self.invoke('preflight', [path, *LOGS[1:]])
                self.assertNotIn('private', err.getvalue())

    def test_ambiguous_or_conflicting_options_rejected_before_opening_files(self):
        for extra in ([], ['--before', 'private'], ['--after', 'private'], ['--pair-plan', 'private']):
            design = ['--effect-plan', str(PLAN)] if extra else []
            with self.subTest(extra=extra), redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit):
                main(['preflight', '--logs', 'private', *extra, *design])
            self.assertNotIn('private', err.getvalue())

    def test_unique_registration_on_initial_request(self):
        from agent_lens.pairing import registered_runs
        plan = json.loads(PLAN.read_text(encoding='utf8'))
        before, after = load_events(LOGS[1]), load_events(LOGS[0])
        for selection in ([before, before], [after], [before, after, after], [before[1:]], [[]]):
            with self.assertRaises(ValueError):
                registered_runs(selection, plan)
        for field in ('side', 'plan_digest', 'pair_id', 'task_id', 'change_id'):
            trace = load_events(LOGS[1])
            trace[0].metadata['effect'][field] = 'private-label'
            with self.assertRaises(ValueError) as caught:
                registered_runs([trace], plan)
            self.assertNotIn('private-label', str(caught.exception))
        for move in (True, False):
            trace = load_events(LOGS[1])
            trace[1].metadata['effect'] = trace[0].metadata['effect']
            if move:
                del trace[0].metadata['effect']
            with self.assertRaises(ValueError):
                registered_runs([trace], plan)
