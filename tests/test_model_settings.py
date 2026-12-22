"""Dashboard model settings use synthetic credentials and fake provider responses."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agent_lens.advisor import AdvisorError, LocalModel
from agent_lens.model_settings import PRESETS, Settings


class ModelSettingsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / 'profiles' / 'model.json'
        env = patch.dict(os.environ, AGENT_LENS_AI_KEY='environment-test', AGENT_LENS_AI_MODEL='pinned',
                         AGENT_LENS_AI_BASE_URL=PRESETS['local'])
        env.start()
        self.addCleanup(env.stop)
        network = patch('agent_lens.advisor.request')
        self.send = network.start()
        self.addCleanup(network.stop)
        self.initial = LocalModel()
        self.settings = Settings(self.initial, path=self.path)

    def params(self, provider='openai', **overrides):
        defaults = dict(provider=provider, base_url=PRESETS[provider], api_key='fake-test-key',
                        model='example-model', revision=self.settings.public()['revision'])
        return {**defaults, **overrides}

    def test_explicit_local_startup_override_keeps_saved_cloud_profile_intact(self):
        self.settings.handle('save', self.params())
        override = Settings(self.initial, path=self.path, load_saved=False)
        self.assertIs(override.client, self.initial)
        self.assertFalse(override.public()['cloud'])
        self.assertTrue(Settings(self.initial, path=self.path).public()['cloud'])

    def test_discover_while_pinned_and_probe_all_providers_without_saving(self):
        for provider, endpoint in {**PRESETS, 'custom': 'https://gateway.example/team/v1'}.items():
            with self.subTest(provider=provider):
                params = self.params(provider, base_url=endpoint)
                self.send.return_value = {'data': [{'id': x} for x in (
                    'team/qwen:32b', 'test.1', 'test.1', 'fake-test-key', None, '<b>invalid</b>')]}
                self.assertEqual(self.settings.handle('discover', params), {'models': ['team/qwen:32b', 'test.1']})
                self.assertEqual(self.send.call_args.args[:2], (endpoint, 'models'))
                self.assertEqual(self.send.call_args.kwargs['key'], 'fake-test-key')
                self.send.return_value = {'choices': [{'message': {'content': 'Some other short reply.'}}]}
                self.assertEqual(self.settings.handle('test', params), {'ok': True})
                host, route, body = self.send.call_args.args
                self.assertEqual((host, route), (endpoint, 'chat/completions'))
                self.assertEqual(body['messages'], [{'role': 'user', 'content': 'Reply only OK.'}])
                self.assertEqual(body['model'], 'example-model')
                self.assertEqual(body['max_completion_tokens' if provider == 'openai' else 'max_tokens'], 32)
                if provider == 'deepseek':
                    self.assertEqual(body['thinking'], {'type': 'disabled'})
                if provider == 'qwen':
                    self.assertFalse(body['enable_thinking'])
        self.assertIs(self.settings.client, self.initial)
        self.assertFalse(self.path.exists())

    def test_qwen_native_catalog_fallback_stays_on_same_host(self):
        params = self.params('qwen', base_url='https://demo.cn-beijing.maas.aliyuncs.com/compatible-mode/v1')
        self.send.side_effect = [AdvisorError('model_error'),
                                 {'output': {'models': [{'model': 'qwen-1'}], 'total': 2}},
                                 {'output': {'models': [{'model': 'qwen-2'}], 'total': 2}}]
        self.assertEqual(self.settings.handle('discover', params), {'models': ['qwen-1', 'qwen-2']})
        for call in self.send.call_args_list[1:]:
            self.assertEqual(call.args[0], 'https://demo.cn-beijing.maas.aliyuncs.com/api/v1')
            self.assertEqual(call.kwargs['key'], 'fake-test-key')
        self.send.side_effect = AdvisorError('unauthorized')
        with self.assertRaisesRegex(AdvisorError, '^unauthorized$'):
            self.settings.handle('discover', params)
        self.assertEqual(self.send.call_count, 4)

    def test_atomic_persistence_revision_and_key_removal(self):
        before = self.settings.handle('settings', {})
        params = self.params()
        saved = self.settings.handle('save', params)
        self.assertNotEqual(before['revision'], saved['revision'])
        self.assertTrue(saved['cloud'] and saved['has_key'])
        self.assertNotIn('fake-test-key', json.dumps(saved))
        self.assertNotIn('environment-test', self.path.read_text())
        if os.name == 'nt':
            self.assertNotIn('fake-test-key', self.path.read_text())
        else:
            self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(self.path.parent.stat().st_mode & 0o777, 0o700)
        for op in ('save', 'discover', 'test'):
            with self.assertRaisesRegex(AdvisorError, 'settings_changed'):
                self.settings.handle(op, params)
        changed = self.params(model='manual-model', api_key='')
        self.settings.handle('save', changed)
        self.settings = Settings(self.initial, path=self.path)
        self.assertEqual(self.settings.client.model, 'manual-model')
        self.assertEqual(self.settings.client._key, 'fake-test-key')
        with self.assertRaisesRegex(AdvisorError, 'consent_required'):
            self.settings.client.review({})
        cleared = self.settings.handle('save', self.params(clear_key=True, api_key=''))
        self.assertFalse(cleared['has_key'])
        self.assertFalse(Settings(self.initial, path=self.path).public()['has_key'])
        with self.assertRaisesRegex(AdvisorError, 'key_required'):
            self.settings.handle('test', self.params(api_key=''))
        self.send.assert_not_called()

    def test_local_endpoint_change_preserves_other_profiles_and_isolates_environment_key(self):
        local = self.settings.handle('save', self.params('local', api_key=''))
        cloud = self.settings.handle('save', self.params())
        other = LocalModel('http://127.0.0.1:4321/v1', key='new-environment-key')
        override = Settings(other, path=self.path, load_saved=False)
        self.assertEqual(len(override.public()['profiles']), 2)
        self.assertIs(override.client, other)
        for profile, key in [(local, ''), (cloud, 'fake-test-key')]:
            override.handle('activate', dict(profile_id=profile['profile_id'],
                                              revision=override.public()['revision']))
            self.assertEqual(override.client._key, key)
        self.assertNotIn('new-environment-key', self.path.read_text())
        restored = Settings(self.initial, path=self.path)
        restored.handle('activate', dict(profile_id=local['profile_id'], revision=restored.public()['revision']))
        self.assertEqual(restored.client._key, 'environment-test')
        self.send.assert_not_called()

    def test_environment_is_never_saved_or_forwarded_to_another_target(self):
        params = self.params('local', api_key='', model='')
        self.settings.handle('save', params)
        self.assertNotIn('environment-test', self.path.read_text())
        self.settings = Settings(self.initial, path=self.path)
        self.assertEqual(self.settings.client._key, 'environment-test')
        self.assertEqual(self.settings.client.model, '')
        self.send.return_value = {'data': []}
        for provider, url in [('local', 'http://127.0.0.1:9876'),
                              ('custom', 'http://[::1]:11434/bridge/v1'),
                              ('custom', PRESETS['local']),
                              ('custom', 'https://remote.example/api/v1')]:
            self.settings.handle('discover', self.params(provider, api_key='', base_url=url, model=''))
            self.assertEqual(self.send.call_args.kwargs['key'], '')
        self.settings.handle('save', self.params())
        self.settings.handle('discover', self.params('custom', api_key='', base_url=PRESETS['openai']))
        self.assertEqual(self.send.call_args.kwargs['key'], '')
        self.settings.handle('save', self.params('custom', base_url='https://remote.example/a'))
        self.settings.handle('discover', self.params('custom', api_key='', base_url='https://remote.example/b'))
        self.assertEqual(self.send.call_args.kwargs['key'], '')
        self.settings.handle('save', self.params('custom', api_key='', base_url='http://localhost:1234/team/v1'))
        self.assertFalse(self.settings.client.cloud)
        self.settings.client._request('models')
        self.assertEqual(self.send.call_args.args[0], 'http://localhost:1234/team/v1')

    def test_untrusted_addresses_and_arbitrary_payloads_never_reach_transport(self):
        for provider, base in [('openai', 'https://api.openai.com.example/v1'),
                               ('deepseek', 'https://api.deepseek.com/other'),
                               ('qwen', 'https://dashscope.aliyuncs.com:8080/compatible-mode/v1'),
                               ('local', 'http://localhost.example:11434/v1'),
                               ('local', 'https://127.0.0.1:11434/v1'),
                               ('custom', 'http://service.example/v1'),
                               ('custom', 'https://invalid..host/v1'),
                               ('custom', 'https://user:password@service.example/v1'),
                               ('custom', 'https://host/v1?api_key=secret'),
                               ('custom', 'https://host/../v1'),
                               ('custom', 'https://host:65537/v1'),
                               ('custom', 'https://host/\r\nX-Demo:1'),
                               ('custom', 'https://host/v1#fragment')]:
            with self.subTest(base=base), self.assertRaisesRegex(AdvisorError, 'invalid_endpoint'):
                self.settings.handle('test', self.params(provider, base_url=base))
        for changes in [{'model': ''}, {'model': 'unknown model'}, {'model': []}, {'api_key': '\n'},
                        {'model': 'fake-test-key'},
                        {'clear_key': 'true'}, {'messages': [{'content': 'not allowed'}]}]:
            with self.subTest(changes=changes), self.assertRaises(AdvisorError):
                self.settings.handle('test', self.params(**changes))
        self.send.assert_not_called()
        self.assertFalse(self.path.exists())

    def test_bad_responses_are_not_success_or_exposed_to_ui(self):
        for response in [None, [], {'choices': []}, {'choices': [{}]},
                         {'choices': [{'message': {'content': ''}}]}, {'error': 'private details'}]:
            self.send.return_value = response
            for op in ('test', 'discover'):
                with self.assertRaisesRegex(AdvisorError, '^invalid_response$'):
                    self.settings.handle(op, self.params())

    def test_failed_replace_never_loses_active_profile(self):
        saved = self.settings.handle('save', self.params())
        previous = self.path.read_bytes()
        with patch('os.replace', side_effect=PermissionError('private failure')):
            with self.assertRaisesRegex(AdvisorError, '^save_failed$'):
                self.settings.handle('save', self.params('deepseek'))
        self.assertEqual(self.settings.public(), saved)
        self.assertEqual(self.path.read_bytes(), previous)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_unreadable_profile_falls_back_to_startup_without_rewriting(self):
        self.path.parent.mkdir()
        self.path.write_bytes(b'not-json')
        self.assertIs(Settings(self.initial, path=self.path).client, self.initial)
        self.assertEqual(self.path.read_bytes(), b'not-json')
        self.send.assert_not_called()

    @unittest.skipUnless(os.name == 'nt', 'Windows DPAPI')
    def test_protected_key_is_bound_to_provider_and_address(self):
        self.settings.handle('save', self.params('custom', base_url='https://trusted.example/v1'))
        record = json.loads(self.path.read_text())
        record['base_url'] = 'https://changed.example/v1'
        self.path.write_text(json.dumps(record))
        self.assertIs(Settings(self.initial, path=self.path).client, self.initial)
        self.send.assert_not_called()
