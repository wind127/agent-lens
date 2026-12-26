"""Acceptance evidence from synthetic events and bundled example logs."""
import json
import unittest
from copy import deepcopy
from pathlib import Path

from agent_lens import acceptance
from agent_lens.acceptance import compare_acceptance
from agent_lens.preflight import inspect_run, preflight
from agent_lens.schema import Event, load_events
from agent_lens.verification import verify

EXAMPLES = Path(__file__).resolve().parents[1] / 'examples'


def finish(*ids):
    checks = [dict(id=name, passed=True) for name in ids]
    return Event('private-event', 'private-session', '', 'assistant', status='ok',
                 output='private-text', metadata=dict(task_completed=True, acceptance_checks=checks))


class ReviewEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.requirement = dict(id='private-cite', scenario='writing', criterion='private-rule',
                                artifact='private-draft', scope='private-claim')
        self.delivery = dict(artifact='private-draft', scope='private-claim', revision='v2',
                             digest='private-digest')
        self.review = dict(self.delivery, requirement_id='private-cite', source='human', passed=True)
        self.call = Event('request', 'private-session', '', 'tool_call', tool='review', parent_id='check')
        self.reply = Event('proof', 'private-session', '', 'tool_result', parent_id='check',
                           status='ok', metadata={'review': self.review})
        self.final = finish('private-cite')
        self.final.metadata['deliverables'] = [self.delivery]
        self.check = self.final.metadata['acceptance_checks'][0]
        self.check.update(source='human', evidence_ref='proof')
        self.rows = [self.call, self.reply, self.final]

    def evidence(self):
        return acceptance.review_evidence(self.rows, [self.requirement])[0]

    def test_reviews_are_ordered_by_requirement_and_redacted(self):
        more = dict(self.requirement, id='private-format')
        requirements = [more, self.requirement]
        for source in ('human', 'tool'):
            self.check['source'] = self.review['source'] = source
            original = deepcopy((self.rows, requirements))
            observed = acceptance.review_evidence(iter(self.rows), requirements)
            self.assertEqual([dict(state='unknown', reason='checklist_missing', index=None),
                              dict(state='passed', reason='review_passed', index=1)], observed)
            self.assertEqual(original, (self.rows, requirements))

    def test_skip_failure_and_absence_are_distinct(self):
        self.review['passed'] = self.check['passed'] = False
        self.assertEqual(dict(state='failed', reason='review_failed', index=1), self.evidence())
        self.review['skipped'] = True
        del self.review['passed']
        self.assertEqual(dict(state='failed', reason='review_skipped', index=1, skipped=True),
                         self.evidence())
        self.check['passed'] = True
        self.assertEqual('unknown', self.evidence()['state'])
        self.check['passed'] = False
        del self.reply.metadata['review']
        self.assertEqual(dict(state='unknown', reason='review_missing', index=None), self.evidence())

    def test_review_must_agree_with_the_checklist_and_declaration(self):
        for target, fields in (
            (self.check, dict(source='tool', passed=1, evidence_ref=[])),
            (self.review, dict(source='tool', requirement_id='other', passed=False, skipped=True,
                               artifact='other', scope='other', criterion='different')),
            (self.requirement, dict(source='tool', scope='other', artifact='other'))):
            original = target.copy()
            for key, value in fields.items():
                target[key] = value
                self.assertEqual('unknown', self.evidence()['state'], key)
                target.clear()
                target.update(original)
        self.check['source'] = self.review['source'] = 'assistant'
        self.assertEqual('unknown', self.evidence()['state'])

    def test_review_must_precede_the_only_completion_and_be_unambiguous(self):
        duplicate = Event('proof', 'private-session', '', 'prompt')
        for rows in ([self.reply, self.final], [self.call, self.final, self.reply],
                     self.rows + [duplicate], self.rows + [self.final]):
            self.assertEqual('unknown', acceptance.review_evidence(rows, [self.requirement])[0]['state'])
        for target, field, value in (
            (self.reply, 'kind', 'assistant'), (self.reply, 'status', 'error'),
            (self.reply, 'status', 'running'), (self.call, 'status', 'cancelled'),
            (self.reply, 'output', {'exit_code': 1}), (self.final, 'session_id', 'elsewhere')):
            old = getattr(target, field)
            setattr(target, field, value)
            self.assertEqual('unknown', self.evidence()['state'], (field, value))
            setattr(target, field, old)
        self.final.metadata['acceptance_checks'].append(dict(self.check, id='another'))
        self.assertEqual('unknown', self.evidence()['state'])

    def test_conflicting_review_chronology_is_unknown(self):
        self.call.ts = '2026-01-01T00:00:01Z'
        self.final.ts = '2026-01-01T00:00:03Z'
        for second in (0, 4):
            self.reply.ts = f'2026-01-01T00:00:0{second}Z'
            self.assertEqual('unknown', self.evidence()['state'])
        self.reply.ts = '2026-01-01T00:00:02Z'
        self.assertEqual('passed', self.evidence()['state'])
        declaration = Event('task', 'private-session', self.reply.ts, 'prompt')
        self.rows.insert(0, declaration)
        self.assertEqual('unknown', self.evidence()['state'])
        declaration.ts = '2026-01-01T00:00:00Z'
        self.assertEqual('passed', self.evidence()['state'])
        self.rows.insert(2, Event('next', 'private-session', '', 'prompt', input='New request'))
        self.assertEqual('unknown', self.evidence()['state'])

    def test_incomplete_or_contradictory_tool_evidence_is_unknown(self):
        for key in ('launch', 'truncated', 'notification', 'cancelled_before_dispatch'):
            self.reply.metadata[key] = True
            self.assertEqual('unknown', self.evidence()['state'], key)
            del self.reply.metadata[key]
        self.reply.status, self.reply.output = 'error', {'exit_code': 0}
        self.assertEqual('unknown', self.evidence()['state'])

    def test_stale_review(self):
        self.assertEqual('passed', self.evidence()['state'])
        self.delivery['revision'] = 'v3'
        self.assertEqual('passed', self.evidence()['state'])
        self.delivery['digest'] = 'changed-claim-or-dependency'
        self.assertEqual(dict(state='unknown', reason='review_stale', index=None), self.evidence())
        call, reply = deepcopy(self.rows[:2])
        call.id, reply.id = 'again', 'updated'
        call.parent_id = reply.parent_id = 'new-check'
        reply.metadata['review'].update(self.delivery)
        self.rows[2:2] = [call, reply]
        self.check['evidence_ref'] = reply.id
        self.assertEqual(dict(state='passed', reason='review_passed', index=3), self.evidence())

    def test_earlier_pass_cannot_mask_a_later_rejection_of_the_same_content(self):
        call, reply = deepcopy(self.rows[:2])
        call.id, reply.id = 'again', 'updated'
        call.parent_id = reply.parent_id = 'new-check'
        reply.metadata['review']['passed'] = False
        self.rows[2:2] = [call, reply]
        self.assertEqual(dict(state='unknown', reason='review_conflict', index=None), self.evidence())
        self.check.update(evidence_ref=reply.id, passed=False)
        self.assertEqual(dict(state='failed', reason='review_failed', index=3), self.evidence())

    def test_unrestricted_source_cannot_ignore_a_later_tool_rejection(self):
        call, reply = deepcopy(self.rows[:2])
        call.id, reply.id = 'tool-request', 'tool-verdict'
        call.parent_id = reply.parent_id = 'tool-check'
        reply.metadata['review'].update(source='tool', passed=False)
        self.rows[2:2] = [call, reply]
        self.assertEqual(dict(state='unknown', reason='review_conflict', index=None), self.evidence())
        self.requirement['source'] = 'human'
        self.assertEqual(dict(state='passed', reason='review_passed', index=1), self.evidence())

    def test_missing_versions_or_digests_cannot_establish_a_match(self):
        for target in (self.review, self.delivery):
            for field in ('revision', 'digest'):
                old = target.pop(field)
                self.assertEqual('unknown', self.evidence()['state'], field)
                target[field] = old
        self.review['digest'] = self.delivery['digest'] = 'unknown'
        self.assertEqual('unknown', self.evidence()['state'])
        self.review['digest'] = self.delivery['digest'] = 'same'
        self.final.metadata['deliverables'].append(dict(self.delivery, digest='ambiguous'))
        self.assertEqual('unknown', self.evidence()['state'])

    def test_stable_requirement_ids_do_not_hide_criterion_changes(self):
        original = self.requirement
        baseline = acceptance.requirement_fingerprints([original])
        self.assertEqual(1, len(baseline))
        self.assertNotIn('private', json.dumps(baseline))
        self.assertEqual(baseline.keys(), acceptance.snapshot([finish(original['id'])])['checks'].keys())
        self.assertEqual(baseline, acceptance.requirement_fingerprints([dict(reversed(original.items()))]))
        for field in ('scenario', 'artifact', 'scope', 'criterion', 'kind'):
            changed = acceptance.requirement_fingerprints([dict(original, **{field: 'different'})])
            self.assertEqual(baseline.keys(), changed.keys())
            self.assertNotEqual(baseline, changed)
        renamed = acceptance.requirement_fingerprints([dict(original, id='other')])
        self.assertNotEqual(baseline.keys(), renamed.keys())
        self.assertEqual(list(baseline.values()), list(renamed.values()))

    def test_missing_or_duplicate_requirements_cannot_establish_equivalence(self):
        item = self.requirement
        self.assertEqual({}, acceptance.requirement_fingerprints([]))
        for invalid in (None, {}, [None], [item, item], [dict(item, criterion='[redacted]')],
                        [dict(item, id=' bad')], [dict(item, scope=None)], [dict(item, artifact=[])],
                        [dict(item, scenario='')], [dict(item, tolerance=float('nan'))]):
            self.assertIsNone(acceptance.requirement_fingerprints(invalid), invalid)

    def test_pairing_requires_one_earlier_call_in_the_same_scope(self):
        call = Event('call', 's', '', 'tool_call', tool='review', parent_id='check')
        result = Event('reply', 's', '', 'tool_result', status='ok', parent_id='check')
        self.assertEqual({1: 0}, acceptance.paired_results(iter([call, result])))
        for rows in ([result, call], [call, call, result], [call, result, result],
                     [call, Event('other', 's', '', 'error', parent_id='check'), result]):
            self.assertEqual({}, acceptance.paired_results(rows))
        for field, value in (('session_id', 'other'), ('metadata', {'branch_id': 'fork'}),
                             ('parent_id', 'other'), ('kind', 'assistant'), ('tool', 'other')):
            changed = deepcopy(result)
            setattr(changed, field, value)
            self.assertEqual({}, acceptance.paired_results([call, changed]), field)
        call.metadata['turn_id'] = 'first'
        result.metadata['turn_id'] = 'next'
        self.assertEqual({}, acceptance.paired_results([call, result]))


class AcceptanceTests(unittest.TestCase):
    def test_nonzero_exit_code_blocks_review_and_completion(self):
        before = inspect_run(load_events(EXAMPLES / 'writing-before.jsonl'))[1]
        for index, code in ((-2, 1), (-3, '1'), (-1, -1)):
            with self.subTest(index=index, code=code):
                rows = load_events(EXAMPLES / 'writing-after.jsonl')
                rows[index].metadata['exit_code'] = code
                result = verify(before, inspect_run(rows)[1])
                self.assertFalse(result['verified'])
                self.assertIsNone(result['strict_reduction'])

    def test_completion_requires_a_successful_assistant_even_without_a_checklist(self):
        event = Event('final', 's', '', 'assistant', status='ok', metadata={'task_completed': True})
        self.assertTrue(acceptance.is_completion(event))
        for code in (0, '0', 1, '-1'):
            event.metadata['exit_code'] = code
            self.assertEqual(code in (0, '0'), acceptance.is_completion(event))
        del event.metadata['exit_code']
        event.kind = 'tool_result'
        self.assertFalse(acceptance.is_completion(event))
        event.kind, event.status = 'assistant', 'cancelled'
        self.assertFalse(acceptance.is_completion(event))
        event.status = 'ok'
        for value in (1, 'true', False, None):
            event.metadata['task_completed'] = value
            self.assertFalse(acceptance.is_completion(event))

    def test_later_delivery_cannot_silently_replace_reviewed_content(self):
        before = inspect_run(load_events(EXAMPLES / 'writing-before.jsonl'))[1]
        rows = load_events(EXAMPLES / 'writing-after.jsonl')
        later = dict(rows[-1].metadata['deliverables'][0], revision='v3')
        rows.append(Event('new-final', rows[-1].session_id, '2026-01-02T09:00:06Z', 'assistant',
                          status='ok', metadata={'deliverables': [later]}))
        self.assertEqual(2, verify(before, inspect_run(rows)[1])['strict_reduction'])
        later['digest'] = 'changed'
        result = verify(before, inspect_run(rows)[1])
        self.assertFalse(result['verified'])
        self.assertEqual('unknown', result['quality']['after_state'])
        self.assertIsNone(result['strict_reduction'])
        del later['digest']
        self.assertIsNone(verify(before, inspect_run(rows)[1])['strict_reduction'])

    def test_later_artifact_revision_must_cover_the_reviewed_scope(self):
        before = inspect_run(load_events(EXAMPLES / 'writing-before.jsonl'))[1]
        rows = load_events(EXAMPLES / 'writing-after.jsonl')
        original = rows[-1].metadata['deliverables'][0]
        revision = dict(artifact=original['artifact'], revision='v3')
        other = dict(revision, scope='another-section', digest='new-section')
        retained = dict(original, revision='v3')
        rows.append(Event('later', rows[-1].session_id, '', 'assistant', status='ok'))
        for updates, reduction in (
            ([revision], None), ([other], None), ([other, original], None),
            ([other, retained], 2), ([dict(revision, artifact='unrelated')], 2)):
            with self.subTest(updates=updates):
                rows[-1].metadata['deliverables'] = updates
                result = verify(before, inspect_run(rows)[1])
                self.assertEqual(reduction, result['strict_reduction'])
                self.assertEqual(reduction is not None, result['verified'])

    def test_recheck_restores_strict_reduction_only_for_the_delivered_scope(self):
        before = inspect_run(load_events(EXAMPLES / 'writing-before.jsonl'))[1]
        rows = load_events(EXAMPLES / 'writing-after.jsonl')

        def reduction():
            return verify(before, inspect_run(rows)[1])['strict_reduction']

        final = rows[-1].metadata
        item = final['deliverables'][0]
        item['revision'] = 'v3'
        self.assertEqual(2, reduction())
        del item['digest']
        self.assertIsNone(reduction())
        item['digest'] = 'updated-claim'
        self.assertIsNone(reduction())
        call, reply = deepcopy(rows[-3:-1])
        call.id, reply.id = 'request-again', 'new-proof'
        call.parent_id = reply.parent_id = 'new-check'
        call.ts, reply.ts = '2026-01-02T09:00:04.1Z', '2026-01-02T09:00:04.2Z'
        reply.metadata['review'].update(item)
        rows[-1:-1] = [call, reply]
        final['acceptance_checks'][0]['evidence_ref'] = reply.id
        self.assertEqual(2, reduction())

    def test_checklist_is_additional_to_code_evidence_and_cannot_be_swapped(self):
        def baseline(side, *names):
            rows = load_events(EXAMPLES / f'retest-{side}.jsonl')
            rows[-1].metadata['acceptance_checks'] = finish(*names).metadata['acceptance_checks']
            return inspect_run(rows)[1]
        old = baseline('before', 'private-one', 'private-two')
        current = baseline('after', 'private-two', 'private-one', 'private-three')
        self.assertNotIn('private-one', json.dumps(old))
        self.assertTrue(verify(old, current)['verified'])
        replaced = baseline('after', 'private-one', 'private-three')
        result = verify(old, replaced)
        self.assertFalse(result['comparable'])
        self.assertEqual(1, result['acceptance']['removed'])
        for value in (None, {}, {'state': 'private-name', 'checks': []},
                      {'state': 'recorded', 'checks': {'0'*64: False}}):
            current['acceptance'] = value
            result = verify(old, current)
            self.assertFalse(result['comparable'])
            self.assertEqual('invalid', result['acceptance']['after_state'])

    def test_preflight_reports_omissions_without_ids_or_claiming_test_coverage(self):
        result = preflight([EXAMPLES/'checklist-before.jsonl'], [EXAMPLES/'checklist-after.jsonl'])
        sample = result['samples'][0]
        self.assertEqual(4, sample['before']['attributed_reads'])
        self.assertEqual(1, sample['before']['candidates'])
        self.assertEqual(1, sample['acceptance']['removed'])
        self.assertEqual(1, sample['acceptance']['added'])
        self.assertNotIn('check-links', json.dumps(result))
        self.assertFalse(sample['comparable'])
        self.assertIsNone(sample['reduction'])

    def test_absence_is_unknown_even_when_task_completed(self):
        empty = finish()
        del empty.metadata['acceptance_checks']
        empty.output = '{"acceptance_checks":[{"id":"private","passed":true}]}'
        for events in ([], [empty], [Event('', 's', '', 'tool_result', metadata={'record_role': 'task_complete'})]):
            self.assertEqual('unknown', compare_acceptance(events)['state'])
            for pair in ((events, [finish('a')]), ([finish('a')], events)):
                result = compare_acceptance(*pair)
                self.assertEqual('unknown', result['state'])
                self.assertIsNone(result['retained'])
                self.assertIsNone(result['removed'])
                self.assertIsNone(result['added'])

    def test_single_log_returns_only_fixed_fields(self):
        evt = finish('private-a', 'private-b')
        evt.metadata['acceptance_checks'][0]['notes'] = 'private-notes'
        result = compare_acceptance([Event('', 's', '', 'prompt'), evt])
        self.assertEqual(dict(state='recorded', before_state='recorded', after_state='unknown',
                              before_count=2, before_failed=0, after_count=None, after_failed=None,
                              retained=None, removed=None, added=None), result)
        evt.metadata['acceptance_checks'][1]['passed'] = False
        self.assertEqual('failed', compare_acceptance([evt])['state'])

    def test_compare_by_identifier_without_returning_input_or_mutating_it(self):
        before = [finish('private-one', 'private-two')]
        after = [finish('private-two', 'private-one')]
        original = deepcopy((before, after))
        result = compare_acceptance(iter(before), iter(after))
        self.assertEqual((before, after), original)
        self.assertEqual('same', result['state'])
        self.assertEqual(2, result['retained'])
        self.assertNotIn('private', json.dumps(result))
        self.assertEqual(set(compare_acceptance([])), set(result))
        self.assertNotIn('verified', result)
        result = compare_acceptance(before, [finish('private-two', 'private-one', 'private-new')])
        self.assertEqual(('expanded', 2, 0, 1), tuple(result[k] for k in ('state','retained','removed','added')))

    def test_extra_checks_cannot_hide_omissions_or_failures(self):
        before = [finish('A', 'B')]
        for names in (('A', 'C'), ('A', 'C', 'D')):
            result = compare_acceptance(before, [finish(*names)])
            self.assertEqual(('changed', 1, 1, len(names)-1),
                             tuple(result[k] for k in ('state','retained','removed','added')))
        failed = finish('A', 'B', 'C')
        failed.metadata['acceptance_checks'][-1]['passed'] = False
        for args, counts in (((before, [failed]), (0, 1)), (([failed], [finish('A', 'B', 'C')]), (1, 0))):
            result = compare_acceptance(*args)
            self.assertEqual('failed', result['state'])
            self.assertEqual(counts, (result['before_failed'], result['after_failed']))
        failed.metadata['acceptance_checks'].pop(1)
        result = compare_acceptance(before, [failed])
        self.assertEqual(('changed', 'failed', 1, 1),
                         tuple(result[k] for k in ('state','after_state','after_failed','removed')))

    def test_requires_one_explicit_assistant_completion(self):
        extra = finish()
        del extra.metadata['acceptance_checks']
        wrong = finish('a')
        wrong.kind = 'tool_result'
        missing = finish('a')
        del missing.metadata['task_completed']
        bad = [[wrong], [missing], [missing, extra], [finish('a'), extra], [finish('a'), finish('a')]]
        for value in (False, 1, 'true', None):
            evt = finish('a')
            evt.metadata['task_completed'] = value
            bad.append([evt])
        for rows in bad:
            self.assertEqual('invalid', compare_acceptance(rows)['state'])

    def test_invalid_or_partial_list_yields_no_comparison_counts(self):
        broken = [[], None, 'x', {}, [None], [{}], [{'id': 'x'}], [{'passed': True}]]
        for value in (1, 0, 'false', None):
            broken.append([dict(id='x', passed=value)])
        for name in ('', ' ', ' x', 'x ', 'x\ny', '\u200b', 'UNKNOWN', '[redacted]', '未知', 'N/A', 1, None, []):
            broken.append([dict(id=name, passed=True)])
        for passed in (True, False):
            broken.append([dict(id='x', passed=True), dict(id='x', passed=passed)])
        for checks in broken:
            evt = finish()
            evt.metadata['acceptance_checks'] = checks
            result = compare_acceptance([finish('x')], [evt])
            self.assertEqual('invalid', result['state'], checks)
            self.assertEqual('invalid', result['after_state'])
            for field in ('after_count', 'after_failed', 'retained', 'removed', 'added'):
                self.assertIsNone(result[field])
