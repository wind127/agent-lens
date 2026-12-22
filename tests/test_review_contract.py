"""Evidence and account boundaries for the model review protocol."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agent_lens.advisor import AdvisorError, LocalModel, Reviews, evidence, prompt
from agent_lens.model_settings import PRESETS, Settings


def metadata(body):
    return json.loads(body['messages'][-1]['content'].split('\n')[1])


def reply(meta, items):
    content = dict(snapshot=meta['snapshot'], status='priorities' if items else 'insufficient', advice=items)
    return {'choices': [{'message': {'content': json.dumps(content)}}]}


class ReviewContract(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'profiles' / 'model.json'
        self.initial = LocalModel(PRESETS['local'], 'demo', key='')
        self.settings = Settings(self.initial, path=self.path)
        self.reviews = Reviews(self.initial, settings=self.settings)
        self.call = self.reviews.handle
        network = patch('agent_lens.advisor.request')
        self.send = network.start()
        self.addCleanup(network.stop)
        chain = [dict(step=n, type='file_read', session=1, call=1, read=[1], write=[], result='ok',
                      path='PRIVATE/path.md', output='SECRET') for n in range(1, 11)]
        self.report = dict(chain=chain, metrics=dict(calls=10), findings=[], omitted=0, partial=False,
                           session_status='review', project_status='not_selected')
        cards = [dict(id=f'E{i}', code='redundant_read', owner='agent', severity='medium', strength='possible',
                      turn=f'T{i}', indices=[i - 1], path='PRIVATE/path', command='PRIVATE/command',
                      title={'en': 'PRIVATE title'}, metrics={'unknown': 'PRIVATE'})
                 for i in range(1, 10)]
        cards.append(dict(id='F1', code='unresolved', owner='tool', strength='observed',
                          severity='high', indices=[9], turn='T10'))
        self.report['insights'] = dict(cards=cards, metrics={'calls': 10, 'reads': 10, 'unknown': 'PRIVATE'},
                                       turns=[dict(id=c['turn'], indices=c['indices'], metrics={'calls': 1},
                                                   cards=[c['id']]) for c in cards])

    def save(self, provider, model, key, **fields):
        return self.call('save', dict(provider=provider, model=model, api_key=key, base_url=PRESETS[provider],
                                      revision=self.settings.public()['revision'], **fields))

    def switch(self, profile, action='activate'):
        return self.call(action, dict(revision=self.settings.public()['revision'], profile_id=profile['profile_id']))

    def test_multiple_profiles_survive_restart_and_clear_independently(self):
        first = self.save('openai', 'aaa', 'first-secret', name='Work', profile_id='')
        second = self.save('openai', 'bbb', 'second-secret', name='Personal', profile_id='')
        self.save('deepseek', 'ccc', 'third-secret')
        self.settings = Settings(self.initial, path=self.path)
        self.call = Reviews(self.initial, settings=self.settings).handle
        switched = self.switch(first)
        self.assertEqual(len(switched['profiles']), 3)
        self.assertEqual(self.settings.client._key, 'first-secret')
        self.assertNotIn('secret', json.dumps(switched))
        self.save('openai', 'aaa', '', clear_key=True, profile_id=first['profile_id'])
        self.switch(second)
        self.assertEqual(self.settings.client._key, 'second-secret')
        self.assertFalse(self.switch(first)['has_key'])
        self.assertEqual(len(self.switch(second, 'remove')['profiles']), 2)
        with self.assertRaises(AdvisorError):
            self.switch(second)
        self.send.assert_not_called()

    def test_migration_and_no_implicit_key_for_another_account(self):
        self.save('openai', 'aaa', 'first-secret')
        old = json.loads(self.path.read_text())
        legacy = {k: v for k, v in old.items() if k in {'key', 'protected_key', 'provider', 'model', 'base_url'}}
        self.path.write_text(json.dumps(legacy))
        self.settings = Settings(self.initial, path=self.path)
        self.call = Reviews(self.initial, settings=self.settings).handle
        self.assertEqual(self.settings.client._key, 'first-secret')
        self.assertEqual(json.loads(self.path.read_text()), legacy)
        with self.assertRaisesRegex(AdvisorError, 'key_required'):
            self.save('openai', 'bbb', '', profile_id='')
        self.save('deepseek', 'bbb', 'second-secret')
        again = Settings(self.initial, path=self.path)
        self.assertEqual(len(again.public()['profiles']), 2)
        with self.assertRaises(AdvisorError):
            self.save('openai', 'ccc', 'third-secret', name='third-secret')
        self.send.assert_not_called()

    def test_switch_and_scope_changes_invalidate_cloud_permission(self):
        first = self.save('openai', 'aaa', 'first-secret')
        second = self.save('deepseek', 'bbb', 'second-secret')
        info = self.reviews.register(self.report)
        self.assertEqual(info['profiles'], second['profiles'])
        params = dict(ticket=info['ticket'], revision=info['revision'], lang='en', model='bbb', turn='T1')
        preview = self.call('consent', params)
        approved = dict(params, grant=preview['grant'], authorized=True)
        with self.assertRaisesRegex(AdvisorError, 'consent_required'):
            self.call('review', dict(approved, turn='T2'))
        with self.assertRaisesRegex(AdvisorError, 'consent_required'):
            self.call('review', approved)
        approved['grant'] = self.call('consent', params)['grant']
        self.switch(first)
        self.switch(second)
        with self.assertRaisesRegex(AdvisorError, 'consent_required'):
            self.call('review', dict(approved, revision=self.settings.public()['revision']))
        self.send.assert_not_called()

    def test_group_before_budget_and_scope_before_sampling(self):
        packet = evidence(self.report)
        self.assertEqual([s['id'] for s in packet['signals']], ['F1', 'E1'])
        self.assertEqual(packet['coverage']['represented'], 10)
        self.assertEqual(packet['coverage']['groups'], 2)
        self.assertEqual(packet['signals'][1]['turns'], [f'T{i}' for i in range(1, 10)])
        self.assertNotIn('PRIVATE', prompt(packet))
        self.assertIn('反例', prompt(packet, 'zh'))
        scoped = evidence(self.report, turn='T2')
        self.assertEqual([s['id'] for s in scoped['signals']], ['E2'])
        self.assertEqual(scoped['metrics']['calls'], 1)
        self.assertEqual([s['step'] for s in scoped['steps']], [2])
        with self.assertRaisesRegex(AdvisorError, 'invalid_request'):
            evidence(self.report, 'F1', turn='T2')

    def test_three_recommendations_for_non_context_cards(self):
        cards = self.report['insights']['cards']
        cards[-1].update(code='execution_failure', recovery='unresolved')
        cards.extend([dict(cards[0], id='R1', code='repeat_return', metrics={'candidate_calls': 2, 'candidate_bytes': 2400}),
                      dict(cards[1], id='D1', code='missing_evidence', owner='analyzer')])
        def suggest(endpoint, path, body, **kwargs):
            meta = metadata(body)
            items = [next(o for o in meta['options'] if o['id'] == ref) for ref in ('F1', 'D1', 'R1')]
            return reply(meta, items)
        self.send.side_effect = suggest
        result = self.initial.review(evidence(self.report), 'zh')
        a, b, c = result['advice']
        self.assertIn('报错', a['change'])
        self.assertIn('开发者', b['change'])
        self.assertEqual((c['metric_value'], c['unit']), (2, '次候选调用'))
        self.assertIn('2,400', c['impact'])
        self.assertIn('无法', c['impact'])
        self.assertIn('无法', a['impact'])
        self.assertIn('无法', b['impact'])
        self.assertIn('复用', c['change'])
        self.assertNotIn('PRIVATE', json.dumps(self.send.call_args.args))
        self.assertEqual(result['rejected'], 0)
        self.send.assert_called_once()

    def test_recovery_and_unsupported_counterexamples_cannot_be_ranked_as_waste(self):
        cards = self.report['insights']['cards']
        cards[-1].update(code='execution_failure', recovery='recovered')
        cards.append(dict(cards[-1], id='E10', code='failed_retry', recovery='unknown'))
        request = prompt(evidence(self.report, 'E10'), structured=True)
        self.assertIn('recovered', request)
        self.assertEqual(json.loads(request.splitlines()[1])['options'], [])

    def test_full_coverage_and_focused_reference_outside_group_budget(self):
        findings = [dict(id=f'E{n}', code='failed_retry', indices=[], sessions=[1, 2], count=2)
                    for n in range(1, 17)]
        self.report.pop('insights')
        self.report.update(findings=findings, cohort=dict(sessions=2, matched=2, delta=None))
        packet = evidence(self.report)
        self.assertEqual(packet['coverage']['findings'], 16)
        self.assertEqual(packet['coverage']['selected'], 12)
        self.assertEqual(packet['coverage']['omitted'], 4)
        self.assertEqual(packet['signals'][0]['counterexamples'], [])
        self.assertTrue(packet['coverage']['reason']['zh'])
        focus = evidence(self.report, 'E16')
        self.assertEqual([f['id'] for f in focus['signals']], ['E16'])
        self.assertEqual(focus['coverage']['omitted'], 15)
        self.send.side_effect = lambda endpoint, path, body, **kw: reply(metadata(body), metadata(body)['options'][:1])
        answer = self.initial.review(focus)['advice'][0]
        self.assertIn('2 of 2', answer['impact'])
        self.assertIn('savings', answer['impact'])

    def test_untrusted_values_never_become_model_vocabulary(self):
        self.report.update(project_status='PRIVATE', session_status='PRIVATE')
        self.report['chain'][0].update(type='PRIVATE', result='PRIVATE', read=['PRIVATE'])
        self.report['insights']['cards'][0].update(code='PRIVATE', severity='PRIVATE', owner='PRIVATE')
        self.report['insights']['cards'][1].update(id='PRIVATE')
        self.assertNotIn('PRIVATE', prompt(evidence(self.report), structured=True))

    def test_cloud_body_is_immutable_and_cannot_be_replayed(self):
        self.save('openai', 'aaa', 'first-secret')
        info = self.reviews.register(self.report)
        params = dict(ticket=info['ticket'], revision=info['revision'], lang='en', model='aaa')
        preview = self.call('consent', params)
        approved = dict(params, authorized=True, grant=preview['grant'])
        meta = metadata(preview['body'])
        preview['body']['messages'][0]['content'] = 'PRIVATE'
        self.send.return_value = reply(meta, meta['options'][:1])
        self.call('review', approved)
        self.assertNotIn('PRIVATE', json.dumps(self.send.call_args.args))
        with self.assertRaisesRegex(AdvisorError, 'consent_required'):
            self.call('review', approved)
        self.send.assert_called_once()

    def test_valid_subset_only_and_no_model_text_or_stale_references(self):
        packet = evidence(self.report)
        seen = []
        def mixed(endpoint, path, body, **kwargs):
            meta = metadata(body)
            seen.append(meta)
            good = meta['options'][0]
            return reply(meta, [good, dict(good, change='save $100 on PRIVATE.txt'),
                                dict(meta['options'][-1], metric_id='M999')])
        self.send.side_effect = mixed
        review = self.initial.review(packet)
        self.assertEqual(self.send.call_count, 1)
        self.assertEqual(len(review['advice']), 1)
        self.assertEqual(review['rejected'], 2)
        self.assertNotIn('PRIVATE', json.dumps(review))
        for key in ('reason', 'condition', 'exception', 'change', 'verify', 'metric_id', 'quality'):
            self.assertTrue(review['advice'][0][key])
        self.send.side_effect = None
        self.send.return_value = reply(seen[0], [seen[0]['options'][0]])
        with self.assertRaisesRegex(AdvisorError, 'invalid_response'):
            self.initial.review(packet)
        with self.assertRaisesRegex(AdvisorError, 'invalid_response'):
            self.initial.review(evidence(self.report))
        self.send.side_effect = lambda endpoint, path, body, **kw: reply(metadata(body), [])
        self.assertEqual(self.initial.review(packet)['advice'], [])

    def test_local_no_repair_or_ranking_retry(self):
        self.send.side_effect = AdvisorError('unsupported_format')
        with self.assertRaisesRegex(AdvisorError, 'unsupported_format'):
            self.initial.review(evidence(self.report))
        self.send.assert_called_once()
