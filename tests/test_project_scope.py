import builtins
import json
import os
import tempfile
import threading
import unittest
from collections import Counter
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlencode

from agent_lens.advisor import LocalModel, Reviews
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
        # Python 3.10's Path.open uses a cached accessor. Observe it directly.
        with (patch.object(Path, 'open', autospec=True, side_effect=Path.open) as paths,
              patch('builtins.open', wraps=builtins.open) as files,
              patch('os.open', wraps=os.open) as descriptors):
            try:
                connection.request('GET' if data is None else 'POST', url, data, headers)
                response = connection.getresponse()
                body = response.read()
            finally:
                connection.close()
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
        self.assertEqual(response.status, status)
        return json.loads(body) if body else None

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
