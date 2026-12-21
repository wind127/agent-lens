import io
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agent_lens.catalog import describe_session, session_catalog
from agent_lens.discover import discover, is_trusted_trace
from agent_lens.schema import load_events, read_events


class SessionCatalogTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name).resolve()

    def put(self, name, body='{"kind":"prompt"}\n'):
        path = self.home / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding='utf-8')
        return path

    def test_catalog_has_no_global_cutoff_and_does_not_open_transcripts(self):
        for i in range(42):
            self.put(f'.codex/sessions/2026/01/01/rollout-{i}.jsonl')
        self.put('.claude/projects/demo/conversation.jsonl')
        self.put('.cursor/projects/example/agent-transcripts/abc/abc.txt')
        self.put('.cursor/projects/example/terminals/1.txt')
        self.put('.cursor/projects/example/notes.txt')
        self.put('.cline/data/tasks/test-42/ui_messages.json')
        self.put('.cline/data/tasks/test-42/api_conversation_history.json')
        self.put('.gemini/antigravity/brain/test-23/.system_generated/logs/transcript.jsonl')
        self.put('.gemini/antigravity/brain/test-23/.system_generated/logs/transcript_full.jsonl')
        self.put('.local/share/opencode/sessions/ses_example.jsonl')
        with patch.object(Path, 'open', side_effect=AssertionError('read a conversation')):
            rows = session_catalog(self.home)
        self.assertEqual(len(discover(self.home)), 40)
        self.assertEqual(len(rows), 47)
        self.assertTrue(all(is_trusted_trace(c.path, c.harness, self.home) for c, _ in rows))
        info = {d['source']: d for _, d in rows}
        self.assertEqual(len(info), 6)
        self.assertEqual(info['antigravity']['title'], 'test-23')
        self.assertEqual(info['antigravity']['name'], 'transcript_full.jsonl')
        self.assertEqual(info['cline']['session_id'], 'test-42')
        self.assertEqual(info['cursor']['name'], 'abc.txt')
        self.assertNotIn(str(self.home), json.dumps(list(info.values())))

    def test_codex_names_models_and_prompt_privacy(self):
        path = self.put('.codex/sessions/rollout-2026-01-01T10-00-00-id-1.jsonl',
                        '{"type":"session_meta","payload":{"id":"id-1","originator":"Codex Desktop"}}\n'
                        '{"type":"turn_context","payload":{"model":"test-model"}}\n')
        self.put('.codex/sessions/rollout-id-2.jsonl')
        self.put('.codex/sessions/rollout-id-3.jsonl')
        self.put('.codex/session_index.jsonl', '{"id":"id-2","thread_name":"old"}\n'
                 '{"id":"id-2","thread_name":"新名称"}\n{"broken":')
        db = sqlite3.connect(self.home / '.codex/state_5.sqlite')
        try:
            db.execute('CREATE TABLE threads(id, name, model, originator, title, first_user_message)')
            db.execute("INSERT INTO threads VALUES('id-1','Project A','test-model','Codex Desktop','secret','secret')")
            db.execute("INSERT INTO threads VALUES('id-3',NULL,NULL,NULL,'private prompt','private prompt')")
            db.commit()
        finally:
            db.close()
        info = {d['session_id']: d for _, d in session_catalog(self.home)}
        self.assertEqual(info['id-1']['title'], 'Project A')
        self.assertEqual(info['id-1']['agent'], 'Codex Desktop')
        self.assertEqual(info['id-1']['model'], 'test-model')
        self.assertEqual(info['id-2']['title'], '新名称')
        self.assertEqual(info['id-3']['title'], 'id-3')
        events = load_events(path)
        self.assertEqual(describe_session(path, events, local=True, home=self.home), info['id-1'])
        with patch.object(Path, 'stat', side_effect=AssertionError('upload touched disk')):
            uploaded = describe_session(path, events)
        self.assertEqual(uploaded['title'], 'id-1')
        self.assertEqual(uploaded['model'], 'test-model')
        self.assertEqual(uploaded['agent'], 'Codex Desktop')

    def test_unavailable_database_and_missing_identity(self):
        self.put('.codex/state_5.sqlite', 'not a database')
        self.put('.codex/sessions/rollout-a.jsonl')
        self.put('.codex/session_index.jsonl', '{"id":"a","thread_name":"Session A"}\n')
        info = session_catalog(self.home)[0][1]
        self.assertEqual(info['title'], 'Session A')
        self.assertEqual(info['model'], '')
        self.assertEqual(info['agent'], 'Codex')

    def test_claude_index_and_explicit_upload_metadata(self):
        self.put('.claude/projects/demo/a.jsonl')
        self.put('.claude/projects/demo/sessions-index.json',
                 '{"entries":[{"sessionId":"a","summary":"Refactor tests","firstPrompt":"private"}]}')
        self.assertEqual(session_catalog(self.home)[0][1]['title'], 'Refactor tests')
        stream = io.StringIO('{"type":"custom-title","sessionId":"a","customTitle":"Title"}\n'
                             '{"type":"assistant","sessionId":"a","message":{"model":"model-a"}}\n'
                             '{"type":"assistant","sessionId":"a","message":{"model":"model-b"}}\n')
        path = Path('upload.jsonl')
        info = describe_session(path, read_events(stream, path))
        self.assertEqual(info['title'], 'Title')
        self.assertEqual(info['agent'], 'Claude Code')
        self.assertEqual(info['session_id'], 'a')
        self.assertEqual(info['model'], 'model-a / model-b')

    def test_paths_are_rechecked_before_switch(self):
        normal = self.put('.codex/sessions/session.jsonl')
        self.assertTrue(is_trusted_trace(normal, 'codex', self.home))
        self.assertFalse(is_trusted_trace(normal, 'cursor', self.home))
        self.assertFalse(is_trusted_trace(self.put('.codex/sessions/notes.txt'), 'codex', self.home))
        outside = self.put('private/other.jsonl')
        self.assertFalse(is_trusted_trace(outside, 'codex', self.home))
        self.assertFalse(is_trusted_trace(normal.parent / '../../private/other.jsonl', 'codex', self.home))
        link = normal.with_name('alias.jsonl')
        folder = normal.parent / 'linked'
        if os.name == 'nt':
            # Junctions need no administrator or developer-mode privileges.
            import _winapi
            _winapi.CreateJunction(str(outside.parent), str(folder))
        else:
            link.symlink_to(outside)
            folder.symlink_to(outside.parent, target_is_directory=True)
            self.assertFalse(is_trusted_trace(link, 'codex', self.home))
        self.assertFalse(is_trusted_trace(folder / outside.name, 'codex', self.home))
        self.assertEqual([c.path for c, _ in session_catalog(self.home)], [normal])
