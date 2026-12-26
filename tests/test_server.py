import json
import socket
from contextlib import ExitStack
import threading
import unittest
from pathlib import Path
from urllib.request import urlopen
from http.server import ThreadingHTTPServer

from agent_lens.analyze import analyze
from agent_lens.replay import build_replay
from agent_lens.schema import load_events
from agent_lens.server import Handler
from agent_lens import server as dashboard

ROOT = Path(__file__).resolve().parents[1]


class ServerTests(unittest.TestCase):
    def test_dashboard_queues_parallel_connections_before_serving_assets(self):
        # A browser may request scripts and styles before the server accepts its first connection.
        with dashboard.DashboardServer(('127.0.0.1', 0), Handler) as server, ExitStack() as clients:
            for _ in range(8):
                clients.enter_context(socket.create_connection(server.server_address, timeout=2))

    def test_replay_endpoint_returns_timestamp_metadata(self):
        events = load_events(ROOT / 'tests/fixtures/codex-real.jsonl', 'codex')
        Handler.events = events
        Handler.replay = build_replay(events)
        Handler.summary = analyze(events)
        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with urlopen(f'http://127.0.0.1:{server.server_port}/api/replay') as response:
                rows = json.loads(response.read().decode('utf-8'))
            self.assertEqual(len(rows), len(events))
            self.assertEqual(rows[1]['delay_ms'], 1000)
            self.assertEqual(rows[2]['kind'], 'shell')
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)


if __name__ == '__main__':
    unittest.main()
