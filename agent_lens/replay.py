from __future__ import annotations

import json
import time
from datetime import datetime
from typing import Iterable

from .schema import Event


def _timestamp_ms(value: str) -> int | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
        return int(parsed.timestamp() * 1000)
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def build_replay(events: Iterable[Event]) -> list[dict]:
    """Add elapsed and inter-event timing to normalized events for replay UIs."""
    rows = list(events)
    if not rows:
        return []
    timestamps = [_timestamp_ms(event.ts) for event in rows]
    first = next((value for value in timestamps if value is not None), 0)
    previous_offset = 0
    output = []
    for index, event in enumerate(rows):
        current = timestamps[index]
        offset = max(previous_offset, current - first) if current is not None else previous_offset
        delay = max(0, offset - previous_offset)
        row = event.to_dict()
        row.update({'replay_index': index, 'offset_ms': offset, 'delay_ms': delay})
        output.append(row)
        previous_offset = offset
    return output


def replay_terminal(events: Iterable[Event], speed: float = 1.0, max_gap: float = 5.0, output=None) -> None:
    """Print a timestamp-aware replay. speed=0 disables waiting."""
    rows = build_replay(events)
    if output is None:
        import sys
        output = sys.stdout
    for row in rows:
        delay = row['delay_ms'] / 1000
        if speed > 0:
            time.sleep(min(max_gap, delay / speed))
        label = row.get('kind', 'unknown').upper()
        detail = row.get('path') or row.get('tool') or row.get('name') or ''
        status = row.get('status') or 'observed'
        output.write(f"[{row['offset_ms'] / 1000:8.2f}s] {label:<12} {detail} · {status}\n")
        output.flush()


def replay_json(events: Iterable[Event]) -> str:
    return json.dumps(build_replay(events), ensure_ascii=False, indent=2)
