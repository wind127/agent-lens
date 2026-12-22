"""AI requests must be intentional, local, and traceable to the right snapshot."""
import contextlib
import io
import json
import os
import tempfile
import threading
import unittest
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from agent_lens.advisor import AdvisorError, LocalModel, Reviews, evidence, prompt
from agent_lens.analyze import analyze
from agent_lens.cli import main
from agent_lens.context import diagnose
from agent_lens.instructions import read_instructions, rule_samples
from agent_lens.schema import Event
from agent_lens.server import Handler


def reply(ref='E1', **overrides):
    def respond(body):
        meta = json.loads(body['messages'][-1]['content'].split('\n')[1])
        item = next((x for x in meta['options'] if x['id'] == ref), {'id': ref})
        result = dict(snapshot=meta['snapshot'], status='priorities', advice=[{**item, **overrides}])
        return {'choices': [{'message': {'content': json.dumps(result)}}]}
    return respond


class Chat(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        data = json.loads(self.rfile.read(int(self.headers['Content-Length']))) if self.command == 'POST' else None
        self.server.calls.append((self.path, data, self.headers.get('Authorization')))
        status, answer = self.server.responses.pop(0)
        if callable(answer):
            answer = answer(data)
        self.send_response(status)
        self.end_headers()
        self.wfile.write(json.dumps(answer).encode())

    do_POST = do_GET


class ModelReview(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, AGENT_LENS_AI_MODEL='', AGENT_LENS_AI_KEY='fake-auth-private',
                         AGENT_LENS_AI_BASE_URL='')
        env.start()
        self.addCleanup(env.stop)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.rules = self.root / 'AGENTS.md'
        self.rules.write_text('# Test\n- Read every file in the project for RULE_PRIVATE.\n'
                              '- Keep UNRELATED_PRIVATE settings unchanged.\n', encoding='utf-8')
        self.scan = read_instructions(self.root)
        self.events = [Event('generic', 'SESSION_PRIVATE', '', 'prompt', input='PROMPT_PRIVATE')]
        self.events.extend(Event('generic', 'SESSION_PRIVATE', '', 'file_read', path='PATH_PRIVATE/a.txt',
                                 input={'filter': 'ARG_PRIVATE'}, tool='TOOL_PRIVATE', output='OUTPUT_PRIVATE')
                           for _ in range(2))
        self.review = diagnose(self.events, self.scan)
        self.packet = evidence(self.review)
        self.chat = self.start_server(Chat)
        self.chat.calls, self.chat.responses = [], []
        self.endpoint = f'http://127.0.0.1:{self.chat.server_port}/v1'
        self.model = LocalModel(self.endpoint)

    def start_server(self, handler):
        server = ThreadingHTTPServer(('127.0.0.1', 0), handler)
        thread = threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join, 2)
        self.addCleanup(server.shutdown)
        return server

    def assert_private(self, data):
        value = json.dumps(data, ensure_ascii=False)
        self.assertNotIn('PRIVATE', value)
        self.assertNotIn('fake-auth-private', value)
        self.assertNotIn(self.root.name, value)

    def test_only_anonymous_categories_leave_the_process_by_default(self):
        self.assert_private(self.packet)
        self.assert_private(prompt(self.packet, 'zh'))
        self.assertIn('R1:2', prompt(self.packet))
        self.assertIn('#2 S1 C1 file_read', prompt(self.packet))
        self.assertEqual(self.packet['steps'][0]['read'], self.packet['steps'][1]['read'])
        reviews = Reviews(self.model)
        params = reviews.register(self.review, rule_samples(self.scan))
        self.assert_private(params)
        data = dict(ticket=params['ticket'], lang='zh')
        self.assert_private(reviews.handle('prompt', data))
        self.assertEqual(self.chat.calls, [])
        with self.assertRaisesRegex(AdvisorError, 'unknown_model'):
            reviews.handle('review', dict(data, model='other'))
        self.chat.responses.extend([(200, {'data': [{'id': 'qwen:local'}, {'id': '<script>'}, {}]}),
                                    (200, reply())])
        self.assertEqual(reviews.handle('models', data), {'models': ['qwen:local']})
        result = reviews.handle('review', dict(data, model='qwen:local'))
        self.assertEqual(result['included_rules'], 0)
        self.assertEqual(result['advice'][0]['id'], 'E1')
        paths, bodies, auth = zip(*self.chat.calls)
        self.assertEqual(paths, ('/v1/models', '/v1/chat/completions'))
        self.assertEqual(auth, ('Bearer fake-auth-private',) * 2)
        self.assert_private(bodies)
        self.assertIn('简体中文', bodies[1]['messages'][-1]['content'])
        self.assertEqual(bodies[1]['response_format']['type'], 'json_schema')
        self.assertIn('E2', bodies[1]['messages'][-1]['content'])
        self.assertEqual(result['coverage']['selected'], 2)

    def test_preview_opt_in_is_bound_to_exact_snapshot_and_never_changes_copy(self):
        reviews = Reviews(LocalModel(self.endpoint, 'local'), capacity=2)
        samples = rule_samples(self.scan)
        def snapshot():
            return {'ticket': reviews.register(self.review, samples)['ticket'], 'lang': 'en'}
        first, second = snapshot(), snapshot()
        preview = reviews.handle('preview', first)
        key = preview['rules_key']
        self.assertEqual(preview['samples'], samples)
        self.rules.write_text('Modified after the preview.', encoding='utf-8')
        for op, request in [('review', dict(second, rules_key=key)), ('prompt', dict(first, rules_key=key)),
                            ('review', dict(first, rules_key='invented'))]:
            with self.assertRaisesRegex(AdvisorError, 'invalid_request'):
                reviews.handle(op, request)
        self.assertEqual(self.chat.calls, [])
        self.chat.responses.extend([(200, reply('R1:2')), (200, reply('E1'))])
        result = reviews.handle('review', dict(first, rules_key=key))
        self.assertEqual(result['included_rules'], 2)
        self.assertEqual(result['advice'][0]['rule'], {'file': 'AGENTS.md', 'line': 2})
        text = self.chat.calls[0][1]['messages'][-1]['content']
        self.assertIn('RULE_PRIVATE', text)
        self.assertNotIn('Modified after', text)
        self.assertNotIn('PATH_PRIVATE', text)
        self.assertNotIn('OUTPUT_PRIVATE', text)
        self.assert_private(reviews.handle('prompt', first))
        reviews.handle('review', first)
        self.assert_private(self.chat.calls[-1][1])
        snapshot()
        with self.assertRaisesRegex(AdvisorError, 'expired'):
            reviews.handle('preview', first)

    def test_untrusted_or_ambiguous_model_replies_are_not_displayed(self):
        client = LocalModel(self.endpoint, 'local')
        self.chat.responses.append((200, reply('E999')))
        with self.assertRaisesRegex(AdvisorError, 'invalid_response'):
            client.review(self.packet)
        self.assertEqual(len(self.chat.calls), 1)
        self.packet = evidence(self.review, 'E1')
        for value in [reply('E999'), reply('R1:2'), reply(change='Same result twice.'),
                      reply(reason='…'), reply(verify=' '), reply(reason='a'*601), [],
                      {'choices': []}, {'choices': [{'message': {'content': 'not json'}}]},
                      {'choices': ['a' * 66000]}]:
            self.chat.responses.append((200, value))
            with self.assertRaisesRegex(AdvisorError, 'invalid_response'):
                client.review(self.packet)
        self.chat.responses.extend([(422, {'error': 'unsupported schema'}), (200, reply())])
        with self.assertRaisesRegex(AdvisorError, 'unsupported_format'):
            client.review(self.packet)
        self.assertEqual(len(self.chat.responses), 1, 'No unapproved repair request')
        self.assertEqual(client.review(self.packet)['advice'][0]['id'], 'E1')
        self.assertEqual(self.chat.calls[-1][1]['response_format']['type'], 'json_schema')
        self.chat.responses.append((302, {'error': 'PRIVATE'}))
        with self.assertRaisesRegex(AdvisorError, '^model_error$'):
            client.review(self.packet)

    def test_no_remote_hosts_ambient_credentials_or_empty_inferences(self):
        for url in ('https://127.0.0.1:8888', 'http://127.0.0.1:80/v1?x=1', 'http://u:p@localhost:80',
                    'http://localhost.example:80', 'http://example.com:11434', 'http://127.0.0.1:80/api'):
            with self.assertRaises(ValueError):
                LocalModel(url)
        self.assertEqual(LocalModel('http://localhost:1234').host, '127.0.0.1')
        client = LocalModel(self.endpoint, 'local')
        with self.assertRaisesRegex(AdvisorError, 'no_evidence'):
            client.review(evidence(diagnose([])))
        with self.assertRaisesRegex(AdvisorError, 'unknown_model'):
            client.review(self.packet, model='not-configured')
        with client._busy, self.assertRaisesRegex(AdvisorError, 'busy'):
            client.review(self.packet)
        self.assertEqual(self.chat.calls, [])

    def test_http_ticket_validation_origin_and_uploaded_snapshot(self):
        class Dashboard(Handler):
            pass
        Dashboard.summary = analyze(self.events, self.scan, include_context=True)
        Dashboard.samples = rule_samples(self.scan)
        Dashboard.reviews = Reviews(self.model)
        http = self.start_server(Dashboard)

        def request(endpoint, body=None, headers=None):
            with contextlib.closing(HTTPConnection('127.0.0.1', http.server_port, timeout=4)) as conn:
                data = json.dumps(body) if body is not None else None
                conn.request('GET' if body is None else 'POST', '/api/' + endpoint, data,
                             {'Content-Type': 'application/json', **(headers or {})})
                response = conn.getresponse()
                raw = response.read()
                return response.status, json.loads(raw) if raw else None

        code, summary = request('summary')
        self.assertEqual(code, 200)
        self.assertNotIn('UNRELATED_PRIVATE', json.dumps(summary))
        data = {'ticket': summary['ai']['ticket'], 'lang': 'en'}
        for bad, headers, expected in [
            (data, {'Origin': 'https://outside.invalid'}, 403),
            (data, {'Sec-Fetch-Site': 'same-site'}, 403), (data, {'Host': 'invalid'}, 403),
            (data, {'Content-Type': 'text/plain'}, 415), (dict(data, ticket='X'*2200), {}, 413),
            (dict(data, endpoint=self.endpoint), {}, 400), (dict(data, lang='fr'), {}, 400),
            (dict(data, ticket='old'), {}, 410), (dict(data, model='not-listed'), {}, 400),
            (dict(data, focus='E999'), {}, 400)
        ]:
            self.assertEqual(request('ai/review', bad, headers)[0], expected)
        self.assertEqual(request('ai/preview', data)[0], 200)
        status, upload = request('open?name=uploaded.jsonl',
                                 {'kind': 'shell', 'tool': 'Bash', 'input': {'cmd': 'echo USER_PRIVATE'}},
                                 {'Content-Type': 'application/octet-stream'})
        self.assertEqual(status, 200)
        other = dict(data, ticket=upload['summary']['ai']['ticket'])
        self.assertNotEqual(data, other)
        before = request('ai/prompt', data)[1]
        after = request('ai/prompt', other)[1]
        self.assertNotEqual(before, after)
        self.assert_private([before, after])
        self.assertEqual(self.chat.calls, [])

    def test_cli_project_only_prompt_and_model_failure_keep_evidence(self):
        args = ['diagnose', '--project', str(self.root), '--lang', 'zh']
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(main(args + ['--prompt']), 0)
        self.assert_private(output.getvalue())
        self.assertIn('规则要求大范围读取', output.getvalue())
        self.chat.responses.append((500, {'detail': 'PRIVATE'}))
        with contextlib.redirect_stdout(io.StringIO()) as output, contextlib.redirect_stderr(io.StringIO()) as err:
            code = main(args + ['--ai-model', 'local', '--ai-base-url', self.endpoint, '--json'])
        self.assertEqual(code, 1)
        result = json.loads(output.getvalue())
        self.assertEqual(result['ai_error'], 'model_error')
        self.assertEqual(result['issues'], 1)
        self.assert_private(err.getvalue())

    def test_focus_keeps_only_the_chosen_signal_and_validates_citations(self):
        selected = evidence(self.review, 'E2')
        self.assertEqual([f['id'] for f in selected['signals']], ['E2'])
        self.assertIn('E2', prompt(selected))
        self.assertNotIn('E1 ', prompt(selected))
        model = LocalModel(self.endpoint, 'local')
        self.chat.responses.extend([(200, reply('E1')), (200, reply('E2'))])
        with self.assertRaisesRegex(AdvisorError, 'invalid_response'):
            model.review(selected)
        self.assertEqual(model.review(selected)['advice'][0]['id'], 'E2')
        with self.assertRaisesRegex(AdvisorError, 'invalid_request'):
            evidence(self.review, 'E400')
