from pathlib import Path
import unittest

from agent_lens.file_access import annotate_file_access
from agent_lens.schema import Event, load_events


def shell(command, **options):
    return Event('e', 's', '', 'shell', input={'cmd': command, **options})


def wrapped(code):
    return Event('e', 's', '', 'shell', tool='exec', input=code)


def paths(*events):
    annotate_file_access(events)
    return [p for e in events for p in e.metadata.get('read_paths', [])]


class FileAccessTests(unittest.TestCase):
    def test_codex_fixture_is_idempotent(self):
        trace = Path(__file__).parent / 'fixtures/reads-codex.jsonl'
        events = load_events(trace)
        expected = ['src/auth.py', 'README.md', 'src/auth.py', 'src/auth.py']
        self.assertEqual(paths(*events), expected)
        self.assertEqual(paths(*events), expected)
        self.assertEqual(len(events), 7)
        self.assertEqual(events[3].kind, 'shell')

    def test_multiple_reads_and_cwd(self):
        events = [
            shell('cat "a b.md" c.md; cd src && head -n 2 ../c.md', workdir='/project'),
            shell(['bash', '-lc', "sed -n '1,80p' ./a.py && grep -n 'foo' a.py"], cwd='/project/src'),
            shell(['cat', 'dir/a b.md']),
        ]
        self.assertEqual(paths(*events), ['/project/a b.md', '/project/c.md', '/project/c.md',
                                        '/project/src/a.py', '/project/src/a.py', 'dir/a b.md'])

    def test_same_command_and_disjoint_sessions(self):
        from agent_lens.analyze import analyze
        command = shell("cd .. && cat ./a.txt a.txt 2>/dev/null", workdir='/repo/src/')
        other = Event('a', 'other', '', 'tool_call', name='read_file', input={'path': '/repo/a.txt'})
        self.assertEqual(paths(command, other), ['/repo/a.txt'] * 3)
        summary = analyze([command, other])
        self.assertEqual(summary['reread_count'], 1)
        self.assertEqual(summary['reread_indices'], [0])
        self.assertEqual(summary['repeated_reads'], [{'path': '/repo/a.txt', 'count': 2}])

    def test_multi_file_tools_and_patch_paths(self):
        read = Event('a', 's', '', 'file_read', name='read_files', input={'paths': ['a.md', 'b.md']})
        write = Event('b', 's', '', 'file_write', name='apply_patch',
                      input=[{'path': 'c.md'}, {'path': 'a.md'}])
        self.assertEqual(paths(read, write), ['a.md', 'b.md'])
        self.assertEqual(write.metadata['write_paths'], ['c.md', 'a.md'])

    def test_windows_and_powershell(self):
        context = Event('c', 's', '', metadata={'record_role': 'session_meta', 'cwd': 'C:/Root'})
        steps = [
            shell(r'Get-Content -Raw -Encoding utf8 -LiteralPath ".\My Dir\Doc.md",src\a.py | Select-Object -First 10'),
            shell(r"""$p='../my dir/doc.md'; $s=Get-Content -Path $p -TotalCount 2""", workdir='src'),
            shell(r"Select-String -Path c:\root\src\a.py -Pattern 'not-a-file.txt','x'"),
            Event('e', 's', '', 'file_read', path='C:/ROOT/SRC/A.PY'),
        ]
        a, b = r'c:\root\my dir\doc.md', r'c:\root\src\a.py'
        self.assertEqual(paths(context, *steps), [a, b, a, b, b])

    def test_ignore_failed_reads_and_tool_results(self):
        call = Event('a', 's', '', 'file_read', path='missing.py', parent_id='read1')
        result = Event('b', 's', '', 'tool_result', path='other.py', parent_id='read1', output={'exit_code': 2})
        other = Event('c', 's2', '', 'file_read', path='other.py', parent_id='read1')
        failed = Event('d', 's', '', 'shell', status='error', input={'cmd': 'cat missing.py'})
        self.assertEqual(paths(call, result, other, failed), ['other.py'])
        self.assertEqual(call.metadata['read_paths'], [])

    def test_ignore_paths_that_are_merely_mentioned(self):
        events = [
            shell("echo 'cat fake.py; cat fake.py'; printf '%s' sample.py"),
            shell('git status -- foo.txt; python -c "print(\'cat source.py\')"'),
            shell('Select-String -Pattern "sample.py"; rg "fake.txt" src; Get-Content *.md'),
            shell("python - <<'PY'\ncat example.txt\nPY"),
            shell('cat "$dynamic"; cat a.txt > output.txt # cat other.txt'),
            wrapped('text("await tools.exec_command({cmd:\'cat fake.py\'})")'),
            wrapped('/* await tools.exec_command({cmd:"cat fake.py"}) */'),
            wrapped('await tools.exec_command({cmd:"cat partial" + name})'),
            shell('rg --files folder.txt'),
            Event('z', 's', '', 'prompt', input='cat fake.py'),
            Event('z', 's', '', 'file_read', tool='Glob', path='/project'),
        ]
        self.assertEqual(paths(*events), ['a.txt'])

    def test_codex_wrapped_commands(self):
        steps = [
            wrapped("""store('dir','/repo'); store('sh',`async(cmd)=>tools.exec_command({cmd,workdir:load('dir')})`)"""),
            wrapped("""await eval(load('sh'))(String.raw`Get-Content -Raw file.txt`)"""),
            wrapped("""await tools.exec_command({workdir:load('dir'),cmd:'cat file.txt'})"""),
            wrapped("""await tools.apply_patch(`*** Begin Patch
*** Update File: /repo/file.txt
+cat fake.py
*** End Patch`)"""),
        ]
        self.assertEqual(paths(*steps), ['/repo/file.txt', '/repo/file.txt'])
        self.assertEqual(steps[-1].metadata['write_paths'], ['/repo/file.txt'])
