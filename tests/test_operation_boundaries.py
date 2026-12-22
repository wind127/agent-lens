"""Synthetic traces only. No recorded command is executed."""
import unittest

from agent_lens.analyze import analyze
from agent_lens.schema import Event


def step(kind, value='', *, path='', status='', out='', key='', tool='', **metadata):
    return Event('', 's', '', kind, input=value, status=status, output=out, tool=tool,
                 parent_id=key, path=path, metadata=metadata)


def read(path='a.py', out='alpha', **kw):
    return step('file_read', path=path, out=out, **kw)


def cmd(text, status='ok', out='', **kw):
    return step('shell', {'cmd': text}, status=status, out=out, **kw)


def js(text, **kw):
    return step('shell', text, tool='exec', **kw)


def audit(rows):
    return analyze(rows, include_context=True)


BAD = 'Ran 9 tests in 0.1s\n\nFAILED (failures=1)'
GOOD = 'Ran 9 tests in 0.2s\n\nOK'


class Boundaries(unittest.TestCase):
    def test_interleaved_retries_same_target_only_before_a_fix(self):
        failed = cmd('python -m unittest x', 'error', BAD)
        capped = cmd('python -m unittest x | tail', 'ok', BAD)
        rows = [failed, read(), capped, failed, cmd('python -m unittest y', out=GOOD),
                failed, step('file_write', path='a.py'), failed,
                cmd('python -m unittest x', out=GOOD), failed, step('prompt', 'Again'), failed]
        data = audit(rows)
        self.assertFalse(data['retries'])
        self.assertEqual(data['repeated_failures'], [[0, 2], [2, 3], [3, 5]])
        self.assertEqual([f['indices'] for f in data['context']['findings'] if f['code'] == 'failed_retry'],
                         [[0, 2, 3, 5]])
        self.assertEqual(audit([failed, failed])['retries'], [[0, 1]])
        self.assertEqual(audit([failed, failed])['repeated_failures'], [[0, 1]])

    def test_parallel_writer_arguments_not_example_commands(self):
        setup = js("""store('save', `async(path, data)=>tools.exec_command({cmd:"Set-Content ..."})`)""")
        call = js("""const rows=[]; await Promise.all([
            eval(load('save'))('fixture/trace.jsonl',rows.map(r=>JSON.stringify(r)).join('\\n')),
            eval(load('save'))('fixture/terminal.txt',`cat example.txt | python -m pytest > fake.log`)])""")
        data = audit([setup, call])
        self.assertEqual([a['path'] for a in data['accesses']], ['fixture/trace.jsonl', 'fixture/terminal.txt'])
        self.assertEqual(data['tests'], [])
        self.assertEqual(data['turns'][0]['first_write'], 1)

    def test_unknown_helper_cannot_replay_a_report(self):
        for value in ('cat report.txt', 'echo pytest'):
            rows = [js(f"await eval(load('mystery'))('{value}')", key='x'),
                    step('tool_result', key='x', out=BAD)]
            self.assertEqual(audit(rows)['tests'], [])

    def test_script_helpers_cannot_turn_help_or_examples_into_checks(self):
        samples = ['pytest --version', 'python -m unittest --help', 'node --test --help',
                   'Write-Host ("pytest")', "echo 'example'; print('pytest x')"]
        for c in samples:
            self.assertEqual(audit([cmd(c)])['tests'], [], c)
        setup = js("store('shell', `async(cmd) => tools.exec_command({cmd})`)")
        probe = js("await eval(load('save'))('tests/test_case.py', `example with pytest`); "
                   "await eval(load('shell'))('python -m unittest test_case.py 2>&1 | Select-Object -Last 20; "
                   "Get-Content later.py')", key='u')
        answer = step('tool_result', key='u', out=BAD.replace('\n', '\\n'), status='error')
        data = audit([step('prompt', 'fix'), setup, read(), probe, answer])
        self.assertEqual(data['tests'][0]['count'], 9)
        self.assertEqual(data['turns'][0]['lead_paths'], ['a.py'])
        self.assertTrue(data['turns'][0]['uncertain'])
        self.assertNotIn('test_case.py', str(data['tests']))

    def test_script_interpreter_parallel_and_conditional(self):
        script = cmd('python - <<\'PY\'\nimport subprocess\nsubprocess.run(["python","-m","unittest","x"])\nPY',
                     out=BAD)
        self.assertEqual(audit([script])['tests'][0]['status'], 'error')
        self.assertEqual(audit([cmd('cd repo && pytest')])['tests'][0]['status'], 'ok')
        self.assertEqual(audit([cmd('exit 1 && pytest', 'error')])['tests'], [])
        mixed = js('await Promise.all([tools.exec_command({cmd:"cat file.py"}),'
                   'tools.exec_command({cmd:"node --test"})])')
        turn = audit([mixed])['turns'][0]
        self.assertEqual(turn['ambiguous_indices'], [0])
        self.assertFalse(turn['lead_paths'])

    def test_no_false_recovery_on_missing_runner_or_count_regression(self):
        rows = [cmd('python -m unittest case', 'error', BAD)]
        for out in ('Ran 0 tests in 0.1s\nOK', 'Ran 1 test in 0.1s\nOK'):
            self.assertEqual(audit(rows+[cmd('python -m unittest case', out=out)])['recoveries'][0]['state'],
                             'unknown')
        self.assertEqual(audit([cmd('pytest', 'error', 'command not found: pytest')])
                         ['calls'][0]['failure_kind'], 'command')

    def test_byte_continuation_and_incomplete_write(self):
        rows = [read(out='Partial read (Showing bytes 0-3 of 6)\nabc'),
                read(out='Partial read (Showing bytes 3-6 of 6)\ndef')]
        self.assertEqual(audit(rows)['accesses'][-1]['reason'], 'byte_continuation')
        concurrent = [read(), step('file_write', path='a.py', key='w'), read(),
                      step('tool_result', key='w', status='ok')]
        a = audit(concurrent)['accesses'][-1]
        self.assertEqual(a['reason'], 'unknown')
        self.assertFalse(a['candidate'])

    def test_explicit_turn_id_and_continuations(self):
        rows = [step('prompt', 'Fix', turn_id='a'), read(turn_id='a'),
                step('prompt', 'Continue', turn_id='a'), read('b.py', turn_id='a'),
                cmd('pytest', turn_id='a'), read('c.py', turn_id='b'), cmd('npm test', turn_id='b')]
        a, b = audit(rows)['turns']
        self.assertEqual(a['lead_paths'], ['a.py', 'b.py'])
        self.assertEqual(b['lead_paths'], ['c.py'])
        self.assertTrue(b['fragment'])

    def test_directory_creation_is_not_a_file_change(self):
        rows = [cmd('New-Item -ItemType Directory -Path build; Get-Content readme.txt'),
                cmd('New-Item -ItemType File -Path build/file.txt')]
        data = audit(rows)
        self.assertEqual(data['turns'][0]['first_write'], 1)
        self.assertEqual(data['turns'][0]['lead_paths'], ['readme.txt'])
        self.assertNotIn('build', [f['path'] for f in data['files']])

    def test_paired_clock_union_excludes_launch_and_out_of_order_times(self):
        rows = [cmd('pytest', '', key='a'), read(key='b'), step('tool_result', key='a', status='ok'),
                step('tool_result', key='b', status='ok'), cmd('long', '', key='c'),
                step('tool_result', key='c', out='Script running with cell ID 1', status='ok'),
                cmd('reversed', '', key='d'), step('tool_result', key='d', status='ok')]
        for event, seconds in zip(rows, [0, 2, 4, 5, 6, 8, 12, 10]):
            event.ts = f'2026-01-01T00:00:{seconds:02d}.000Z'
        data = audit(rows)
        tools = [i for i in data['intervals'] if i['kind'] == 'tool']
        self.assertEqual([(x['ms'], x['basis']) for x in tools], [(4000, 'paired'), (3000, 'paired')])
        self.assertEqual(data['activity']['tool_ms'], 5000)
        self.assertEqual(data['calls'][2]['status'], 'running')

    def test_wrapped_failure_cuts_at_nine_not_forty_six(self):
        files = [read(f'{n}.py') for n in range(46)]
        call = js('const cmd = "python -m unittest discover -p test_sample.py | Select-Object -Last 10";'
                  'text(await tools.exec_command({cmd}))', key='c', status='ok')
        result = step('tool_result', key='c', status='error', out=BAD)
        for early in (True, False):
            rows = [step('prompt', 'Fix this bug')] + files[:5]
            if early:
                rows.append(step('file_write', path='main.py'))
            rows += files[5:9] + [call, result] + files[9:]
            data = audit(rows)
            self.assertNotIn('read_frontload', [x['code'] for x in data['context']['findings']])
            test, = data['tests']
            self.assertEqual((test['status'], test['runner'], test['count']), ('error', 'unittest', 9))
            turn, = data['turns']
            self.assertEqual(len(turn['lead_paths']), 5 if early else 9)
            self.assertEqual(len(turn['pretest_paths']), 9)
            self.assertEqual(turn['first_test'], rows.index(call))
            self.assertEqual(turn['first_write'], 6 if early else None)
            self.assertEqual(data['context']['metrics']['reads'], 46)

    def test_runner_result_and_subcommand_order(self):
        for output, status in ((BAD, 'error'), (GOOD, 'ok'), ('', 'unknown')):
            data = audit([cmd('cat first.py; python -m unittest x 2>&1 | Select-Object -Last 8\ncat last.py', out=output)])
            self.assertEqual(data['turns'][0]['lead_paths'], ['first.py'])
            self.assertEqual(data['tests'][0]['status'], status)
            self.assertEqual(data['tests'][0]['order'], 1)
        data = audit([cmd('pytest || true'), cmd('node --test example.js', 'running'), cmd('npm test', '')])
        self.assertEqual([x['status'] for x in data['tests']], ['unknown', 'running', 'unknown'])

    def test_echoes_comments_and_scripts_do_not_run(self):
        data = audit([step('prompt', 'Read every file and research test runners.'),
                      cmd('echo "pytest"; # python -m unittest', out=BAD),
                      cmd('cat test_results.txt', out=BAD),
                      cmd("python -c 'print(\"pytest\")'", out=BAD),
                      js('text("await tools.exec_command({cmd: \\"pytest\\"})")', out=BAD),
                      js('const example = () => tools.exec_command({cmd:"pytest"})', out=BAD),
                      cmd("python - <<'PY'\n# pytest\nprint('node --test')\nPY", out=BAD)])
        self.assertEqual(data['tests'], [])
        self.assertIsNone(data['turns'][0]['lead_paths'])

    def test_dynamic_only_with_paired_runner_evidence(self):
        data = audit([js('await tools.exec_command({cmd: build(args)})', key='d'),
                      step('tool_result', key='d', out=BAD, status='error')])
        self.assertEqual(data['tests'][0]['count'], 9)
        self.assertIsNone(data['tests'][0]['order'])
        self.assertEqual(data['tests'][0]['precision'], 'call')
        self.assertFalse(audit([js('await tools.exec_command({cmd: build(args)})')])['tests'])

    def test_compaction_parallel_and_failed_patch(self):
        data = audit([step('prompt', 'Fix'), read(), step('unknown', record_role='compacted'),
                      step('prompt', 'Background progress', notification=True),
                      cmd('pytest', branch_id='side'), read('second'),
                      js('await tools.apply_patch("*** Begin Patch\\n*** Update File: code.py\\n*** End Patch")',
                         status='error'), read('late'), step('prompt', 'Next'), read('next')])
        head, side, tail = data['turns']
        self.assertEqual(head['lead_paths'], ['a.py', 'second'])
        self.assertEqual(head['first_write'], 6)
        self.assertIsNone(head['first_test'])
        self.assertEqual(side['first_test'], 4)
        self.assertTrue(side['fragment'])
        self.assertIsNone(tail['lead_paths'])

    def test_untrusted_paths_do_not_appear_in_reads(self):
        data = audit([cmd('cat ok.py; Get-Content "$file"; cat `template`; cat )}; cat %missing%'),
                      read(')}'), read('$bad'), read('failed.py', status='error'), read('{{path}}')])
        self.assertEqual([f['path'] for f in data['files']], ['ok.py'])
        self.assertTrue(any(not a['counted'] for a in data['accesses']))

    def test_same_target_and_same_turn_required(self):
        rows = [cmd('python -m unittest me | tail', out=BAD), cmd('python -m unittest other', out=GOOD)]
        self.assertEqual(audit(rows)['recoveries'][0]['state'], 'unknown')
        check = cmd('python -m unittest me', out=GOOD)
        self.assertEqual(audit(rows + [check])['recoveries'][0]['state'], 'recovered')
        self.assertEqual(audit(rows + [step('prompt'), check])['recoveries'][0]['state'], 'unknown')
        self.assertEqual(audit(rows + rows[:1])['recoveries'][0]['state'], 'unresolved')
        self.assertEqual(audit([cmd('pytest', 'error'), cmd('pytest | tail')])['recoveries'][0]['state'], 'unknown')

    def test_replay_copies_and_unpaired_signals(self):
        rows = [cmd('pytest', '', key='c'), step('tool_result', out='1 failed', key='c', status='error')]
        data = audit(rows + rows + [step('tool_result', key='other', status='error')])
        self.assertEqual(data['tool_calls'], 1)
        self.assertEqual(data['unmatched'], [4])
        self.assertEqual(data['calls'][0]['failure_kind'], 'test')
        self.assertEqual(data['replicas'], {2: 0, 3: 1})

    def test_codex_patch_receipt_and_background_replay_are_not_new_calls(self):
        patch = step('file_write', '*** Begin Patch\n*** Update File: F:/Workspace/agent-lens-review/app.py\n*** End Patch',
                     key='p', tool='apply_patch', record_role='custom_tool_call')
        receipt = step('file_write', {'app.py': {}}, key='p', tool='apply_patch',
                       record_role='patch_apply_end', status='ok')
        notify = step('tool_result', key='a', status='ok', notification=True, task_id='worker', out='done')
        copy = step('tool_result', status='ok', notification=True, task_id='worker', out='done')
        for ending in ([], [step('tool_result', key='p', status='ok')]):
            data = audit([patch, receipt] + ending + [cmd('build', '', key='a'), notify, copy])
            self.assertEqual(data['tool_calls'], 2)
            self.assertEqual(data['calls'][0]['status'], 'ok')
            self.assertEqual(data['notifications'], 1)
            self.assertFalse(data['unmatched'])
            self.assertEqual(data['files'][0]['writes'], 1)

    def test_candidate_bytes_are_only_later_comparable_fragments(self):
        rows = [read(out='好' * 400) for _ in range(3)]
        data = audit(rows)
        self.assertEqual(sum(a['duplicate_bytes'] or 0 for a in data['accesses']), 2400)
        self.assertEqual([a['previous'] for a in data['accesses']], [None, 0, 1])
        for middle in (step('unknown', record_role='compacted'), step('prompt', 'Please recheck'),
                       cmd('pytest', 'error'), step('file_write', path='dependency.py')):
            data = audit([rows[0], middle, rows[1]])
            self.assertFalse(data['accesses'][-1]['candidate'])
            self.assertNotIn('redundant_read', [x['code'] for x in data['context']['findings']])
        for content in ('x' * 300 + '... output truncated', ''):
            self.assertEqual(audit([read(out=content), read(out=content)])['accesses'][1]['reason'], 'unknown')
        batch = step('file_read', {'paths': ['a.py', 'b.py']}, out='combined')
        self.assertFalse(any(a['candidate'] for a in audit([batch, batch])['accesses']))

    def test_only_proven_overlap_attributed(self):
        a = read(out='a\nb\nc\n', value={'StartLine': 1, 'EndLine': 3})
        b = read(out='b\nc\nd\n', value={'StartLine': 2, 'EndLine': 4})
        last = audit([a, b])['accesses'][-1]
        self.assertEqual((last['reason'], last['duplicate_bytes']), ('overlap', 4))
        mixed = audit([read(), cmd('cat a.py', out='alpha')])
        self.assertEqual(mixed['accesses'][1]['previous'], 0)
        self.assertNotEqual(mixed['accesses'][1]['reason'], 'first')
        repeated = [a for a in mixed['accesses'] if a['reason'] != 'first']
        self.assertEqual(len(repeated), mixed['reread_count'])
