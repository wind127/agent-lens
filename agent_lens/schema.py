from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

KINDS = {"prompt", "assistant", "tool_call", "tool_result", "file_read", "file_write", "shell", "error", "subagent", "unknown"}
ANTIGRAVITY_TYPES = {"USER_INPUT", "PLANNER_RESPONSE", "VIEW_FILE", "LIST_DIRECTORY", "CODE_ACTION", "RUN_COMMAND", "SEARCH_WEB", "SYSTEM_MESSAGE", "ERROR_MESSAGE", "GENERIC"}
CODEX_TOP_TYPES = {"session_meta", "turn_context", "event_msg", "response_item"}
CLAUDE_TYPES = {"user", "assistant", "system", "progress", "file-history-snapshot", "queue-operation"}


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


def _number(value: Any, default: int = 0) -> int:
    try:
        if isinstance(value, bool):
            return int(value)
        return int(value or 0)
    except (TypeError, ValueError):
        return default


def _json_value(value: Any) -> Any:
    """Decode JSON strings used by Codex function-call arguments when possible."""
    if not isinstance(value, str):
        return value
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return value


def _token_counts(value: Any) -> tuple[int, int]:
    """Find input/output token counts in the small usage envelopes seen in logs."""
    if not isinstance(value, dict):
        return 0, 0
    usage = value.get("usage") if isinstance(value.get("usage"), dict) else value
    tin = _number(_first(usage, "input_tokens", "inputTokens", "prompt_tokens", "promptTokens", default=0))
    tout = _number(_first(usage, "output_tokens", "outputTokens", "completion_tokens", "completionTokens", default=0))
    if not tin and not tout:
        for nested_key in ("info", "total_token_usage", "last_token_usage", "token_usage", "tokenUsage"):
            nested = value.get(nested_key)
            if isinstance(nested, dict):
                tin, tout = _token_counts(nested)
                if tin or tout:
                    break
    return tin, tout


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
    patterns = [r"(?<![\w.-])[\w.-]+(?:[\\/][\w.-]+)+\.[A-Za-z0-9]{1,12}", r"(?:[A-Za-z]:[\\/]|/|~[\\/]|\.\.?[\\/])[^\s'\"]+"]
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


def _codex_meta(raw: dict[str, Any], payload: dict[str, Any], payload_type: str) -> dict[str, Any]:
    meta = {
        "codex_type": str(raw.get("type", "")),
        "codex_payload_type": payload_type,
    }
    for key in ("cwd", "cli_version", "model_context_window", "turn_id", "call_id", "namespace"):
        value = payload.get(key, raw.get(key))
        if value not in (None, ""):
            meta[key] = value
    return meta


def _codex_message_blocks(value: Any) -> list[Any]:
    if isinstance(value, list):
        return value
    return [value] if value not in (None, "") else []


def normalize_codex(raw: dict[str, Any], index: int, session_id: str = "session", context: dict[str, Any] | None = None) -> list[Event]:
    """Normalize Codex CLI rollout JSONL records observed under ~/.codex/sessions."""
    context = context if context is not None else {}
    payload = raw.get("payload") if isinstance(raw.get("payload"), dict) else raw.get("item") if isinstance(raw.get("item"), dict) else {}
    top_type = str(raw.get("type", "")).lower()
    payload_type = str(_first(payload, "type", "event", "kind", default="")).lower()
    sid = str(_first(payload, "session_id", "sessionId", "conversation_id", default=context.get("session_id", session_id)))
    if top_type == "session_meta":
        sid = str(_first(payload, "session_id", "sessionId", "id", default=sid))
        context["session_id"] = sid
    ts = _iso(_first(raw, "timestamp", "ts", "created_at", default=_first(payload, "timestamp", "ts", default="")))
    base = f"e{index:05d}"
    meta = _codex_meta(raw, payload, payload_type)

    if top_type == "session_meta":
        context["cwd"] = _first(payload, "cwd", default=context.get("cwd", ""))
        return [Event(base, sid, ts, "unknown", "Session metadata", "", "ok", input=payload, source="codex", metadata={**meta, "record_role": "session_meta"})]
    if top_type == "turn_context":
        context["cwd"] = _first(payload, "cwd", default=context.get("cwd", ""))
        return [Event(base, sid, ts, "unknown", "Turn context", "", "ok", input=payload, source="codex", metadata={**meta, "record_role": "turn_context"})]

    if top_type == "event_msg":
        event_type = payload_type
        if event_type == "user_message":
            text = _content_text(_first(payload, "message", "content", default=""))
            return [Event(base, sid, ts, "prompt", "User prompt", "", "ok", input=text, source="codex", metadata={**meta, "record_role": event_type})]
        if event_type == "agent_message":
            text = _content_text(_first(payload, "message", "content", default=""))
            return [Event(base, sid, ts, "assistant", "Assistant", "", "ok", output=text, source="codex", metadata={**meta, "record_role": event_type})]
        if event_type == "token_count":
            tin, tout = _token_counts(payload)
            return [Event(base, sid, ts, "unknown", "Token usage", "", "ok", tokens_in=tin, tokens_out=tout, input=payload.get("info", payload), source="codex", metadata={**meta, "record_role": event_type})]
        if event_type == "patch_apply_end":
            success = payload.get("success")
            status = _status(payload.get("status"), "ok" if success is not False else "error")
            output = _first(payload, "stdout", "stderr", default="")
            if payload.get("stderr") and payload.get("stdout"):
                output = f"{payload['stdout']}\n{payload['stderr']}"
            return [Event(base, sid, ts, "file_write", "apply_patch", "apply_patch", status, _path_from(payload.get("changes", payload)), _number(payload.get("duration_ms", payload.get("duration", 0))), input=payload.get("changes", payload), output=output, parent_id=str(payload.get("call_id", "")), source="codex", metadata={**meta, "record_role": event_type})]
        if event_type == "mcp_tool_call_end":
            invocation = payload.get("invocation", {})
            name = str(_first(invocation if isinstance(invocation, dict) else {}, "name", "tool", "server", default="mcp_tool"))
            result = payload.get("result", "")
            status = "error" if isinstance(result, dict) and result.get("is_error") else "ok"
            return [Event(base, sid, ts, "tool_result", name, name, status, _path_from(invocation), _number(payload.get("duration")), input=invocation, output=result, parent_id=str(payload.get("call_id", "")), source="codex", metadata={**meta, "record_role": event_type})]
        if event_type == "web_search_end":
            return [Event(base, sid, ts, "tool_result", "web_search", "web_search", "ok", input=payload.get("query", ""), output=payload.get("action", ""), parent_id=str(payload.get("call_id", "")), source="codex", metadata={**meta, "record_role": event_type})]
        if event_type == "task_complete":
            return [Event(base, sid, ts, "tool_result", "Task complete", "", "ok", duration_ms=_number(payload.get("duration_ms")), output=payload.get("last_agent_message", ""), source="codex", metadata={**meta, "record_role": event_type})]
        if event_type == "turn_aborted":
            return [Event(base, sid, ts, "error", "Turn aborted", "", "error", output=payload.get("reason", ""), duration_ms=_number(payload.get("duration_ms")), source="codex", metadata={**meta, "record_role": event_type})]
        return [Event(base, sid, ts, "unknown", event_type or "Codex event", "", "", input=payload, source="codex", metadata={**meta, "record_role": event_type})]

    if top_type == "response_item":
        item_type = payload_type
        if item_type in {"function_call", "custom_tool_call"}:
            name = str(_first(payload, "name", "tool", default=item_type))
            arguments = _json_value(_first(payload, "arguments", "input", "args", default=""))
            call_id = str(_first(payload, "call_id", "callId", "id", default=""))
            if call_id:
                context.setdefault("codex_calls", {})[call_id] = name
            status = _status(payload.get("status"))
            kind = _tool_kind(name, arguments)
            return [Event(base, sid, ts, kind, name, name, status, _path_from(arguments), 0, 0, 0, arguments, "", call_id, "codex", {**meta, "record_role": item_type})]
        if item_type in {"function_call_output", "custom_tool_call_output"}:
            call_id = str(_first(payload, "call_id", "callId", default=""))
            name = str(context.get("codex_calls", {}).get(call_id, item_type.replace("_output", "")))
            output = _first(payload, "output", "result", default="")
            status = "error" if isinstance(output, dict) and (output.get("error") or output.get("is_error")) else "ok"
            return [Event(base, sid, ts, "tool_result", name, name, status, _path_from(output), 0, 0, 0, "", output, call_id, "codex", {**meta, "record_role": item_type})]
        if item_type in {"message", "reasoning"}:
            role = str(payload.get("role", "assistant"))
            blocks = _codex_message_blocks(payload.get("content", payload.get("summary", "")))
            events: list[Event] = []
            for offset, block in enumerate(blocks):
                text = _content_text(block)
                if not text.strip():
                    continue
                kind = "prompt" if role in {"user", "human"} else "assistant"
                events.append(Event(f"{base}-{offset}", sid, ts, kind, "User prompt" if kind == "prompt" else "Assistant", "", "ok", input=text if kind == "prompt" else "", output=text if kind != "prompt" else "", source="codex", metadata={**meta, "record_role": item_type, "role": role}))
            return events or [Event(base, sid, ts, "assistant", "Assistant", "", "ok", output=_content_text(payload), source="codex", metadata={**meta, "record_role": item_type})]
        return [Event(base, sid, ts, "unknown", item_type or "Codex response item", "", "", input=payload, source="codex", metadata={**meta, "record_role": item_type})]

    return [Event(base, sid, ts, "unknown", top_type or "Codex record", "", "", input=raw, source="codex", metadata=meta)]


def _claude_usage(message: dict[str, Any], context: dict[str, Any]) -> tuple[int, int]:
    usage = message.get("usage") if isinstance(message.get("usage"), dict) else {}
    key = str(message.get("id") or context.get("request_id") or "")
    if key and key in context.setdefault("claude_usage_seen", set()):
        return 0, 0
    if key:
        context.setdefault("claude_usage_seen", set()).add(key)
    return _token_counts(usage)


def normalize_claude(raw: dict[str, Any], index: int, session_id: str = "session", context: dict[str, Any] | None = None) -> list[Event]:
    """Normalize Claude Code JSONL messages and pair tool_use with tool_result."""
    context = context if context is not None else {}
    typ = str(raw.get("type", "")).lower()
    message = raw.get("message") if isinstance(raw.get("message"), dict) else {}
    sid = str(_first(raw, "sessionId", "session_id", default=session_id))
    ts = _iso(_first(raw, "timestamp", "ts", "created_at", default=""))
    base = f"e{index:05d}"
    request_id = str(raw.get("requestId", message.get("id", "")))
    context["request_id"] = request_id
    meta = {"claude_type": typ, "request_id": request_id, "message_id": message.get("id", ""), "is_sidechain": bool(raw.get("isSidechain", False))}
    tokens_in, tokens_out = _claude_usage(message, context) if typ == "assistant" else (0, 0)
    content = message.get("content", raw.get("content", ""))
    blocks = content if isinstance(content, list) else [content]
    events: list[Event] = []

    if typ == "user":
        for offset, block in enumerate(blocks):
            if isinstance(block, dict) and block.get("type") == "tool_result":
                call_id = str(_first(block, "tool_use_id", "toolUseId", default=""))
                name = str(context.get("claude_calls", {}).get(call_id, "tool result"))
                result = block.get("content", "")
                envelope = raw.get("toolUseResult") if isinstance(raw.get("toolUseResult"), dict) else {}
                error = bool(block.get("is_error") or envelope.get("isError") or envelope.get("is_error"))
                status = "error" if error else "ok"
                duration = _number(_first(envelope, "durationMs", "duration_ms", "duration", default=0))
                events.append(Event(f"{base}-{offset}", sid, ts, "tool_result", name, name, status, _path_from(result) or _path_from(envelope), duration, input=block, output=result, parent_id=call_id, source="claude_code", metadata={**meta, "record_role": "tool_result"}))
            else:
                text = _content_text(block)
                if text.strip():
                    events.append(Event(f"{base}-{offset}", sid, ts, "prompt", "User prompt", "", "ok", input=text, source="claude_code", metadata={**meta, "record_role": "user"}))
        return events or [Event(base, sid, ts, "prompt", "User prompt", "", "ok", input=_content_text(content), source="claude_code", metadata={**meta, "record_role": "user"})]

    if typ == "assistant":
        for offset, block in enumerate(blocks):
            if not isinstance(block, dict):
                text = _content_text(block)
                if text.strip():
                    events.append(Event(f"{base}-{offset}", sid, ts, "assistant", "Assistant", "", "ok", output=text, tokens_in=tokens_in if offset == 0 else 0, tokens_out=tokens_out if offset == 0 else 0, source="claude_code", metadata={**meta, "record_role": "assistant", "block_type": "text"}))
                continue
            block_type = str(block.get("type", ""))
            if block_type == "tool_use":
                name = str(block.get("name", "tool"))
                call_id = str(block.get("id", ""))
                if call_id:
                    context.setdefault("claude_calls", {})[call_id] = name
                arguments = block.get("input", {})
                events.append(Event(f"{base}-{offset}", sid, ts, _tool_kind(name, arguments), name, name, "", _path_from(arguments), 0, tokens_in if offset == 0 else 0, tokens_out if offset == 0 else 0, arguments, "", call_id, "claude_code", {**meta, "record_role": "tool_use", "block_type": block_type}))
            elif block_type in {"text", "thinking"}:
                text = _content_text(block.get("text", block.get("thinking", "")))
                if text.strip():
                    events.append(Event(f"{base}-{offset}", sid, ts, "assistant", "Thinking" if block_type == "thinking" else "Assistant", "", "ok", output=text, tokens_in=tokens_in if offset == 0 else 0, tokens_out=tokens_out if offset == 0 else 0, source="claude_code", metadata={**meta, "record_role": "assistant", "block_type": block_type}))
        return events or [Event(base, sid, ts, "assistant", "Assistant", "", "ok", output=_content_text(content), tokens_in=tokens_in, tokens_out=tokens_out, source="claude_code", metadata={**meta, "record_role": "assistant"})]

    if typ == "system":
        subtype = str(_first(raw, "subtype", default=message.get("subtype", "")))
        if subtype == "turn_duration":
            duration = _number(_first(raw, "durationMs", "duration_ms", default=0))
            return [Event(base, sid, ts, "tool_result", "Turn duration", "", "ok", duration_ms=duration, input=raw, source="claude_code", metadata={**meta, "record_role": subtype})]
        return [Event(base, sid, ts, "unknown", subtype or "System event", "", "", input=raw, source="claude_code", metadata={**meta, "record_role": "system"})]
    if typ == "progress":
        return [Event(base, sid, ts, "unknown", "Progress", "", "running", output=raw.get("data", raw.get("content", "")), source="claude_code", metadata={**meta, "record_role": "progress"})]
    if typ in {"file-history-snapshot", "queue-operation"}:
        return [Event(base, sid, ts, "unknown", typ, "", "ok", input=raw, source="claude_code", metadata={**meta, "record_role": typ})]
    return [Event(base, sid, ts, "unknown", typ or "Claude Code record", "", "", input=raw, source="claude_code", metadata=meta)]


def normalize(raw: dict[str, Any], index: int, source: str = "generic", session_id: str = "session", context: dict[str, Any] | None = None) -> list[Event]:
    """Convert one raw JSON object into one or more evidence events."""
    raw_type = str(raw.get("type", "")).upper()
    if source == "antigravity" or raw_type in ANTIGRAVITY_TYPES:
        return normalize_antigravity(raw, index, session_id)
    if raw_type.lower() in CODEX_TOP_TYPES or (source == "codex" and isinstance(raw.get("payload"), dict)):
        return normalize_codex(raw, index, session_id, context)
    if raw_type.lower() in CLAUDE_TYPES or (source == "claude_code" and isinstance(raw.get("message"), dict) and "kind" not in raw):
        return normalize_claude(raw, index, session_id, context)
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
    if ".codex" in lowered or "codex" in lowered or path.name.lower().startswith("rollout-"):
        return "codex"
    if ".claude" in lowered or "claude_code" in lowered:
        return "claude_code"
    return path.stem.lower()


def load_events(path: str | Path, source: str = "auto") -> list[Event]:
    path = Path(path)
    inferred = source if source != "auto" else _infer_source(path)
    fallback_session = _antigravity_session_id(path, path.stem) if inferred == "antigravity" else path.stem
    events: list[Event] = []
    context: dict[str, Any] = {}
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
            raw_session = str(raw.get("session_id", raw.get("sessionId", raw.get("conversation_id", context.get("session_id", fallback_session)))))
            events.extend(normalize(raw, i, inferred, raw_session, context))
    return events


def dump_events(events: Iterable[Event], path: str | Path) -> None:
    with Path(path).open("w", encoding="utf-8") as fh:
        for event in events:
            fh.write(json.dumps(event.to_dict(), ensure_ascii=False) + "\n")
