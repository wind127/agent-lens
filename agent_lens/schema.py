from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

KINDS = {"prompt", "assistant", "tool_call", "tool_result", "file_read", "file_write", "shell", "error", "subagent", "unknown"}
ANTIGRAVITY_TYPES = {"USER_INPUT", "PLANNER_RESPONSE", "VIEW_FILE", "LIST_DIRECTORY", "CODE_ACTION", "RUN_COMMAND", "SEARCH_WEB", "SYSTEM_MESSAGE", "ERROR_MESSAGE", "GENERIC"}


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


def _content_text(value: Any) -> str:
    if isinstance(value, dict):
        for key in ("text", "content", "body", "message"):
            if value.get(key) not in (None, ""):
                return _text(value[key])
    return _text(value)


def _first(mapping: dict[str, Any], *keys: str, default: Any = "") -> Any:
    for key in keys:
        if key in mapping and mapping[key] not in (None, ""):
            return mapping[key]
    return default


def _status(value: Any, default: str = "") -> str:
    raw = str(value or "").strip().lower()
    if raw in {"done", "success", "succeeded", "ok", "complete", "completed"}:
        return "ok"
    if raw in {"error", "failed", "failure", "cleared", "cancelled", "canceled"}:
        return "error"
    if raw in {"running", "started", "pending"}:
        return "running"
    return raw or default


def _path_from(value: Any) -> str:
    if isinstance(value, dict):
        for key in ("path", "file_path", "filePath", "filename", "file", "target", "relative_path", "cwd"):
            if value.get(key):
                return str(value[key])
        for nested in value.values():
            found = _path_from(nested)
            if found:
                return found
        return ""
    if not isinstance(value, str):
        return ""
    # Prefer explicit absolute or home-relative paths.
    patterns = [r"(?:[A-Za-z]:[\\/]|/|~[\\/]|\.\.?[\\/])[^\s'\"]+", r"(?<![\w.-])[\w.-]+(?:[\\/][\w.-]+)+\.[A-Za-z0-9]{1,12}"]
    for pattern in patterns:
        for match in re.findall(pattern, value):
            cleaned = match.rstrip(".,;:)")
            if "." in Path(cleaned).name or cleaned.endswith(("/", "\\")):
                return cleaned
    return ""


def _tool_kind(tool: str, payload: Any = None) -> str:
    t = tool.lower().replace("_", "-")
    if any(x in t for x in ("read", "view-file", "cat", "grep", "glob", "list-dir", "search")):
        return "file_read"
    if any(x in t for x in ("write", "edit", "patch", "code-action", "mkdir", "delete", "rename", "move")):
        return "file_write"
    if any(x in t for x in ("bash", "shell", "command", "exec", "terminal", "run")):
        return "shell"
    if "spawn" in t or "subagent" in t or "delegate" in t or "task" == t:
        return "subagent"
    if isinstance(payload, dict) and any(k in payload for k in ("command", "cmd", "shell_command")):
        return "shell"
    return "tool_call"


def _antigravity_request(text: str) -> str:
    match = re.search(r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", text, re.IGNORECASE | re.DOTALL)
    if match:
        return match.group(1).strip()
    text = re.sub(r"<USER_SETTINGS_CHANGE>.*?</USER_SETTINGS_CHANGE>", "", text, flags=re.IGNORECASE | re.DOTALL)
    text = re.sub(r"<ADDITIONAL_METADATA>.*?</ADDITIONAL_METADATA>", "", text, flags=re.IGNORECASE | re.DOTALL)
    return text.strip()


def _antigravity_call_parts(call: Any) -> tuple[str, Any, str]:
    if isinstance(call, str):
        return call, {}, ""
    if not isinstance(call, dict):
        return "tool", call, ""
    function = call.get("function") if isinstance(call.get("function"), dict) else {}
    name = str(_first(call, "name", "tool_name", "toolName", "action", "type", default=_first(function, "name", default="tool")))
    payload = _first(call, "args", "arguments", "parameters", "input", "params", default=_first(function, "arguments", "parameters", default={}))
    call_id = str(_first(call, "id", "call_id", "callId", "tool_call_id", default=""))
    return name, payload, call_id


def _antigravity_session_id(path: Path, fallback: str) -> str:
    parts = list(path.parts)
    lowered = [p.lower() for p in parts]
    for marker in ("brain", "conversations"):
        if marker in lowered:
            index = lowered.index(marker)
            if index + 1 < len(parts):
                return parts[index + 1]
    return fallback


def normalize_antigravity(raw: dict[str, Any], index: int, session_id: str = "session") -> list[Event]:
    """Normalize Antigravity brain transcript steps.

    Antigravity writes one JSON object per step. The adapter understands the
    public plain-text transcript vocabulary and never reads the opaque SQLite
    or protobuf conversation store.
    """
    typ = str(raw.get("type", "")).upper()
    sid = str(_first(raw, "session_id", "sessionId", "conversation_id", "conversationId", default=session_id))
    ts = _iso(_first(raw, "created_at", "timestamp", "ts", "time"))
    status = _status(raw.get("status"))
    meta = {"antigravity_type": typ, "step_index": raw.get("step_index"), "record_source": raw.get("source", "")}
    base = f"e{index:05d}"

    if typ == "USER_INPUT":
        return [Event(base, sid, ts, "prompt", "User prompt", status or "ok", input=_antigravity_request(_content_text(raw.get("content"))), source="antigravity", metadata=meta)]

    if typ == "PLANNER_RESPONSE":
        events: list[Event] = []
        calls = raw.get("tool_calls", raw.get("toolCalls", []))
        if isinstance(calls, dict):
            calls = [calls]
        if not isinstance(calls, list):
            calls = []
        tokens_in = int(raw.get("input_tokens", raw.get("inputTokens", 0)) or 0)
        tokens_out = int(raw.get("output_tokens", raw.get("outputTokens", 0)) or 0)
        for offset, call in enumerate(calls):
            name, payload, call_id = _antigravity_call_parts(call)
            events.append(Event(f"{base}-{offset}", sid, ts, _tool_kind(name, payload), name, name, status if status == "error" else "", _path_from(payload), 0, tokens_in if offset == 0 else 0, tokens_out if offset == 0 else 0, payload, "", call_id, "antigravity", {**meta, "record_role": "tool_call"}))
        text = _content_text(raw.get("content"))
        if text.strip() and text.strip().lower() not in {"null", "none"}:
            events.append(Event(f"{base}-reply", sid, ts, "assistant", "Assistant", status, output=text, source="antigravity", metadata={**meta, "record_role": "assistant"}))
        if events:
            return events
        return [Event(base, sid, ts, "assistant", "Assistant", status, output=text, source="antigravity", metadata=meta)]

    result_map = {
        "VIEW_FILE": ("file_read", "View file"),
        "LIST_DIRECTORY": ("file_read", "List directory"),
        "CODE_ACTION": ("file_write", "Code action"),
        "RUN_COMMAND": ("shell", "Run command"),
        "SEARCH_WEB": ("tool_result", "Search web"),
        "GENERIC": ("tool_result", "Tool result"),
    }
    if typ in result_map:
        kind, name = result_map[typ]
        content = raw.get("content", "")
        path = _path_from(raw) or _path_from(content)
        return [Event(base, sid, ts, kind, name, name, status, path, 0, 0, 0, raw.get("tool_calls", ""), content, source="antigravity", metadata=meta)]
    if typ == "SYSTEM_MESSAGE":
        return [Event(base, sid, ts, "subagent", "Sub-agent report", status, input=raw.get("sender", ""), output=raw.get("content", ""), parent_id=str(raw.get("sender", "")), source="antigravity", metadata=meta)]
    if typ == "ERROR_MESSAGE":
        return [Event(base, sid, ts, "error", "Antigravity error", status or "error", output=raw.get("error", raw.get("content", "")), source="antigravity", metadata=meta)]
    return [Event(base, sid, ts, "unknown", typ or "Antigravity step", status, input=raw.get("content", ""), output=raw.get("error", ""), source="antigravity", metadata=meta)]


def normalize(raw: dict[str, Any], index: int, source: str = "generic", session_id: str = "session") -> list[Event]:
    """Convert one raw JSON object into one or more evidence events."""
    raw_type = str(raw.get("type", "")).upper()
    if source == "antigravity" or raw_type in ANTIGRAVITY_TYPES:
        return normalize_antigravity(raw, index, session_id)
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


def _infer_source(path: Path) -> str:
    lowered = {part.lower() for part in path.parts}
    if any("antigravity" in part for part in lowered) or "transcript_full.jsonl" in path.name.lower() or "transcript.jsonl" == path.name.lower():
        return "antigravity"
    return path.stem.lower()


def load_events(path: str | Path, source: str = "auto") -> list[Event]:
    path = Path(path)
    inferred = source if source != "auto" else _infer_source(path)
    fallback_session = _antigravity_session_id(path, path.stem) if inferred == "antigravity" else path.stem
    events: list[Event] = []
    with path.open("r", encoding="utf-8-sig") as fh:
        for i, line in enumerate(fh):
            line = line.strip()
            if not line:
                continue
            try:
                raw = json.loads(line)
            except json.JSONDecodeError:
                events.append(Event(f"e{i:05d}", fallback_session, datetime.now(timezone.utc).isoformat(), "unknown", "Unparsed line", output=line, source=inferred))
                continue
            if not isinstance(raw, dict):
                continue
            raw_session = str(raw.get("session_id", raw.get("sessionId", raw.get("conversation_id", fallback_session))))
            events.extend(normalize(raw, i, inferred, raw_session))
    return events


def dump_events(events: Iterable[Event], path: str | Path) -> None:
    with Path(path).open("w", encoding="utf-8") as fh:
        for event in events:
            fh.write(json.dumps(event.to_dict(), ensure_ascii=False) + "\n")
