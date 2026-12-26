"""Synthetic recovery evidence. No recorded command is executed."""
import unittest

from agent_lens import activity
from agent_lens.analyze import analyze
from agent_lens.schema import Event, normalize, normalize_codex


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


def command(minute, status, session='s', cmd=BUILD, **kwargs):
    return Event('', session, f'2026-01-01T00:{minute:02}:00Z', 'shell',
                 input={'cmd': cmd}, status=status, **kwargs)


def window(*events, **kwargs):
    return activity.recovery_window(events, analyze(events), **kwargs)


class RecoveryWindow(unittest.TestCase):
    def test_an_invalid_original_case_list_cannot_be_recovered_by_count_alone(self):
        failure = command(0, 'error', cmd='pytest tests', output='1 failed', metadata={'test_ids': []})
        retry = command(1, 'ok', cmd='pytest tests', output='1 passed')
        end = Event('', 's', '2026-01-01T00:12:00Z', 'assistant')
        self.assertEqual(0, window(failure, retry, end)['rate'])

    def test_recovery_requires_the_original_cases_when_recorded(self):
        case, other = 'tests/t.py::test_bad', 'tests/t.py::test_other'
        for ids, expected in [([case], 1), ([other, case], 1), ([other], 0), ([], 0), (None, 0)]:
            with self.subTest(ids=ids):
                failure = command(0, 'error', cmd='pytest tests', output='1 failed',
                                  metadata={'test_ids': [case]})
                retry = command(1, 'ok', cmd='pytest tests', output=f'{len(ids or [case])} passed',
                                metadata={'test_ids': ids} if ids is not None else {})
                end = Event('', 's', '2026-01-01T00:12:00Z', 'assistant')
                self.assertEqual(expected, window(failure, retry, end)['rate'])

    def test_inline_result_time_controls_deadline_observation_and_retry_order(self):
        end = Event('', 's', '2026-01-01T00:10:30Z', 'assistant')
        failure = command(0, 'error')
        late = command(9, 'ok', duration_ms=20000, metadata={'time_basis':'start'})
        late.ts = '2026-01-01T00:09:50Z'
        self.assertEqual(0, window(failure, late, end)['rate'])
        late.duration_ms = 10000
        self.assertEqual(1, window(failure, late, end)['rate'])
        failure.duration_ms = 60000
        failure.metadata['time_basis'] = 'start'
        retry = command(1, 'ok')
        self.assertEqual(1, window(failure, retry, end)['insufficient'])
        retry.ts = '2026-01-01T00:00:40Z'
        retry.duration_ms = 30000
        self.assertNotEqual('recovered', row(failure, retry)['state'])
        self.assertEqual(0, window(failure, retry, command(12,'ok',cmd='other'))['rate'])

    def test_early_success_does_not_shorten_observation_or_borrow_another_session(self):
        brief = [command(0, 'error'), command(1, 'ok'), command(2, 'ok')]
        full = [command(0, 'error', 'b'), command(1, 'ok', 'b'),
                Event('', 'b', '2026-01-01T00:10:00Z', 'assistant')]
        self.assertEqual(dict(window_ms=600000, eligible=1, recovered=1, insufficient=1, rate=1),
                         window(*brief, *full))
        self.assertIsNone(window(*brief)['rate'])
        self.assertEqual(1, window(*brief, window_ms=120000)['eligible'])

    def test_only_result_times_define_start_and_inclusive_deadline(self):
        failure, result = pair('a', blocks(DONE + 'Process exited with code 1\n'))
        retry, passed = pair('b', blocks(ZERO))
        failure.ts, result.ts = '2026-01-01T00:00:00Z', '2026-01-01T00:05:00Z'
        retry.ts = '2026-01-01T00:06:00Z'
        for stamp, expected in [('15:00', 1), ('15:00.001', 0), ('04:59', 0), ('', 0)]:
            with self.subTest(stamp=stamp):
                passed.ts = f'2026-01-01T00:{stamp}Z' if stamp else ''
                end = Event('', failure.session_id, '2026-01-01T00:20:00Z', 'assistant')
                self.assertEqual(expected, window(failure, result, retry, passed, end)['rate'])
        result.ts = ''
        self.assertEqual(1, window(failure, result, retry, passed, end)['insufficient'])

    def test_concurrent_retries_use_the_earliest_valid_successful_result(self):
        for cmd in (BUILD, 'pytest tests'):
            a, b = pair('a', blocks(DONE + 'Process exited with code 1\n'), cmd)
            c, d = pair('b', blocks(ZERO), cmd)
            e, f = pair('c', blocks(ZERO), cmd)
            events = [a, b, c, e, f, d]
            for event, minute in zip(events, (0, 1, 2, 3, 4, 12)):
                event.ts = f'2026-01-01T00:{minute:02}:00Z'
            end = Event('', a.session_id, '2026-01-01T00:12:00Z', 'assistant')
            for stamp in (d.ts, '', a.ts):
                with self.subTest(cmd=cmd, first_retry_end=stamp):
                    d.ts = stamp
                    summary = analyze([*events, end])
                    self.assertEqual(1, summary['recovery_window']['rate'])
                    self.assertEqual(4, summary['recoveries'][0]['verification'])
            f.ts = d.ts = ''
            self.assertEqual(5, row(*events)['verification'])

    def test_same_command_can_reference_two_files_with_the_same_name(self):
        cmd = "python -c \"open('a/test'); open('b/test')\""
        failed = command(0, 'error', cmd=cmd,
                         output="FileNotFoundError: [Errno 2] No such file or directory: 'a/test'")
        passed = command(1, 'ok', cmd=cmd)
        end = Event('', 's', '2026-01-01T00:10:00Z', 'assistant')
        self.assertEqual(1, window(failed, passed, end)['rate'])
        self.assertEqual('same_command', row(failed, passed)['basis'])

    def test_unpaired_invocation_time_cannot_substitute_for_a_result(self):
        native, _ = pair('a', blocks(ZERO))
        native.status = 'error'
        native.ts = '2026-01-01T00:00:00Z'
        end = Event('', native.session_id, '2026-01-01T00:10:00Z', 'assistant')
        self.assertEqual(dict(window_ms=600000, eligible=0, recovered=0, insufficient=1, rate=None),
                         window(native, end))
        inline = command(0, 'error', native.session_id, parent_id='b', output={'exit_code': 1})
        self.assertEqual(1, window(inline, end)['eligible'])

    def test_text_and_unpaired_errors_are_signals_but_runner_failures_count(self):
        text = command(0, '', output='Error: copied diagnostic')
        failed = command(1, '', cmd='pytest tests', output='1 failed, 2 passed')
        passed = command(2, 'ok', cmd='pytest tests', output='3 passed')
        orphan = Event('', 's', '2026-01-01T00:12:00Z', 'tool_result', status='error')
        self.assertEqual(dict(window_ms=600000, eligible=1, recovered=1, insufficient=0, rate=1),
                         window(text, failed, passed, orphan))

    def test_no_recovery_for_other_target_or_working_directory(self):
        failed = command(0, 'error', metadata={'cwd': 'alpha'})
        other = command(1, 'ok', cmd='python other.py', metadata={'cwd': 'alpha'})
        elsewhere = command(2, 'ok', metadata={'cwd': 'beta'})
        self.assertEqual(0, window(failed, other, elsewhere, command(10, 'ok', 'b'),
                                   Event('', 's', '2026-01-01T00:10:00Z', 'assistant'))['rate'])

    def test_same_command_text_requires_identical_arguments_and_session_root(self):
        def root(folder):
            return Event('', 's', '', 'unknown', metadata={'record_role': 'turn_context', 'cwd': folder})
        failed, passed = command(0, 'error'), command(10, 'ok')
        self.assertEqual(0, window(root('alpha'), failed, root('beta'), passed)['rate'])
        failed = command(0, 'error', cmd=['build', 'one two'])
        passed = command(10, 'ok', cmd=['build', 'one', 'two'])
        self.assertEqual(0, window(failed, passed)['rate'])

    def test_inferred_diagnostic_does_not_count_even_after_a_verified_retry(self):
        events = [*pair('a', blocks(DONE, 'Error: copied')), *pair('b', blocks(ZERO))]
        for minute, event in enumerate(events):
            event.ts = f'2026-01-01T00:{minute:02}:00Z'
        events.append(Event('', events[0].session_id, '2026-01-01T00:12:00Z', 'assistant'))
        self.assertEqual(dict(window_ms=600000, eligible=0, recovered=0, insufficient=0, rate=None),
                         window(*events))

    def test_adapters_preserve_explicit_failures_and_flag_inferred_ones(self):
        for source, record, native in (
            ('generic', dict(type='tool_result', output='Error: copied'), dict(status='error')),
            ('codex', dict(type='response_item', payload=dict(type='function_call_output',
                            call_id='a', output='Error: copied')), dict(status='error')),
            ('cursor', dict(role='user', content=[dict(type='tool_result', tool_use_id='a',
                                                       content='Error: copied')]), dict(is_error=True)),
            ('cline', dict(say='command_output', call_id='a', text='Error: copied'), dict(isError=True)),
            ('opencode', dict(kind='tool-call', tool='shell', output='Error: copied'), dict(status='error')),
        ):
            with self.subTest(source=source):
                inferred = normalize(record, 0, source)[0]
                self.assertEqual('error', inferred.status)
                self.assertTrue(inferred.metadata.get('failure_signal_only'))
                body = record['content'][0] if source == 'cursor' else record.get('payload', record)
                body.update(native)
                explicit = normalize(record, 0, source)[0]
                self.assertEqual('error', explicit.status)
                self.assertFalse(explicit.metadata.get('failure_signal_only'))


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
