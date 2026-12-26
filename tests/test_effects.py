"""Paired observations from synthetic, independently timed writing sessions."""
import json
import unittest
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path

from agent_lens import effects
from agent_lens.analyze import analyze
from agent_lens.schema import load_events
from agent_lens.verification import fingerprint

EXAMPLES = Path(__file__).resolve().parents[1] / 'examples'


def study(n=2, *, kind='workflow', metric='activity_ms', statistic='median'):
    versions = dict(rule_revision='r1', workflow_revision='w1', dependencies_revision='d1', triggered=True)
    if kind == 'rule':
        old = dict(versions, rule_line=1)
        new = dict(versions, rule_revision='r2', triggered=False)
    else:
        old = dict(versions, step_id=1)
        new = dict(versions, workflow_revision='w2', step_id=2)
    change = dict(id='private-change', target='AGENTS.md' if kind == 'rule' else 'private-step',
                  change_kind=kind, task_id='private-task', scenarios=['writing'], requirements=['cite'],
                  before=old, after=new, min_pairs=2, resource=dict(metric=metric, statistic=statistic),
                  quality_metric=dict(scenario='writing', id='citation_accuracy', direction='higher', tolerance=0))
    conditions = dict(model='example-model', permissions='read-edit', cache_state='cold', task_scale='one paragraph')
    return dict(windows=[dict(id='A', start='2026-01-01T00:00:00Z', end='2026-02-01T00:00:00Z')],
                changes=[change], pairs=[dict(id=f'private-{i}', change=change['id'], window='A',
                                              conditions=conditions.copy()) for i in range(n)])


def trace(plan, i, side):
    item = plan['pairs'][i]
    change = next(c for c in plan['changes'] if c['id'] == item['change'])
    window = next(w for w in plan['windows'] if w['id'] == item['window'])
    start = datetime.fromisoformat(window['start'].replace('Z', '+00:00'))
    start += timedelta(minutes=i*5 + int((side == 'after') != bool(i % 2)))
    rows = load_events(EXAMPLES / f'writing-{side}.jsonl')
    spec = change[side]
    prompt = rows[0].metadata
    prompt.update(item['conditions'])
    prompt['evaluation']['primary_metric'] = change['resource']['metric']
    prompt['effect'] = dict(plan_digest=fingerprint(plan), pair_id=item['id'], side=side,
                            task_id=change['task_id'], change_id=change['id'], changed_targets=[change['target']],
                            **{key: spec[key] for key in ('rule_revision', 'workflow_revision', 'dependencies_revision')})
    calls = rows[1:-3] if spec['triggered'] else []
    if change['change_kind'] == 'rule' and calls:
        rule = deepcopy(rows[1])
        rule.id, rule.path, rule.input = 'policy', 'AGENTS.md', {}
        rule.output = 'Read sources.md for each claim.'
        rule.metadata = dict(rule_revision='r1')
        rows.insert(1, rule)
        for call in calls:
            call.metadata.update(trigger=dict(kind='rule', event_id='policy', rule_ref=dict(file='AGENTS.md', line=1)))
    else:
        for call in calls:
            call.metadata.update(workflow_revision=spec['workflow_revision'], step_id=spec['step_id'],
                                 requirement_ids=['cite'])
    rows[-1].metadata['effect_trace'] = dict(target=change['target'], triggered=spec['triggered'],
                                            call_refs=[c.id for c in calls], requirement_ids=['cite'])
    for j, event in enumerate(rows):
        event.session_id = f'private-session-{i}-{side}'
        event.ts = (start + timedelta(seconds=j)).astimezone(timezone.utc).isoformat()
    return rows


def capture(rows):
    return effects.observe(rows, analyze(rows, include_context=True))


def pair(plan, i=0, *, change_before=None, change_after=None, missing=False):
    a, b = (trace(plan, i, side) for side in ('before', 'after'))
    if change_before:
        change_before(a)
    if change_after:
        change_after(b)
    return dict(id=plan['pairs'][i]['id'], before=capture(a), after=None if missing else capture(b))


def skipped(rows):
    rows[-2].metadata['review'].update(passed=False, skipped=True)
    rows[-1].metadata['acceptance_checks'][0]['passed'] = False


class EffectsTests(unittest.TestCase):
    def test_failure_denominator(self):
        plan = study(10)
        observations = [pair(plan, i, change_after=skipped if i < 4 else None) for i in range(10)]
        data = effects.summarize(plan, observations)
        self.assertEqual((10, 6, 4), (data['planned'], data['resource_pairs'], len(data['excluded'])))
        self.assertEqual(10, sum(data['quality_transitions'].values()))
        self.assertEqual(4, data['quality_transitions']['passed_to_failed'])
        self.assertEqual(6, data['quality_transitions']['passed_to_passed'])
        observations[8]['after'] = None
        data = effects.summarize(plan, observations[-2::-1])
        self.assertEqual((10, 4, 2), (data['planned'], data['resource_pairs'], data['quality_transitions']['unknown']))
        self.assertEqual('missing_retest', data['pairs'][8]['reasons'][0])
        self.assertEqual('missing_baseline', data['pairs'][9]['reasons'][0])
        self.assertNotIn('private-', json.dumps(data))
        self.assertNotIn('example-model', json.dumps(data))

    def test_rule_removal(self):
        plan = study(1, kind='rule')
        data = effects.summarize(plan, [pair(plan)])
        row = data['pairs'][0]
        self.assertTrue(row['linked'])
        self.assertEqual(1, row['before']['rule_line'])
        self.assertEqual([2, 3, 4, 5], row['before']['calls'])
        self.assertFalse(row['after']['triggered'])
        self.assertEqual([], row['after']['calls'])
        self.assertEqual('single_pair', data['groups'][0]['status'])
        def no_trigger(rows):
            del rows[2].metadata['trigger']
        for observation in (pair(plan, change_before=no_trigger),
                            pair(plan, change_after=lambda r: r[-1].metadata.pop('effect_trace'))):
            self.assertFalse(effects.summarize(plan, [observation])['pairs'][0]['linked'])

    def test_single_change_only(self):
        plan = study()
        def extra(rows):
            rows[0].metadata['effect']['changed_targets'].append('private-other')
        def different(rows):
            rows[0].metadata['evaluation']['input_revision'] = 'another'
        def old(rows):
            rows[0].metadata['effect']['plan_digest'] = 'old'
        for fn in (extra, different, old, lambda r: r[0].metadata['effect'].update(dependencies_revision='d2'),
                   lambda r: r[0].metadata.update(model='other'), lambda r: r[0].metadata['effect'].update(side='before')):
            with self.subTest(fn=fn):
                row = effects.summarize(plan, [pair(plan, change_after=fn)])['pairs'][0]
                self.assertFalse(row['linked'])
                self.assertTrue(row['reasons'])
        saved = pair(plan)
        saved['before'].base['definition'] = 'old'
        old_row = effects.summarize(plan, [saved])['pairs'][0]
        self.assertFalse(old_row['linked'])
        self.assertIsNone(old_row['reduction'])

    def test_workflow_only(self):
        plan = study(1)
        row = effects.summarize(plan, [pair(plan)])['pairs'][0]
        self.assertTrue(row['linked'])
        self.assertTrue(row['quality_preserved'])
        self.assertEqual((1, 2), (row['before']['step_id'], row['after']['step_id']))
        self.assertEqual((400, 200), (row['before']['activity_ms'], row['after']['activity_ms']))
        self.assertEqual([1, 2], row['after']['calls'])
        self.assertEqual([4], row['after']['reviews'])
        self.assertEqual(200, row['reduction'])
        for fn in (lambda r: r[-1].metadata['effect_trace'].pop('call_refs'),
                   lambda r: r[-1].metadata['effect_trace'].update(call_refs=['after-1', 'after-1']),
                   lambda r: r[-1].metadata['effect_trace'].update(call_refs=['after-1']),
                   lambda r: r[1].metadata.update(step_id=5),
                   lambda r: r[1].metadata.update(requirement_ids=['unrelated']),
                   lambda r: r[1].metadata.update(workflow_revision='wrong')):
            row = effects.summarize(plan, [pair(plan, change_after=fn)])['pairs'][0]
            self.assertFalse(row['linked'])
            self.assertEqual(200, row['reduction'])  # The paired observation still exists.

    def test_missing_and_skipped_do_not_prove_an_accuracy_gain(self):
        plan = study(2)
        items = [pair(plan, change_before=skipped),
                 pair(plan, 1, change_before=lambda r: r[-2].metadata.pop('review'))]
        data = effects.summarize(plan, items)
        self.assertEqual(['failed', 'unknown'], [r['before']['state'] for r in data['pairs']])
        self.assertEqual([1, 1], [data['quality_transitions'][key] for key in ('failed_to_passed', 'unknown')])
        for row in data['pairs']:
            self.assertIsNone(row['quality_delta'])
            self.assertIsNone(row['quality_preserved'])
            self.assertEqual(1, row['after']['quality']['value'])
        self.assertEqual(0, data['resource_pairs'])

    def test_cache_mix(self):
        plan = study(6)
        plan['windows'].append(dict(id='B', start='2026-02-01T00:00:00Z', end='2026-03-01T00:00:00Z'))
        def duration(total):
            def adjust(rows):
                for event in rows[1:-3]:
                    event.duration_ms = total // len(rows[1:-3])
            return adjust
        for i, item in enumerate(plan['pairs']):
            item['window'] = 'A' if i < 3 else 'B'
            item['conditions']['cache_state'] = 'cold' if i in (0, 1, 3) else 'warm'
        observations = [pair(plan, i, change_before=duration(400),
                             change_after=duration(300 if i in (0, 1, 3) else 420)) for i in range(6)]
        data = effects.summarize(plan, observations)
        early, late = data['trend']
        self.assertEqual([[2, 1], [1, 2]], [[g['planned'] for g in w['groups']] for w in (early, late)])
        self.assertTrue(late['mix_changed'])
        self.assertFalse(late['version_break'])
        for w in (early, late):
            self.assertEqual([100, -20], [g['median'] for g in w['groups']])
            self.assertNotIn('median', w)

    def test_window_gap_and_regression(self):
        plan = study()
        plan['windows'].extend([dict(id='gap', start='2026-02-01T00:00:00Z', end='2026-03-01T00:00:00Z'),
                                dict(id='B', start='2026-03-01T00:00:00Z', end='2026-04-01T00:00:00Z')])
        new = deepcopy(plan['changes'][0])
        new['id'] += '2'
        new['after']['workflow_revision'] = 'w3'
        plan['changes'].append(new)
        plan['pairs'][1].update(window='B', change=new['id'])
        data = effects.summarize(plan, [pair(plan), pair(plan, 1, change_after=skipped)])
        self.assertEqual(2, len(data['groups']))
        self.assertFalse(data['trend'][1]['groups'])
        self.assertTrue(data['trend'][2]['version_break'])
        self.assertEqual(1, data['trend'][2]['groups'][0]['quality_transitions']['passed_to_failed'])
        self.assertIsNone(data['trend'][2]['groups'][0]['median'])
        self.assertEqual([2], data['trend'][2]['groups'][0]['pairs'])

    def test_conflicting_records_do_not_count_as_trigger_proof(self):
        design = study(1, kind='rule')
        def contradict(rows):
            rows[1].metadata['trigger'] = dict(kind='rule', event_id='absent',
                                                rule_ref=dict(file='AGENTS.md', line=1))
        def contradictory_result(rows):
            rows[-2].metadata['trigger'] = dict(kind='rule', event_id='absent',
                                                 rule_ref=dict(file='AGENTS.md', line=1))
        def hidden_revision(rows):
            rows[1].metadata['rule_revision'] = 'another-version'
        for mutation in (contradict, contradictory_result, hidden_revision):
            result = effects.summarize(design, [pair(design, change_after=mutation)])['pairs'][0]
            self.assertFalse(result['linked'])

    def test_out_of_window_time_and_partial_workflow_proof(self):
        plan = study(1)
        for mutation in (lambda r: setattr(r[-1], 'ts', '2026-02-01T00:00:00Z'),
                         lambda r: setattr(r[1], 'duration_ms', 10000),
                         lambda r: r[-1].metadata['effect_trace'].update(step_id=111),
                         lambda r: r[2].metadata.update(steps_complete=False),
                         lambda r: r[-1].metadata.update(notification=True)):
            with self.subTest(mutation=mutation):
                row = effects.summarize(plan, [pair(plan, change_after=mutation)])['pairs'][0]
                self.assertFalse(row['linked'])

    def test_require_registered_scope_and_reject_typos(self):
        for edit in (lambda c: c.update(quality_metic=c.pop('quality_metric')),
                     lambda c: c.update(requirements=[]),
                     lambda c: c.update(scenarios=['unknown'])):
            plan = study(1)
            edit(plan['changes'][0])
            with self.assertRaises(ValueError):
                effects.summarize(plan, [])

    def test_no_plan_and_invalid_selections(self):
        plan = study()
        one = pair(plan)
        self.assertEqual(dict(observed=1, planned=None), effects.summarize(None, [one]))
        for selected in ([one, one], [one, dict(one, id='private-1')], [dict(one, id='private-extra')]):
            with self.assertRaises(ValueError):
                effects.summarize(plan, selected)
        for mutate in (lambda p: p['pairs'].append(p['pairs'][0]),
                       lambda p: p['changes'][0]['before'].update(rule_revision='different'),
                       lambda p: p['changes'][0]['quality_metric'].update(tolerance=-1),
                       lambda p: p['windows'].append(dict(p['windows'][0], id='other')),
                       lambda p: p['changes'][0].update(min_pairs=True)):
            bad = deepcopy(plan)
            mutate(bad)
            with self.assertRaisesRegex(ValueError, 'effect plan'):
                effects.summarize(bad, [one])
