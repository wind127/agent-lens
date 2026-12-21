from pathlib import Path
import unittest
from agent_lens.schema import load_events
from agent_lens.analyze import analyze

ROOT = Path(__file__).resolve().parents[1]

class AntigravityAdapterTests(unittest.TestCase):
    def test_transcript_steps_are_normalized_with_tool_and_result_evidence(self):
        events = load_events(ROOT / 'tests/fixtures/antigravity-transcript.jsonl', 'antigravity')
        self.assertEqual(events[0].kind, 'prompt')
        self.assertEqual(events[0].input, 'Fix the failing auth test')
        self.assertEqual(events[0].metadata['model'], 'gemini-4-neon-high')
        self.assertEqual(events[1].kind, 'file_read')
        self.assertEqual(events[1].path, 'src/auth.py')
        self.assertEqual(events[1].tokens_in, 120)
        self.assertEqual(events[2].kind, 'tool_result')
        self.assertEqual(events[2].parent_id, events[1].parent_id)
        self.assertEqual(events[5].parent_id, events[4].parent_id)
        self.assertEqual(events[4].kind, 'shell')
        self.assertEqual(events[5].status, 'error')
        self.assertEqual(events[6].kind, 'subagent')

    def test_antigravity_failures_feed_the_analyzer(self):
        events = load_events(ROOT / 'tests/fixtures/antigravity-transcript.jsonl', 'antigravity')
        summary = analyze(events)
        self.assertEqual(summary['failures'], 1)
        self.assertEqual(summary['tools'][0]['name'], 'view_file')
        self.assertEqual(summary['files'], [{'path': 'src/auth.py', 'count': 1, 'reads': 1, 'writes': 0}])
        self.assertEqual(summary['reread_count'], 0)

if __name__ == '__main__':
    unittest.main()
