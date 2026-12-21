from __future__ import annotations

import json
import mimetypes
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .analyze import analyze
from .replay import build_replay
from .schema import load_events

ROOT = Path(__file__).resolve().parent.parent
WEB = Path(__file__).resolve().parent / 'web'
if not WEB.exists():
    WEB = ROOT / 'web'

class Handler(BaseHTTPRequestHandler):
    events = []
    replay = []
    summary = {}
    project = None

    def log_message(self, fmt, *args):
        return

    def _send(self, status=200, content_type='application/json', body=b''):
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Access-Control-Allow-Origin', '*')
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        route = urlparse(self.path).path
        if route == '/api/events':
            self._send(body=json.dumps([e.to_dict() for e in self.events], ensure_ascii=False).encode())
            return
        if route == '/api/summary':
            self._send(body=json.dumps(self.summary, ensure_ascii=False).encode())
            return
        if route == '/api/replay':
            self._send(body=json.dumps(self.replay, ensure_ascii=False).encode())
            return
        if route == '/api/health':
            self._send(body=b'{"ok":true,"name":"agent-lens"}')
            return
        rel = 'index.html' if route in {'/', ''} else route.lstrip('/')
        path = (WEB / rel).resolve()
        if WEB.resolve() not in path.parents and path != WEB.resolve():
            self._send(403, body=b'forbidden'); return
        if not path.exists() or not path.is_file():
            self._send(404, body=b'not found'); return
        content_type = mimetypes.guess_type(path.name)[0] or 'application/octet-stream'
        self._send(200, content_type, path.read_bytes())


def serve(trace_path: str | Path, project: str | Path | None, port: int = 8765, open_browser: bool = True, source: str = 'auto') -> str:
    Handler.events = load_events(trace_path, source)
    Handler.replay = build_replay(Handler.events)
    Handler.summary = analyze(Handler.events, project)
    Handler.project = project
    server = ThreadingHTTPServer(('127.0.0.1', port), Handler)
    url = f'http://127.0.0.1:{server.server_port}'
    if open_browser:
        threading.Timer(0.25, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return url


