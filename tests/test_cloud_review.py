"""The only cloud analysis payload is the one explicitly approved for this snapshot."""
import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from agent_lens.advisor import AdvisorError, LocalModel, Reviews
from agent_lens.analyze import analyze
from agent_lens.context import diagnose
from agent_lens.instructions import read_instructions, rule_samples
from agent_lens.model_settings import PRESETS, Settings
from agent_lens.preflight import inspect_run
from agent_lens.schema import Event, load_events


class CloudReviewTests(unittest.TestCase):
    def test_local_scenario_and_dependency_evidence_stays_out_of_model_requests(self):
        root = Path(__file__).resolve().parents[1] / 'examples'
        rows = load_events(root / 'writing-before.jsonl')
        spec = rows[0].metadata['evaluation']
        spec['input_revision'] = 'REVISION_PRIVATE'
        spec['requirements'][0].update(criterion='CRITERION_PRIVATE', id='CHECK_PRIVATE')
        rows[-2].metadata['review']['requirement_id'] = 'CHECK_PRIVATE'
        rows[-1].metadata['acceptance_checks'][0]['id'] = 'CHECK_PRIVATE'
        for event in rows[1:5]:
            event.path = 'PATH_PRIVATE/SKILL.md'
        with tempfile.TemporaryDirectory() as temp:
            project = Path(temp)
            (project / 'AGENTS.md').write_text('Read [RULE_PRIVATE](PATH_PRIVATE/SKILL.md).', encoding='utf8')
            summary = analyze(rows, project, include_context=True)
            self.assertIn('PATH_PRIVATE', json.dumps(summary['rule_dependencies']))
            self.report = summary['context']
            self.assertEqual(self.report['insights']['quality']['state'], 'passed')
            params = self.snapshot()
            local = self.call('prompt', params)
            preview = self.call('consent', params)
            self.send.assert_not_called()
            self.call('review', dict(params, grant=preview['grant'], authorized=True))
            self.send.assert_called_once()
            body = self.send.call_args.args[2]
            self.assertEqual(preview['body'], body)
            public, _ = inspect_run(rows)
            self.assertEqual(public['scenarios'], ['writing'])
            for packet in (public, local, preview, body):
                self.assertNotIn('PRIVATE', json.dumps(packet))

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        (root / 'AGENTS.md').write_text('Read every file in the project for RULE_PRIVATE.', encoding='utf8')
        scan = read_instructions(root)
        self.samples = rule_samples(scan)
        self.assertTrue(self.samples)
        events = [Event('generic', 'SESSION_PRIVATE', '', 'prompt', input='PROMPT_PRIVATE')]
        events.extend(Event('generic', 'SESSION_PRIVATE', '', 'file_read', path='PATH_PRIVATE/a.txt',
                            input={'filter': 'ARG_PRIVATE'}, tool='TOOL_PRIVATE', output='OUTPUT_PRIVATE')
                      for _ in range(2))
        self.report = diagnose(events, scan)
        self.report['metrics']['future_path'] = 'METRIC_PRIVATE'
        initial = LocalModel(PRESETS['local'], 'example', key='')
        self.settings = Settings(initial, path=root / 'config' / 'model.json')
        self.reviews = Reviews(initial, settings=self.settings, capacity=2)
        self.call = self.reviews.handle
        self.save('openai')
        self.params = self.snapshot()
        network = patch('agent_lens.advisor.request')
        self.send = network.start()
        self.addCleanup(network.stop)
        def respond(endpoint, path, body, **kwargs):
            meta = json.loads(body['messages'][-1]['content'].split('\n')[1])
            answer = dict(snapshot=meta['snapshot'], status='priorities', advice=[meta['options'][0]])
            return {'choices': [{'message': {'content': json.dumps(answer)}}]}
        self.send.side_effect = respond

    def save(self, provider):
        return self.call('save', dict(provider=provider, base_url=PRESETS[provider] or 'https://gateway.example/api',
                                      model='example', api_key='KEY_PRIVATE',
                                      revision=self.call('settings', {})['revision']))

    def snapshot(self):
        info = self.reviews.register(self.report, self.samples)
        self.assertTrue(info['cloud'])
        return dict(ticket=info['ticket'], revision=info['revision'], lang='zh', model=info['model'])

    def test_all_cloud_providers_send_one_exact_redacted_body(self):
        for provider in ('openai', 'deepseek', 'qwen', 'custom'):
            profile = self.save(provider)
            params = self.snapshot()
            self.send.reset_mock()
            preview = self.call('consent', params)
            self.send.assert_not_called()
            self.assertNotIn('PRIVATE', json.dumps(preview))
            self.assertIn('E1', json.dumps(preview))
            self.assertEqual(preview['provider'], provider)
            self.assertEqual(preview['endpoint'], profile['base_url'])
            answer = self.call('review', dict(params, grant=preview['grant'], authorized=True))
            self.assertEqual(answer['included_rules'], 0)
            self.assertEqual(answer['coverage'], preview['coverage'])
            self.assertEqual(answer['rejected'], 0)
            self.send.assert_called_once_with(preview['endpoint'], 'chat/completions', preview['body'],
                                              key='KEY_PRIVATE')

    def test_missing_consent_changed_scope_and_excerpt_injection_fail_closed(self):
        params = self.params
        grant = self.call('consent', params)['grant']
        approved = dict(params, grant=grant, authorized=True)
        for payload in (params, dict(params, grant=grant), dict(approved, authorized=1),
                        dict(approved, model='other'), dict(approved, lang='en'),
                        dict(approved, ticket=self.snapshot()['ticket']), dict(approved, focus='E1'),
                        dict(approved, rules_key='bad'), dict(approved, body={'prompt': 'injected'})):
            with self.assertRaises(AdvisorError):
                self.call('review', payload)
        with self.assertRaises(AdvisorError):
            self.call('preview', params)
        self.assertNotIn('PRIVATE', self.call('prompt', params)['prompt'])
        self.send.assert_not_called()

    def test_cancel_expiry_config_change_and_eviction(self):
        def approve():
            return dict(self.params, grant=self.call('consent', self.params)['grant'], authorized=True)

        canceled = approve()
        self.call('cancel', dict(self.params, grant=canceled['grant']))
        with self.assertRaisesRegex(AdvisorError, 'consent_required'):
            self.call('review', canceled)
        stale = approve()
        with patch('agent_lens.advisor.time.monotonic', return_value=float('inf')):
            with self.assertRaisesRegex(AdvisorError, 'consent_required'):
                self.call('review', stale)
        self.save('deepseek')
        with self.assertRaisesRegex(AdvisorError, 'settings_changed'):
            self.call('review', stale)
        self.params = self.snapshot()
        evicted = approve()
        self.snapshot()
        self.snapshot()
        with self.assertRaisesRegex(AdvisorError, 'expired'):
            self.call('review', evicted)
        self.send.assert_not_called()

    def test_concurrent_duplicate_approval_is_consumed_once(self):
        approved = dict(self.params, grant=self.call('consent', self.params)['grant'], authorized=True)

        def submit(_):
            try:
                self.call('review', approved)
                return 'ok'
            except AdvisorError as error:
                return str(error)

        with ThreadPoolExecutor(max_workers=4) as pool:
            outcomes = list(pool.map(submit, range(4)))
        self.assertCountEqual(outcomes, ['ok'] + ['consent_required'] * 3)
        self.send.assert_called_once()

    def test_failure_never_retries_or_reuses_approval(self):
        approved = dict(self.params, grant=self.call('consent', self.params)['grant'], authorized=True)
        self.send.side_effect = AdvisorError('unsupported_format')
        with self.assertRaisesRegex(AdvisorError, 'unsupported_format'):
            self.call('review', approved)
        with self.assertRaisesRegex(AdvisorError, 'consent_required'):
            self.call('review', approved)
        self.send.assert_called_once()
