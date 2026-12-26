"""Synthetic task-scoped evidence. No command or manuscript is used."""
import json
import unittest
from copy import deepcopy
from pathlib import Path

from agent_lens.scenario_metrics import experiment_evidence, measure, valid_protocol
from agent_lens.quality import QUALITY_REASONS, assess_profile
from agent_lens.schema import Event, load_events


def example(name, side='after'):
    rows = load_events(Path(__file__).parents[1] / 'examples' / f'{name}-{side}.jsonl')
    return rows[0].metadata['evaluation'], rows


def reviewed(spec, rows, kind):
    req = next(item for item in spec['requirements'] if item['kind'] == kind)
    proof = next(e.metadata for e in rows if e.metadata.get('review', {}).get('requirement_id') == req['id'])
    return req, proof


PROTOCOL = dict(dataset_revision='private-v1', parameters={'size': 2}, environment='private-env',
                randomness={'seed': 0}, metric='private-score', unit='point',
                target=10, abs_tol=0.5, repetitions=2)


def pair(key, **metadata):
    return [Event('call-' + key, 'private', '', 'tool_call', parent_id=key, tool='check'),
            Event('result-' + key, 'private', '', 'tool_result', parent_id=key, status='ok',
                  metadata=metadata)]


def runs(*values):
    events = []
    for number, value in enumerate(values):
        key = 'private-' + str(number)
        events.extend(pair(key, measurements=[dict(run_id=key, metric=PROTOCOL['metric'],
                                                   unit=PROTOCOL['unit'], value=value)]))
    return events


def manuscript():
    spec = dict(requirements=[])
    checks, items = [], []
    events = [Event('start', 'private', '', 'prompt', metadata={'evaluation': spec})]
    for i in range(11):
        key = 'private-' + str(i)
        scope = dict(artifact='private-draft', scope='pair-' + key)
        spec['requirements'].append(dict(id=key, scenario='writing', criterion='private-criterion',
                                         kind='citation' if i < 10 else 'format', **scope))
        item = dict(revision='r1', digest='private-hash', **scope)
        items.append(item)
        if i not in (8, 9):
            review = dict(source='human', requirement_id=key, passed=i != 7, **item)
            events.extend(pair(key, review=review))
            checks.append(dict(id=key, passed=i != 7, source='human', evidence_ref=events[-1].id))
    events.append(Event('finish', 'private', '', 'assistant', status='ok',
                        metadata=dict(task_completed=True, deliverables=items, acceptance_checks=checks)))
    return spec, events


class ScenarioMetricsTests(unittest.TestCase):
    def test_conflicting_skip_is_missing_once(self):
        spec, rows = example('analysis')
        req, proof = reviewed(spec, rows, 'value')
        proof['review'].update(skipped=True, passed=False, unit='other')
        check = next(c for c in rows[-1].metadata['acceptance_checks'] if c['id']==req['id'])
        check.update(passed=False, skipped=True)
        record = measure('analysis', spec, rows)['data_accuracy']
        self.assertEqual((1, 1, 1, 0, 0), tuple(record[k] for k in
                         ('numerator', 'denominator', 'unknown', 'skipped', 'failed')))

    def test_newer_structured_review_cannot_be_bypassed_by_an_old_pass(self):
        for name, kind, field, bad in [('analysis','value','value',555),
                                       ('literature','claim','supported',False),
                                       ('office','delivery','delivered',False)]:
            spec, rows = example(name)
            req, metadata = reviewed(spec, rows, kind)
            index = next(i for i, e in enumerate(rows) if e.metadata is metadata)
            call, result = deepcopy(rows[index-1:index+1])
            call.id, result.id = 'later-call', 'later-result'
            call.parent_id = result.parent_id = 'later-pair'
            call.ts = result.ts = rows[-2].ts
            result.metadata['review'][field] = bad
            rows[-1:-1] = [call, result]
            self.assertEqual('unknown', assess_profile(name, spec, rows)['state'])
            check = next(c for c in rows[-1].metadata['acceptance_checks'] if c['id'] == req['id'])
            check['evidence_ref'] = result.id
            self.assertEqual('failed', assess_profile(name, spec, rows)['state'])

    def test_descriptive_metrics_use_only_the_declared_criteria(self):
        spec, rows = example('analysis')
        _, metadata = reviewed(spec, rows, 'value')
        metadata['review']['value'] = 555
        alternate = deepcopy(spec)
        req, _ = reviewed(alternate, rows, 'value')
        req['reference'] = 555
        self.assertFalse(measure('analysis', alternate, rows))
        spec['profiles']['analysis'].append('writing')
        self.assertFalse(measure('analysis', spec, rows))

    def test_explicit_evidence_must_not_contradict_the_requirement(self):
        for name, kind, side, key, value in [('analysis','question','omitted','data_scope','wrong-group'),
                                              ('analysis','value','after','reference',555),
                                              ('office','delivery','after','kind','format')]:
            spec, rows = example(name, side)
            req = next(item for item in spec['requirements'] if item['kind']==kind
                       and (side != 'omitted' or item['id']=='east'))
            proof = next(e.metadata['review'] for e in rows
                         if e.metadata.get('review', {}).get('requirement_id') == req['id'])
            proof[key] = value
            self.assertEqual('unknown', assess_profile(name, spec, rows)['state'])

    def test_source_counts_require_all_topics_per_database(self):
        spec, rows = example('literature')
        sources = [r for r in spec['requirements'] if r['kind'] == 'source']
        req = sources[1]
        search = next(e.metadata['search'] for e in rows
                      if e.metadata.get('review', {}).get('requirement_id') == req['id'])
        req.update(database=sources[0]['database'], topic='second topic')
        search.update(database=req['database'], topic=req['topic'])
        result = measure('literature', spec, rows)['source_coverage']
        self.assertEqual((1, 1), (result['numerator'], result['denominator']))
        search['topic'] = 'another topic'
        result = measure('literature', spec, rows)['source_coverage']
        self.assertIsNone(result['value'])
        self.assertEqual(1, result['unknown'])

    def test_new_metrics_only_apply_to_native_methods(self):
        for name, fields in (
            ('analysis', {'data_accuracy','duplicate_computations','analysis_completeness'}),
            ('literature', {'source_coverage','duplicate_searches','evidence_quality'}),
            ('office', {'task_completion','format_compliance','rework_batches'}),
        ):
            with self.subTest(name=name):
                spec, rows = example(name)
                result = measure(name, spec, rows)
                self.assertEqual(fields, set(result))
                for field in result.values():
                    self.assertEqual('task', field['scope'])
                    self.assertIsNotNone(field['value'])
                    self.assertIsNone(field['missing_reason'])
                    if field['unit'] == 'ratio':
                        self.assertEqual(1, field['value'])
                        self.assertGreater(field['denominator'], 0)
                spec['profiles'][name] = ['custom']
                self.assertEqual({}, measure(name, spec, rows))

    def test_data_accuracy_needs_an_independent_reference_and_matching_units(self):
        spec, rows = example('analysis')
        req, proof = reviewed(spec, rows, 'value')
        req.update(reference=0.1, abs_tol=0.2)
        proof['review']['value'] = 0.3
        self.assertEqual('passed', assess_profile('analysis', spec, rows)['state'])
        proof['review']['value'] = 0.301
        self.assertEqual('failed', assess_profile('analysis', spec, rows)['state'])
        for key in ('outside_tolerance', 'invalid_measurement'):
            self.assertNotIn('实验', QUALITY_REASONS[key]['zh'])
        record = measure('analysis', spec, rows)['data_accuracy']
        self.assertEqual(record['numerator'], record['denominator'] - 1)
        proof['review']['unit'] = 'unrelated'
        self.assertEqual('unknown', assess_profile('analysis', spec, rows)['state'])
        record = measure('analysis', spec, rows)['data_accuracy']
        self.assertEqual(1, record['unknown'])
        self.assertEqual(record['required'] - 1, record['observed'])
        self.assertEqual(record['observed'], record['denominator'])
        req['abs_tol'] = True
        self.assertEqual('unknown', assess_profile('analysis', spec, rows)['state'])

    def test_changed_subgroup_or_missing_search_cannot_pass(self):
        for scenario, kind, field in [('analysis','question','data_scope'), ('office','format','template')]:
            spec, rows = example(scenario)
            _, proof = reviewed(spec, rows, kind)
            proof['review'][field] = 'wrong-scope'
            self.assertEqual('unknown', assess_profile(scenario, spec, rows)['state'])
        spec, rows = example('literature')
        _, proof = reviewed(spec, rows, 'source')
        del proof['search']
        self.assertEqual('unknown', assess_profile('literature', spec, rows)['state'])
        self.assertEqual(1, measure('literature', spec, rows)['source_coverage']['unknown'])

    def test_claim_quality_counts_conflicts_and_unchecked_claims(self):
        spec, rows = example('literature')
        _, proof = reviewed(spec, rows, 'claim')
        proof['review']['conflicts'] = False
        self.assertEqual('failed', assess_profile('literature', spec, rows)['state'])
        q = measure('literature', spec, rows)['evidence_quality']
        self.assertEqual((1, 0), (q['failed'], q['unknown']))
        del proof['review']['conflicts']
        q = measure('literature', spec, rows)['evidence_quality']
        self.assertEqual((0, 1), (q['failed'], q['unknown']))
        self.assertEqual(q['required'], q['passed']+q['failed']+q['unknown'])

    def test_office_delivery_and_format_are_separate(self):
        spec, rows = example('office', 'omitted')
        data = measure('office', spec, rows)
        self.assertEqual(1, data['task_completion']['value'])
        self.assertLess(data['format_compliance']['value'], 1)
        spec, rows = example('office')
        _, proof = reviewed(spec, rows, 'delivery')
        proof['review']['delivered'] = False
        self.assertEqual('failed', assess_profile('office', spec, rows)['state'])
        self.assertLess(measure('office', spec, rows)['task_completion']['value'], 1)

    def test_defects_need_review_and_deduplicate_failures(self):
        events = []
        for i in range(3):
            events.extend(pair(str(i), defects=[dict(id='private-bug', status='new', severity='high')]))
            events[-1].status = 'error'
        result = measure('code', {}, events)
        self.assertEqual(1, result['defects']['value'])
        self.assertEqual([1, 3, 5], result['defects']['indices'])
        self.assertEqual(1, result['defects']['severity']['high'])
        self.assertNotIn('private', json.dumps(result))
        for event in events:
            event.metadata.clear()
        self.assertIsNone(measure('code', {}, events)['defects']['value'])
        self.assertEqual(0, measure('code', {}, pair('d', defects=[]))['defects']['value'])

    def test_final_cases_and_rework_are_counted_once(self):
        events = []
        for i in range(2):
            events.extend(pair(str(i), test_ids=['private-case'],
                               rework=dict(batch_id='private-batch', requirement_id='fix')))
            events[-2].kind = 'shell'
            events[-2].input = {'cmd': 'pytest -q'}
            events[-1].output = '1 passed'
        original = deepcopy(events)
        spec = dict(test_ids=['private-case', 'absent'], requirements=[dict(id='fix', scenario='code')])
        result = measure('code', spec, events)
        rate = result['test_pass_rate']
        self.assertEqual((1, 2, 1), (rate['numerator'], rate['denominator'], rate['missing']))
        self.assertEqual(1, result['rework_batches']['value'])
        self.assertEqual(original, events)
        self.assertNotIn('private', json.dumps(result))

    def test_runner_evidence_distinguishes_skipped_failed_and_missing(self):
        events = pair('check')
        events[0].kind, events[0].input = 'shell', {'cmd': 'pytest -v'}
        ids = ['a.py::test_skip_word', 'a.py::test_b', 'a.py::test_c', 'a.py::test_d']
        events[1].output = ('a.py::test_skip_word PASSED\na.py::test_b FAILED\na.py::test_c SKIPPED\n'
                            '1 failed, 1 passed, 1 skipped in 0.1s')
        rate = measure('code', {'test_ids': ids}, events)['test_pass_rate']
        self.assertEqual((1, 1, 1, 1), tuple(rate[k] for k in ('numerator', 'failed', 'skipped', 'missing')))
        self.assertEqual(4, rate['denominator'])

    def test_later_subset_does_not_reuse_an_earlier_pass_for_the_same_target(self):
        events = pair('first', test_ids=['a', 'b']) + pair('last', test_ids=['a'])
        for call, result in ((0, 1), (2, 3)):
            events[call].kind, events[call].input = 'shell', {'cmd': 'pytest -q'}
            events[result].output = str(len(events[result].metadata['test_ids'])) + ' passed'
        rate = measure('code', {'test_ids': ['a', 'b']}, events)['test_pass_rate']
        self.assertEqual((1, 1), (rate['numerator'], rate['missing']))

    def test_citation_accuracy_and_coverage_exclude_format_checks(self):
        spec, events = manuscript()
        result = measure('writing', spec, iter(events))
        for key, counts in [('citation_accuracy', (7, 8)), ('citation_coverage', (8, 10))]:
            row = result[key]
            self.assertEqual(counts, (row['numerator'], row['denominator']))
            self.assertEqual(counts[0] / counts[1], row['value'])
            self.assertEqual((8, 10), (row['observed'], row['required']))
            self.assertEqual(list(range(2, 17, 2)), row['indices'])
        self.assertEqual(1, result['revision_rounds']['value'])
        self.assertEqual(2, result['omitted_requirements']['unknown'])
        self.assertNotIn('private', json.dumps(result))
        events[-1].metadata['deliverables'][0]['digest'] = 'changed'
        self.assertEqual(7, measure('writing', spec, events)['citation_accuracy']['denominator'])

    def test_skipped_review_is_an_omission_not_a_negative_citation_verdict(self):
        spec, events = manuscript()
        events[16].metadata['review']['skipped'] = True
        result = measure('writing', spec, events)
        self.assertEqual(1, result['omitted_requirements']['value'])
        self.assertEqual(7, result['citation_accuracy']['denominator'])
        self.assertEqual(1, result['citation_accuracy']['value'])
        self.assertEqual(0.7, result['citation_coverage']['value'])
        self.assertIsNone(measure('writing', spec, [])['citation_accuracy']['value'])
        spec['requirements'] = [spec['requirements'][7]]
        skipped = measure('writing', spec, events)
        self.assertEqual(0, skipped['citation_coverage']['value'])
        self.assertEqual([16], skipped['citation_coverage']['indices'])
        self.assertIsNone(skipped['citation_accuracy']['value'])

    def test_protocol_requires_finite_numbers_and_real_conditions(self):
        self.assertTrue(valid_protocol(PROTOCOL))
        for name in PROTOCOL:
            self.assertFalse(valid_protocol({k: v for k, v in PROTOCOL.items() if k != name}), name)
        for name, value in [('repetitions', True), ('repetitions', 0), ('repetitions', 2.0),
                            ('abs_tol', -1), ('abs_tol', float('inf')), ('target', float('nan')),
                            ('target', True), ('unit', 'unknown'), ('parameters', {'a': float('nan')}),
                            ('randomness', {}), ('environment', ' '), ('metric', 5)]:
            bad = dict(PROTOCOL, **{name: value})
            self.assertFalse(valid_protocol(bad), name)
            self.assertEqual('unknown', experiment_evidence([], bad)['state'])

    def test_execution_is_separate_from_reproducibility(self):
        events = runs(9.5, 10.5)
        self.assertEqual(dict(state='passed', required=2, passed=2, missing=0, reason_codes=[]),
                         experiment_evidence(iter(events), PROTOCOL))
        events = runs(9.5, 10.6)
        events[1].duration_ms = events[3].duration_ms = 100
        self.assertEqual(dict(state='failed', required=2, passed=1, missing=0,
                              reason_codes=['outside_tolerance']), experiment_evidence(events, PROTOCOL))
        result = measure('experiment', {'protocol': PROTOCOL}, events)
        self.assertEqual(1, result['run_success_rate']['value'])
        self.assertEqual(0.5, result['reproducibility']['value'])
        self.assertEqual([1, 3], result['reproducibility']['indices'])
        self.assertNotIn('private', json.dumps(result, allow_nan=False))
        for key in ('gpu_ms', 'wall_ms', 'cpu_ms', 'peak_memory_bytes', 'cost'):
            self.assertIsNone(result[key]['value'])
            self.assertTrue(result[key]['missing_reason'])

    def test_independent_results_only(self):
        for change in [dict(run_id='private-0'), dict(run_id=''), dict(unit='seconds'),
                       dict(metric='other'), dict(value=True), dict(value=float('inf')),
                       dict(value=float('nan')), dict(value='10')]:
            events = runs(10, 10)
            events[-1].metadata['measurements'][0].update(change)
            self.assertEqual('unknown', experiment_evidence(events, PROTOCOL)['state'], change)
        events = runs(10, 10)
        batch = deepcopy(events[:2])
        batch[-1].metadata['measurements'] += events[-1].metadata['measurements']
        for incomplete in [batch, events[1:], events[:2], events[:2] * 2, runs(10, 10, 10)]:
            self.assertEqual('unknown', experiment_evidence(incomplete, PROTOCOL)['state'])
        events[-1].output = {'exit_code': 1}
        self.assertEqual('failed', experiment_evidence(events, PROTOCOL)['state'])
        self.assertEqual(0.5, measure('experiment', {'protocol': PROTOCOL}, events)['run_success_rate']['value'])

    def test_nonzero_exit_on_either_side_of_the_pair_fails_the_run(self):
        for index in (0, 1):
            with self.subTest(index=index):
                events = runs(10, 10)
                events[index].metadata['exit_code'] = 2
                self.assertEqual(dict(state='failed', required=2, passed=1, missing=0,
                                      reason_codes=['run_failed']), experiment_evidence(events, PROTOCOL))

    def test_recorded_protocol_preserves_json_types_and_ignores_key_order(self):
        events = runs(10, 10)
        for record in (events[0].metadata, events[1].metadata, events[1].metadata['measurements'][0]):
            with self.subTest(location=list(record)):
                record['protocol'] = dict(reversed(PROTOCOL.items()))
                self.assertEqual('passed', experiment_evidence(events, PROTOCOL)['state'])
                for value in (False, float('nan')):
                    record['protocol']['randomness'] = {'seed': value}
                    self.assertIn('invalid_measurement', experiment_evidence(events, PROTOCOL)['reason_codes'])
            record.pop('protocol')

    def test_resource_totals_require_every_run_and_peaks_use_max(self):
        events = runs(10, 10)
        for i in (1, 3):
            events[i].metadata['resources'] = dict(gpu_ms=i * 10, peak_memory_bytes=i * 100)
        events[3].metadata['resources']['cpu_ms'] = 3
        data = measure('experiment', {'protocol': PROTOCOL}, events)
        self.assertEqual(40, data['gpu_ms']['value'])
        self.assertEqual(300, data['peak_memory_bytes']['value'])
        self.assertIsNone(data['cpu_ms']['value'])
        self.assertEqual(1, data['cpu_ms']['observed'])

    def test_invalid_records_cannot_be_ignored_after_reaching_target(self):
        events = runs(10, 10, float('nan'))
        report = experiment_evidence(events, PROTOCOL)
        self.assertEqual('unknown', report['state'])
        self.assertLess(report['passed'], report['required'])
        self.assertIsNone(measure('experiment', {'protocol': PROTOCOL}, events)['reproducibility']['value'])

    def test_measurements_must_be_inside_the_task_and_bound_to_a_run(self):
        for change in ('late', 'cross_turn', 'replayed', 'mismatch', 'read', 'truncated', 'nonzero_exit'):
            events = runs(10, 10)
            finish = Event('end', 'private', '2026-01-01T00:00:00Z', 'assistant',
                           metadata={'task_completed': True, 'turn_id': 'current'})
            if change == 'late':
                events[-1].ts = '2026-01-01T00:00:01Z'
            elif change == 'cross_turn':
                events[-1].metadata['turn_id'] = 'previous'
            elif change == 'replayed':
                events[-1].parent_id = events[-2].parent_id = events[0].parent_id
            elif change == 'mismatch':
                events[-1].metadata['protocol'] = dict(PROTOCOL, abs_tol=10)
            elif change == 'read':
                events[-2].kind = 'file_read'
            elif change == 'truncated':
                events[-1].metadata['truncated'] = True
            else:
                events[-1].metadata['exit_code'] = 2
            self.assertNotEqual('passed', experiment_evidence(events + [finish], PROTOCOL)['state'], change)

    def test_billing_requires_measured_usage_and_matching_terms(self):
        events = runs(10, 10)
        for i in (1, 3):
            events[i].tokens_in = 40
            events[i].metadata.update(billing_expected_records=2, model='private-model',
                                      billing=dict(amount=i / 10, model='private-model', rate_version='v1',
                                                   currency='USD', cache_relation='none'))
        data = measure('experiment', {'protocol': PROTOCOL}, events)
        self.assertEqual(0.4, data['cost']['value'])
        events[1].metadata['billing']['rate_version'] = 'v2'
        self.assertIsNone(measure('experiment', {'protocol': PROTOCOL}, events)['cost']['value'])
