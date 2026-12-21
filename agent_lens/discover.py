from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class TraceCandidate:
    path: Path
    harness: str
    mtime: float
    size: int


def _roots(home: Path) -> list[tuple[str, Path]]:
    return [
        ('codex', home / '.codex' / 'sessions'),
        ('claude_code', home / '.claude' / 'projects'),
        # Antigravity CLI and IDE keep readable mirrors under brain/<id>.
        ('antigravity', home / '.gemini' / 'antigravity' ),
        ('antigravity', home / '.gemini' / 'antigravity-cli'),
        ('antigravity', home / '.gemini' / 'antigravity-ide'),
        ('antigravity', home / '.antigravity-cli'),
        ('antigravity', home / '.antigravity'),
        ('cursor', home / '.cursor' / 'projects'),
        ('cline', home / '.cline' / 'data' / 'tasks'),
        ('cline', home / '.config' / 'Code' / 'User' / 'globalStorage' / 'saoudrizwan.claude-dev' / 'tasks'),
        ('cline', home / 'AppData' / 'Roaming' / 'Code' / 'User' / 'globalStorage' / 'saoudrizwan.claude-dev' / 'tasks'),
        ('opencode', home / '.local' / 'share' / 'opencode'),
        ('opencode', home / '.config' / 'opencode'),
        ('opencode', home / '.cache' / 'opencode'),
    ]


def _paths_for(harness: str, root: Path):
    if harness == 'antigravity':
        # Prefer the authoritative plain-text transcript. The shorter mirror
        # is still useful, but SQLite and protobuf state are intentionally out.
        yielded: set[Path] = set()
        for pattern in ('brain/*/.system_generated/logs/transcript_full.jsonl', 'brain/*/.system_generated/logs/transcript.jsonl'):
            for path in root.glob(pattern):
                yielded.add(path)
                yield path
        # Derivative CLIs may use a flatter project/session layout.
        for path in root.rglob('transcript*.jsonl'):
            if path not in yielded:
                yield path
        return
    if harness == 'cursor':
        yield from root.rglob('*.jsonl')
        yield from root.rglob('*.txt')
        return
    if harness == 'cline':
        for name in ('ui_messages.json', 'api_conversation_history.json'):
            yield from root.rglob(name)
        return
    yield from root.rglob('*.jsonl')


def discover(home: str | Path | None = None, limit: int = 40) -> list[TraceCandidate]:
    home_path = Path(home).expanduser() if home else Path.home()
    found: list[TraceCandidate] = []
    seen: set[str] = set()
    for harness, root in _roots(home_path):
        if not root.exists():
            continue
        try:
            candidates = _paths_for(harness, root)
            for path in candidates:
                key = str(path.resolve())
                if key in seen:
                    continue
                seen.add(key)
                try:
                    stat = path.stat()
                    if stat.st_size == 0:
                        continue
                    found.append(TraceCandidate(path, harness, stat.st_mtime, stat.st_size))
                except OSError:
                    continue
        except OSError:
            continue
    found.sort(key=lambda x: x.mtime, reverse=True)
    return found[:limit]


def latest(home: str | Path | None = None) -> TraceCandidate | None:
    items = discover(home, limit=1)
    return items[0] if items else None
