from __future__ import annotations

import os
import stat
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


def _is_trace(harness: str, path: Path) -> bool:
    name = path.name.lower()
    if harness == 'antigravity':
        return name.startswith('transcript') and name.endswith('.jsonl')
    if harness == 'cursor':
        # In particular, never offer terminal captures or project documentation.
        return name.endswith(('.jsonl', '.txt')) and any(
            part in ('agent-transcripts', 'transcripts') for part in path.parts[:-1]
        )
    if harness == 'cline':
        return name in ('ui_messages.json', 'api_conversation_history.json')
    return name.endswith('.jsonl')


def unlinked(path: Path) -> bool:
    """Check the full path, including any linked parent directories."""
    try:
        return path.resolve(strict=True) == path.absolute()
    except (OSError, RuntimeError, ValueError):
        return False


def is_trusted_trace(path: str | Path, harness: str, home: str | Path | None = None) -> bool:
    """Recheck an item from a previous discovery before opening it."""
    base = Path(home).expanduser() if home else Path.home()
    path = Path(path).absolute()
    return unlinked(path) and path.is_file() and any(
        harness == source and path.is_relative_to(root) and _is_trace(source, path.relative_to(root))
        for source, root in _roots(base.absolute())
    )


def _candidates(harness: str, root: Path):
    # Do not descend into symlinks or Windows junctions, even on Python 3.10.
    pending = [root]
    while pending:
        try:
            with os.scandir(pending.pop()) as entries:
                for entry in entries:
                    try:
                        info = entry.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    if os.name == 'nt' and info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                        continue
                    path = Path(entry.path)
                    if stat.S_ISDIR(info.st_mode):
                        if entry.name not in ('.git', 'node_modules', 'terminals'):
                            pending.append(path)
                    elif stat.S_ISREG(info.st_mode) and info.st_size and _is_trace(harness, path.relative_to(root)):
                        yield TraceCandidate(path, harness, info.st_mtime, info.st_size)
        except OSError:
            continue


def discover(home: str | Path | None = None, limit: int | None = 40) -> list[TraceCandidate]:
    home_path = Path(home).expanduser() if home else Path.home()
    found = [row for harness, root in _roots(home_path) if unlinked(root)
             for row in _candidates(harness, root)]
    # Some agents write two views of the same task. Prefer the complete one.
    paths = {row.path for row in found}
    mirrors = {'transcript.jsonl': 'transcript_full.jsonl', 'api_conversation_history.json': 'ui_messages.json'}
    found = [row for row in found if row.path.name not in mirrors
             or row.path.with_name(mirrors[row.path.name]) not in paths]
    found.sort(key=lambda x: x.mtime, reverse=True)
    return found[:limit]


def latest(home: str | Path | None = None) -> TraceCandidate | None:
    items = discover(home, limit=1)
    return items[0] if items else None
