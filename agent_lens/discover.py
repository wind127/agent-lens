from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import os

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
        ('antigravity', home / '.antigravity'),
        ('antigravity', home / '.gemini' / 'antigravity'),
        ('opencode', home / '.local' / 'share' / 'opencode'),
    ]


def discover(home: str | Path | None = None, limit: int = 40) -> list[TraceCandidate]:
    home_path = Path(home).expanduser() if home else Path.home()
    found: list[TraceCandidate] = []
    seen: set[str] = set()
    for harness, root in _roots(home_path):
        if not root.exists():
            continue
        try:
            candidates = root.rglob('*.jsonl')
        except OSError:
            continue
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
    found.sort(key=lambda x: x.mtime, reverse=True)
    return found[:limit]


def latest(home: str | Path | None = None) -> TraceCandidate | None:
    items = discover(home, limit=1)
    return items[0] if items else None
