import json
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from agent_lens.analyze import analyze
from agent_lens.replay import build_replay
from agent_lens.schema import load_events
from agent_lens.server import Handler, Sessions


class SessionAPITests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        home = Path(directory.name).resolve()
        self.codex = home / '.codex/sessions'
        self.codex.mkdir(parents=True)
        self.start = self.codex / 'rollout-a.jsonl'
        self.start.write_text('{"type":"session_meta","payload":{"id":"a","originator":"Codex Desktop"}}\n'
                              '{"type":"turn_context","payload":{"model":"model-a"}}\n', encoding='utf-8')
        (home / '.codex/session_index.jsonl').write_text(
            '{"id":"a","thread_name":"Project A"}\n{"id":"b","thread_name":"Project B"}\n', encoding='utf-8')
        self.other = self.codex / 'rollout-b.jsonl'
        self.other.write_text('{"type":"session_meta","payload":{"id":"b","model":"model-b"}}\n', encoding='utf-8')
        self.claude = home / '.claude/projects/demo/c.jsonl'
        self.claude.parent.mkdir(parents=True)
        self.claude.write_text('{"type":"assistant","sessionId":"c","message":{"model":"model-c",'
                               '"content":"private answer","usage":{"input_tokens":20,"output_tokens":3}}}\n',
                               encoding='utf-8')

        class TestHandler(Handler):
            pass

        events = load_events(self.start)
        TestHandler.events = events
        TestHandler.sessions = Sessions(self.start, events, home=home)
        TestHandler.summary = analyze(events)
        TestHandler.replay = build_replay(events)
        httpd = ThreadingHTTPServer(('127.0.0.1', 0), TestHandler)
        self.addCleanup(httpd.server_close)
        self.base = f'http://127.0.0.1:{httpd.server_port}'
        thread = threading.Thread(target=httpd.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        self.addCleanup(thread.join, 2)
        self.addCleanup(httpd.shutdown)

    def get(self, route, **headers):
        with urlopen(Request(self.base + '/api/' + route, headers=headers), timeout=5) as response:
            self.assertEqual(response.headers['Cache-Control'], 'no-store')
            return json.load(response)

    def expect_error(self, route, code, **headers):
        with self.assertRaises(HTTPError) as caught:
            self.get(route, **headers)
        caught.exception.close()
        self.assertEqual(caught.exception.code, code)

    def test_switch_agent_and_session_without_changing_another_tab(self):
        entries = self.get('sessions', Origin=self.base)
        self.assertNotIn('private answer', json.dumps(entries))
        self.assertFalse(any('path' in item for item in entries))
        self.assertEqual(len({item['key'] for item in entries}), 3)
        items = {item['session_id']: item for item in entries}
        self.assertEqual(items['a']['title'], 'Project A')
        self.assertEqual(items['a']['agent'], 'Codex Desktop')
        self.assertEqual(items['a']['key'], 'initial')
        initial = self.get('summary')
        for sid in ('b', 'c', 'a'):
            result = self.get('session?' + urlencode({'key': items[sid]['key']}))
            summary = result['summary']
            trace = summary['trace']
            self.assertEqual(trace['session_id'], sid)
            self.assertEqual(trace['model'], 'model-' + sid)
            self.assertEqual(trace['source'], 'claude_code' if sid == 'c' else 'codex')
            self.assertEqual(trace['title'], items[sid]['title'])
            self.assertEqual(summary['tokens'], 23 if sid == 'c' else 0)
            self.assertEqual({e['session_id'] for e in result['replay']}, {sid})
            self.assertEqual(self.get('summary'), initial)

    def test_refresh_rereads_the_selected_file_and_drops_expired_keys(self):
        entries = {item['session_id']: item['key'] for item in self.get('sessions')}
        route = 'session?' + urlencode({'key': entries['b']})
        self.assertEqual(self.get(route)['summary']['events'], 1)
        with self.other.open('a', encoding='utf-8') as stream:
            stream.write('{"type":"event_msg","payload":{"type":"user_message","message":"new"}}\n')
        self.assertEqual(self.get(route)['summary']['events'], 2)
        self.claude.rename(self.claude.with_suffix('.bak'))
        (self.codex / 'rollout-d.jsonl').write_text('invalid json\n', encoding='utf-8')
        refreshed = {item['session_id']: item['key'] for item in self.get('sessions')}
        self.assertEqual(set(refreshed), {'a', 'b', 'd'})
        self.assertEqual(entries['b'], refreshed['b'])
        self.expect_error('session?' + urlencode({'key': entries['c']}), 404)
        self.expect_error('session?' + urlencode({'key': refreshed['d']}), 422)

    def test_arbitrary_paths_and_foreign_origins_are_rejected(self):
        self.get('sessions')
        for key in ('', 'unknown', '../rollout-b.jsonl', str(self.other)):
            self.expect_error('session?' + urlencode({'key': key}), 404)
        for route in ('sessions', 'session?key=initial', 'summary', 'replay'):
            for headers in ({'Host': 'elsewhere.invalid'}, {'Origin': 'https://elsewhere.invalid'},
                            {'Sec-Fetch-Site': 'cross-site'}):
                with self.subTest(route=route, headers=headers):
                    self.expect_error(route, 403, **headers)
