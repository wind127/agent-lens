from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, TextIO

KINDS = {"prompt", "assistant", "tool_call", "tool_result", "file_read", "file_write", "shell", "error", "subagent", "unknown"}
ANTIGRAVITY_TYPES = {"CHECKPOINT", "USER_INPUT", "PLANNER_RESPONSE", "VIEW_FILE", "LIST_DIRECTORY", "CODE_ACTION", "RUN_COMMAND", "SEARCH_WEB", "SYSTEM_MESSAGE", "ERROR_MESSAGE", "GENERIC"}
CODEX_TOP_TYPES = {"session_meta", "turn_context", "event_msg", "response_item", "token_usage_record", "compacted"}
CLAUDE_TYPES = {"user", "assistant", "system", "progress", "file-history-snapshot", "queue-operation", "custom-title"}
CURSOR_ROLES = {"user", "assistant", "system"}
OPENCODE_KINDS = {"user-message", "user-text", "llm-text", "thinking", "tool-call", "subtask", "agent-switch", "step-finish", "assistant-done", "session-status", "retry"}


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
        try:
            n = float(value) / (1000 if value > 10_000_000_000 else 1)
            return datetime.fromtimestamp(n, tz=timezone.utc).isoformat()
        except (ValueError, OverflowError, OSError):
            return ""
    # Missing times must not shift the rest of a replay to today's date.
    return value if isinstance(value, str) else ""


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
    except (TypeError, ValueError, OverflowError):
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
    if raw in {"cancelled", "canceled"}:
        return "cancelled"
    if raw in {"error", "failed", "failure", "cleared"}:
        return "error"
    if raw in {"running", "started", "pending"}:
        return "running"
    return raw or default


def _result_status(value: dict[str, Any]) -> bool | None:
    if value.get("is_error") is True or value.get("isError") is True or value.get("success") is False:
        return True
    for key in ("exit_code", "exitCode", "returncode"):
        if key in value and re.fullmatch(r"-?\d+", str(value[key])):
            return bool(str(value[key]).lstrip("-0"))
    return None


def execution_failed(value: Any) -> bool | None:
    """An explicit tool error or exit code takes precedence over free text."""
    if isinstance(value, list):
        # A single Codex invocation may return a header followed by several
        # separate text blocks. A failed command wins over successful siblings.
        result = None
        for part in value:
            status = execution_failed(part)
            if status is True:
                return True
            if status is False:
                result = False
        return result
    if isinstance(value, dict):
        status = _result_status(value)
        if status is not None or value.get("type", "text") not in ("input_text", "output_text", "text"):
            return status
        value = value.get("text")
    if isinstance(value, str):
        # Only parse a command header or an entire JSON envelope. Searching
        # inside stdout misclassifies logs, source code and example exit codes.
        text = re.sub(r"(?i)^\s*Script completed[^\n]*\n(?:Wall time:[^\n]*\n)?Output:\s*", "", value).strip()
        code = re.match(r"(?i)^(?:(?:chunk id|wall time|original token count):[^\n]*\n)*"
                        r"(?:process exited with code|exit code:?)\s+(-?\d+)\s*(?:\n|$)", text)
        if code:
            return bool(code[1].lstrip("-0"))
        if text.startswith("{") and text.endswith("}"):
            try:
                return _result_status(json.loads(text))
            except (ValueError, RecursionError):
                return None
    return None


def error_signal(value: Any, *, envelope: bool = True) -> bool:
    """Look for failure evidence in a result, not mentions in an instruction."""
    outcome = execution_failed(value) if envelope else None
    if not envelope and isinstance(value, dict):
        outcome = _result_status(value)
    if outcome is not None:
        return outcome
    if isinstance(value, dict):
        for key in ("error", "exception"):
            if value.get(key) not in (None, "", False, [], {}):
                return True
        return any(error_signal(value[k], envelope=False) for k in ("result", "output", "text", "content", "stderr") if k in value)
    if isinstance(value, list):
        return any(error_signal(item, envelope=False) for item in value)
    if isinstance(value, str):
        return bool(re.search(
            r"(?im)^\s*(?:error\b|failed\b|failure\b|exception\b|script failed\b|traceback \(most recent|fatal:)"
            r"|\b[1-9]\d* (?:failed|errors?)\b", value
        ))
    return False


def _inferred_error(output: Any, metadata: dict[str, Any]) -> bool:
    """Preserve legacy status without promoting a diagnostic to a verified failure."""
    if not error_signal(output):
        return False
    if execution_failed(output) is not True:
        metadata["failure_signal_only"] = True
    return True


def _path_from(value: Any) -> str:
    if isinstance(value, list):
        return next((path for item in value if (path := _path_from(item))), "")
    if isinstance(value, dict):
        for key in ("Path", "path", "file_path", "filePath", "filename", "file", "relative_path", "AbsolutePath", "TargetFile"):
            if isinstance(value.get(key), str) and value[key]:
                return value[key]
    return ""


def _tool_kind(tool: str, payload: Any = None) -> str:
    t = tool.lower().replace("_", "-")
    if t in {"write-stdin", "functions.write-stdin", "wait", "functions.wait", "update-steps"}:
        return "tool_call"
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


def normalize_antigravity(raw: dict[str, Any], index: int, session_id: str = "session",
                          context: dict[str, Any] | None = None) -> list[Event]:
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
    pending = context.setdefault("antigravity_calls", {}).setdefault(sid, {}) if context is not None else {}

    from .antigravity import envelope
    meta.update(raw_index=index, recorded_at=ts)
    if typ == "CHECKPOINT":
        return [Event(base, sid, ts, "unknown", "Checkpoint", status=status, source="antigravity",
                      metadata={**meta, "record_role": "compacted"})]
    if typ == "GENERIC":
        event = Event(base, sid, ts, "tool_result", "Tool result", output=raw.get("content", ""),
                      parent_id=str(_first(raw, "call_id", "callId", "tool_call_id", default="")),
                      source="antigravity", metadata=meta)
        envelope(raw, event)
        return [event]
    if typ == "USER_INPUT":
        pending.clear()
        setting = re.search(r"<USER_SETTINGS_CHANGE>\s*([\w./:-]+)\s*</USER_SETTINGS_CHANGE>",
                            _content_text(raw.get("content")))
        if setting:
            meta["model"] = setting[1]
        return [Event(base, sid, ts, "prompt", "User prompt", status=status or "ok", input=_antigravity_request(_content_text(raw.get("content"))), source="antigravity", metadata=meta)]

    if typ == "PLANNER_RESPONSE":
        pending.clear()
        events: list[Event] = []
        calls = raw.get("tool_calls", raw.get("toolCalls", []))
        if isinstance(calls, dict):
            calls = [calls]
        if not isinstance(calls, list):
            calls = []
        tokens_in, tokens_out = _token_counts(raw)
        for offset, call in enumerate(calls):
            name, payload, call_id = _antigravity_call_parts(call)
            payload = _json_value(payload)
            call_id = call_id or f"{base}-{offset}"
            pending.setdefault(name.upper(), []).append(call_id)
            events.append(Event(f"{base}-{offset}", sid, ts, _tool_kind(name, payload), name, name,
                                status if status == "error" else "", _path_from(payload), input=payload,
                                parent_id=call_id, source="antigravity", metadata={**meta, "record_role": "tool_call"}))
        text = _content_text(raw.get("content"))
        if text.strip() and text.strip().lower() not in {"null", "none"}:
            events.append(Event(f"{base}-reply", sid, ts, "assistant", "Assistant", status=status, output=text, source="antigravity", metadata={**meta, "record_role": "assistant"}))
        if not events:
            events.append(Event(base, sid, ts, "assistant", "Assistant", status=status, output=text, source="antigravity", metadata=meta))
        events[0].tokens_in, events[0].tokens_out = tokens_in, tokens_out
        return events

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
        # A planner invocation and its system result are one operation. Text
        # printed by the tool can mention other files without opening them.
        call_id = _first(raw, "call_id", "tool_call_id", default="")
        if pending.get(typ) and (not call_id or call_id in pending[typ]):
            call_id = call_id or pending[typ][0]
            pending[typ].remove(call_id)
            return [Event(base, sid, ts, "tool_result", name, name, status, parent_id=call_id,
                          output=content, source="antigravity", metadata=meta)]
        path = _path_from({k: v for k, v in raw.items() if k != "content"})
        return [Event(base, sid, ts, kind, name, name, status, path, 0, 0, 0, raw.get("tool_calls", ""), content, source="antigravity", metadata=meta)]
    if typ == "SYSTEM_MESSAGE":
        event = Event(base, sid, ts, "subagent", "Sub-agent report", status=status, input=raw.get("sender", ""), output=raw.get("content", ""), parent_id=str(raw.get("sender", "")), source="antigravity", metadata=meta)
        envelope(raw, event)
        return [event]
    if typ == "ERROR_MESSAGE":
        return [Event(base, sid, ts, "error", "Antigravity error", status="error", output=raw.get("error", raw.get("content", "")), source="antigravity", metadata={**meta, "error_code":raw.get("error_code")})]
    return [Event(base, sid, ts, "unknown", typ or "Antigravity step", status=status, input=raw.get("content", ""), output=raw.get("error", ""), source="antigravity", metadata=meta)]


def _codex_meta(raw: dict[str, Any], payload: dict[str, Any], payload_type: str) -> dict[str, Any]:
    meta = {
        "codex_type": str(raw.get("type", "")),
        "codex_payload_type": payload_type,
    }
    for key in ("cwd", "cli_version", "model_context_window", "turn_id", "call_id", "namespace",
                "branch_id", "agent_path", "subagent_id"):
        value = payload.get(key, raw.get(key))
        if value not in (None, ""):
            meta[key] = value
    return meta


def _codex_message_blocks(value: Any) -> list[Any]:
    if isinstance(value, list):
        return value
    return [value] if value not in (None, "") else []


@dataclass
class _CodexUsage:
    """One session's counters. Only deltas belong in the additive Event fields."""

    totals: tuple[int, ...] = (0, 0, 0)
    total: int = 0
    unsplit: list[Event] = field(default_factory=list)
    responses: set[str] = field(default_factory=set)
    # Old rollouts have only token_count. New ones can send both streams in
    # either order; token_usage_record also covers context compaction.
    legacy: list[Event] | None = field(default_factory=list)

    def account(self, event: Event, payload: dict[str, Any], modern: bool) -> None:
        if not modern and self.legacy is None:
            return
        info = payload.get("info") if isinstance(payload.get("info"), dict) else payload
        cumulative = info.get("thread_token_usage" if modern else "total_token_usage")
        detail = info.get("usage" if modern else "last_token_usage")
        if not isinstance(detail, dict):
            detail = info
        tin, tout = _token_counts(cumulative)
        amount = _number(cumulative.get("total_tokens")) if isinstance(cumulative, dict) else 0
        snapshot = tin > 0 or tout > 0 or amount > 0
        if not snapshot:
            tin, tout = _token_counts(detail)
            amount = _number(detail.get("total_tokens"))
        reset = payload.get('counter_reset') is True or info.get('counter_reset') is True
        if tin <= 0 and tout <= 0 and amount <= 0 and not reset:
            return

        if modern and self.legacy is not None:
            # Keep all raw evidence, but undo any provisional contributions.
            for row in self.legacy:
                row.tokens_in = row.tokens_out = 0
                row.metadata.pop("cached_input_tokens", None)
                row.metadata.pop("unsplit_tokens", None)
                row.metadata["usage_basis"] = "superseded"
            self.legacy = None
            self.responses.clear()
            self.totals = (0, 0, 0)
            self.total = 0
            self.unsplit.clear()

        response = str(payload.get("response_id") or info.get("response_id") or "")
        if response:
            if response in self.responses and (not snapshot or reset):
                event.metadata['usage_basis'] = 'replay'
                return
            self.responses.add(response)
        if reset:
            self.unsplit.clear()
            self.total, self.totals = 0, (0, 0, 0)
        event.metadata['usage_basis'] = ('reset' if reset else 'older_or_reset' if snapshot and
            (tin + tout or amount) < self.total else 'snapshot' if snapshot else 'response')
        cached = _number(_first(cumulative if snapshot else detail, "cached_input_tokens", "cachedInputTokens"))
        counts = (tin, tout, min(cached, tin))
        # Repeated or out-of-order snapshots do not lower the high-water mark.
        old_balance = self.total - sum(self.totals[:2])
        delta = tuple(max(0, value - old if snapshot else value) for value, old in zip(counts, self.totals))
        self.totals = tuple(old + change for old, change in zip(self.totals, delta))
        event.tokens_in, event.tokens_out, event.metadata["cached_input_tokens"] = delta
        # A total-only snapshot cannot be split into input and output. Reconcile
        # the outstanding balance if a later snapshot supplies the breakdown.
        amount = tin + tout if tin or tout else amount
        self.total = max(self.total, amount) if snapshot else self.total + amount
        remaining = self.total - self.totals[0] - self.totals[1]
        change = remaining - old_balance
        while change < 0 and self.unsplit:
            row = self.unsplit[-1]
            removed = min(row.metadata["unsplit_tokens"], -change)
            row.metadata["unsplit_tokens"] -= removed
            change += removed
            if not row.metadata["unsplit_tokens"]:
                row.metadata.pop("unsplit_tokens")
                self.unsplit.pop()
        if change > 0:
            self.unsplit.append(event)
            event.metadata["unsplit_tokens"] = change
        if self.legacy is not None:
            self.legacy.append(event)


def normalize_codex(raw: dict[str, Any], index: int, session_id: str = "session", context: dict[str, Any] | None = None) -> list[Event]:
    """Normalize Codex CLI rollout JSONL records observed under ~/.codex/sessions."""
    context = context if context is not None else {}
    payload = raw.get("payload") if isinstance(raw.get("payload"), dict) else raw.get("item") if isinstance(raw.get("item"), dict) else {}
    top_type = str(raw.get("type", "")).lower()
    payload_type = str(_first(payload, "type", "event", "kind", default="")).lower()
    sid = str(_first(payload, "session_id", "sessionId", "conversation_id", "thread_id",
                     default=_first(raw, "session_id", "sessionId", "conversation_id", "thread_id",
                                    default=context.get("session_id", session_id))))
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

    if top_type == "token_usage_record" or (top_type == "event_msg" and payload_type in {"token_count", "token_usage_record"}):
        modern = top_type == "token_usage_record" or payload_type == "token_usage_record"
        record = payload or raw
        event = Event(base, sid, ts, "unknown", "Token usage", status="ok", source="codex",
                      input=record if modern else record.get("info", record),
                      metadata={**meta, "record_role": "token_usage_record" if modern else "token_count"})
        ledgers = context.setdefault("codex_usage", {})
        fallback = context.get("fallback_session", session_id)
        if "session_id" not in context and sid != fallback:
            # In an excerpt without session_meta the first named counter can
            # follow anonymous token_count rows for the very same session.
            context["session_id"] = sid
            if fallback in ledgers:
                ledgers[sid] = ledgers.pop(fallback)
                for old in ledgers[sid].legacy or ():
                    old.session_id = sid
        ledger = ledgers.setdefault(sid, _CodexUsage())
        ledger.account(event, record, modern)
        return [event]

    if top_type == "event_msg":
        event_type = payload_type
        if event_type == "user_message":
            text = _content_text(_first(payload, "message", "content", default=""))
            return [Event(base, sid, ts, "prompt", "User prompt", "", "ok", input=text, source="codex", metadata={**meta, "record_role": event_type})]
        if event_type == "agent_message":
            text = _content_text(_first(payload, "message", "content", default=""))
            return [Event(base, sid, ts, "assistant", "Assistant", "", "ok", output=text, source="codex", metadata={**meta, "record_role": event_type})]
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
            status = _status(payload.get("status"))
            # The native sentinel is a bare result. Wrapped stdout may quote it.
            if status in ("", "cancelled") and output == "aborted before dispatch":
                status = "cancelled"
                meta["cancelled_before_dispatch"] = True
            status = status or ("error" if _inferred_error(output, meta) else "ok")
            return [Event(base, sid, ts, "tool_result", name, name, status, output=output, parent_id=call_id, source="codex", metadata={**meta, "record_role": item_type})]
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


def _claude_usage(message: dict[str, Any], context: dict[str, Any], session_id: str) -> tuple[int, int]:
    usage = message.get("usage") if isinstance(message.get("usage"), dict) else {}
    mid = str(message.get("id") or context.get("request_id") or "")
    key = (session_id, mid)
    counts = _token_counts(usage)
    if not mid:
        return counts
    seen = context.setdefault("claude_usage_seen", {})
    old = seen.get(key, (0, 0))
    seen[key] = tuple(max(a, b) for a,b in zip(counts,old))
    return tuple(max(a-b, 0) for a,b in zip(counts,old))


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
    tokens_in, tokens_out = _claude_usage(message, context, sid) if typ == "assistant" else (0, 0)
    content = message.get("content", raw.get("content", ""))
    blocks = content if isinstance(content, list) else [content]
    events: list[Event] = []

    if typ == "user":
        for offset, block in enumerate(blocks):
            if isinstance(block, dict) and block.get("type") == "tool_result":
                call_id = str(_first(block, "tool_use_id", "toolUseId", default=""))
                name = str(context.get("claude_calls", {}).get((sid,call_id), "tool result"))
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
                    context.setdefault("claude_calls", {})[sid,call_id] = name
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


def _strip_cursor_query(text: str) -> str:
    match = re.search(r"<user_query>\s*(.*?)\s*</user_query>", text, re.IGNORECASE | re.DOTALL)
    return match.group(1).strip() if match else text.strip()


def normalize_cursor(raw: dict[str, Any], index: int, session_id: str = "session", context: dict[str, Any] | None = None) -> list[Event]:
    """Normalize Cursor agent-transcript JSONL records.

    Cursor stores message records with a role and content blocks. The adapter
    keeps tool calls and results as separate evidence rows and pairs them by
    ``tool_use_id`` when the transcript provides one.
    """
    context = context if context is not None else {}
    message = raw.get("message") if isinstance(raw.get("message"), dict) else raw
    role = str(_first(message, "role", default=raw.get("role", ""))).lower()
    sid = str(_first(raw, "session_id", "sessionId", "conversation_id", "conversationId", default=session_id))
    ts = _iso(_first(raw, "timestamp", "ts", "created_at", "time", default=_first(message, "timestamp", "ts", default="")))
    base = f"e{index:05d}"
    meta = {"cursor_role": role, "record_source": raw.get("source", "")}
    content = message.get("content", raw.get("content", ""))
    blocks = content if isinstance(content, list) else [content]
    events: list[Event] = []
    for offset, block in enumerate(blocks):
        if isinstance(block, str):
            text = _strip_cursor_query(block)
            if not text:
                continue
            kind = "prompt" if role in {"user", "human"} else "assistant"
            events.append(Event(f"{base}-{offset}", sid, ts, kind, "User prompt" if kind == "prompt" else "Assistant", "", "ok", input=text if kind == "prompt" else "", output=text if kind != "prompt" else "", source="cursor", metadata={**meta, "block_type": "text"}))
            continue
        if not isinstance(block, dict):
            continue
        block_type = str(block.get("type", "text")).lower()
        if block_type in {"tool_use", "tool_call", "function_call"}:
            name = str(_first(block, "name", "tool", "tool_name", default="tool"))
            payload = _first(block, "input", "arguments", "args", "parameters", default={})
            call_id = str(_first(block, "id", "call_id", "callId", "tool_use_id", default=""))
            if call_id:
                context.setdefault("cursor_calls", {})[sid,call_id] = name
            events.append(Event(f"{base}-{offset}", sid, ts, _tool_kind(name, payload), name, name, _status(block.get("status")), _path_from(payload), _number(block.get("duration_ms", block.get("duration", 0))), 0, 0, payload, "", call_id, "cursor", {**meta, "block_type": block_type}))
        elif block_type in {"tool_result", "function_call_output"}:
            call_id = str(_first(block, "tool_use_id", "toolUseId", "call_id", "callId", default=""))
            name = str(context.get("cursor_calls", {}).get((sid,call_id), "tool result"))
            result = _first(block, "content", "output", "result", default="")
            result_meta = {**meta, "block_type": block_type}
            error = bool(block.get("is_error") or block.get("isError") or _inferred_error(result, result_meta))
            events.append(Event(f"{base}-{offset}", sid, ts, "tool_result", name, name, "error" if error else "ok", _path_from(result), _number(block.get("duration_ms", block.get("duration", 0))), 0, 0, block, result, call_id, "cursor", result_meta))
        else:
            text = _strip_cursor_query(_content_text(block.get("text", block.get("content", ""))))
            if text:
                kind = "prompt" if role in {"user", "human"} else "assistant"
                events.append(Event(f"{base}-{offset}", sid, ts, kind, "User prompt" if kind == "prompt" else "Assistant", "", "ok", input=text if kind == "prompt" else "", output=text if kind != "prompt" else "", source="cursor", metadata={**meta, "block_type": block_type}))
    return events or [Event(base, sid, ts, "unknown", "Cursor record", "", "", input=raw, source="cursor", metadata=meta)]


def _cline_payload(value: Any) -> Any:
    if not isinstance(value, str):
        return value
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return value


def normalize_cline(raw: dict[str, Any], index: int, session_id: str = "session", context: dict[str, Any] | None = None) -> list[Event]:
    """Normalize Cline ui_messages.json and Anthropic-style task records."""
    context = context if context is not None else {}
    if isinstance(raw.get("message"), dict) and raw.get("role"):
        # Cline's API conversation history has the same content-block shape as Claude.
        return normalize_claude({**raw, "type": raw.get("role"), "sessionId": raw.get("sessionId", session_id)}, index, session_id, context)
    typ = str(raw.get("type", "")).lower()
    ask = str(raw.get("ask", "")).lower()
    say = str(raw.get("say", "")).lower()
    sid = str(_first(raw, "session_id", "sessionId", "taskId", "task_id", default=session_id))
    ts = _iso(_first(raw, "ts", "timestamp", "created_at", "time", default=""))
    base = f"e{index:05d}"
    text = raw.get("text", raw.get("content", ""))
    parsed = _cline_payload(text)
    meta = {"cline_type": typ, "cline_ask": ask, "cline_say": say, "partial": bool(raw.get("partial", False))}
    if ask in {"followup", "user_feedback", "new_task"} or say in {"user_feedback", "user_message"}:
        return [Event(base, sid, ts, "prompt", "User prompt", "", "ok", input=_content_text(text), source="cline", metadata=meta)]
    if ask in {"tool", "command", "use_mcp_server"} or say in {"tool", "command", "use_mcp_server"}:
        payload = parsed if isinstance(parsed, dict) else {"command": text} if ask == "command" or say == "command" else {"input": text}
        name = str(_first(payload, "tool", "name", "type", "server_name", default=ask or say or "tool"))
        call_id = str(_first(payload, "id", "call_id", "callId", default=""))
        if call_id:
            context.setdefault("cline_calls", {})[sid, call_id] = name
        kind = _tool_kind(name, payload)
        return [Event(base, sid, ts, kind, name, name, _status(raw.get("status")), _path_from(payload), _number(_first(raw, "duration_ms", "duration", default=0)), input=payload, parent_id=call_id, source="cline", metadata=meta)]
    if say in {"command_output", "tool_result", "browser_action_result"} or ask in {"tool_result", "command_output"}:
        payload = parsed
        call_id = str(_first(raw, "call_id", "callId", "tool_use_id", default=""))
        name = str(context.get("cline_calls", {}).get((sid, call_id), "tool result"))
        error = bool(raw.get("is_error") or raw.get("isError")) or _inferred_error(payload, meta)
        return [Event(base, sid, ts, "tool_result", name, name, "error" if error else "ok", _path_from(payload), _number(_first(raw, "duration_ms", "duration", default=0)), input=raw, output=payload, parent_id=call_id, source="cline", metadata=meta)]
    if ask in {"api_req_failed", "error"} or say in {"api_req_failed", "error"} or raw.get("error"):
        return [Event(base, sid, ts, "error", "Cline error", status="error", input=text, output=raw.get("error", text), source="cline", metadata=meta)]
    if ask in {"subagent", "new_task"} or say in {"subagent", "new_task"}:
        return [Event(base, sid, ts, "subagent", "Sub-agent", status="ok", input=text, output=parsed, source="cline", metadata=meta)]
    if ask in {"api_req_started", "api_req_finished"} or say in {"api_req_started", "api_req_finished"}:
        tin, tout = _token_counts(parsed)
        return [Event(base, sid, ts, "unknown", "API request", "", "ok", tokens_in=tin, tokens_out=tout, input=parsed, source="cline", metadata=meta)]
    if text not in (None, ""):
        return [Event(base, sid, ts, "assistant", "Assistant", "", "ok", output=_content_text(text), source="cline", metadata=meta)]
    return [Event(base, sid, ts, "unknown", "Cline record", "", "", input=raw, source="cline", metadata=meta)]


def normalize_opencode(raw: dict[str, Any], index: int, session_id: str = "session", context: dict[str, Any] | None = None) -> list[Event]:
    """Normalize OpenCode session-logger JSONL and flat run-format records."""
    context = context if context is not None else {}
    kind = str(_first(raw, "kind", "type", "event", default="")).lower()
    sid = str(_first(raw, "sessionID", "session_id", "sessionId", default=session_id))
    ts = _iso(_first(raw, "ts", "timestamp", "created_at", "time", default=""))
    base = f"e{index:05d}"
    meta = {"opencode_kind": kind, "part_id": raw.get("partID", raw.get("part_id", "")), "message_id": raw.get("messageID", raw.get("message_id", ""))}
    if kind in {"user-text", "user-message"}:
        text = _content_text(_first(raw, "text", "content", "message", default=""))
        return [Event(base, sid, ts, "prompt", "User prompt", "", "ok", input=text, source="opencode", metadata=meta)]
    if kind in {"llm-text", "text", "assistant"}:
        return [Event(base, sid, ts, "assistant", "Assistant", "", "ok", output=_content_text(_first(raw, "text", "content", "message", default="")), source="opencode", metadata=meta)]
    if kind == "thinking":
        return [Event(base, sid, ts, "assistant", "Thinking", "", "ok", output=_content_text(_first(raw, "text", "content", default="")), source="opencode", metadata=meta)]
    if kind in {"tool-call", "tool_use", "tool_call"}:
        payload = _first(raw, "input", "arguments", "args", "parameters", default={})
        name = str(_first(raw, "tool", "name", "tool_name", default="tool"))
        status = _status(raw.get("status"))
        if not status and _inferred_error(raw.get("output"), meta):
            status = "error"
        return [Event(base, sid, ts, _tool_kind(name, payload), name, name, status, _path_from(payload), _number(_first(raw, "duration", "duration_ms", default=0)), _number(raw.get("tokens_in")), _number(raw.get("tokens_out")), payload, raw.get("output", ""), str(raw.get("call_id", "")), "opencode", metadata=meta)]
    if kind in {"subtask", "agent-switch"}:
        return [Event(base, sid, ts, "subagent", "Sub-agent", status="ok", input=raw.get("agent", raw.get("input", "")), output=raw.get("output", raw.get("text", "")), source="opencode", metadata=meta)]
    if kind in {"step-finish", "assistant-done"}:
        tin, tout = _token_counts(raw)
        return [Event(base, sid, ts, "tool_result", "Step complete", status="ok", duration_ms=_number(_first(raw, "duration", "duration_ms", default=0)), tokens_in=tin, tokens_out=tout, input=raw, output=raw.get("output", ""), source="opencode", metadata=meta)]
    if kind == "retry":
        return [Event(base, sid, ts, "error", "Retry", status="error", input=raw, output=raw.get("error", raw.get("message", "")), source="opencode", metadata=meta)]
    if kind in {"error", "exception", "failed"} or raw.get("error"):
        return [Event(base, sid, ts, "error", "OpenCode error", status="error", input=raw, output=raw.get("error", raw.get("message", "")), source="opencode", metadata=meta)]
    return [Event(base, sid, ts, "unknown", kind or "OpenCode event", "", _status(raw.get("status")), input=raw, source="opencode", metadata=meta)]


def normalize(raw: dict[str, Any], index: int, source: str = "generic", session_id: str = "session", context: dict[str, Any] | None = None) -> list[Event]:
    """Convert one raw JSON object into one or more evidence events."""
    raw_type = str(raw.get("type", "")).upper()
    if source == "antigravity" or raw_type in ANTIGRAVITY_TYPES:
        return normalize_antigravity(raw, index, session_id, context)
    if raw_type.lower() in CODEX_TOP_TYPES or (source == "codex" and isinstance(raw.get("payload"), dict)):
        return normalize_codex(raw, index, session_id, context)
    if raw_type.lower() in CLAUDE_TYPES or (source == "claude_code" and isinstance(raw.get("message"), dict) and "kind" not in raw):
        return normalize_claude(raw, index, session_id, context)
    if source == "cursor" or (str(raw.get("role", "")).lower() in CURSOR_ROLES and isinstance(raw.get("message"), dict)):
        return normalize_cursor(raw, index, session_id, context)
    if source == "cline" or raw.get("ask") or raw.get("say"):
        return normalize_cline(raw, index, session_id, context)
    if source == "opencode" or str(raw.get("kind", "")).lower() in OPENCODE_KINDS:
        return normalize_opencode(raw, index, session_id, context)
    if raw.get("kind") in KINDS:
        data = dict(raw)
        data.setdefault("id", f"e{index:05d}")
        data.setdefault("session_id", session_id)
        data["ts"] = _first(raw, "ts", "timestamp", "created_at", "time")
        data.setdefault("source", source)
        # Keep permissive playback, but do not certify coerced canonical usage.
        metadata = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
        # A later response fragment may coerce metadata fields to increments.
        # Retain any invalid source value as a gap before that normalization.
        counters = [data[k] for k in ("tokens_in", "tokens_out") if k in data]
        counters.extend(metadata[k] for k in ("cache_read_tokens", "cache_write_tokens",
                                              "cached_input_tokens", "unsplit_tokens") if k in metadata)
        if any(type(n) is not int or n < 0 for n in counters):
            metadata = {**metadata, "usage_missing": True}
        return [Event(
            id=str(data.get("id", f"e{index:05d}")), session_id=str(data.get("session_id", session_id)), ts=_iso(data.get("ts")),
            kind=str(data.get("kind", "unknown")), name=str(data.get("name", "")), tool=str(data.get("tool", "")),
            status=str(data.get("status", "")), path=str(data.get("path", "")), duration_ms=_number(data.get("duration_ms")),
            tokens_in=_number(data.get("tokens_in")), tokens_out=_number(data.get("tokens_out")),
            input=data.get("input", ""), output=data.get("output", ""), parent_id=str(data.get("parent_id", "")),
            source=str(data.get("source", source)), metadata=metadata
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
    duration = _number(_first(raw, "duration_ms", "duration", "latency_ms"))
    tin = _number(_first(raw, "tokens_in", "input_tokens"))
    tout = _number(_first(raw, "tokens_out", "output_tokens"))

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
        meta = {}
        status = status or ("error" if _inferred_error(output, meta) else "ok")
        return [Event(f"e{index:05d}", sid, ts, "tool_result", name, name, status, _path_from(payload), duration, tin, tout, payload, output, source=source, metadata=meta)]
    if typ in {"function_call", "tool_call", "command_execution", "shell_command", "file_change", "tool"} or tool:
        name = tool or str(_first(raw, "operation", "action", default=typ or "tool"))
        kind = _tool_kind(name, payload)
        if typ == "file_change" and kind == "tool_call":
            kind = "file_write"
        return [Event(f"e{index:05d}", sid, ts, kind, name, name, status or ("error" if raw.get("error") else ""), _path_from(payload) or _path_from(raw), duration, tin, tout, payload, output or raw.get("error", ""), source=source)]
    if typ in {"error", "exception", "failed"} or raw.get("error"):
        return [Event(f"e{index:05d}", sid, ts, "error", "Error", status=status or "error", input=payload, output=output or raw.get("error", ""), source=source)]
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
    if ".cursor" in lowered or "agent-transcripts" in lowered or "cursor" in lowered:
        return "cursor"
    if "saoudrizwan.claude-dev" in lowered or ".cline" in lowered or path.name.lower() in {"ui_messages.json", "api_conversation_history.json"}:
        return "cline"
    if ".opencode" in lowered or "opencode" in lowered:
        return "opencode"
    return path.stem.lower()


def load_events(path: str | Path, source: str = "auto", *, media_dir=None, session_root=None, registered=False) -> list[Event]:
    path = Path(path)
    with path.open("r", encoding="utf-8-sig") as stream:
        events = read_events(stream, path, source, registered=registered)
    if session_root:
        from .file_access import annotate_file_access
        annotate_file_access(events, session_root)
    if media_dir:
        from .antigravity import verify_media
        verify_media(path.resolve(), events, media_dir)
    return events


def _record_identity(raw: dict[str, Any], event: Event) -> None:
    """Keep explicit identity fields, never looking inside arbitrary tool inputs."""
    fields = [raw]
    if isinstance(raw.get("message"), dict):
        fields.append(raw["message"])
    payload = raw.get("payload")
    if isinstance(payload, dict) and (raw.get("type") in {"session_meta", "turn_context", "token_usage_record"}
                                     or raw.get("type") == "event_msg" and payload.get("type") in
                                     {"thread_settings_applied", "token_usage_record", "task_started"}):
        fields.append(payload)
    if event.source == 'antigravity' and isinstance(raw.get('cwd'),str):
        event.metadata['cwd'] = raw['cwd']
    for item in fields:
        model = _first(item, "model", "modelID", "modelId", "model_id")
        if isinstance(model, dict):
            model = _first(model, "modelID", "id", "name")
        if isinstance(model, str) and model.strip():
            event.metadata["model"] = model.strip()
        title = _first(item, "customTitle", "sessionTitle", "session_title", "thread_name", "title")
        if isinstance(title, str) and title.strip() and event.kind in {"unknown", "prompt", "assistant"}:
            event.metadata["session_title"] = title.strip()
        if isinstance(item.get("originator"), str) and item["originator"].strip():
            event.metadata["originator"] = item["originator"].strip()


def unique_fields(items):
    obj = dict(items)
    if len(obj) != len(items):
        raise ValueError('Duplicate JSON field.')
    return obj


def read_events(stream: TextIO, path: Path, source: str = "auto", *, registered=False) -> list[Event]:
    """Read an open stream. The path is only a hint for the adapter and session."""
    from .file_access import annotate_file_access

    # Mixed registered files must stand on their own, without filename hints.
    inferred = "generic" if registered else source if source != "auto" else _infer_source(path)
    unique = unique_fields if registered else None
    fallback_session = _antigravity_session_id(path, path.stem) if inferred == "antigravity" else path.stem
    events: list[Event] = []
    context: dict[str, Any] = {"fallback_session": fallback_session}
    if path.suffix.lower() == ".txt" and inferred == "cursor":
        current_role = ""
        current: list[str] = []
        rows: list[dict[str, Any]] = []
        def flush() -> None:
            nonlocal current, current_role
            if current:
                rows.append({"role": current_role or "assistant", "message": {"role": current_role or "assistant", "content": "\n".join(current)}})
                current = []
        for line in stream:
            line = line.rstrip('\r\n')
            marker = re.match(r"^\s*(user|assistant|system)\s*:\s*(.*)$", line, re.IGNORECASE)
            if marker:
                flush(); current_role = marker.group(1).lower(); current = [marker.group(2)]
            else:
                current.append(line)
        flush()
        for i, raw in enumerate(rows):
            events.extend(normalize_cursor(raw, i, fallback_session, context))
        annotate_file_access(events)
        return events

    def records():
        if path.suffix.lower() == ".json":
            try:
                value = json.load(stream, object_pairs_hook=unique)
            except json.JSONDecodeError as exc:
                if registered:
                    raise
                yield 0, exc.doc
                return
            yield from enumerate(value if isinstance(value, list) else [value])
            return
        for i, line in enumerate(stream):
            if not line.strip():
                continue
            try:
                yield i, json.loads(line, object_pairs_hook=unique)
            except json.JSONDecodeError:
                if registered:
                    raise
                yield i, line.strip()

    from .antigravity import correlate
    from .usage import usage_record
    usage_seen = {}
    for i, raw in records():
        if registered and (not isinstance(raw, dict) or not isinstance(raw.get('session_id'), str)
                           or not raw['session_id'].strip()):
            raise ValueError('Each registered event needs an explicit session ID.')
        if not isinstance(raw, dict):
            events.append(Event(f"e{i:05d}", fallback_session, "", "unknown", "Unparsed line", output=raw, source=inferred))
            continue
        raw_session = str(_first(raw, "session_id", "sessionId", "taskId", "conversation_id", default=context.get("session_id", fallback_session)))
        rows = normalize(raw, i, inferred, raw_session, context)
        if rows:
            for event in rows:
                event.metadata["raw_index"] = i
                for name in ("branch_id", "agent_path", "subagent_id", "agentId", "turn_id"):
                    if isinstance(raw.get(name), str) and raw[name]:
                        event.metadata[name] = raw[name]
            _record_identity(raw, rows[0])
            usage_record(raw, rows[0], usage_seen, i)
            events.extend(rows)
    correlate(events)
    annotate_file_access(events)
    return events


def dump_events(events: Iterable[Event], path: str | Path) -> None:
    with Path(path).open("w", encoding="utf-8") as fh:
        for event in events:
            fh.write(json.dumps(event.to_dict(), ensure_ascii=False) + "\n")
