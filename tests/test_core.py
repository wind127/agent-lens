import json
import tempfile
import unittest
from pathlib import Path

from agent_lens.analyze import analyze
from agent_lens.schema import load_events

ROOT = Path(__file__).resolve().parents[1]

class CoreTests(unittest.TestCase):
    def test_canonical_demo(self):
        events = load_events(ROOT / 'examples/demo.jsonl')
        summary = analyze(events, ROOT / 'examples/project')
        self.assertEqual(len(events), 8)
        self.assertEqual(summary['failures'], 1)
        self.assertEqual(summary['repeated_reads'][0]['count'], 2)
        self.assertGreater(summary['rationality_score'], 0)

    def test_claude_tool_use_is_normalized(self):
        events = load_events(ROOT / 'tests/fixtures/claude.jsonl', 'claude_code')
        self.assertEqual(events[0].kind, 'prompt')
        self.assertEqual(events[1].kind, 'file_read')
        self.assertEqual(events[1].path, 'src/auth.py')
        self.assertEqual(events[2].kind, 'tool_result')

    def test_generic_and_codex_like_records_keep_tool(self):
        events = load_events(ROOT / 'tests/fixtures/codex.jsonl', 'codex')
        self.assertEqual(len(events), 2)
        self.assertTrue(events[0].tool)
        self.assertEqual(events[0].kind, 'shell')

    def test_codex_rollout_records_use_dedicated_adapter(self):
        events = load_events(ROOT / 'tests/fixtures/codex-real.jsonl', 'codex')
        self.assertEqual(events[0].metadata['record_role'], 'session_meta')
        self.assertEqual(events[1].kind, 'prompt')
        self.assertEqual(events[2].kind, 'shell')
        self.assertEqual(events[2].parent_id, 'call-read')
        self.assertEqual(events[3].kind, 'tool_result')
        self.assertEqual(events[4].kind, 'file_write')
        self.assertEqual(events[5].tokens_in, 120)

    def test_claude_code_pairs_tool_use_and_result(self):
        events = load_events(ROOT / 'tests/fixtures/claude-real.jsonl', 'claude_code')
        self.assertEqual(events[0].kind, 'prompt')
        self.assertEqual(events[1].kind, 'file_read')
        self.assertEqual(events[1].parent_id, 'toolu-read')
        self.assertEqual(events[2].kind, 'tool_result')
        self.assertEqual(events[2].tool, 'Read')
        self.assertEqual(events[3].kind, 'shell')
        self.assertEqual(events[4].status, 'ok')
        self.assertEqual(events[5].duration_ms, 5000)

    def test_malformed_lines_remain_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'bad.jsonl'
            path.write_text('{"kind":"prompt","input":"hi"}\nnot-json\n', encoding='utf8')
            events = load_events(path)
            self.assertEqual(len(events), 2)
            self.assertEqual(events[1].name, 'Unparsed line')

if __name__ == '__main__':
    unittest.main()
