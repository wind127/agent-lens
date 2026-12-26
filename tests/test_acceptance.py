"""Acceptance evidence from synthetic events and bundled example logs."""
import json
import unittest
from copy import deepcopy
from pathlib import Path

from agent_lens.acceptance import compare_acceptance
from agent_lens.preflight import inspect_run, preflight
from agent_lens.schema import Event, load_events
from agent_lens.verification import verify

EXAMPLES = Path(__file__).resolve().parents[1] / 'examples'


def finish(*ids):
    checks = [dict(id=name, passed=True) for name in ids]
    return Event('private-event', 'private-session', '', 'assistant', status='ok',
                 output='private-text', metadata=dict(task_completed=True, acceptance_checks=checks))


class AcceptanceTests(unittest.TestCase):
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
