import unittest
from pathlib import Path

from agent_lens.replay import build_replay
from agent_lens.schema import load_events

ROOT = Path(__file__).resolve().parents[1]


class ReplayTests(unittest.TestCase):
    def test_replay_preserves_real_timestamp_offsets(self):
        events = load_events(ROOT / 'tests/fixtures/codex-real.jsonl', 'codex')
        rows = build_replay(events)
        self.assertEqual(len(rows), len(events))
        self.assertEqual(rows[0]['offset_ms'], 0)
        self.assertEqual(rows[1]['delay_ms'], 1000)
        self.assertEqual(rows[-1]['offset_ms'], 6000)
        self.assertEqual(rows[2]['kind'], 'shell')


if __name__ == '__main__':
    unittest.main()
