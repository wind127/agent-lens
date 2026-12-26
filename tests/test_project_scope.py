import builtins
import io
import json
import os
import tempfile
import threading
import unittest
from collections import Counter
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlencode

from agent_lens.advisor import LocalModel, Reviews
from agent_lens.cli import main
from agent_lens.schema import load_events
from agent_lens.server import Handler, Sessions


class ProjectScopeTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.home = Path(directory.name).resolve()
        self.project = self.home / 'project'
        self.other = self.home / 'project-other'
        self.rules = self.project / 'AGENTS.md'
        self.filename = self.other / 'upload.jsonl'
        self.start = self.home / '.codex/sessions/rollout-a.jsonl'
        self.second = self.start.with_name('rollout-b.jsonl')
        self.start.parent.mkdir(parents=True)
        self.project.mkdir()
        self.other.mkdir()
        self.rules.write_text('- Run pytest after changes.\n', encoding='utf-8')
        (self.project / 'source.py').write_text('local = True', encoding='utf-8')
        (self.other / 'AGENTS.md').write_text('- Run unittest after changes.\n', encoding='utf-8')
        self.filename.write_text(self.trace('on-disk'), encoding='utf-8')
        self.start.write_text(self.trace('a'), encoding='utf-8')
        self.second.write_text(self.trace('b'), encoding='utf-8')

        class Dashboard(Handler):
            project = self.project
            sessions = Sessions(self.start, load_events(self.start), home=self.home)
            reviews = Reviews(LocalModel('http://127.0.0.1:11434', model='', key=''))

        self.dashboard = Dashboard
        server = ThreadingHTTPServer(('127.0.0.1', 0), Dashboard)
        self.addCleanup(server.server_close)
        self.port = server.server_port
        thread = threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        self.addCleanup(thread.join, 2)
        self.addCleanup(server.shutdown)

    def trace(self, sid):
        return ''.join(json.dumps(dict(session_id=sid, kind='file_read', tool='read_file',
                                       status='ok', path=str(path), output=sid,
                                       metadata={'cwd': str(self.other)})) + '\n'
                       for path in (self.other / 'AGENTS.md', self.project / 'source.py'))

    def request(self, route, data=None, *, expected=(), status=200, origin=None, **query):
        headers = {'Origin': origin} if origin else {}
        if isinstance(data, dict):
            headers['Content-Type'] = 'application/json'
            data = json.dumps(data).encode()
        elif data is not None:
            headers['Content-Type'] = 'application/octet-stream'
        url = '/api/' + route + '?' + urlencode(query)
        connection = HTTPConnection('127.0.0.1', self.port, timeout=5)
        with self.expect_opened(*expected):
            try:
                connection.request('GET' if data is None else 'POST', url, data, headers)
                response = connection.getresponse()
                body = response.read()
            finally:
                connection.close()
        self.assertEqual(response.status, status)
        return json.loads(body) if body else None

    @contextmanager
    def expect_opened(self, *expected):
        # Python 3.10's Path.open uses a cached accessor. Observe it directly.
        with (patch.object(Path, 'open', autospec=True, side_effect=Path.open) as paths,
              patch('builtins.open', wraps=builtins.open) as files,
              patch('os.open', wraps=os.open) as descriptors):
            yield
        opened = Counter()
        for spy in (paths, files, descriptors):
            for call in spy.call_args_list:
                name = call.args[0] if call.args else call.kwargs.get('file', call.kwargs.get('path'))
                if not isinstance(name, int):
                    path = Path(os.fsdecode(name)).resolve()
                    if path.is_relative_to(self.home):
                        opened[path] += 1
        self.assertEqual(sum(n for path, n in opened.items() if path not in expected), 0, opened)
        for path in expected:
            self.assertGreater(opened[path], 0, path)

    def test_upload_paths_and_forged_binding_cannot_choose_a_project(self):
        query = dict(name=self.filename, project=self.other, session_root=self.other,
                     key='initial', bound='1')
        for bind, bound in (({}, False), ({'bind': self.other}, False), ({'bind': '1'}, True), ({}, False)):
            with self.subTest(bind=bind):
                result = self.request('open', self.trace('uploaded').encode(),
                                      expected=(self.rules,) if bound else (), **query, **bind)
                summary = result['summary']
                self.assertEqual(summary['trace']['session_id'], 'uploaded')
                self.assertEqual(summary['project_option'], str(self.project))
                self.assertIs(summary['project_bound'], bound)
                self.assertEqual([r['path'] for r in summary['agents_md']],
                                 [str(self.rules)] if bound else [])

    def dependency_fixture(self):
        skill = self.project / 'SKILL.md'
        script = self.project / 'source.py'
        blocked = self.project / 'private.md'
        blocked.write_text('blocked specimen', encoding='utf-8')
        self.rules.write_text('Read [guide](SKILL.md) and [note](private.md).\n'
                              'Read [outside](../project-other/AGENTS.md).\n', encoding='utf-8')
        skill.write_text('Read [script](source.py).\ninternal specimen', encoding='utf-8')
        self.dashboard.dependency_files = (skill, script)
        return skill, script, blocked

    def test_dependency_cli_requires_a_bound_project_and_explicit_paths(self):
        skill, script, blocked = self.dependency_fixture()
        def run(*args):
            out = io.StringIO()
            with redirect_stdout(out), redirect_stderr(io.StringIO()):
                self.assertEqual(0, main(['analyze', str(self.start), '--json', *map(str, args)]))
            return json.loads(out.getvalue())

        for args in [('--dependency-file', skill),
                     ('--project', self.project, '--dependency-file', self.other / 'AGENTS.md'),
                     ('--project', self.rules, '--dependency-file', skill)]:
            with self.subTest(args=args), self.assertRaises(SystemExit):
                run(*args)
        with self.expect_opened(self.start, self.rules):
            only = run('--project', self.project)
        self.assertFalse(any(e['source'] == 'SKILL.md' for e in only['rule_dependencies']['edges']))
        with self.expect_opened(self.start, self.rules, skill, script):
            result = run('--project', self.project, '--dependency-file', skill.name, '--dependency-file', script)
        self.assertTrue(any(e['source'] == 'SKILL.md' and e['target'] == script.name
                            for e in result['rule_dependencies']['edges']))
        self.assertNotIn('internal specimen', json.dumps(result))
        self.assertNotIn('blocked specimen', json.dumps(result))
        self.assertIn('attribution', result)

    def test_server_startup_passes_only_its_validated_allowlist(self):
        skill, script, blocked = self.dependency_fixture()
        args = ['serve', '--no-open', '--file', str(self.start), '--dependency-file', skill.name,
                '--ai-model', 'synthetic']
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            main(args)
        # Capture startup before any browser request, with no listener or provider.
        args += ['--project', str(self.project)]
        with patch('agent_lens.server.DashboardServer') as listener, redirect_stdout(io.StringIO()):
            with self.expect_opened(self.start):
                self.assertEqual(0, main(args + ['--session-root', str(self.other)]))
            self.assertEqual([], listener.call_args.args[1].summary['rule_dependencies']['nodes'])
            equivalent = self.project / '..' / self.project.name
            with self.expect_opened(self.start, self.rules, skill):
                self.assertEqual(0, main([*args[:-1], str(equivalent), '--session-root', str(self.project)]))
            with self.expect_opened(self.start, self.rules, skill):
                self.assertEqual(0, main(args))
        handler = listener.call_args.args[1]
        self.assertEqual((skill,), handler.dependency_files)
        nodes = {n['id']: n for n in handler.summary['rule_dependencies']['nodes']}
        self.assertEqual('parsed', nodes[skill.name]['status'])
        self.assertEqual('unauthorized', nodes[script.name]['status'])
        self.assertEqual('unauthorized', nodes[blocked.name]['status'])

    def test_dependency_access_stays_bound_across_import_switch_and_batch(self):
        skill, script, blocked = self.dependency_fixture()
        allowed = (self.rules, skill, script)
        forged = {'dependency_file': str(blocked), 'dependency-file': str(self.other / 'AGENTS.md')}
        keys = {r['session_id']: r['key'] for r in self.request('sessions')}
        for bind in ('0', '1', '0'):
            bound = bind == '1'
            files = allowed if bound else ()
            upload = self.request('open', self.trace('imported').encode(), name=self.filename,
                                  expected=files, bind=bind, **forged)
            switched = self.request('session', key=keys['b'], expected=(self.second, *files), bind=bind, **forged)
            for data in (upload, switched):
                graph = data['summary']['rule_dependencies']
                self.assertEqual(bound, any(n['id'] == script.name and n['status'] == 'parsed'
                                            for n in graph['nodes']))
                self.assertNotIn('internal specimen', json.dumps(data))
        self.request('session', key='initial', expected=(self.start, *allowed), **forged)
        payload = dict(before=[dict(name='x.jsonl', body=self.trace(s)) for s in 'ab'],
                       after=[], dependency_files=[str(blocked), str(self.other / 'AGENTS.md')])
        result = self.request('cohort', payload, expected=allowed, **forged)
        self.assertNotIn('internal specimen', json.dumps(result))
        self.assertEqual(4, result['evaluation']['behavior']['before']['eligible'])
        self.assertIsNone(result['evaluation']['behavior']['after'])
        self.dashboard.dependency_files = ()
        self.request('cohort', payload, expected=(self.rules,), **forged)
        self.request('session', key=keys['b'], expected=(self.second, self.rules), bind=1, **forged)

    def test_session_binding_is_per_request_and_keys_are_not_paths(self):
        keys = {row['session_id']: row['key'] for row in self.request('sessions')}
        self.request('session', key=self.filename, bind='1', status=404)
        self.request('session', key=keys['a'], expected=(self.start, self.rules))
        for bind, bound in (({}, False), ({'bind': '1'}, True), ({}, False)):
            with self.subTest(bind=bind):
                result = self.request('session', key=keys['b'], project=self.other,
                                      expected=(self.second, self.rules) if bound else (self.second,), **bind)
                self.assertIs(result['summary']['project_bound'], bound)
                self.assertEqual(result['summary']['trace']['session_id'], 'b')

    def test_foreign_origin_cannot_trigger_binding(self):
        self.request('open', self.trace('uploaded').encode(), name=self.filename, bind='1',
                     origin='https://elsewhere.invalid', status=403)
        self.request('session', key='initial', bind='1', origin='https://elsewhere.invalid', status=403)

    def test_unbound_initial_session_requires_explicit_binding_each_time(self):
        # serve() records this state when the session root conflicts with the startup project.
        self.dashboard.sessions.initial.update(session_root=str(self.other), bound=False)
        self.request('session', key='initial', bound='1', expected=(self.start,))
        self.request('session', key='initial', bind='1', expected=(self.start, self.rules))
        self.request('session', key='initial', expected=(self.start,))

    def test_cohort_uses_only_startup_project_for_both_groups(self):
        def group(ids):
            return [dict(name=str(self.filename), body=self.trace(sid)) for sid in ids]

        data = dict(before=group('ab'), after=group('cd'), project=str(self.other),
                    after_project=str(self.other))
        report = self.request('cohort', data, expected=(self.rules,), project=self.other)
        self.assertEqual(len(report['evaluation']['pairs']), 2)
        self.dashboard.project = None
        self.request('cohort', data, project=self.other, bind='1', status=400)

    def test_retest_never_opens_a_project_or_the_named_file(self):
        opened = self.request('open', self.trace('before').encode(), name=self.filename)
        baseline = opened['summary']['context']['insights']['baseline']
        data = dict(baseline=baseline, file=dict(name=str(self.filename), body=self.trace('after')))
        result = self.request('retest', data, bind='1', project=self.other)
        self.assertEqual(result['mode'], 'rerun')

    def test_bind_cannot_supply_a_missing_startup_project(self):
        self.dashboard.project = None
        result = self.request('open', self.trace('uploaded').encode(), name=self.filename,
                              project=self.other, bind='1')
        self.assertFalse(result['summary']['project_bound'])
        self.assertIsNone(result['summary']['project_option'])
