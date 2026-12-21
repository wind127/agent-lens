import json
from pathlib import Path
import unittest

from agent_lens.schema import load_events
from agent_lens.advisor import evidence, prompt
from agent_lens.series import review_series


class ProjectTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(__file__).resolve().parents[1] / 'examples'
        self.before, self.after = [[load_events(self.root / f'series-{stage}-{n}.jsonl') for n in (1,2)]
                                   for stage in ('before','after')]

    def test_paired_review(self):
        report = review_series(self.before, self.after, self.root/'context-project')
        self.assertEqual({g['code'] for g in report['groups']},{'failed_retry','redundant_read'})
        self.assertEqual(report['evaluation']['matched_checks'],2)
        self.assertEqual(report['evaluation']['delta']['same_text'], -2)
        self.assertEqual(report['evaluation']['delta']['retries'], -2)
        self.assertTrue(all(g['after_sessions']==0 and len(g['evidence'])==2 for g in report['groups']))
        self.assertIn('router.py',json.dumps(report['groups']))
        packet = prompt(evidence(report['review']))
        self.assertIn('sessions',packet)
        for secret in ('router.py','demo-before','pytest -q','Check route','return user'):
            self.assertNotIn(secret,packet)

    def test_missing_checks_and_mirror(self):
        with self.assertRaises(ValueError):
            review_series([self.before[0],self.before[0]],[],self.root)
        with self.assertRaises(ValueError):
            review_series(self.before,self.before,self.root)
        self.after[0].pop()
        report = review_series(self.before,self.after,self.root)
        self.assertEqual(report['evaluation']['matched_checks'],1)
        self.assertFalse(report['evaluation']['comparable'])

    def test_cross_project_and_edit_guards(self):
        self.before[0][1].path = '/elsewhere/router.py'
        self.before[0][1].metadata.clear()
        self.before[0][2].path = '/elsewhere/router.py'
        self.before[0][2].metadata.clear()
        report = review_series(self.before,[],self.root)
        self.assertEqual([g['code'] for g in report['groups']],['failed_retry'])
