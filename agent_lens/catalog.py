"""Display metadata for local traces, without parsing conversations to list them."""
from __future__ import annotations

import json
import re
import sqlite3
from contextlib import closing
from pathlib import Path

from .discover import TraceCandidate, discover, is_trusted_trace, unlinked
from .schema import Event


AGENTS = {
    'codex': 'Codex', 'claude_code': 'Claude Code', 'antigravity': 'Antigravity',
    'cursor': 'Cursor', 'cline': 'Cline', 'opencode': 'OpenCode',
}


def _label(value: object) -> str:
    return ' '.join(value.split())[:200] if isinstance(value, str) else ''


def _session_id(path: Path, source: str) -> str:
    if source == 'codex':
        return re.sub(r'^rollout-(?:\d{4}-\d\d-\d\dT\d\d-\d\d-\d\d-)?', '', path.stem)
    if source == 'antigravity':
        for parent in path.parents:
            if parent.parent.name in ('brain', 'conversations'):
                return parent.name
    if source == 'cline' and path.parent.name:
        return path.parent.name
    return path.stem


def _codex_metadata(root: Path, ids: set[str]) -> dict[str, dict]:
    """Codex renames are appended to session_index. Only resolve IDs on the menu."""
    rows = {sid: {} for sid in ids}
    index = root / 'session_index.jsonl'
    if unlinked(index) and index.is_file():
        try:
            with index.open('rb') as stream:
                for line in stream:
                    try:
                        item = json.loads(line)
                    except (ValueError, RecursionError):
                        continue
                    if not isinstance(item, dict):
                        continue
                    sid = _label(item.get('id'))
                    title = _label(item.get('thread_name'))
                    if sid in rows and title:
                        rows[sid]['title'] = title
        except OSError:
            pass

    # Desktop's schema varies by version. A missing/locked DB must not prevent
    # switching. Never display a raw first prompt as a thread's title.
    if not unlinked(root):
        return rows
    databases = [p for p in root.glob('state_*.sqlite') if p.stem[6:].isdecimal() and unlinked(p)]
    for path in sorted(databases, key=lambda p: int(p.stem[6:]), reverse=True):
        try:
            with closing(sqlite3.connect(path.absolute().as_uri() + '?mode=ro', uri=True, timeout=0.1)) as db:
                db.execute('PRAGMA trusted_schema=OFF')
                columns = {row[1] for row in db.execute('PRAGMA table_info(threads)')}
                if 'id' not in columns:
                    continue
                fields = [key for key in ('id', 'name', 'model', 'originator') if key in columns]
                if 'title' in columns:
                    condition = "length(title) <= 200 AND instr(title, char(10)) = 0"
                    if 'first_user_message' in columns:
                        condition += " AND title IS NOT first_user_message"
                    fields.append(f"CASE WHEN {condition} THEN title END AS title")
                db.row_factory = sqlite3.Row
                keys = list(ids)
                for i in range(0, len(keys), 400):
                    batch = keys[i:i + 400]
                    placeholders = ','.join('?' for _ in batch)
                    query = f"SELECT {', '.join(fields)} FROM threads WHERE id IN ({placeholders})"
                    for record in db.execute(query, batch):
                        data = dict(record)
                        meta = rows.get(data['id'])
                        if meta is None:
                            continue
                        meta['title'] = _label(data.get('name')) or meta.get('title') or _label(data.get('title'))
                        meta['agent'] = _label(data.get('originator'))
                        meta['model'] = _label(data.get('model'))
            break
        except (sqlite3.Error, OSError):
            continue
    return rows


def _claude_titles(project: Path) -> dict[str, str]:
    index = project / 'sessions-index.json'
    if not unlinked(index) or not index.is_file():
        return {}
    try:
        data = json.loads(index.read_bytes())
    except (ValueError, OSError, RecursionError):
        return {}
    if not isinstance(data, dict) or not isinstance(data.get('entries'), list):
        return {}
    return {_label(row.get('sessionId')): _label(row.get('customTitle') or row.get('summary'))
            for row in data['entries'] if isinstance(row, dict)}


def _info(path: Path, source: str, sid: str, mtime: float, meta: dict) -> dict:
    if source == 'antigravity' and set(path.parts).intersection({'antigravity-cli','.antigravity-cli'}):
        meta['agent'] = 'Antigravity CLI'
    elif source == 'antigravity' and 'antigravity-ide' in path.parts:
        meta['agent'] = 'Antigravity IDE'
    return {
        'untitled': not bool(meta.get('title')),
        'source': source, 'name': path.name, 'session_id': sid, 'mtime': mtime,
        'agent': meta.get('agent') or AGENTS.get(source, ''),
        'title': meta.get('title') or sid or path.name, 'model': meta.get('model') or '',
    }


def session_catalog(home: str | Path | None = None) -> list[tuple[TraceCandidate, dict]]:
    """List metadata for every supported local agent; no trace bodies or prompts."""
    base = Path(home).expanduser() if home else Path.home()
    candidates = discover(base, limit=None)
    ids = {_session_id(c.path, 'codex') for c in candidates if c.harness == 'codex'}
    codex = _codex_metadata(base / '.codex', ids) if ids else {}
    claude = {folder: _claude_titles(folder) for folder in
              {c.path.parent for c in candidates if c.harness == 'claude_code'}}
    result = []
    for item in candidates:
        path, source = item.path, item.harness
        sid = _session_id(path, source)
        meta = codex[sid] if source == 'codex' else {}
        if source == 'claude_code':
            meta['title'] = claude[path.parent].get(sid)
        result.append((item, _info(path, source, sid, item.mtime, meta)))
    return result


def describe_session(path: str | Path, events: list[Event], source: str = 'auto', *,
                     local: bool = False, home: str | Path | None = None) -> dict:
    """Resolve an opened session. Uploaded filenames must never trigger disk reads."""
    path = Path(path)
    if source == 'auto':
        source = next((event.source for event in events if event.source in AGENTS), 'generic')
    sid = _session_id(path, source)
    meta = {}
    models = {}
    for event in events:
        if event.source != source and source != 'generic':
            continue
        if event.session_id and event.session_id not in ('session', path.stem):
            sid = event.session_id
        data = event.metadata if isinstance(event.metadata, dict) else {}
        raw = event.input if isinstance(event.input, dict) and event.kind == 'unknown' else {}
        if data.get('record_role') == 'session_meta':
            sid = _label(raw.get('id')) or sid
            meta['agent'] = _label(raw.get('originator'))
            meta['title'] = _label(raw.get('thread_name') or raw.get('title'))
        if data.get('session_title'):
            meta['title'] = _label(data['session_title'])
        if data.get('originator'):
            meta['agent'] = _label(data['originator'])
        model = _label(data.get('model') or raw.get('model') or raw.get('modelId'))
        if model and model != '<synthetic>':
            models[model] = None

    mtime = 0
    if local:
        try:
            mtime = path.stat().st_mtime
        except OSError:
            pass
        if is_trusted_trace(path, source, home):
            if source == 'codex':
                base = Path(home).expanduser() if home else Path.home()
                indexed = _codex_metadata(base / '.codex', {sid})[sid]
                meta.update({key: val for key, val in indexed.items() if val})
            elif source == 'claude_code' and not meta.get('title'):
                meta['title'] = _claude_titles(path.parent).get(sid)
    if models:
        meta['model'] = ' / '.join(models)
    return _info(path, source, sid, mtime, meta)
