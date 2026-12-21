from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

KINDS = {"prompt", "assistant", "tool_call", "tool_result", "file_read", "file_write", "shell", "error", "subagent", "unknown"}

@dataclass
class Event:
    id: str
    session_id: str
    ts: str
    kind: str = "unknown"
    name: str = ""
    tool: str = ""
    status: str = ""
    path: str = ""
    duration_ms: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    input: Any = ""
    output: Any = ""
    parent_id: str = ""
    source: str = "generic"
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _iso(value: Any) -> str:
    if isinstance(value, (int, float)):
        # Treat large values as milliseconds, smaller values as seconds.
        n = float(value) / (1000 if value > 10_000_000_000 else 1)
        return datetime.fromtimestamp(n, tz=timezone.utc).isoformat()
    if isinstance(value, str) and value:
        return value
    return datetime.now(timezone.utc).isoformat()


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return "\n".join(_text(x.get("text", x.get("content", x)) if isinstance(x, dict) else x) for x in value)
    try:
        return json.dumps(value, ensure_ascii=False)
    except Exception:
        return str(value)


def _first(mapping: dict[str, Any], *keys: str, default: Any = "") -> Any:
    for key in keys:
        if key in mapping and mapping[key] not in (None, ""):
            return mapping[key]
    return default


def _path_from(value: Any) -> str:
    if isinstance(value, str):
        for match in re.findall(r"(?:[A-Za-z]:[\\/]|/|~[/\\])[^\s'\"]+", value):
            if "." in Path(match).name or match.endswith("/"):
                return match.rstrip(".,;")
        return ""
    if isinstance(value, dict):
        for key in ("path", "file_path", "filePath", "filename", "file", "target"):
            if value.get(key):
                return str(value[key])
    return ""


def _tool_kind(tool: str, payload: Any = None) -> str:
    t = tool.lower().replace("_", "-")
    if any(x in t for x in ("read", "cat", "grep", "glob", "search")):
        return "file_read"
    if any(x in t for x in ("write", "edit", "patch", "mkdir", "delete", "rename", "move")):
        return "file_write"
    if any(x in t for x in ("bash", "shell", "command", "exec", "terminal", "run")):
        return "shell"
    if "spawn" in t or "subagent" in t or "delegate" in t:
        return "subagent"
    if isinstance(payload, dict) and any(k in payload for k in ("command", "cmd", "shell_command")):
        return "shell"
    return "tool_call"


def normalize(raw: dict[str, Any], index: int, source: str = "generic", session_id: str = "session") -> list[Event]:
    """Convert one raw JSON object into one or more evidence events.

    Adapters are deliberately heuristic so a new harness can be tried immediately.
    Canonical events pass through unchanged when they have a ``kind`` field.
    """
    if raw.get("kind") in KINDS:
        data = dict(raw)
        data.setdefault("id", f"e{index:05d}")
        data.setdefault("session_id", session_id)
        data["ts"] = _iso(data.get("ts"))
        data.setdefault("source", source)
        return [Event(
            id=str(data.get("id", f"e{index:05d}")), session_id=str(data.get("session_id", session_id)), ts=_iso(data.get("ts")),
            kind=str(data.get("kind", "unknown")), name=str(data.get("name", "")), tool=str(data.get("tool", "")),
            status=str(data.get("status", "")), path=str(data.get("path", "")), duration_ms=int(data.get("duration_ms", 0) or 0),
            tokens_in=int(data.get("tokens_in", 0) or 0), tokens_out=int(data.get("tokens_out", 0) or 0),
            input=data.get("input", ""), output=data.get("output", ""), parent_id=str(data.get("parent_id", "")),
            source=str(data.get("source", source)), metadata=data.get("metadata", {}) or {}
        )]

    nested = raw.get("item")
    if isinstance(nested, dict):
        merged = dict(raw)
        merged.update(nested)
        raw = merged
    sid = str(_first(raw, "session_id", "sessionId", "conversation_id", default=session_id))
    ts = _iso(_first(raw, "ts", "timestamp", "created_at", "time"))
    typ = str(_first(raw, "type", "event", "role", "item_type", default="")).lower()
    tool = str(_first(raw, "tool", "tool_name", "name", "function", "command_name", default=""))
    payload = _first(raw, "input", "arguments", "args", "parameters", "content", "message", "data", default="")
    output = _first(raw, "output", "result", "response", "text", default="")
    status = str(_first(raw, "status", "state", default=""))
    duration = int(_first(raw, "duration_ms", "duration", "latency_ms", default=0) or 0)
    tin = int(_first(raw, "tokens_in", "input_tokens", default=0) or 0)
    tout = int(_first(raw, "tokens_out", "output_tokens", default=0) or 0)

    # Claude Code messages and tool blocks.
    message = raw.get("message") if isinstance(raw.get("message"), dict) else {}
    content = message.get("content", raw.get("content"))
    if typ in {"user", "human"}:
        return [Event(f"e{index:05d}", sid, ts, "prompt", "User prompt", input=_text(content or payload), source=source)]
    if typ in {"assistant", "model"} or message.get("role") == "assistant":
        blocks = content if isinstance(content, list) else [content or payload]
        events: list[Event] = []
        for j, block in enumerate(blocks):
            if isinstance(block, dict) and block.get("type") in {"tool_use", "tool_call"}:
                name = str(_first(block, "name", "tool", default=tool))
                inp = _first(block, "input", "arguments", default="")
                events.append(Event(f"e{index:05d}-{j}", sid, ts, _tool_kind(name, inp), name, name, "", _path_from(inp), 0, 0, 0, inp, "", str(block.get("id", "")), source))
            else:
                text = _text(block)
                if text.strip():
                    events.append(Event(f"e{index:05d}-{j}", sid, ts, "assistant", "Assistant", output=text, source=source))
        return events or [Event(f"e{index:05d}", sid, ts, "assistant", "Assistant", output=_text(output or content), source=source)]
    if typ in {"tool_result", "tool_response", "function_call_output"}:
        name = tool or "tool result"
        return [Event(f"e{index:05d}", sid, ts, "tool_result", name, name, status or "ok", _path_from(payload), duration, tin, tout, payload, output, source=source)]

    # Codex-style response items and generic tool records.
    if typ in {"function_call", "tool_call", "command_execution", "shell_command", "file_change", "tool"} or tool:
        name = tool or str(_first(raw, "operation", "action", default=typ or "tool"))
        kind = _tool_kind(name, payload)
        if typ == "file_change" and kind == "tool_call":
            kind = "file_write"
        return [Event(f"e{index:05d}", sid, ts, kind, name, name, status or ("error" if raw.get("error") else ""), _path_from(payload) or _path_from(raw), duration, tin, tout, payload, output or raw.get("error", ""), source=source)]
    if typ in {"error", "exception", "failed"} or raw.get("error"):
        return [Event(f"e{index:05d}", sid, ts, "error", "Error", status or "error", input=payload, output=output or raw.get("error", ""), source=source)]
    text = _text(_first(raw, "text", "content", "message", "body", default=""))
    kind = "prompt" if typ in {"input", "request"} else "unknown"
    return [Event(f"e{index:05d}", sid, ts, kind, typ or "Event", status=status, input=text, output=_text(output), source=source)]


def load_events(path: str | Path, source: str = "auto") -> list[Event]:
    path = Path(path)
    inferred = source if source != "auto" else path.stem.lower()
    events: list[Event] = []
    with path.open("r", encoding="utf-8-sig") as fh:
        for i, line in enumerate(fh):
            line = line.strip()
            if not line:
                continue
            try:
                raw = json.loads(line)
            except json.JSONDecodeError:
                events.append(Event(f"e{i:05d}", path.stem, datetime.now(timezone.utc).isoformat(), "unknown", "Unparsed line", output=line, source=inferred))
                continue
            if not isinstance(raw, dict):
                continue
            events.extend(normalize(raw, i, inferred, str(raw.get("session_id", path.stem))))
    return events


def dump_events(events: Iterable[Event], path: str | Path) -> None:
    with Path(path).open("w", encoding="utf-8") as fh:
        for event in events:
            fh.write(json.dumps(event.to_dict(), ensure_ascii=False) + "\n")


