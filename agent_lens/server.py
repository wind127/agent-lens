from __future__ import annotations

import io
import json
import mimetypes
import secrets
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import DATA_ROOT
from .advisor import AdvisorError, LocalModel, Reviews
from .analyze import analyze
from .catalog import describe_session, session_catalog
from .discover import is_trusted_trace
from .instructions import read_instructions, rule_samples
from .replay import build_replay
from .schema import load_events, read_events

ROOT = Path(__file__).resolve().parent.parent
WEB = Path(__file__).resolve().parent / 'web'
if not WEB.exists():
    WEB = ROOT / 'web'

MAX_UPLOAD = 64 * 1024 * 1024
MODEL_SETTINGS = {'settings', 'save', 'test', 'discover', 'activate', 'remove'}
MODEL_ACTIONS = MODEL_SETTINGS | {'review', 'models', 'prompt', 'preview', 'consent', 'cancel'}
DEMO = (DATA_ROOT / 'examples' / 'demo.jsonl').resolve()


class Sessions:
    """Only the server can assign a file to a key. Never interpret a key as a path."""

    def __init__(self, path, events, source='auto', home=None, media_dir=None, session_root=None):
        self.home = home
        self.media_dir = media_dir
        self.session_root = session_root
        self.path = Path(path).resolve()
        self.source = source
        self.lock = threading.Lock()
        self.entries = {}
        self.initial = self.describe(self.path, events, source, 'initial')

    def describe(self, path, events, source, key):
        info = describe_session(path, events, source, local=True, home=self.home)
        if key == 'initial' and self.session_root:
            info['session_root'] = self.session_root
        return dict(info, key=key, demo=path == DEMO)

    def list(self):
        with self.lock:
            previous = {item.path: key for key, item in self.entries.items()}
            entries, options = {}, []
            for item, meta in session_catalog(self.home):
                if item.path == self.path:
                    options.append({**self.initial, 'mtime': item.mtime})
                    continue
                key = previous.get(item.path) or secrets.token_urlsafe(18)
                entries[key] = item
                options.append(dict(meta, key=key, demo=False))
            self.entries = entries
            if not any(item['key'] == 'initial' for item in options):
                options.insert(0, self.initial)
            return options

    def read(self, key):
        if key == 'initial':
            path, source = self.path, self.source
            if not path.is_file() or path.resolve() != path:
                raise FileNotFoundError
        else:
            item = self.entries.get(key)
            if item is None or not is_trusted_trace(item.path, item.harness, self.home):
                raise FileNotFoundError
            path, source = item.path, item.harness
        events = load_events(path, source, media_dir=self.media_dir if key=='initial' else None,
                             session_root=self.session_root if key=='initial' else None)
        return events, self.describe(path, events, source, key)


class DashboardServer(ThreadingHTTPServer):
    # Allow bursts of script and stylesheet connections while the accept loop is busy.
    request_queue_size = max(16, ThreadingHTTPServer.request_queue_size)


class Handler(BaseHTTPRequestHandler):
    sessions = None
    reviews = None
    samples = ()
    events = []
    replay = []
    summary = {}
    project = None
    dependency_files = ()
    trace_name = ''
    demo = False

    def log_message(self, fmt, *args):
        return

    def _send(self, status=200, content_type='application/json', body=b''):
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Content-Security-Policy', "default-src 'self'; style-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass  # The user switched to another trace before this one finished.

    def _local_request(self):
        host = self.headers.get('Host', '').lower()
        origin = self.headers.get('Origin')
        port = self.server.server_port
        return (host in {f'127.0.0.1:{port}', f'localhost:{port}'}
                and (not origin or origin == 'http://' + host)
                and self.headers.get('Sec-Fetch-Site') not in ('cross-site', 'same-site'))

    def _reject_post(self, status):
        # Windows can reset the connection before the client sees the error if
        # we close while its request body is still arriving. Reply immediately,
        # then discard at most one small buffer without parsing the rejected data.
        self.close_connection = True
        self._send(status)
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if size > 0:
                self.connection.settimeout(0.1)
                self.rfile.read1(min(size, 64 * 1024))
        except (OSError, ValueError):
            pass

    def _snapshot(self, summary, info, samples=()):
        data = {**summary, 'trace': info}
        if self.sessions:
            data['project_option'] = str(self.project) if self.project else None
            data['project_bound'] = bool(self.project and info.get('bound', info.get('key') == 'initial'))
        if self.reviews and 'context' in data:
            data['ai'] = self.reviews.register(data['context'], samples)
        return data

    def _review(self, events, info):
        if not any(e.name != 'Unparsed line' and (e.kind != 'unknown' or e.metadata) for e in events):
            self._send(422)
            return
        # A different session or upload never inherits the initial session's rules.
        bound = not self.sessions or (info.get('key') == 'initial' and self.sessions.initial.get('bound',True))
        bound |= parse_qs(urlparse(self.path).query).get('bind') == ['1']
        if self.sessions:
            info['bound'] = bound
        scan = read_instructions(self.project if bound else None)
        summary = analyze(events, scan, include_context=bool(self.reviews),
                          dependency_files=self.dependency_files if bound and self.project else ())
        payload = {'summary': self._snapshot(summary, info, rule_samples(scan)), 'replay': build_replay(events)}
        self._send(body=json.dumps(payload, ensure_ascii=False, allow_nan=False).encode())

    def _advisor(self, operation):
        if not self.reviews:
            self._reject_post(404)
            return
        if self.headers.get_content_type() != 'application/json':
            self._reject_post(415)
            return
        try:
            size = int(self.headers.get('Content-Length', '0'))
            limit = 16384 if operation in MODEL_SETTINGS else 2048
            if not 0 < size <= limit:
                self._reject_post(413 if size > limit else 400)
                return
            data = json.loads(self.rfile.read(size))
            result = self.reviews.handle(operation, data)
            self._send(body=json.dumps(result).encode())
        except (ValueError, RecursionError):
            self._send(400)
        except AdvisorError as exc:
            code = str(exc)
            status = {'expired': 410, 'invalid_request': 400, 'unknown_model': 400,
                      'consent_required': 403, 'settings_changed': 409,
                      'invalid_endpoint': 400, 'invalid_model': 400, 'invalid_key': 400,
                      'invalid_profile': 400, 'profile_limit': 400,
                      'key_required': 400, 'rate_limit': 429, 'unauthorized': 401,
                      'no_evidence': 422, 'timeout': 504, 'busy': 429}.get(code, 502)
            self._send(status, body=json.dumps({'error': code}).encode())

    def _retest(self):
        """Only compare the selected bytes. Do not open referenced paths or contact a provider."""
        from .verification import verify
        if self.headers.get_content_type() != 'application/json':
            self._reject_post(415)
            return
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if not 0 < size <= MAX_UPLOAD:
                self._reject_post(413)
                return
            data = json.loads(self.rfile.read(size))
            entry = data['file']
            name = Path(entry['name'].replace('\\', '/')).name
            adapter = 'cursor' if name.lower().endswith('.txt') else 'auto'
            events = read_events(io.StringIO(entry['body'].lstrip('\ufeff')), Path(name), adapter)
            result = analyze(events, include_context=True)['context']['insights']
            if data.get('turn'):
                result = next(t for t in result['turns'] if t['id']==data['turn'])
            pair = verify(data['baseline'], result['baseline'], data.get('issue'))
            self._send(body=json.dumps(pair, allow_nan=False).encode())
        except (ValueError, TypeError, KeyError, IndexError, AttributeError, OverflowError,
                StopIteration, OSError, RecursionError):
            self._send(422)

    def _cohort(self):
        """Only the startup project is eligible. Parse selected bytes in memory."""
        from .series import review_series
        if not self.project or not self.reviews or self.headers.get_content_type() != 'application/json':
            self._reject_post(400)
            return
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if not 0 < size <= MAX_UPLOAD:
                self._reject_post(413)
                return
            data = json.loads(self.rfile.read(size))
            def parse(items, limit=32):
                if not isinstance(items,list) or len(items)>limit:
                    raise ValueError
                traces = []
                for entry in items:
                    name = Path(entry['name'].replace('\\\\','/')).name
                    adapter = 'cursor' if name.lower().endswith('.txt') else 'auto'
                    traces.append(read_events(io.StringIO(entry['body'].lstrip('\ufeff')), Path(name), adapter,
                                              registered='logs' in data))
                return traces
            from .pairing import parse_plan, registered_runs
            design = parse_plan(data['effect_plan'], effects=True) if 'effect_plan' in data else None
            if 'logs' in data:
                if not design or {'before', 'after', 'pair_plan'}.intersection(data):
                    raise ValueError
                before, after, plan = registered_runs(parse(data['logs'], 64), design)
                if len(before) > 32:
                    raise ValueError
            else:
                plan = parse_plan(data['pair_plan']) if 'pair_plan' in data else None
                before, after = parse(data['before']), parse(data['after'])
            result = review_series(before, after, self.project,
                                   pair_plan=plan, effect_plan=design, dependency_files=self.dependency_files)
            from .effect_view import sections
            verification = result['evaluation']['verification']
            verification['effect_view'] = sections(verification['effects'], 'zh' if data.get('lang') == 'zh' else 'en')
            result['ai'] = self.reviews.register(result.pop('review'))
            self._send(body=json.dumps(result).encode())
        except (ValueError, TypeError, KeyError, AttributeError, OverflowError, OSError, RecursionError):
            self._send(422)

    def do_POST(self):
        """Parse a browser-selected file in memory without changing other tabs."""
        url = urlparse(self.path)
        if not self._local_request():
            self._reject_post(403)
            return
        operation = url.path.removeprefix('/api/ai/')
        if url.path.startswith('/api/ai/') and operation in MODEL_ACTIONS:
            self._advisor(operation)
            return
        if url.path == '/api/retest':
            self._retest()
            return
        if url.path == '/api/cohort':
            self._cohort()
            return
        if url.path != '/api/open':
            self._reject_post(404)
            return
        if self.headers.get_content_type() != 'application/octet-stream':
            self._reject_post(415)
            return
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if not 0 < size <= MAX_UPLOAD:
                self._reject_post(413 if size > MAX_UPLOAD else 400)
                return
            # Never use the request to open a path on disk.
            path = Path(parse_qs(url.query).get('name', ['trace.jsonl'])[0].replace('\\', '/'))
            name = path.name
            if path.suffix.lower() not in {'.json', '.txt', '.jsonl', '.ndjson'}:
                self._reject_post(415)
                return
            with io.StringIO(self.rfile.read(size).decode('utf-8-sig')) as stream:
                source = 'cursor' if path.suffix.lower() == '.txt' else 'auto'
                events = read_events(stream, Path(name), source)
            self._review(events, dict(describe_session(name, events, source), demo=False))
        except (ValueError, TypeError, AttributeError, OverflowError, OSError, RecursionError):
            self._send(422)
            return

    def do_GET(self):
        url = urlparse(self.path)
        route = url.path
        if route.startswith('/api/') and not self._local_request():
            self._send(403)
            return
        if route == '/api/sessions' and self.sessions:
            self._send(body=json.dumps(self.sessions.list()).encode())
            return
        if route == '/api/session' and self.sessions:
            key = parse_qs(url.query).get('key', [''])[0]
            try:
                self._review(*self.sessions.read(key))
            except FileNotFoundError:
                self._send(404)
            except (ValueError, TypeError, AttributeError, OverflowError, OSError, RecursionError):
                self._send(422)
            return
        if route == '/api/events':
            self._send(body=json.dumps([e.to_dict() for e in self.events], ensure_ascii=False).encode())
            return
        if route == '/api/summary':
            info = self.sessions.initial if self.sessions else {'name': self.trace_name, 'demo': self.demo}
            summary = self._snapshot(self.summary, info, self.samples)
            self._send(body=json.dumps(summary, ensure_ascii=False).encode())
            return
        if route == '/api/replay':
            self._send(body=json.dumps(self.replay, ensure_ascii=False).encode())
            return
        if route == '/api/health':
            from . import __version__
            self._send(body=json.dumps(dict(ok=True,name='agent-lens',version=__version__)).encode())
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


def serve(trace_path: str | Path, project: str | Path | None, port: int = 8765, open_browser: bool = True,
          source: str = 'auto', *, media_dir=None, session_root=None, advisor: LocalModel | None = None,
          dependency_files: tuple[Path, ...] = ()) -> str:
    class Dashboard(Handler):
        pass

    if dependency_files:
        from .dependencies import validate_allowed_files
        if not project:
            raise ValueError('Dependency files require an explicitly selected project.')
        Dashboard.dependency_files = validate_allowed_files(Path(project), dependency_files)

    Dashboard.events = load_events(trace_path, source, media_dir=media_dir, session_root=session_root)
    Dashboard.sessions = Sessions(trace_path, Dashboard.events, source, media_dir=media_dir, session_root=session_root)
    from .model_settings import Settings
    initial = advisor or LocalModel()
    Dashboard.reviews = Reviews(initial, settings=Settings(initial, load_saved=advisor is None))
    # A working directory label is never used to open an instruction tree.
    # An explicit conflict requires a local binding in the rules view.
    bound = bool(project)
    if project and session_root:
        import ntpath
        root = ntpath.normcase(ntpath.normpath(session_root))
        supplied = ntpath.normcase(ntpath.normpath(str(Path(project).absolute()))).rstrip('\\')
        bound = root == supplied or root.startswith(supplied + '\\')
    Dashboard.sessions.initial['bound'] = bound
    scan = read_instructions(project if bound else None)
    Dashboard.summary = analyze(Dashboard.events, scan, include_context=True,
                                dependency_files=Dashboard.dependency_files if bound else ())
    Dashboard.samples = rule_samples(scan)
    Dashboard.replay = build_replay(Dashboard.events)
    Dashboard.project = project
    server = DashboardServer(('127.0.0.1', port), Dashboard)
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
