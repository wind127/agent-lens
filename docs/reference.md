# Agent Lens internals and research notes

[English guide](../README.md) · [简体中文指南](../README.zh-CN.md)

## Architecture

```text
raw JSONL ──> adapters / normalizer ──> agent-lens/0.1 events
                                      ├─> analyzer ──> summary + recommendations
                                      └─> local HTTP server ──> static dashboard
```

Agent Lens uses only the Python standard library at runtime. That keeps installation small and makes the project easy to embed in CI or wrap around a new harness.

## Canonical event shape

```json
{"id":"e42","session_id":"run-7","ts":"2026-12-21T02:00:04Z","kind":"shell","name":"pytest","tool":"pytest","path":"","status":"ok","duration_ms":880,"tokens_in":0,"tokens_out":0,"input":{"command":"pytest -q"},"output":"1 passed","parent_id":"","source":"codex","metadata":{}}
```

Supported kinds include `prompt`, `assistant`, `tool_call`, `tool_result`, `file_read`, `file_write`, `shell`, `error` and `subagent`.

### Antigravity transcript adapter

Agent Lens reads the plain-text Antigravity brain transcript and prefers `transcript_full.jsonl` when it is available.

```text
~/.gemini/antigravity*/brain/<conversation-id>/.system_generated/logs/transcript_full.jsonl
~/.gemini/antigravity*/brain/<conversation-id>/.system_generated/logs/transcript.jsonl
```

The adapter normalizes `USER_INPUT`, `PLANNER_RESPONSE`, `VIEW_FILE`, `LIST_DIRECTORY`, `CODE_ACTION`, `RUN_COMMAND`, `SEARCH_WEB`, `SYSTEM_MESSAGE` and `ERROR_MESSAGE`. It strips Antigravity metadata wrappers from user prompts, preserves typed tool arguments, captures file and command effects and keeps token counts when the transcript provides them. Opaque SQLite and protobuf conversation stores remain out of scope. The path and vocabulary are consistent with the plain-text formats documented by [aicoder-session-viewer](https://github.com/seastart/aicoder-session-viewer) and [claudescope](https://github.com/vladar107/claudescope).

### Codex transcript adapter

Codex CLI rollout files are discovered under `~/.codex/sessions/YYYY/MM/DD/rollout-*.jsonl`. The adapter handles `session_meta`, `turn_context`, `event_msg` and `response_item` records, including `function_call`, `function_call_output`, `custom_tool_call`, `patch_apply_end`, `mcp_tool_call_end`, `web_search_end`, token counts and task completion. Calls and outputs are joined by `call_id`, while opaque reasoning payloads stay attached as local metadata. The observed shape is cross-checked against the [Codex Session JSONL format notes](https://github.com/simonholm/codex-session-tools/blob/main/docs/session-format.md).

### Claude Code transcript adapter

Claude Code sessions are discovered under `~/.claude/projects/<project-slug>/<session-uuid>.jsonl`. The adapter understands the one-line-per-content-block format, pairs `assistant` `tool_use` blocks with `user` `tool_result` blocks by `tool_use_id`, keeps `toolUseResult` duration metadata and deduplicates repeated per-request usage. Subagent sidechains remain marked in event metadata. The observed shape is cross-checked against the [Claude Code transcript schema](https://github.com/markmdev/claude-skills/blob/main/transcript-parser/references/transcript-schema.md) and [tool invocation reference](https://github.com/frederick-douglas-pearce/claude-code-sessions/blob/main/reference/tool-invocation.md).

### Cursor, Cline and OpenCode adapters

Cursor JSONL and text transcripts are discovered under `~/.cursor/projects`. Cline task files are read from `ui_messages.json` or `api_conversation_history.json` under its VS Code global storage or `~/.cline/data/tasks`. OpenCode JSONL session logs are discovered under its local data, config and cache directories. Each adapter keeps prompts, assistant text, tool calls, results, paths, errors and timing as normalized evidence. Opaque databases and encrypted stores remain out of scope.

## Research notes

The initial feature decisions were informed by active open-source projects checked on **2026-12-21**. GitHub star counts and update dates below are a snapshot and will change over time.

| Project | Stars at research time | Useful idea we borrowed | Boundary |
| --- | ---: | --- | --- |
| [Langfuse](https://github.com/langfuse/langfuse) | 38.9k | Open observability plus evals | Primarily application instrumentation |
| [AgentOps](https://github.com/AgentOps-AI/agentops) | 6.0k | Agent monitoring and benchmarking | SDK-oriented workflows |
| [claude-tap](https://github.com/liaohch3/claude-tap) | 3.3k | Local trace capture across many CLIs | Focuses on API traffic and request diffs |
| [AgentSight](https://github.com/eunomia-bpf/agentsight) | 838 | System-level effects without SDK changes | eBPF and process-level scope |
| [agent-profiler](https://github.com/DevonPeroutky/agent-profiler) | 16 | Tool leaderboard and context pressure | Harness transcript viewer |
| [cctrace](https://github.com/androidZzT/cctrace) | 11 | Waterfall timeline and replayable JSONL | Claude Code and Codex wrapper |
| [tracebench](https://github.com/Skandesh/tracebench) | 3 | Cross-harness local index | Pre-1.0, heavier indexed stack |

Agent Lens combines the most relevant pieces for a narrow review loop. It keeps raw evidence visible, adds an `AGENTS.md` audit and exposes a deterministic evaluation seam from the start.

## Roadmap

- [x] Native discovery for common Codex, Claude Code, Antigravity, Cursor, Cline and OpenCode roots
- [x] Dedicated Codex and Claude Code transcript adapters
- [x] Antigravity transcript adapter
- [x] Cursor, Cline and OpenCode adapters
- [x] Side-by-side before/after comparison for an `AGENTS.md` revision
- [x] Timestamp-aware replay for real Codex, Claude Code, Antigravity, Cursor, Cline and OpenCode logs
- [x] Export a self-contained HTML review artifact
- [x] GitHub Actions smoke checks for tests, evals, browser interactions and wheel installation
- [ ] Optional process and file-system correlation on Linux
