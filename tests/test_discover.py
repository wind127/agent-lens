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

if __name__ == '__main__':
    unittest.main()
