import unittest
from pathlib import Path

from agent_lens.analyze import analyze, compare
from agent_lens.schema import load_events

ROOT = Path(__file__).resolve().parents[1]


class CompareTests(unittest.TestCase):
    def test_agents_revision_delta_is_reported_with_run_delta(self):
        before = analyze(load_events(ROOT / 'examples/revisions/before.jsonl'), ROOT / 'examples/revisions/before-project')
        after = analyze(load_events(ROOT / 'examples/revisions/after.jsonl'), ROOT / 'examples/revisions/after-project')
        result = compare(before, after)
        self.assertEqual(result['delta']['score_delta'], 17)
        self.assertEqual(result['delta']['failures'], -1)
        self.assertEqual(result['agents_md']['delta']['lines'], -7)
        self.assertEqual(result['agents_md']['delta']['bytes'], -242)


if __name__ == '__main__':
    unittest.main()
