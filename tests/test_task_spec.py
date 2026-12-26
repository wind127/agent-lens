"""Synthetic task declarations, local evidence and saved comparisons."""
import json
import unittest
from copy import deepcopy
from hashlib import sha256
from pathlib import Path

from agent_lens.acceptance import ordered_turn, review_evidence, snapshot
from agent_lens.preflight import inspect_run
from agent_lens.quality import assess_profile, compare_quality, required_conditions, task_spec
from agent_lens.schema import Event, load_events
from agent_lens.verification import verify

EXAMPLES = Path(__file__).resolve().parents[1] / 'examples'


def event(key, kind, *, parent='', **metadata):
    return Event(key, 'demo', '', kind, parent_id=parent, status='ok', metadata=metadata)


def declaration(*scenarios):
    profiles = {s: [s if s in ('writing', 'code', 'experiment') else 'custom'] for s in scenarios}
    requirements = [dict(id='hidden-' + s, criterion='hidden-rule', scenario=s, artifact='hidden-draft',
                         scope='hidden-section') for s in scenarios if s not in ('code', 'experiment')]
    spec = dict(scenarios=list(scenarios), profiles=profiles, requirements=requirements)
    if set(scenarios) - {'code'}:
        spec['input_revision'] = 'hidden-source'
    if 'experiment' in scenarios:
        spec['protocol'] = dict(dataset_revision='hidden-data', parameters={'size': 3}, environment='hidden-env',
                                randomness={'seed': 0}, metric='score', unit='point', target=10,
                                abs_tol=0.5, repetitions=2)
    return spec


def run_rows(*scenarios):
    spec = declaration(*scenarios)
    rows = [event('start', 'prompt', evaluation=spec)]
    checks, deliverables = [], []
    for req in spec['requirements']:
        key = req['id']
        item = dict(artifact=req['artifact'], scope=req['scope'], revision='hidden-version', digest='hidden-value')
        if item not in deliverables:
            deliverables.append(item)
        proof = dict(source='human', requirement_id=key, passed=True, **item)
        rows.extend([event(key, 'tool_call', parent=key),
                     event(key+'-proof', 'tool_result', parent=key, review=proof)])
        checks.append(dict(id=key, source='human', evidence_ref=key+'-proof', passed=True))
    if 'experiment' in scenarios:
        for key, value in [('a', 9.5), ('b', 10.5)]:
            measurement = dict(run_id=key, metric='score', unit='point', value=value)
            rows.extend([event(key, 'tool_call', parent=key),
                         event(key+'-result', 'tool_result', parent=key, measurements=[measurement])])
    final = event('finish', 'assistant', task_completed=True)
    if checks:
        final.metadata.update(deliverables=deliverables, acceptance_checks=checks)
    return [*rows, final]


def compare(left, right):
    def baseline(task):
        checks = {key: True for group in task.get('requirements', {}).values() for key in group}
        return dict(task=task, acceptance=dict(state='recorded' if checks else 'unknown', checks=checks or None))
    return compare_quality(baseline(left), baseline(right))['reason_codes']


class TaskSpecTests(unittest.TestCase):
    def test_no_declaration_only_legacy_path(self):
        legacy = task_spec([event('start', 'prompt')])
        self.assertEqual(('legacy', ['code']), (legacy['mode'], legacy['scenarios']))
        self.assertEqual([], compare(legacy, legacy))
        for value in (None, 0, {}, [], 'hidden'):
            task = task_spec([event('start', 'prompt', evaluation=value)])
            self.assertEqual('invalid', task['mode'])
            self.assertTrue(compare(task, task))
            self.assertNotIn('hidden', json.dumps(task))
        self.assertIn('scope_changed', compare(legacy, task_spec(run_rows('code'))))

    def test_invalid_scenario_method_or_metric_never_falls_back(self):
        for field, bad in [('scenarios', (None, [], [[]], ['hidden'], ['writing', 'writing'])),
                           ('profiles', (None, [], {}, {'writing': ['custom']}, {'writing': [{}]},
                                         {'writing': ['writing', 'writing']},
                                         {'writing': ['writing'], 'hidden': ['custom']})),
                           ('primary_metric', (None, [], 'hidden')),
                           ('input_revision', (None, 'unknown', '', False))]:
            for value in bad:
                with self.subTest(field=field, value=value):
                    rows = run_rows('writing')
                    rows[0].metadata['evaluation'][field] = value
                    task = task_spec(rows)
                    self.assertEqual('invalid', task['mode'])
                    self.assertTrue(compare(task, task))
                    self.assertNotIn('hidden', json.dumps(task))

    def test_required_fields_match_scope(self):
        common = ('goal', 'model', 'permissions', 'cache_state', 'task_scale')
        for scenario in ('writing', 'experiment', 'analysis', 'literature', 'office', 'other'):
            rows = run_rows(scenario)
            rows[1].tool = 'python'
            task = task_spec(rows)
            self.assertEqual(common, required_conditions(task))
            self.assertEqual([], compare(task, task), scenario)
            self.assertNotIn('hidden', json.dumps(task))
        for rows in ([], run_rows('code'), run_rows('code', 'writing')):
            self.assertEqual((*common, 'code_start'), required_conditions(task_spec(rows)))

    def test_scope_revisions_requirements_and_protocol_are_fixed(self):
        rows = run_rows('writing', 'experiment', 'code')
        original = deepcopy(rows)
        before = task_spec(iter(rows))
        self.assertEqual(original, rows)
        self.assertEqual('passed', before['state'])
        self.assertNotIn('hidden', json.dumps(before))
        self.assertIn('scope_changed', compare(before, task_spec(run_rows('writing', 'experiment'))))
        spec = rows[0].metadata['evaluation']
        spec['scenarios'].reverse()
        self.assertFalse(compare(before, task_spec(rows)))
        for owner, field, value in [(spec, 'input_revision', 'other'),
                                    (spec['protocol'], 'abs_tol', 0.7),
                                    (spec['requirements'][0], 'criterion', 'other')]:
            old, owner[field] = owner[field], value
            self.assertIn('spec_changed', compare(before, task_spec(rows)))
            owner[field] = old
        spec['primary_metric'] = 'activity_ms'
        self.assertIn('metric_changed', compare(before, task_spec(rows)))

    def test_missing_method_or_requirements_identifies_affected_scenario(self):
        for scenario in ('experiment', 'writing', 'office'):
            rows = run_rows('writing', 'experiment', 'office')
            spec = rows[0].metadata['evaluation']
            methods = spec['profiles'].pop(scenario)
            task = task_spec(rows)
            self.assertEqual('invalid', task['mode'])
            self.assertIn('profile_missing', task['profiles'][scenario]['reason_codes'])
            spec['profiles'][scenario] = methods
            if scenario == 'experiment':
                del spec['protocol']
            else:
                spec['requirements'] = [r for r in spec['requirements'] if r['scenario'] != scenario]
            self.assertNotEqual('passed', task_spec(rows)['profiles'][scenario]['state'])

    def test_experiment_and_code_accept_only_additional_custom_checks(self):
        for scenario in ('experiment', 'code'):
            rows = run_rows(scenario)
            spec = rows[0].metadata['evaluation']
            spec['profiles'][scenario] = ['custom']
            self.assertIn('profile_missing', task_spec(rows)['reason_codes'])
            spec['profiles'][scenario].append(scenario)
            self.assertIn('requirement_missing', task_spec(rows)['reason_codes'])
            spec['requirements'] = declaration('writing')['requirements']
            spec['requirements'][0]['scenario'] = scenario
            self.assertEqual('unknown', task_spec(rows)['state'])

    def test_declared_case_ids_are_hashed_and_cannot_be_removed(self):
        rows = run_rows('code')
        spec = rows[0].metadata['evaluation']
        plain = task_spec(rows)
        spec['test_ids'] = ['hidden-case-b', 'hidden-case-a']
        task = task_spec(rows)
        self.assertNotIn('hidden', json.dumps(task))
        self.assertEqual(sorted(sha256(k.encode('utf8')).hexdigest() for k in spec['test_ids']),
                         task['test_ids'])
        self.assertIn('spec_changed', compare(task, plain))
        spec['test_ids'].reverse()
        self.assertFalse(compare(task, task_spec(rows)))
        for value in ([], None, ['unknown'], ['a', 'a'], [None], ['x\ny']):
            spec['test_ids'] = value
            self.assertIn('requirement_invalid', task_spec(rows)['reason_codes'])
        rows = run_rows('writing')
        rows[0].metadata['evaluation']['test_ids'] = ['hidden-case']
        self.assertIn('requirement_invalid', task_spec(rows)['reason_codes'])

    def test_unscoped_or_ambiguous_requirements_cannot_pass(self):
        for field, value in [('id', ''), ('criterion', 'unknown'), ('artifact', None), ('scope', ''),
                             ('scenario', 'other'), ('scenario', None), ('id', 'hidden-office')]:
            rows = run_rows('writing', 'office')
            rows[0].metadata['evaluation']['requirements'][0][field] = value
            self.assertIn('requirement_invalid', task_spec(rows)['reason_codes'])

    def test_missing_evidence_is_unknown_and_confirmed_failure_wins(self):
        rows = run_rows('writing', 'experiment')
        spec = rows[0].metadata['evaluation']
        self.assertEqual('not_applicable', assess_profile('code', spec, rows)['state'])
        self.assertEqual('passed', assess_profile('writing', spec, rows)['state'])
        del rows[2].metadata['review']
        task = task_spec(rows)
        self.assertEqual('unknown', task['state'])
        self.assertTrue(compare(task, task))
        rows[-2].metadata['measurements'][0]['value'] = 11
        task = task_spec(rows)
        self.assertEqual('failed', task['state'])
        self.assertEqual('unknown', task['profiles']['writing']['state'])
        self.assertIn('outside_tolerance', compare(task, task))
        saved = json.loads(json.dumps(task, sort_keys=True))
        self.assertEqual(compare(task, task), compare(saved, saved))

    def test_custom_profile_requires_each_declared_review(self):
        rows = run_rows('office', 'literature', 'experiment')
        spec = rows[0].metadata['evaluation']
        task = task_spec(rows)
        self.assertEqual(task['profiles']['office'], assess_profile('office', task, rows))
        profile = assess_profile('custom', spec, rows)
        self.assertEqual(('passed', 2, 2), (profile['state'], profile['passed'], profile['required']))
        del rows[2].metadata['review']
        self.assertEqual(1, assess_profile('custom', spec, rows)['missing'])
        self.assertEqual('unknown', assess_profile('office', task, rows)['state'])

    def test_additional_checklist_cannot_supply_a_new_criterion(self):
        rows = run_rows('writing')
        checks = rows[-1].metadata['acceptance_checks']
        checks.append(dict(id='added', passed=True))
        self.assertIn('requirement_invalid', task_spec(rows)['reason_codes'])
        checks[-1] = {}
        self.assertNotEqual('passed', task_spec(rows)['state'])

    def test_reject_late_or_cross_task_evidence(self):
        for fault in ('prompt', 'late', 'session', 'turn', 'branch', 'second'):
            rows = run_rows('writing')
            if fault == 'prompt':
                rows.insert(1, event('another', 'prompt'))
            elif fault == 'late':
                rows[1].metadata['evaluation'] = rows[0].metadata.pop('evaluation')
            elif fault == 'session':
                rows[2].session_id = 'another'
            elif fault == 'turn':
                rows[0].metadata['turn_id'] = '1'
                rows[-1].metadata['turn_id'] = '2'
            elif fault == 'branch':
                rows[2].metadata['branch_id'] = '2'
            else:
                rows[-1].metadata['evaluation'] = declaration('writing')
            self.assertIn('task_boundary', task_spec(rows)['reason_codes'], fault)

    def test_turn_zero_cannot_borrow_turn_one_evidence(self):
        rows = run_rows('writing')
        requirements = rows[0].metadata['evaluation']['requirements']
        rows[0].metadata['turn_id'] = 0
        rows[-1].metadata['turn_id'] = '0'
        self.assertEqual('passed', task_spec(rows)['state'])
        rows[-1].metadata['turn_id'] = 1
        self.assertFalse(ordered_turn(*rows))
        self.assertEqual('unknown', review_evidence(rows, requirements)[0]['state'])
        self.assertIn('task_boundary', task_spec(rows)['reason_codes'])

    def test_noncode_declaration_conflicts_with_existing_code_test_scope(self):
        observations = []
        for side in ('before', 'after'):
            rows = load_events(EXAMPLES / f'writing-{side}.jsonl')
            rows[0].metadata['code_start'] = 'demo-v1'
            if side == 'before':
                rows[-1].metadata['coverage'] = 90
            test = load_events(EXAMPLES / f'retest-{side}.jsonl')[-2]
            test.session_id = rows[0].session_id
            rows.insert(1, test)
            observations.append(inspect_run(rows))
        pair = verify(*(base for _, base in observations))
        self.assertFalse(pair['verified'])
        self.assertFalse(pair['comparable'])
        self.assertIsNone(pair['strict_reduction'])
        self.assertIn('code_scope_conflict', pair['quality']['reason_codes'])
        for public, _ in observations:
            self.assertIn('code_scope_conflict', public['missing'])
            self.assertEqual('unknown', public['acceptance_state'])

    def test_code_start_and_python_alone_do_not_establish_test_scope(self):
        rows = load_events(EXAMPLES / 'writing-after.jsonl')
        rows[0].metadata['code_start'] = 'demo-v1'
        command = event('draw', 'shell')
        command.session_id = rows[0].session_id
        command.tool, command.input, command.output = 'python', {'cmd': 'python draw.py'}, 'done'
        rows.insert(1, command)
        public, _ = inspect_run(rows)
        self.assertEqual([], public['missing'])
        self.assertEqual('passed', public['acceptance_state'])

    def test_direct_code_profile_uses_runner_and_coverage(self):
        legacy = load_events(EXAMPLES / 'retest-before.jsonl')
        self.assertEqual('passed', assess_profile('code', task_spec(legacy), legacy)['state'])
        rows = run_rows('writing', 'code')
        rows[0].metadata['code_start'] = 'demo-v1'
        spec = rows[0].metadata['evaluation']
        test = load_events(EXAMPLES / 'retest-after.jsonl')[-2]
        test.session_id = rows[0].session_id
        rows.insert(1, test)
        original = deepcopy(rows)
        result = assess_profile('code', spec, rows)
        self.assertEqual('unknown', result['state'])
        self.assertIn('coverage', result['reason_codes'])
        self.assertEqual(1, result['missing'])
        self.assertEqual(original, rows)
        rows[-1].metadata['coverage'] = 90
        result = assess_profile('code', spec, rows)
        self.assertEqual('passed', result['state'])
        self.assertGreater(result['required'], 0)
        self.assertEqual(result['required'], result['passed'])
        spec['test_ids'] = ['hidden-omitted']
        result = assess_profile('code', spec, rows)
        self.assertEqual('failed', result['state'])
        self.assertIn('required_cases', result['reason_codes'])
        del spec['test_ids']
        del test.metadata['test_ids']
        self.assertIn('test_ids', assess_profile('code', spec, rows)['reason_codes'])
        rows.pop(1)
        self.assertIn('test_targets', assess_profile('code', spec, rows)['reason_codes'])

    def test_invalid_saved_tasks_do_not_inject_labels_or_pass(self):
        task = task_spec(run_rows('writing'))
        for value in (None, [], {}, {'mode': 'legacy'}, dict(task, fingerprint='x'),
                      dict(task, state='hidden'), dict(task, reason_codes=['hidden']),
                      dict(task, scenarios=['hidden']), dict(task, profiles={}),
                      dict(task, profiles={'writing': dict(task['profiles']['writing'], passed=True)})):
            result = compare_quality({'task': task}, {'task': value})
            self.assertIn('task_invalid', result['reason_codes'])
            self.assertNotIn('hidden', json.dumps(result))
        self.assertIn('task_invalid', compare_quality({}, {})['reason_codes'])
        damaged = task_spec([])
        damaged['profiles']['code']['required'] = False
        self.assertIn('task_invalid', compare(damaged, damaged))

    def test_saved_checklist_still_matches_passed_task(self):
        rows = run_rows('writing')
        base = dict(task=task_spec(rows), acceptance=snapshot(rows))
        self.assertFalse(compare_quality(base, base)['reason_codes'])
        for replacement in (dict(state='unknown', checks=None), dict(state='recorded', checks={'a'*64: True})):
            changed = dict(base, acceptance=replacement)
            self.assertIn('task_invalid', compare_quality(changed, changed)['reason_codes'])
        del base['acceptance']
        self.assertIn('task_invalid', compare_quality(base, base)['reason_codes'])
