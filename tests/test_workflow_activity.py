"""Synthetic evidence for repeated work and returned deliveries."""
import json
import unittest
from copy import deepcopy

from agent_lens.schema import Event
from agent_lens.workflow_activity import activity_metric, valid_search


SPEC = dict(input_revision='private-data',
            requirements=[dict(scenario='office', template='private-template')])
COMPUTE = dict(input_revision='private-data', logic='private-sum', parameters='group',
               environment='local', purpose='normal', valid=True)
SEARCH = dict(database='private-db', topic='topic', filters='articles', window='2020-2024',
              cutoff='2025-01', query='Alpha AND beta', page=1, purpose='normal', valid=True, results=0)
RETURN = dict(batch_id='private-batch', template='private-template', reason='private-field', kind='return')


def trace(field, *records):
    events = [Event('start', 'private', '', 'prompt')]
    for i, row in enumerate(records):
        key = str(i)
        events.append(Event('call-' + key, 'private', '', 'tool_call', parent_id=key))
        events.append(Event('result-' + key, 'private', '', 'tool_result', parent_id=key,
                            status='ok', metadata={field: row.copy()}))
    events.append(Event('finish', 'private', '', 'assistant',
                        metadata=dict(task_completed=True, redelivery_log_complete=True)))
    return events


class WorkflowActivityTests(unittest.TestCase):
    def test_compute_identity_and_exclusions(self):
        rows = [COMPUTE, COMPUTE]
        rows.extend(dict(COMPUTE, **{key: 'different'}) for key in ('logic', 'parameters', 'environment'))
        rows.extend(dict(COMPUTE, purpose=p) for p in ('review', 'reproduce', 'sample'))
        events = trace('computation', *rows)
        original = deepcopy(events)
        row = activity_metric('analysis', SPEC, events)
        self.assertEqual((1, 'call', 'lower'), (row['value'], row['unit'], row['direction']))
        self.assertEqual((8, 8), (row['observed'], row['required']))
        self.assertEqual(list(range(2, 17, 2)), row['indices'])
        self.assertNotIn('private', json.dumps(row))
        self.assertEqual(original, events)

    def test_existing_result_must_be_available_when_the_next_call_starts(self):
        concurrent = trace('computation', COMPUTE, COMPUTE)
        concurrent[2], concurrent[3] = concurrent[3], concurrent[2]
        self.assertEqual(0, activity_metric('analysis', SPEC, concurrent)['value'])
        extra = dict(COMPUTE, database='other')
        self.assertEqual(1, activity_metric('analysis', SPEC, trace('computation', extra, COMPUTE))['value'])

    def test_expired_results_do_not_count_or_supply_a_later_repeat(self):
        for scenario, field, row in [('analysis', 'computation', COMPUTE), ('literature', 'search', SEARCH)]:
            expired = dict(row, valid=False)
            refreshed = dict(row, invalidated=True)
            for rows, expected in [([row, expired], 0), ([expired, row], 0), ([row, expired, row], 0),
                                   ([row, refreshed], 0), ([refreshed, row], 1), ([row, refreshed, row], 1)]:
                with self.subTest(scenario=scenario, rows=rows):
                    self.assertEqual(expected, activity_metric(scenario, SPEC, trace(field, *rows))['value'])

    def test_search_preserves_pages_scope_updates_and_quoted_terms(self):
        rows = [SEARCH, dict(SEARCH, query='alpha   and BETA'), dict(SEARCH, page=2),
                dict(SEARCH, page=2), dict(SEARCH, purpose='expand'), dict(SEARCH, purpose='update'),
                dict(SEARCH, query='"Alpha  beta"'), dict(SEARCH, query='"alpha beta"')]
        rows.extend(dict(SEARCH, **{key: 'changed'}) for key in ('database', 'filters', 'window', 'cutoff'))
        row = activity_metric('literature', SPEC, trace('search', *rows))
        self.assertEqual((2, 1, 1, 1), tuple(row[k] for k in ('value', 'pagination', 'updates', 'expansions')))
        self.assertNotIn('private', json.dumps(row))
        self.assertEqual(0, activity_metric('literature', SPEC, trace('search', SEARCH))['value'])

    def test_expired_page_does_not_hide_the_first_valid_page(self):
        second = dict(SEARCH, page=2)
        events = trace('search', SEARCH, dict(second, valid=False), second)
        row = activity_metric('literature', SPEC, events)
        self.assertEqual((0, 1), (row['value'], row['pagination']))

    def test_search_schema_requires_explicit_types_and_scope(self):
        self.assertTrue(valid_search(SEARCH))
        self.assertTrue(valid_search(dict(SEARCH, valid=False)))
        for key in SEARCH:
            self.assertFalse(valid_search({k: v for k, v in SEARCH.items() if k != key}), key)
        for key, value in [('page', True), ('page', 0), ('results', False), ('results', -1),
                           ('filters', 'unknown'), ('query', '  '), ('valid', 1),
                           ('purpose', []), ('invalidated', 'true')]:
            bad = dict(SEARCH, **{key: value})
            self.assertFalse(valid_search(bad))
            row = activity_metric('literature', SPEC, trace('search', SEARCH, bad))
            self.assertIsNone(row['value'])
            self.assertIsNone(row['pagination'])
            self.assertEqual('partial_evidence', row['missing_reason'])

    def test_return_requires_a_reason_original_template_and_complete_history(self):
        rows = [RETURN, dict(RETURN, reason='second'), dict(RETURN, batch_id='two'),
                dict(RETURN, kind='autosave'), dict(RETURN, kind='new_request'),
                dict(RETURN, kind='new_template', template='new')]
        events = trace('redelivery', *rows)
        row = activity_metric('office', SPEC, events)
        self.assertEqual((2, 'batch'), (row['value'], row['unit']))
        self.assertNotIn('private', json.dumps(row))
        self.assertEqual([1], activity_metric('office', SPEC, trace('redelivery'))['indices'])
        self.assertEqual(0, activity_metric('office', SPEC, trace('redelivery'))['value'])
        events[-1].metadata.pop('redelivery_log_complete')
        self.assertIsNone(activity_metric('office', SPEC, events)['value'])
        for key in ('truncated', 'notification'):
            events = trace('redelivery')
            events[-1].metadata[key] = True
            self.assertIsNone(activity_metric('office', SPEC, events)['value'])
        for bad in [dict(RETURN, reason=''), dict(RETURN, template='new'), dict(RETURN, batch_id=None)]:
            self.assertIsNone(activity_metric('office', SPEC, trace('redelivery', bad))['value'])

    def test_new_requirements_and_templates_have_separate_batch_counts(self):
        change = dict(RETURN, kind='new_request')
        template = dict(RETURN, kind='new_template', template='new')
        events = trace('redelivery', change, change, dict(change, batch_id='two'), template, template)
        keys = ('value', 'new_requests', 'new_templates')
        row = activity_metric('office', SPEC, events)
        self.assertEqual((0, 2, 1), tuple(row[k] for k in keys))
        events[-1].metadata.pop('redelivery_log_complete')
        row = activity_metric('office', SPEC, events)
        self.assertTrue(all(row[k] is None for k in keys))

    def test_activity_requires_one_complete_task_and_all_dispatched_results(self):
        for scenario, field, record in [('analysis', 'computation', COMPUTE),
                                        ('literature', 'search', SEARCH), ('office', 'redelivery', RETURN)]:
            events = trace(field, record, record)
            for incomplete in [events[:4], events[:4] + events[5:], events[1:], events[:-1],
                               events[:1] + events, events + events[-1:]]:
                with self.subTest(scenario=scenario, ids=[e.id for e in incomplete]):
                    self.assertIsNone(activity_metric(scenario, SPEC, incomplete)['value'])

    def test_unfinished_shell_blocks_a_count_but_standalone_files_do_not(self):
        events = trace('computation', COMPUTE)
        events.insert(1, Event('read', 'private', '', 'file_read'))
        events.insert(2, Event('write', 'private', '', 'file_write'))
        self.assertEqual(0, activity_metric('analysis', SPEC, events)['value'])
        events.insert(-1, Event('shell', 'private', '', 'shell', parent_id='pending'))
        self.assertIsNone(activity_metric('analysis', SPEC, events)['value'])

    def test_unknown_is_distinct_from_zero(self):
        for scenario in ('analysis', 'literature', 'office'):
            row = activity_metric(scenario, SPEC, [])
            self.assertEqual((None, 'missing_activity'), (row['value'], row['missing_reason']))
        for bad in [dict(COMPUTE, input_revision='different'), dict(COMPUTE, valid=1),
                    dict(COMPUTE, purpose=None), dict(COMPUTE, logic=[])]:
            self.assertIsNone(activity_metric('analysis', SPEC, trace('computation', bad))['value'])

    def test_unpaired_failed_or_out_of_scope_activity_cannot_prove_a_count(self):
        for scenario, field, record in [('analysis', 'computation', COMPUTE),
                                        ('literature', 'search', SEARCH), ('office', 'redelivery', RETURN)]:
            for change in ('missing', 'error', 'exit', 'truncated', 'branch', 'turn', 'late', 'replayed'):
                with self.subTest(scenario=scenario, change=change):
                    events = trace(field, record, record)
                    if change == 'missing':
                        events.pop(3)
                    elif change == 'error':
                        events[4].status = 'error'
                    elif change == 'exit':
                        events[3].metadata['exit_code'] = 2
                    elif change == 'truncated':
                        events[4].metadata['truncated'] = True
                    elif change == 'branch':
                        events[3].metadata['branch_id'] = events[4].metadata['branch_id'] = 'other'
                    elif change == 'turn':
                        events[1].metadata['turn_id'], events[3].metadata['turn_id'] = 'one', 'two'
                    elif change == 'late':
                        events[4], events[5] = events[5], events[4]
                    else:
                        events.insert(4, events[4])
                    self.assertIsNone(activity_metric(scenario, SPEC, events)['value'])
