"""Only explicitly selected project files may be opened."""
import json
import stat
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from agent_lens import instructions
from agent_lens.dependencies import build_graph, validate_allowed_files


class DependencyTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / 'repo'
        self.root.mkdir()

    def write(self, name, text):
        file = self.root / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(text.encode())
        return file

    def graph(self, project, *allowed, opened=()):
        with patch.object(Path, 'open', autospec=True, side_effect=Path.open) as spy:
            result = build_graph(project, allowed)
        self.assertEqual(Counter(call.args[0] for call in spy.call_args_list), Counter(opened))
        return result

    def test_reference_is_not_access(self):
        self.write('AGENTS.md', 'Read [guide](skills/SKILL.md#start).\n'
                   'If PRIVATE_CONTEXT, read `./skills/SKILL.md`.\n')
        skill = self.write('skills/SKILL.md', 'Run `python ../tools/check.py`.\n')
        script = self.write('tools/check.py', 'raise SystemExit("PRIVATE_SCRIPT")\nopen("settings.toml")')
        config = self.write('tools/settings.toml', 'debug = false')
        extra = self.write('unrelated.md', 'Do not load.')
        project = instructions.read_instructions(self.root)
        graph = self.graph(project, script, config, extra)
        self.assertEqual([e['line'] for e in graph['edges']], [1, 2])
        self.assertEqual([e['condition'] for e in graph['edges']], [None, 'conditional'])
        self.assertEqual([e['status'] for e in graph['edges']], ['unauthorized'] * 2)
        self.assertEqual([n['id'] for n in graph['nodes']], ['AGENTS.md', 'skills/SKILL.md'])
        self.assertIsNone(graph['nodes'][1]['bytes'])
        self.assertEqual(graph, self.graph(project))
        graph = self.graph(project, skill, Path('tools/check.py'), config, extra, opened=(skill, script, config))
        self.assertFalse(graph['partial'])
        self.assertEqual([n['kind'] for n in graph['nodes']], ['rule', 'skill', 'script', 'config'])
        self.assertEqual([e['target'] for e in graph['edges']],
                         ['skills/SKILL.md'] * 2 + ['tools/check.py', 'tools/settings.toml'])
        self.assertEqual(graph['nodes'][-1]['bytes'], config.stat().st_size)
        for marker in ('PRIVATE_', self.root.as_posix(), self.root.name + '/skills'):
            self.assertNotIn(marker, json.dumps(graph))

    def test_graph_boundaries(self):
        self.write('AGENTS.md', 'Read `a.md`, `missing.md`, `../external.md`, `huge.md`.\n'
                   '[remote](https://example.invalid/private.md) `$DIR/private.md` `alias.md` `other.xyz`')
        a = self.write('a.md', '[cycle](AGENTS.md)')
        huge = self.write('huge.md', 'x' * (512 * 1024 + 1))
        outside = self.write('../external.md', 'external')
        alias = self.write('alias.md', 'alias')
        other = self.write('other.xyz', 'unknown format')
        project = instructions.read_instructions(self.root)
        original = Path.lstat

        def reparse_point(path, *args, **kwargs):
            if path == alias:
                return SimpleNamespace(st_mode=stat.S_IFREG, st_file_attributes=0x400)
            return original(path, *args, **kwargs)

        with patch.object(Path, 'lstat', reparse_point):
            graph = self.graph(project, a, self.root / 'missing.md', outside, huge, alias, other, opened=(a,))
        self.assertTrue(graph['partial'])
        self.assertCountEqual([e['status'] for e in graph['edges']],
                              ['parsed', 'missing', 'outside', 'limit', 'remote', 'dynamic',
                               'unsafe', 'unsupported', 'cycle'])
        for marker in ('example.invalid', 'private.md', 'external.md', 'alias.md'):
            self.assertNotIn(marker, json.dumps(graph))

    def test_ancestor_override(self):
        self.write('AGENTS.md', 'Run `pytest`.\nRead `guide.md`.')
        self.write('sub/AGENTS.md', 'Never run `pytest`.\nNever read `../guide.md`.')
        self.write('sub/nested/AGENTS.md', 'Run `pytest`.\nRead `../../guide.md`.')
        project = instructions.read_instructions(self.root)
        edges = self.graph(project)['edges']
        parents = [e['target'] for e in edges if e['relation'] == 'inheritance']
        self.assertEqual(parents, ['AGENTS.md', 'sub/AGENTS.md'])
        references = [e for e in edges if e['relation'] == 'reference']
        self.assertEqual([e['negative'] for e in references], [False, True, False])
        self.assertEqual([e['overrides'] for e in references],
                         [None, {'source': 'AGENTS.md', 'line': 2}, {'source': 'sub/AGENTS.md', 'line': 2}])
        checks = instructions.instruction_findings(project, lambda *a, **kw: None)
        self.assertFalse(checks['sub/nested', 'pytest'][0])

    def test_single_binding_and_unsafe_permissions(self):
        rule = self.write('AGENTS.md', 'Read `guide.md`, `credentials.json`, `CON.md`, `.env`.')
        guide = self.write('guide.md', 'ordinary')
        sensitive = self.write('credentials.json', 'private')
        env = self.write('.env', 'private')
        outside = self.write('../external.md', 'external')
        self.assertEqual(validate_allowed_files(self.root, (guide, Path('guide.md'))), (guide,))
        for root, file in ((rule, guide), (self.root, sensitive), (self.root, env),
                           (self.root, self.root), (self.root, outside), (self.root, Path('CON.md')),
                           (self.root, Path('guide.md:stream')), (self.root, Path('missing.md'))):
            with self.subTest(file=file), self.assertRaises(ValueError):
                validate_allowed_files(root, (file,))
        self.graph(instructions.read_instructions(rule), guide)
        graph = self.graph(instructions.read_instructions(self.root), guide, env, sensitive, opened=(guide,))
        self.assertEqual([e['status'] for e in graph['edges']], ['parsed', 'unsafe', 'unsafe', 'unsafe'])

    def test_file_and_byte_limits_are_shared(self):
        self.write('AGENTS.md', 'Read `a.md` and `b.md`.')
        a = self.write('a.md', 'manual')
        b = self.write('b.md', 'more')
        for key, value in (('_MAX_FILES', 2), ('_MAX_PROJECT_BYTES', (self.root / 'AGENTS.md').stat().st_size + 6)):
            with self.subTest(limit=key), patch.object(instructions, key, value):
                graph = self.graph(instructions.read_instructions(self.root), a, b, opened=(a,))
                self.assertTrue(graph['partial'])
                self.assertEqual([e['status'] for e in graph['edges']], ['parsed', 'limit'])

    def test_parent_alias_rechecked_after_startup(self):
        self.write('AGENTS.md', 'Read `docs/info.md`.')
        guide = self.write('docs/info.md', 'content')
        allowed = validate_allowed_files(self.root, (guide,))
        project = instructions.read_instructions(self.root)
        original = Path.lstat

        def directory_alias(path, *args, **kwargs):
            if path == guide.parent:
                return SimpleNamespace(st_mode=stat.S_IFDIR, st_file_attributes=0x400)
            return original(path, *args, **kwargs)

        with patch.object(Path, 'lstat', directory_alias):
            with self.assertRaises(ValueError):
                validate_allowed_files(self.root, allowed)
            with self.assertRaises(ValueError):
                validate_allowed_files(guide.parent / '..', (Path('AGENTS.md'),))
            graph = self.graph(project, *allowed)
        self.assertEqual(graph['edges'][0]['status'], 'unsafe')
        self.assertIsNone(graph['edges'][0]['target'])

    def test_dynamic_and_remote_suffixes_are_not_local_paths(self):
        self.write('AGENTS.md', 'Run `tool.py`.\nhttps://example.invalid/?file=local.md\n'
                   'Read `$(get-dir)/local.md`, `$HOME/local.md` or `docs/*.md`.')
        tool = self.write('tool.py', 'open(dir + "local.md")\nopen(f"{base}/local.md")\n'
                          'open(os.path.join(folder, "local.md"))\nprint("PRIVATE CONTENT local.md")')
        local = self.write('local.md', 'do not load')
        graph = self.graph(instructions.read_instructions(self.root), tool, local, opened=(tool,))
        self.assertIn('remote', [e['status'] for e in graph['edges']])
        self.assertIn('dynamic', [e['status'] for e in graph['edges']])
        for label in ('example.invalid', 'local.md', 'PRIVATE', 'HOME', 'get-dir'):
            self.assertNotIn(label, json.dumps(graph))

    def test_formats_and_relative_aliases(self):
        self.write('AGENTS.md', 'When editing, see [notes](prompts/review%20steps.md) and `src/app.rs`.\n'
                   'Also read `./src/../src/app.rs` and `src\\app.rs`.')
        prompt = self.write('prompts/review steps.md', '[guide](../guide.md)')
        code = self.write('src/app.rs', 'fn main() {}')
        guide = self.write('guide.md', '')
        graph = self.graph(instructions.read_instructions(self.root), prompt, code, guide,
                           opened=(prompt, code, guide))
        self.assertEqual([n['kind'] for n in graph['nodes']], ['rule', 'prompt', 'code', 'reference'])
        self.assertEqual([e['line'] for e in graph['edges'] if e['target'] == 'src/app.rs'], [1, 2, 2])
        self.assertFalse(graph['partial'])

    def test_computed_paths_nested_and_split_across_lines(self):
        self.write('AGENTS.md', 'Run `tool.py`.\nRead `docs/${FILE}`.')
        tool = self.write('tool.py', 'open(os.path.join(getroot(), "local.md"))\n'
                          'open(os.path.join(base,\n "other.md"))\n'
                          'open(Path(base) / ("third.md"))\nopen("literal.md")')
        leaves = [self.write(name, 'unrelated') for name in ('local.md', 'other.md', 'third.md')]
        literal = self.write('literal.md', 'reference')
        graph = self.graph(instructions.read_instructions(self.root), tool, literal, *leaves, opened=(tool, literal))
        dynamic = [edge for edge in graph['edges'] if edge['status'] == 'dynamic']
        self.assertEqual([edge['line'] for edge in dynamic], [2, 1, 3, 4])
        self.assertTrue(all(edge['target'] is None for edge in dynamic))
        for label in ('FILE', 'local.md', 'other.md', 'third.md'):
            self.assertNotIn(label, json.dumps(graph))

    def test_conditions_and_negations_apply_per_clause(self):
        self.write('AGENTS.md', 'Read a.md and b.md.\nRead foo.md, and if necessary bar.md.')
        self.write('sub/AGENTS.md', 'Read ../a.md; never read ../b.md.')
        edges = self.graph(instructions.read_instructions(self.root))['edges']
        refs = [e for e in edges if e['relation'] == 'reference']
        self.assertEqual([e['line'] for e in refs], [1, 1, 2, 2, 1, 1])
        self.assertEqual([e['target'] for e in refs if e['negative']], ['b.md'])
        self.assertEqual([e['target'] for e in refs if e['condition']], ['bar.md'])
        self.assertIsNone(refs[-2]['overrides'])
        self.assertEqual(refs[-1]['overrides'], {'source': 'AGENTS.md', 'line': 1})

    def test_continued_operators_and_string_transformations(self):
        self.write('AGENTS.md', 'Run `tool.py`.')
        tool = self.write('tool.py', 'open(Path(base) /\n    "fourth.md")\n'
                          'open(prefix +\n    "fifth.md")\n'
                          'open("suffix.md".replace("suffix", target))\n'
                          'open("literal.md")')
        leaves = [self.write(name, 'not a literal') for name in ('fourth.md', 'fifth.md', 'suffix.md')]
        literal = self.write('literal.md', 'reference')
        graph = self.graph(instructions.read_instructions(self.root), tool, *leaves, literal, opened=(tool, literal))
        self.assertTrue(graph['partial'])
        self.assertEqual([(e['line'], e['status'], e['target']) for e in graph['edges'] if e['source'] == 'tool.py'],
                         [(2, 'dynamic', None), (4, 'dynamic', None), (5, 'dynamic', None),
                          (6, 'parsed', 'literal.md')])

    def test_canonical_project_root_and_titled_link(self):
        self.write('AGENTS.md', 'Read [manual](docs/manual.md "Guide").')
        manual = self.write('docs/manual.md', 'reference')
        root = self.root / '..' / self.root.name
        self.assertEqual(validate_allowed_files(root, (Path('docs/manual.md'),)), (manual,))
        graph = self.graph(instructions.read_instructions(self.root), manual, opened=(manual,))
        self.assertEqual(graph['edges'][0]['target'], 'docs/manual.md')
        self.assertNotIn('Guide', json.dumps(graph))

    def test_large_reference_lists_are_bounded(self):
        self.write('AGENTS.md', 'Read `a.md`.\n' * 6 + 'Read `b.md`.')
        b = self.write('b.md', 'over budget')
        with patch('agent_lens.dependencies._MAX_EDGES', 4):
            graph = self.graph(instructions.read_instructions(self.root), b)
        self.assertTrue(graph['partial'])
        self.assertEqual(graph['limits'], ['edges'])
        self.assertEqual([e['line'] for e in graph['edges']], [1, 2, 3, 4])
        self.write('AGENTS.md', 'x' * 8193 + ' `b.md`\nRead `a.md`.')
        graph = self.graph(instructions.read_instructions(self.root), b)
        self.assertEqual(graph['limits'], ['line_length'])
        self.assertEqual([e['line'] for e in graph['edges']], [2])

    def test_absolute_local_path_and_hidden_outside_targets(self):
        guide = self.write('guide.md', 'content')
        foreign = self.write('../foreign.md', 'content')
        self.write('AGENTS.md', f'Read `{guide}`, `{foreign}` and `.ssh/id_rsa`.\n'
                   'See `personal-access-token.json`, `.env.local`, `.npmrc`, `file:///external.md`.')
        graph = self.graph(instructions.read_instructions(self.root), guide, foreign, opened=(guide,))
        self.assertEqual([n['id'] for n in graph['nodes']], ['AGENTS.md', 'guide.md'])
        self.assertEqual(graph['edges'][0]['status'], 'parsed')
        self.assertEqual(graph['edges'][1]['status'], 'outside')
        for marker in ('foreign', 'ssh', 'token', 'env', 'npmrc', 'external', self.root.as_posix()):
            self.assertNotIn(marker, json.dumps(graph))
