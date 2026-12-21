import io
import json
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from agent_lens.analyze import analyze
from agent_lens.replay import build_replay
from agent_lens.schema import Event, load_events, read_events
from agent_lens.server import Handler

ROOT = Path(__file__).resolve().parents[1]


class EvidenceTests(unittest.TestCase):
    def test_failure_signals_come_from_outcomes_not_prompts_or_configuration(self):
        events = [
            Event("a", "s", "", "unknown", input={"tools": [{"description": "Report an error"}]}),
            Event("b", "s", "", "prompt", input="Fix the failed test."),
            Event("c", "s", "", "shell", input={"command": "grep error app.log"}),
            Event("d", "s", "", "assistant", output="No exception was raised."),
            Event("e", "s", "", "tool_result", output="Process exited with code 0\nOutput:\nerror handler"),
            Event("f", "s", "", "tool_result", output={"exit_code": 1}),
            Event("g", "s", "", "shell", status="error"),
            Event("h", "s", "", "tool_result", output="2 failed, 3 passed"),
        ]
        result = analyze(events)
        self.assertEqual(result["failure_indices"], [5, 6, 7])
        self.assertEqual(result["failures"], 3)

    def test_explicit_result_flags_override_generic_completed_status(self):
        events = [
            Event("a", "s", "", "shell", status="completed", output={"exitCode": 3}),
            Event("b", "s", "", "tool_result", status="ok", input={"is_error": True}),
            Event("c", "s", "", "tool_result", status="ok", output="Process exited with code 1\nOutput:\n"),
            Event("d", "s", "", "shell", status="ok", output="Error handling is enabled"),
            Event("e", "s", "", "tool_result", output={"exit_code": 0, "text": "Error fixture"}),
        ]
        self.assertEqual(analyze(events)["failure_indices"], [0, 1, 2])

    def test_malformed_json_remains_inspectable_from_cli(self):
        events = read_events(io.StringIO('{"truncated"'), Path("broken.json"))
        self.assertEqual(events[0].kind, "unknown")
        self.assertEqual(events[0].output, '{"truncated"')
        self.assertEqual(events[0].ts, "")

    def test_missing_times_do_not_create_artificial_replay_gaps(self):
        events = read_events(io.StringIO(
            '{"kind":"prompt","ts":"2025-01-01T00:00:02Z"}\n'
            'unparsed\n'
            '{"kind":"file_read","path":"src/auth.py"}\n'
            '{"kind":"file_write","timestamp":"2025-01-01T00:00:05Z"}\n'
        ), Path("session.jsonl"))
        self.assertEqual([r["offset_ms"] for r in build_replay(events)], [0, 0, 0, 3000])

    def test_codex_marks_nonzero_exit_and_finds_patch_path(self):
        events = read_events(io.StringIO(
            '{"type":"response_item","payload":{"type":"function_call_output","output":"Process exited with code 2"}}\n'
            '{"type":"event_msg","payload":{"type":"patch_apply_end","success":true,"changes":[{"path":"src/a.py"}]}}\n'
        ), Path("rollout-demo.jsonl"))
        self.assertEqual(events[0].status, "error")
        self.assertEqual(events[1].path, "src/a.py")
        self.assertEqual(analyze(events)["failure_indices"], [0])


class DashboardServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        class Demo(Handler):
            project = ROOT / "examples/project"
            events = load_events(ROOT / "examples/demo.jsonl")
            summary = analyze(events, project)
            replay = build_replay(events)
            trace_name = "demo.jsonl"
            demo = True

        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Demo)
        cls.url = f"http://127.0.0.1:{cls.server.server_port}"
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=2)

    def upload(self, name, body, origin=None, mime="application/octet-stream"):
        request = Request(self.url + "/api/open?name=" + name, data=body,
                          headers={"Content-Type": mime, "Origin": origin or self.url})
        with urlopen(request, timeout=5) as response:
            return json.load(response)

    def test_open_uses_same_adapters_scores_and_timing_as_cli(self):
        for fixture in ["codex-real.jsonl", "claude-real.jsonl", "cursor-real.jsonl",
                        "antigravity-transcript.jsonl", "cline-real.json", "opencode-real.jsonl"]:
            with self.subTest(fixture=fixture):
                path = ROOT / "tests/fixtures" / fixture
                opened = self.upload(fixture, path.read_bytes())
                events = load_events(path)
                self.assertEqual(opened["replay"], build_replay(events))
                trace = opened["summary"].pop("trace")
                self.assertEqual(trace["name"], fixture)
                self.assertFalse(trace["demo"])
                self.assertTrue(trace["title"])
                self.assertTrue(trace["agent"])
                self.assertIn("model", trace)
                self.assertNotIn("key", trace)
                self.assertEqual(opened["summary"], analyze(events, ROOT / "examples/project"))
        with urlopen(self.url + "/api/summary", timeout=5) as response:
            original = json.load(response)
        self.assertEqual(original["trace"], {"name": "demo.jsonl", "demo": True})
        self.assertEqual(original["events"], 8)

    def test_utf8_file_name_is_a_hint_not_a_server_path(self):
        body = '{"kind":"prompt","input":"请运行测试"}'.encode("utf-8-sig")
        opened = self.upload("..%2F%E6%B5%8B%E8%AF%95.jsonl", body)
        self.assertEqual(opened["summary"]["trace"]["name"], "测试.jsonl")
        self.assertEqual(opened["replay"][0]["input"], "请运行测试")
        self.assertEqual(opened["summary"]["rationality_score"], 100)

    def test_malformed_empty_or_cross_origin_uploads_are_rejected(self):
        for filename, payload, options, expected in (
            ("session.json", b"{", {}, 422),
            ("session.jsonl", b"not a trace", {}, 422),
            ("session.jsonl", b"", {}, 400),
            ("session.jsonl", b"{}", {"origin": "https://example.org"}, 403),
            ("session.jsonl", b"{}", {"mime": "text/plain"}, 415),
        ):
            with self.subTest(expected=expected):
                with self.assertRaises(HTTPError) as error:
                    self.upload(filename, payload, **options)
                self.assertEqual(error.exception.code, expected)
                error.exception.close()

    def test_local_assets_and_private_api(self):
        with urlopen(self.url, timeout=5) as response:
            page = response.read().decode("utf-8")
            self.assertNotIn("fonts.googleapis", page)
            self.assertIn('lang="en"', page)
        for asset in ["review.js", "ui.js", "app.js", "styles.css", "lens.svg", "observatory.svg", "api/replay"]:
            with urlopen(self.url + "/" + asset, timeout=5) as response:
                self.assertEqual(response.status, 200)
                self.assertNotIn("Access-Control-Allow-Origin", response.headers)
                self.assertIn("default-src 'self'", response.headers["Content-Security-Policy"])
