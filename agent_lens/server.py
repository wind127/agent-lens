from __future__ import annotations

import io
import json
import mimetypes
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .analyze import analyze
from .replay import build_replay
from .schema import load_events, read_events

ROOT = Path(__file__).resolve().parent.parent
WEB = Path(__file__).resolve().parent / 'web'
if not WEB.exists():
    WEB = ROOT / 'web'

MAX_UPLOAD = 64 * 1024 * 1024


class Handler(BaseHTTPRequestHandler):
    events = []
    replay = []
    summary = {}
    project = None
    trace_name = ''
    demo = False

    def log_message(self, fmt, *args):
        return

    def _send(self, status=200, content_type='application/json', body=b''):
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Content-Security-Policy', "default-src 'self'; style-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        """Parse a browser-selected file in memory without changing other tabs."""
        url = urlparse(self.path)
        if url.path != '/api/open':
            self._send(404)
            return
        origin = self.headers.get('Origin')
        if origin and origin != 'http://' + self.headers.get('Host', ''):
            self._send(403)
            return
        if self.headers.get_content_type() != 'application/octet-stream':
            self._send(415)
            return
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if not 0 < size <= MAX_UPLOAD:
                self._send(413 if size > MAX_UPLOAD else 400)
                return
            # Never use the request to open a path on disk.
            path = Path(parse_qs(url.query).get('name', ['trace.jsonl'])[0].replace('\\', '/'))
            name = path.name
            if path.suffix.lower() not in {'.json', '.txt', '.jsonl', '.ndjson'}:
                self._send(415)
                return
            with io.StringIO(self.rfile.read(size).decode('utf-8-sig')) as stream:
                source = 'cursor' if path.suffix.lower() == '.txt' else 'auto'
                events = read_events(stream, Path(name), source)
            if not any(e.name != 'Unparsed line' and (e.kind != 'unknown' or e.metadata) for e in events):
                self._send(422)
                return
            summary = analyze(events, self.project)
            summary['trace'] = {'name': name, 'demo': False}
            payload = json.dumps({'summary': summary, 'replay': build_replay(events)}, ensure_ascii=False, allow_nan=False)
            body = payload.encode('utf-8')
        except (ValueError, TypeError, AttributeError, OverflowError, OSError, RecursionError):
            self._send(422)
            return
        self._send(body=body)

    def do_GET(self):
        route = urlparse(self.path).path
        if route == '/api/events':
            self._send(body=json.dumps([e.to_dict() for e in self.events], ensure_ascii=False).encode())
            return
        if route == '/api/summary':
            summary = {**self.summary, 'trace': {'name': self.trace_name, 'demo': self.demo}}
            self._send(body=json.dumps(summary, ensure_ascii=False).encode())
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
        content_type = {'.js': 'text/javascript', '.css': 'text/css', '.html': 'text/html'}.get(path.suffix)
        content_type = content_type or mimetypes.guess_type(path.name)[0] or 'application/octet-stream'
        self._send(200, content_type, path.read_bytes())


def serve(trace_path: str | Path, project: str | Path | None, port: int = 8765, open_browser: bool = True, source: str = 'auto') -> str:
    Handler.trace_name = Path(trace_path).name
    Handler.demo = Path(trace_path).resolve() == (ROOT / 'examples' / 'demo.jsonl').resolve()
    Handler.events = load_events(trace_path, source)
    Handler.replay = build_replay(Handler.events)
    Handler.summary = analyze(Handler.events, project)
    Handler.project = project
    server = ThreadingHTTPServer(('127.0.0.1', port), Handler)
    url = f'http://127.0.0.1:{server.server_port}'
    print(f"Agent Lens running at {url}", flush=True)
    if open_browser:
        threading.Timer(0.25, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return url


