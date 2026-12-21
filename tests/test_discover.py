from pathlib import Path
import tempfile
import unittest
from agent_lens.discover import discover, latest

class DiscoverTests(unittest.TestCase):
    def test_discovers_known_harness_roots_by_mtime(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / '.codex' / 'sessions' / '2026' / 'run.jsonl'
            path.parent.mkdir(parents=True)
            path.write_text('{"kind":"prompt"}\n', encoding='utf8')
            rows = discover(root)
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0].harness, 'codex')
            self.assertEqual(latest(root).path, path)

    def test_discovers_antigravity_brain_transcript_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / '.gemini' / 'antigravity-cli' / 'brain' / 'conv-123' / '.system_generated' / 'logs'
            folder.mkdir(parents=True)
            transcript = folder / 'transcript_full.jsonl'
            transcript.write_text('{"type":"USER_INPUT","content":"hi"}\n', encoding='utf8')
            (folder / 'other.jsonl').write_text('{"noise":true}\n', encoding='utf8')
            rows = discover(root)
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0].harness, 'antigravity')
            self.assertEqual(rows[0].path, transcript)
if __name__ == '__main__':
    unittest.main()
