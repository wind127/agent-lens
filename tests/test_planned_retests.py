"""Synthetic pair plans, missing runs and distinct measurement conditions."""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest

from agent_lens.cli import main
from agent_lens.preflight import inspect_run, preflight
from agent_lens.schema import load_events
from agent_lens.series import review_series
from agent_lens.verification import cohort, verify

EXAMPLES = Path(__file__).resolve().parents[1] / 'examples'


class PlannedRetests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.before = [self.trace('before', name) for name in 'ABC']
        self.after = [self.trace('after', name) for name in 'CBA']
        self.plan = self.folder / 'private-selector.json'
        self.plan.write_text(json.dumps(dict(before=['private-A', 'private-B', 'private-C'],
                                             after=['private-C', 'private-A'])), encoding='utf8')

    def trace(self, stage, name):
        path = self.folder / (stage + name + '.jsonl')
        rows = (EXAMPLES / f'retest-{stage}.jsonl').read_text(encoding='utf8').splitlines()
        records = [json.loads(row) for row in rows]
        for row in records:
            row['session_id'] += '-' + name
            row['ts'] = row['ts'].replace('09:', {'A': '10:', 'B': '11:', 'C': '12:'}[name])
        # A and C are each comparable only with their own model.
        records[0]['metadata']['model'] = 'private-engine-' + ('2' if name == 'C' else '1')
        path.write_text('\n'.join(map(json.dumps, records)), encoding='utf8')
        return path

    def test_explicit_plan_retains_missing_pair_without_exposing_labels(self):
        args = ['preflight', '--before', *map(str, self.before), '--after', *map(str, self.after[::2]),
                '--json', '--pair-plan', str(self.plan), '--require-comparable']
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(1, main(args))
        self.assertNotIn('private-', out.getvalue())
        data = json.loads(out.getvalue())
        self.assertEqual((3, 2, 2, 1), tuple(data[k] for k in ('pairs','comparable','verified','missing_retests')))
        self.assertEqual([True, False, True], [r['verified'] for r in data['samples']])
        self.assertIsNone(data['samples'][1]['reduction'])
        self.assertEqual('missing_retest', data['samples'][1]['status'])
        self.assertIsNone(data['median_reduction'])
        self.assertEqual([2, 2], [g['median_reduction'] for g in data['groups']])
        self.assertEqual([1, 3], [g['pairs'][0] for g in data['groups']])

    def test_project_review_and_preflight_use_the_same_mapping(self):
        data = review_series(list(map(load_events,self.before)), list(map(load_events,self.after[::2])),
                             EXAMPLES/'project', pair_plan=json.loads(self.plan.read_text(encoding='utf8')))
        results = data['evaluation']
        self.assertIsNone(results['delta'])
        self.assertFalse(results['comparable'])
        self.assertIsNone(data['review']['cohort']['delta'])
        v = results['verification']
        self.assertEqual((3, 2, 1), (v['total_pairs'], v['valid_pairs'], v['missing_retests']))
        self.assertEqual([], v['metrics'])
        self.assertEqual([True, False, True], [p['verified'] for p in v['pairs']])
        self.assertEqual([[1], [3]], [g['pairs'] for g in v['groups']])
        self.assertNotIn('private-', json.dumps(v))

    def test_bad_or_reused_identifiers_are_rejected_without_echoing_values(self):
        args = ['preflight','--before',*map(str,self.before),'--after',*map(str,self.after[::2]),
                '--pair-plan', str(self.plan)]
        for keys in (['A','A'],['A','private-extra'],['A'],['A',None],['A',' ']):
            self.plan.write_text(json.dumps(dict(before=list('ABC'),after=keys)),encoding='utf8')
            with redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit):
                main(args)
            self.assertNotIn('private-',err.getvalue())
        with self.assertRaises(ValueError):
            preflight(self.before, self.after[::2])
        with self.assertRaises(ValueError):
            cohort([{},{}],[{}])

    def test_condition_groups_and_signed_reductions(self):
        def snap(path):
            return inspect_run(load_events(path))[1]
        a,b,c = map(snap,self.before)
        z,y,x = map(snap,self.after)
        self.assertEqual(-2,verify(x,a)['strict_reduction'])
        with self.assertRaisesRegex(ValueError, 'Duplicate'):
            cohort([a,b], [x,x])
        self.assertEqual(0,verify(a,b)['strict_reduction'])
        self.assertIsNone(verify(a,z)['strict_reduction'])
        result = cohort([a,y,c],[x,b,z])
        self.assertFalse(result['metrics'])
        self.assertEqual([[1,2],[3]], [g['pairs'] for g in result['groups']])
        rows = result['groups'][0]['metrics']
        r = next(row for row in rows if row['id']=='candidate_calls')
        self.assertEqual((-2,0,2),(r['min'], r['median'], r['max']))

    def test_cache_mix_does_not_change_within_group_results(self):
        def snaps(paths):
            return [inspect_run(load_events(p))[1] for p in paths]
        a,b,c = snaps(self.before)
        z,y,x = snaps(self.after)
        for cold in (1, 2):
            for i,(old,new) in enumerate(zip((a,b,c), (x,y,z))):
                for s in (old,new):
                    s['conditions']['model'] = 'same'
                    s['conditions']['cache_state'] = 'cold' if i < cold else 'warm'
                old['metrics']['activity_ms'] = 1200
                new['metrics']['activity_ms'] = 1100 if i < cold else 1220
            result = cohort([a,b,c], [x,y,z])
            self.assertFalse(result['metrics'])
            rows = [next(r for r in g['metrics'] if r['id'] == 'activity_ms') for g in result['groups']]
            self.assertEqual([(cold,100), (3-cold,-20)], [(r['n'], r['median']) for r in rows])

    def test_plan_with_no_retests_preserves_every_unknown(self):
        result = preflight(self.before, [], pair_plan=dict(before=list('ABC'), after=[]))
        self.assertEqual(3, result['missing_retests'])
        self.assertEqual(3, result['pairs'])
        self.assertEqual(0, result['verified'])
        self.assertIsNone(result['median_reduction'])

    def test_preflight_joins_a_separate_effect_plan_and_writes_a_safe_report(self):
        from test_effects import study, trace
        from agent_lens.verification import fingerprint
        design = study(4)
        registered = self.folder/'design.json'
        registered.write_text(json.dumps(design), encoding='utf8')
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(0, main(['plan-id', str(registered)]))
        self.assertEqual(fingerprint(design), out.getvalue().strip())

        def write(side, i):
            name = self.folder / (side + str(i) + '.jsonl')
            name.write_text('\n'.join(json.dumps(e.to_dict()) for e in trace(design, i, side)), encoding='utf8')
            return str(name)
        files = dict(before=['private-2', 'private-1', 'private-0'], after=['private-0', 'private-2'])
        self.plan.write_text(json.dumps(files), encoding='utf8')
        page = self.folder/'effect.html'
        args = ['preflight', '--before', *(write('before', i) for i in (2, 1, 0)),
                '--after', *(write('after', i) for i in (0, 2)), '--pair-plan', str(self.plan),
                '--effect-plan', str(registered), '--lang', 'zh']
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(1, main([*args, '--effect-report', str(page), '--require-comparable', '--json']))
        result = json.loads(out.getvalue())['effects']
        self.assertEqual((4, 2, 2), tuple(result[k] for k in ('planned', 'observed', 'resource_pairs')))
        self.assertEqual([3, 2, 1, None], [p['selection'] for p in result['pairs']])
        html = page.read_text(encoding='utf8')
        for word in ('private-', 'example-model', 'Source A', 'sources.md', 'draft-v1', fingerprint(design)):
            self.assertNotIn(word, html + out.getvalue())
        self.assertNotIn('<script', html)
        for i in range(1, 5):
            self.assertIn(f'href="#pair-{i}"', html)
            self.assertIn(f'id="pair-{i}"', html)
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(0, main(args))
        for term in ('预定 4', '步骤 1', '200 ms', '缺少基线', '缺少复测', '核查 #5'):
            self.assertIn(term, html)
            self.assertIn(term, out.getvalue())
        with self.assertRaisesRegex(ValueError, 'pair plan'):
            preflight(self.before, self.after, effect_plan=design)

    def test_extra_or_mislabeled_input_cannot_support_a_registered_result(self):
        from test_effects import study, trace
        design = study(2)
        labels = dict(before=['private-0', 'private-1'], after=['private-0', 'private-1'])
        selected = [[trace(design, i, side) for i in seq]
                    for side,seq in (('before', [0,1]), ('after', [1,0]))]
        with self.assertRaisesRegex(ValueError, 'label'):
            review_series(*selected, EXAMPLES/'project', pair_plan=labels, effect_plan=design)
