"""Exercise the same public verification path for writing, experiments and mixed tasks."""
import io
import json
import unittest
from pathlib import Path

from agent_lens.analyze import analyze
from agent_lens.preflight import inspect_run
from agent_lens.quality import assess_profile, task_spec
from agent_lens.schema import load_events, read_events
from agent_lens.verification import cohort, verify

EXAMPLES = Path(__file__).resolve().parents[1] / 'examples'


def writing(side):
    return load_events(EXAMPLES / f'writing-{side}.jsonl')


def experiment(side, values=(9.5, 10.5)):
    protocol = dict(dataset_revision='dataset-a', parameters={'size': 5}, environment='cpu',
                    randomness={'seed': 3}, metric='score', unit='points', target=10, abs_tol=0.5, repetitions=2)
    decl = dict(scenarios=['experiment'], profiles={'experiment': ['experiment']},
                primary_metric='activity_ms', input_revision='input-v1', protocol=protocol)
    rows = [dict(kind='prompt', input='Reproduce the experiment.', metadata=dict(
        evaluation=decl, model='example-model', permissions='local', cache_state='cold', task_scale='two runs'))]
    for i, value in enumerate(values):
        parent = f'call-{i}'
        rows.extend([dict(kind='tool_call', tool='measure', parent_id=parent),
                     dict(kind='tool_result', parent_id=parent, output='done', metadata=dict(
                         measurements=[dict(run_id=f'run-{side}-{i}', metric='score', unit='points', value=value)]))])
    rows.append(dict(kind='assistant', metadata={'task_completed': True}))
    length = 600 if side == 'before' else 450
    for i, row in enumerate(rows):
        ms = length if row['kind'] == 'tool_result' else 0
        row.update(status='ok', session_id=side, id=f'{side}-{i}',
                   ts=f'2026-01-01T08:00:0{(i+1)//2}.{ms:03}Z')
    return read_events(io.StringIO('\n'.join(map(json.dumps, rows))), Path('experiment.jsonl'))


def base(events):
    return inspect_run(events)[1]


def mixed(side):
    events = writing(side)
    start = events[0].metadata
    start['evaluation']['scenarios'].append('code')
    start['evaluation']['profiles']['code'] = ['code']
    start['code_start'] = 'code-v1'
    events[-1].metadata['coverage'] = 90
    test = load_events(EXAMPLES / f'retest-{side}.jsonl')[-2]
    test.session_id = events[0].session_id
    events.insert(1, test)
    return events


class QualityTests(unittest.TestCase):
    def test_a_partial_completion_cannot_verify_an_improvement(self):
        for name in ('analysis', 'literature', 'office', 'writing', 'experiment', 'retest'):
            before = base(load_events(EXAMPLES / f'{name}-before.jsonl'))
            for flag in ('truncated', 'notification'):
                with self.subTest(scenario=name, flag=flag):
                    rows = load_events(EXAMPLES / f'{name}-after.jsonl')
                    rows[-1].metadata[flag] = True
                    public, saved = inspect_run(rows)
                    self.assertEqual('unknown', public['acceptance_state'])
                    result = verify(before, saved)
                    self.assertFalse(result['verified'])
                    self.assertIsNone(result['strict_reduction'])

    def test_a_truncated_declaration_and_old_definition_require_new_evidence(self):
        for name in ('analysis','literature','office'):
            before = base(load_events(EXAMPLES / f'{name}-before.jsonl'))
            rows = load_events(EXAMPLES / f'{name}-after.jsonl')
            old = dict(before, definition='agent-lens/attributed-8')
            self.assertEqual('reanalysis', verify(old, base(rows))['mode'])
            rows[0].metadata['truncated'] = True
            self.assertEqual('unknown', inspect_run(rows)[0]['acceptance_state'])
            self.assertFalse(verify(before, base(rows))['verified'])

    def test_native_and_additional_custom_checks_stay_separate(self):
        rows = load_events(EXAMPLES / 'analysis-after.jsonl')
        spec = rows[0].metadata['evaluation']
        spec['profiles']['analysis'].append('custom')
        self.assertEqual('invalid', task_spec(rows)['mode'])
        spec['requirements'].append(dict(id='appendix', kind='custom', scenario='analysis',
                                         artifact='annex', scope='notes', criterion='Check the annex.'))
        profile = assess_profile('custom', spec, rows)
        self.assertEqual((1, 1), (profile['required'], profile['missing']))
        self.assertEqual('unknown', assess_profile('analysis', spec, rows)['state'])
        self.assertNotEqual('passed', base(rows)['task']['state'])

    def test_scenario_inputs_stay_out_of_preflight_and_baselines(self):
        for name, marker in [('analysis', 'ledger-v1/count'), ('literature', 'Canopy'),
                             ('office', 'inventory-v3')]:
            events = load_events(EXAMPLES / f'{name}-after.jsonl')
            self.assertIn(marker, json.dumps(events[0].metadata))
            public, saved = inspect_run(events)
            self.assertEqual('passed', public['acceptance_state'])
            self.assertNotIn(marker, json.dumps([public, saved]))

    def check_native_scope(self, name, reason):
        before, after, omitted = (load_events(EXAMPLES / f'{name}-{side}.jsonl')
                                  for side in ('before', 'after', 'omitted'))
        first = base(before)
        spec = after[0].metadata['evaluation']
        self.assertEqual('passed', assess_profile(name, spec, after)['state'])
        success = verify(first, base(after))
        self.assertTrue(success['verified'], success['reasons'])
        self.assertGreater(success['strict_reduction'], 0)
        self.assertTrue(success['quality']['acceptance_matched'])
        failed = verify(first, base(omitted))
        self.assertEqual('failed', failed['quality']['after_state'])
        self.assertIn(reason, failed['quality']['reason_codes'])
        self.assertIsNone(failed['strict_reduction'])
        self.assertFalse(failed['quality']['acceptance_matched'])
        proof = next(e for e in after if 'review' in e.metadata)
        del proof.metadata['review']
        public, saved = inspect_run(after)
        self.assertEqual('unknown', public['acceptance_state'])
        self.assertIsNone(verify(first, saved)['strict_reduction'])

    def test_analysis_scope(self):
        self.check_native_scope('analysis', 'question_omitted')

    def test_literature_scope(self):
        self.check_native_scope('literature', 'source_omitted')

    def test_office_scope(self):
        self.check_native_scope('office', 'field_failed')

    def test_changing_native_method_or_criteria_requires_a_new_baseline(self):
        for name, kind, key in [('analysis', 'value', 'abs_tol'), ('literature', 'source', 'cutoff'),
                                ('office', 'format', 'criterion')]:
            with self.subTest(name=name):
                left, right = (load_events(EXAMPLES / f'{name}-{side}.jsonl') for side in ('before','after'))
                before = base(left)
                spec = right[0].metadata['evaluation']
                spec['profiles'][name] = ['custom']
                # Relabeling a native checklist must not turn off its evidence checks.
                self.assertEqual('invalid', task_spec(right)['mode'])
                kinds = [r.pop('kind') for r in spec['requirements']]
                self.assertIn('scope_changed', verify(before, base(right))['quality']['reason_codes'])
                for item, label in zip(spec['requirements'], kinds):
                    item['kind'] = label
                spec['profiles'][name] = ['writing']
                self.assertEqual('invalid', task_spec(right)['mode'])
                spec['profiles'][name] = [name]
                item = next(r for r in spec['requirements'] if r['kind'] == kind)
                item[key] = item[key]+1 if key=='abs_tol' else 'changed'
                pair = verify(before, base(right))
                self.assertIn('spec_changed', pair['quality']['reason_codes'])
                self.assertFalse(pair['comparable'])

    def test_native_methods_reject_generic_only_checks(self):
        for name in ('analysis', 'literature', 'office'):
            rows = writing('after')
            spec = rows[0].metadata['evaluation']
            spec.update(scenarios=[name], profiles={name: [name, 'custom']})
            spec['requirements'][0].update(scenario=name, kind='custom')
            self.assertIn('requirement_missing', task_spec(rows)['reason_codes'])

    def test_unmatched_issue_does_not_fall_back_to_session_total(self):
        before = base(writing('before'))
        after = base([e for e in writing('after') if e.kind != 'file_read'])
        result = verify(before, after, next(iter(before['issues'])))
        self.assertEqual('target', result['focus'])
        self.assertIsNone(result['strict_reduction'])
        row = next(r for r in result['metrics'] if r['id'] == 'target')
        self.assertIsNone(row['after'])

    def test_selected_target_cannot_exceed_its_scope(self):
        for count in (98, 1.5, True):
            before, after = (base(writing(side)) for side in ('before', 'after'))
            issue = next(iter(before['issues']))
            before['targets'][before['issues'][issue]['target']]['count'] = count
            result = verify(before, after, issue)
            self.assertFalse(result['comparable'])
            self.assertIsNone(result['strict_reduction'])

    def test_missing_saved_timing_is_not_a_measured_change(self):
        before, after = (base(experiment(side)) for side in ('before', 'after'))
        after['evidence']['activity_ms'] = None
        result = verify(before, after)
        self.assertFalse(result['comparable'])
        self.assertIsNone(result['strict_reduction'])

    def test_incomplete_rereads_leave_timing_comparable(self):
        left, right = (writing(side) for side in ('before', 'after'))
        for rows in (left, right):
            rows[0].metadata['evaluation']['primary_metric'] = 'activity_ms'
        right[2].metadata['truncated'] = True
        result = cohort([base(left)], [base(right)])
        self.assertEqual(200, result['pairs'][0]['strict_reduction'])
        for field in ('candidate_calls', 'candidate_bytes'):
            self.assertNotIn(field, {row['id'] for row in result['metrics']})

    def test_explicit_noncompletion_fails_preflight_and_both_comparison_sides(self):
        for subject in ('retest', 'writing', 'experiment'):
            for side in ('before', 'after'):
                with self.subTest(subject=subject, side=side):
                    runs = {s: load_events(EXAMPLES / f'{subject}-{s}.jsonl') for s in ('before', 'after')}
                    runs[side][-1].metadata['task_completed'] = False
                    public, _ = inspect_run(runs[side])
                    pair = verify(base(runs['before']), base(runs['after']))
                    self.assertIs(pair[side + '_completed'], False)
                    self.assertEqual('failed', public['acceptance_state'])
                    self.assertEqual('failed', pair['quality'][side + '_state'])
                    self.assertFalse(pair['comparable'])
                    self.assertIsNone(pair['strict_reduction'])

    def test_invalid_completion_and_cross_turn_evidence_do_not_pass(self):
        for subject in ('retest', 'experiment', 'writing'):
            def load(side):
                return load_events(EXAMPLES / f'{subject}-{side}.jsonl')
            before = base(load('before'))
            for variant in ('failed', 'wrong_kind', 'misplaced', 'cross_turn'):
                after = load('after')
                if variant == 'failed':
                    after[-1].status = 'error'
                elif variant == 'wrong_kind':
                    after[-1].kind = 'tool_result'
                elif variant == 'misplaced':
                    after[0].metadata.update(after.pop().metadata)
                else:
                    extra = load('after')[0]
                    extra.metadata.clear()
                    extra.input = 'A different task starts here.'
                    after.insert(-3,extra)
                pair = verify(before, base(after))
                self.assertFalse(pair['comparable'], (subject, variant))
                self.assertIsNone(pair['strict_reduction'])
                if variant in ('misplaced', 'wrong_kind'):
                    self.assertIsNone(pair['after_completed'])
                    self.assertEqual('unknown',pair['quality']['after_state'])

    def test_conflicting_code_starts_cannot_hide_a_dropped_test_target(self):
        runs = []
        for side in ('before', 'omitted'):
            rows = load_events(EXAMPLES / f'mixed-{side}.jsonl')
            task = rows[0].metadata['evaluation']
            task['scenarios'].remove('code')
            del task['profiles']['code'], task['test_ids']
            rows[1].metadata['code_start'] = 'another-revision'
            runs.append(inspect_run(rows))
        for public, snapshot in runs:
            self.assertIn('code_scope_conflict', public['missing'])
            self.assertNotIn('another-revision', json.dumps(snapshot))
        result = verify(*(snapshot for _, snapshot in runs))
        self.assertTrue(result['quality']['code_required'])
        self.assertFalse(result['verified'])
        self.assertIsNone(result['strict_reduction'])

    def test_relabelling_both_sides_must_preserve_known_code_obligations(self):
        runs = [mixed(side) for side in ('before','after')]
        for events in runs:
            spec = events[0].metadata['evaluation']
            spec['scenarios'].remove('code')
            del spec['profiles']['code']
        del runs[1][-1].metadata['coverage']
        self.assertIn('code_scope_conflict',inspect_run(runs[1])[0]['missing'])
        self.assertFalse(verify(*map(base,runs))['comparable'])

    def test_saved_candidate_count_needs_matching_evidence(self):
        a,b = map(base, (writing('before'), writing('after')))
        a['metrics']['candidate_calls'] = 99
        self.assertIsNone(verify(a,b)['strict_reduction'])
        self.assertFalse(verify(a,b)['verified'])

    def test_unknown_additional_rereads_must_not_look_like_saved_calls(self):
        before = base(writing('before'))
        source = EXAMPLES / 'writing-after.jsonl'
        raw = [json.loads(line) for line in source.read_text(encoding='utf8').splitlines()]
        def run(truncated):
            extras = [dict(raw[2], id=f'new-{i}', path='new.md', metadata=dict(truncated=truncated),
                           ts=f'2026-01-02T09:00:02.{i+3}00Z') for i in range(4)]
            data = raw[:3] + extras + raw[3:]
            return read_events(io.StringIO('\n'.join(map(json.dumps, data))), source)
        self.assertEqual(-1, verify(before, base(run(False)))['strict_reduction'])
        public, saved = inspect_run(run(True))
        for left, right in ((before, saved), (saved, before)):
            pair = verify(left, right)
            self.assertFalse(pair['comparable'])
            self.assertIsNone(pair['strict_reduction'])
        self.assertIn('candidate_calls', public['missing'])
        self.assertEqual('passed', public['acceptance_state'])
        selected = next(k for k, v in before['issues'].items() if v['metric'] == 'candidate_calls')
        self.assertEqual(2, verify(before, saved, selected)['strict_reduction'])

    def test_changed_standard_does_not_count_as_retained(self):
        events = writing('after')
        events[0].metadata['evaluation']['requirements'][0]['criterion'] = 'Only verify citation format.'
        pair = verify(base(writing('before')), base(events))
        self.assertFalse(pair['verified'])
        self.assertEqual(0, pair['acceptance']['retained'])
        self.assertEqual('changed', pair['acceptance']['state'])

    def test_legacy_and_invalid_spec(self):
        legacy = base(load_events(EXAMPLES / 'retest-before.jsonl'))
        self.assertEqual('legacy', legacy['task']['mode'])
        for value in (None, [], {}, {'scenarios': ['invented']}):
            after = writing('after')
            after[0].metadata['evaluation'] = value
            self.assertFalse(verify(base(writing('before')), base(after))['comparable'])

    def test_writing_retained_vs_omitted(self):
        a = base(writing('before'))
        pair = verify(a, base(writing('after')))
        self.assertTrue(pair['verified'], pair['reasons'])
        self.assertEqual(2, pair['strict_reduction'])
        self.assertIsNone(pair['quality_preserved'])
        self.assertEqual('passed', pair['quality']['after_state'])
        self.assertFalse(pair['quality']['code_required'])
        for state in ('omitted', 'absent', 'swapped', 'assistant', 'stale'):
            rows = writing('omitted' if state == 'omitted' else 'after')
            if state == 'absent':
                del rows[-2].metadata['review']
            elif state == 'swapped':
                rows[0].metadata['evaluation']['requirements'][0]['criterion'] = 'Only check formatting.'
            elif state == 'assistant':
                rows[-2].metadata['review']['source'] = 'assistant'
            elif state == 'stale':
                rows[-1].metadata['deliverables'][0].update(revision='v3', digest='changed')
            result = verify(a, base(rows))
            self.assertFalse(result['comparable'], state)
            self.assertIsNone(result['strict_reduction'])
            if state != 'swapped':
                self.assertEqual('failed' if state == 'omitted' else 'unknown', result['quality']['after_state'])
            self.assertNotIn('测试覆盖', ''.join(reason['zh'] for reason in result['reasons']))

    def test_turn_isolation(self):
        rows = writing('before')
        other = writing('after')
        for event in other:
            event.session_id = rows[0].session_id
        info = analyze(rows[:-3] + other, include_context=True)['context']['insights']
        a,b = (t['baseline'] for t in info['turns'])
        self.assertNotEqual('passed', a['task']['state'])
        self.assertEqual('passed', b['task']['state'])
        self.assertFalse(verify(info['baseline'], base(writing('after')))['comparable'])
        self.assertFalse(verify(a,b)['comparable'])
        evidence = info['turns'][1]['scenario_metrics']['writing']['citation_accuracy']['indices']
        self.assertEqual([len(rows[:-3])+len(other)-2], evidence)

    def test_nested_calls_do_not_create_strict_time_savings(self):
        traces = [experiment(side, (10,)) for side in ('before','after')]
        for rows in traces:
            rows[0].metadata['evaluation']['protocol']['repetitions'] = 1
            rows[2].ts = '2026-01-01T08:00:02.000Z'
            rows[-1].ts = '2026-01-01T08:00:03.000Z'
        # Both short calls lie entirely inside the first trial's 1000 ms interval.
        extras = writing('before')[1:3]
        for i, e in enumerate(extras):
            e.ts = f'2026-01-01T08:00:01.{100+200*i}Z'
            e.session_id = 'before'
            e.duration_ms = 100
        traces[0][2:2] = extras
        result = verify(*map(base,traces))
        self.assertEqual(('activity_ms',0), (result['focus'],result['strict_reduction']))
        self.assertTrue(result['comparable'])
        self.assertFalse(result['verified'])

    def test_experiment_protocol(self):
        before = base(experiment('before'))
        after = base(experiment('after'))
        result = verify(before,after)
        self.assertTrue(result['verified'], result['reasons'])
        self.assertEqual(('activity_ms',300), (result['focus'], result['strict_reduction']))
        self.assertEqual('passed', result['quality']['after_state'])
        for values in ((10,10.6), (10,), (10,float('inf'))):
            self.assertIsNone(verify(before, base(experiment('after',values)))['strict_reduction'])
        for key in ('unit','dataset_revision'):
            rows = experiment('after')
            rows[0].metadata['evaluation']['protocol'][key] = 'changed'
            self.assertFalse(verify(before,base(rows))['comparable'])
        after['evidence']['activity_ms'].pop()
        self.assertFalse(verify(before,after)['comparable'])

    def test_mixed_requires_all_and_cannot_downgrade(self):
        before = base(mixed('before'))
        self.assertTrue(verify(before,base(mixed('after')))['verified'])
        after = mixed('after')
        del after[-1].metadata['coverage']
        self.assertFalse(verify(before,base(after))['comparable'])
        self.assertFalse(verify(before,base(writing('after')))['comparable'])
        self.assertFalse(verify(before,base(load_events(EXAMPLES / 'retest-after.jsonl')))['comparable'])

    def test_missing_code_revision_cannot_match_mixed_acceptance(self):
        rows = mixed('after')
        del rows[0].metadata['code_start']
        public, saved = inspect_run(rows)
        pair = verify(base(mixed('before')), saved)
        self.assertEqual('unknown', public['acceptance_state'])
        self.assertEqual('unknown', pair['quality']['after_state'])
        self.assertFalse(pair['quality']['acceptance_matched'])
        self.assertIsNone(pair['strict_reduction'])

    def test_mixed_code_failure_takes_precedence_over_missing_review(self):
        for failure in ('failed', 'omitted', 'unknown'):
            with self.subTest(failure=failure):
                rows = mixed('after')
                del rows[-2].metadata['review']
                if failure == 'failed':
                    rows[1].status = 'error'
                    rows[1].output = '1 failed, 2 passed in 0.65s'
                elif failure == 'omitted':
                    rows[0].metadata['evaluation']['test_ids'] = ['required::missing']
                expected = 'unknown' if failure == 'unknown' else 'failed'
                public, saved = inspect_run(rows)
                pair = verify(base(mixed('before')), saved)
                self.assertEqual(expected, public['acceptance_state'])
                self.assertEqual(expected, pair['quality']['after_state'])
                self.assertIsNone(pair['strict_reduction'])

    def test_same_omission_on_both_sides_does_not_satisfy_declared_tests(self):
        runs = [mixed(side) for side in ('before','after')]
        for events in runs:
            events[0].metadata['evaluation']['test_ids'] = events[1].metadata['test_ids'][:]
        self.assertTrue(verify(*map(base,runs))['verified'])
        for events in runs:
            events[0].metadata['evaluation']['test_ids'].append('private::extra')
        result = verify(*map(base,runs))
        self.assertFalse(result['comparable'])
        self.assertIsNone(result['strict_reduction'])
        self.assertNotIn('private::extra',json.dumps(result))

    def test_custom_and_flat_metric(self):
        traces = [writing(side) for side in ('before','after')]
        del traces[0][1:3]
        for rows in traces:
            spec = rows[0].metadata['evaluation']
            spec.update(scenarios=['other'],profiles={'other':['custom']})
            spec['requirements'][0]['scenario'] = 'other'
        result = verify(*map(base,traces))
        self.assertTrue(result['comparable'], result['reasons'])
        self.assertEqual(0,result['strict_reduction'])
        self.assertFalse(result['verified'])

    def test_signed_reduction_and_separate_groups(self):
        a,b = (base(writing(side)) for side in ('before','after'))
        self.assertEqual(-2, verify(b,a)['strict_reduction'])
        result = cohort([a,base(experiment('before'))], [b,base(experiment('after'))])
        self.assertEqual(2,len(result['groups']))
        self.assertFalse(result['metrics'])

    def test_no_raw_task_evidence_in_baseline_or_preflight(self):
        public, snapshot = inspect_run(writing('before'))
        for token in ('Source A', 'claim-and-source','synthetic-claim-source-v2','draft-v1','review-01'):
            self.assertNotIn(token,json.dumps([public,snapshot]))
        self.assertNotIn('fingerprint',json.dumps(public))
        self.assertEqual([],public['missing'])
        self.assertEqual(['writing'], public['scenarios'])
