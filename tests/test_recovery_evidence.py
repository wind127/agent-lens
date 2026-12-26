"""Synthetic recovery evidence. No recorded command is executed."""
import unittest

from agent_lens.analyze import analyze
from agent_lens.schema import Event, normalize_codex


FAILED = 'Script failed\nError: private-diagnostic'
DONE = 'Script completed\nWall time: 1s\nOutput:\n'
ZERO = DONE + 'Process exited with code 0\n'
BUILD = 'python private-build.py'


def blocks(*parts):
    return [dict(type='input_text', text=text) for text in parts]


def pair(key, output, command=BUILD):
    context = {}
    call = dict(type='function_call', call_id=key, name='functions.exec',
                arguments='text(await tools.exec_command({cmd:"' + command + '"}))')
    result = dict(type='function_call_output', call_id=key, output=output)
    return [normalize_codex(dict(type='response_item', payload=p), i, context=context)[0]
            for i, p in enumerate((call, result))]


def row(*events):
    return analyze(events)['recoveries'][0]


class RecoveryEvidence(unittest.TestCase):
    def test_wrapper_completion_does_not_prove_command_or_test_success(self):
        for command in (BUILD, 'python -m unittest sample'):
            for output in (DONE, blocks(DONE, 'private-output'), blocks(DONE + 'log: exit code 0')):
                with self.subTest(command=command, output=output):
                    failure = row(*pair('a', blocks(FAILED), command), *pair('b', output, command))
                    self.assertEqual('unknown', failure['state'])
                    self.assertEqual('wrapper_only', failure['recovery_evidence'])
                    self.assertNotIn('verification', failure)
                    self.assertNotIn('private-', str(failure))

    def test_stronger_evidence_supersedes_other_work_and_wrapper(self):
        before = [*pair('a', blocks(FAILED)), *pair('b', blocks(DONE)),
                  *pair('c', blocks(ZERO), 'python other.py')]
        self.assertEqual('other_success', row(*before)['recovery_evidence'])
        for result in (blocks(ZERO), blocks(DONE, '{"exit_code":0}')):
            failure = row(*before, *pair('d', result))
            self.assertEqual(('recovered', 'confirmed', 'same_command', 6, 7),
                             tuple(failure[k] for k in ('state', 'recovery_evidence', 'basis', 'fix', 'verification')))

    def test_compatible_test_summary_can_confirm_a_wrapped_retry(self):
        command = 'python -m unittest sample'
        before = pair('a', blocks(DONE + 'Ran 2 tests in 0.1s\nFAILED (failures=1)'), command)
        small = pair('b', blocks(DONE + 'Ran 1 test in 0.1s\nOK'), command)
        passed = pair('c', blocks(DONE + 'Ran 2 tests in 0.1s\nOK'), command)
        self.assertEqual('unknown', row(*before, *small)['state'])
        failure = row(*before, *passed)
        self.assertEqual(('recovered', 'confirmed', 'same_test'),
                         (failure['state'], failure['recovery_evidence'], failure['basis']))

    def test_failure_overrides_completed_wrapper_and_passing_summary(self):
        command = 'python -m unittest sample'
        failed = pair('a', blocks(FAILED), command)
        conflict = blocks(DONE, 'Ran 2 tests in 0.1s\nOK', '{"exit_code":1}')
        self.assertNotEqual('recovered', row(*failed, *pair('b', conflict, command))['state'])
        repeated = row(*pair('c', blocks(FAILED)), *pair('d', blocks(DONE, '{"exit_code":1}')))
        self.assertEqual(('unresolved', 'none'), (repeated['state'], repeated['recovery_evidence']))

    def test_overlap_and_next_turn_do_not_supply_success(self):
        a, b = pair('a', blocks(FAILED))
        c, d = pair('b', blocks(ZERO))
        for failure in (row(a, c, b, d), row(a, b, Event('', a.session_id, '', 'prompt', input='new task'), c, d)):
            self.assertEqual(('unknown', 'none'), (failure['state'], failure['recovery_evidence']))

    def test_direct_command_status_stays_sufficient(self):
        retry = [Event('', 's', '', 'shell', input={'cmd': BUILD}, status=status)
                 for status in ('error', 'ok')]
        self.assertEqual('confirmed', row(*retry)['recovery_evidence'])
        retry[1].input['cmd'] = 'python other.py'
        self.assertEqual('other_success', row(*retry)['recovery_evidence'])

    def test_zero_exit_needs_an_identifiable_target_in_the_same_directory(self):
        for wrapped in (False, True):
            failed, retry = pair('a', blocks(FAILED)), pair('b', blocks(ZERO))
            for call, root in ((failed[0], 'left'), (retry[0], 'right')):
                if wrapped:
                    call.input = call.input.replace('{cmd:', '{workdir:"' + root + '", cmd:')
                else:
                    call.tool = 'exec_command'
                    call.input = {'cmd': BUILD, 'workdir': root}
            self.assertEqual('other_success', row(*failed, *retry)['recovery_evidence'])
            retry[0].input = failed[0].input
            self.assertEqual('confirmed', row(*failed, *retry)['recovery_evidence'])
        failed[0].input = retry[0].input = 'text(await tools.exec_command({cmd:variable}))'
        self.assertEqual('other_success', row(*failed, *retry)['recovery_evidence'])
