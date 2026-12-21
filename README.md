# ✦ Agent Lens

**English** · [简体中文](README.zh-CN.md)

> **What did your coding agent read, change and run?** Replay a session locally, jump to the command that failed and see which files the agent kept reopening.

[![Local-first](https://img.shields.io/badge/privacy-local--first-c9f56d?style=flat-square&labelColor=11151a&color=c9f56d)](#privacy) [![Python](https://img.shields.io/badge/python-3.10%2B-76e6d0?style=flat-square&labelColor=11151a)](LICENSE) [![MIT](https://img.shields.io/badge/license-MIT-8d9794?style=flat-square&labelColor=11151a)](LICENSE) [![Tests](https://github.com/wind127/agent-lens/actions/workflows/test.yml/badge.svg)](https://github.com/wind127/agent-lens/actions/workflows/test.yml)

<p align="center"><img src="docs/dashboard.png" alt="Agent Lens shows a failed auth test, a second read of src/auth.py, an edit and a passing test" width="100%"></p>

<p align="center">
  <a href="#start-in-under-a-minute">Start in under a minute</a> ·
  <a href="#what-you-can-review">What you can review</a> ·
  <a href="#supported-harnesses">Supported harnesses</a> ·
  <a href="#privacy">Privacy</a>
</p>

Agent Lens helps developers review runs from **Codex, Claude Code, Antigravity, Cursor, Cline and OpenCode**. If you maintain `AGENTS.md`, compare two runs to see whether a shorter set of instructions reduced repeated work. Your prompts, code and tool output stay on your machine.

## Start in under a minute

Requires Python 3.10 or newer. There is no database, account or Docker setup.

```bash
git clone https://github.com/wind127/agent-lens
cd agent-lens
python -m agent_lens serve
```

Open the printed local URL. Agent Lens checks common local session roots first. If no trace is found, it opens the included demo trace so the first screen is useful immediately.

Choose an **Agent** and click **Session** to search by name, model, file name or ID. Each tab remembers your last selection per agent and defaults to the most recently updated trace for a new agent. **Refresh** rescans the list and reloads the selected file. Switching does not affect other tabs.

The picker uses file metadata and local indexes, including the Codex session index, read-only thread metadata and Claude Code's session index. It parses a transcript when selected. Missing titles fall back to a session ID or file name. Missing models appear as “Not recorded”.

Choose **Open trace** or drop a UTF-8 JSONL, NDJSON, JSON or Cursor TXT file onto the page. Files up to 64 MiB are parsed in memory on the local server for that tab. Use `--file` for larger traces. The `AGENTS.md` tab always refers to the project selected at startup.

### Give the setup to a coding agent

```text
Clone https://github.com/wind127/agent-lens, cd into it, run `python -m agent_lens serve --no-open`, then tell me the local URL.
```

### Inspect a specific run

```bash
python -m agent_lens discover
python -m agent_lens analyze path/to/session.jsonl --project path/to/repo
python -m agent_lens serve --file path/to/session.jsonl --project path/to/repo
```

## What you can review

Try the run shown above with `python -m agent_lens serve --file examples/demo.jsonl --project examples/project`. Click the red mark at **4 s** to see why the test failed. Select `src/auth.py` to inspect both reads and the edit, then check the passing rerun at **8 s**.

| View | Review question | Output |
| --- | --- | --- |
| **Activity** | Where did the run go wrong? | Select a mark to inspect a step or a group of nearby steps. Drag the slider to replay part of the run. |
| **Timeline** | What did a command return? | Search steps, open paired inputs and outputs, or select **System** to inspect setup records. |
| **Files** | Which files did the agent revisit? | Select a path to see detected reads and writes in order. |
| **Flow** | How did a request lead to a change? | Follow the connected steps and open any node for details. |
| **AGENTS.md** | Which instruction files need attention? | Compare line counts, sizes, structure and focus scores. |
| **Review score** | Which steps deserve a closer look? | Jump to failure signals and rereads, or filter by tool or path. |
| **Eval harness** | Did a parser or analyzer change regress? | Deterministic JSON cases for smoke checks |

## Supported harnesses

| Harness | Local input | Coverage |
| --- | --- | --- |
| Codex CLI | `~/.codex/sessions/YYYY/MM/DD/rollout-*.jsonl` | Session metadata, tool calls, outputs, patches, MCP calls and token counts |
| Claude Code | `~/.claude/projects/<project-slug>/<session-uuid>.jsonl` | Content blocks, tool pairing, durations, usage and subagent metadata |
| Antigravity | `~/.gemini/antigravity*/brain/<conversation-id>/.system_generated/logs/` | Planner, file, command, web-search and error records |
| Cursor | `~/.cursor/projects` | JSONL and text transcripts with normalized effects |
| Cline | VS Code global storage or `~/.cline/data/tasks` | UI messages, API history, tools, paths and errors |
| OpenCode | Local data, config and cache directories | JSONL sessions with prompts, tools, results and timing |

New harnesses can be added through adapters without changing the dashboard.

## Who this is for

- **AI-assisted developers** who need to verify what an agent actually read, ran and changed.
- **Teams maintaining `AGENTS.md`** who want evidence about context bloat, repeated reads and noisy rules.
- **Agent-framework builders** who need a small, adapter-friendly event schema and deterministic smoke evals.
- **Reviewers and educators** who want a replayable artifact instead of a terminal scrollback.

## About | 关于

Agent Lens is a local-first visual debugger and evaluation surface for coding agents. It helps developers inspect the evidence behind an agent's answer, compare runs and reduce instruction overhead. Prompts, source code and tool output stay on the user's machine. | Agent Lens 是面向 coding agent 的本地优先可视化调试与评测工具。它帮助开发者查看 Agent 答案背后的证据、比较不同运行结果，并减少工程规则带来的上下文负担。Prompt、源代码和工具输出都留在本机。

## Why this exists

An agent can say “done” while the useful evidence is scattered across JSONL transcripts, shell output and changed files. Existing observability platforms are strong for instrumented applications. Coding agents add a different shape with local file effects, long tool-heavy runs, subagents and instruction files.

Agent Lens answers four review questions in one local dashboard.

1. What did the agent do, in order?
2. Which tools and files dominated the run?
3. Where did it fail, retry or reread the same context?
4. Is the project instruction surface becoming a liability?

This repository is intentionally local-first. The server binds to `127.0.0.1`, reads files on demand and sends no telemetry.

`discover` prints the newest local candidates and their harness guess. Use `--normalized ... --json` with `analyze` when another tool needs the normalized event stream.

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

### Replay a real run

Replay the actual event order and timestamp gaps in a terminal, or open the dashboard replay bar for play, pause, step, reset and speed control.

```bash
python -m agent_lens replay ~/.codex/sessions/2026/12/21/rollout-example.jsonl --speed 10
python -m agent_lens replay path/to/session.jsonl --speed 0 --json
python -m agent_lens serve --file path/to/session.jsonl --project path/to/repo
```

The local server exposes the same timing metadata at `/api/replay`. Long gaps are capped in the terminal command so an idle period cannot block a review indefinitely.

### Compare an AGENTS.md revision

Use separate project roots for the before and after instruction files. The comparison reports run score, failures, event and token deltas, plus the change in AGENTS.md bytes, lines, headings, bullets and focus score.

```bash
python -m agent_lens compare before.jsonl after.jsonl \
  --before-project path/to/before-project \
  --after-project path/to/after-project \
  --json
```

### Export a shareable HTML report

Create one static file containing the replay timeline, run summary, recommendations and optional before/after `AGENTS.md` comparison. It has no CDN, server or telemetry dependency.

```bash
python -m agent_lens report examples/revisions/after.jsonl --output review.html \
  --before examples/revisions/before.jsonl \
  --before-project examples/revisions/before-project \
  --after-project examples/revisions/after-project
```

Open `review.html` locally or attach a redacted copy to a code review.

## Evaluate and iterate

Run the built-in deterministic suite.

```bash
python -m agent_lens eval
```

The 0–100 run score starts with the percentage of records without a failure signal, including system records. Each extra read of a file costs 2.5 points (up to 22). Each use of a tool after its second call costs 1.5 points (up to 18). The dashboard shows the whole-run score during replay, while the timeline follows the playback position.

Click the **token count** to see the input and output breakdown. Codex thread counters in `token_usage_record` include context compaction. Agent Lens counts increases in these counters, falling back to individual usage deduplicated by response ID. Older logs use differences between cumulative `token_count` snapshots or the individual increments. Cached Codex input is already included in input.

**Rereads** count each additional read of a normalized path within the same session. A single step can contain several rereads. File tools and recognizable commands such as `Get-Content`, `cat` and `sed` supply the evidence. Explicit failures and incidental path mentions are excluded. Dynamic paths, wildcards and reads inside scripts may be missed. Elapsed time includes idle intervals. Failure signals use status, exit codes and output patterns and cannot establish task success.

Use the score to decide where to look. A repeated test may be exactly what you wanted. The `AGENTS.md` focus score and suggestions about verification are separate from the run score.

## Architecture

```text
raw JSONL ──> adapters / normalizer ──> agent-lens/0.1 events
                                      ├─> analyzer ──> summary + recommendations
                                      └─> local HTTP server ──> static dashboard
```

The first implementation uses Python standard library only. That keeps installation small and makes the project easy to embed in CI or wrap around a new harness.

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

## Privacy

Everything runs on your machine. The default server listens on `127.0.0.1`. The project does not include an analytics SDK or a hosted collector. Treat trace files like source code because they may contain prompts, secrets or proprietary output. Redact before sharing.

## Roadmap

- [x] Native discovery for common Codex, Claude Code, Antigravity, Cursor, Cline and OpenCode roots
- [x] Dedicated Codex and Claude Code transcript adapters
- [x] Antigravity transcript adapter
- [x] Cursor, Cline and OpenCode adapters
- [x] Side-by-side before/after comparison for an `AGENTS.md` revision
- [x] Timestamp-aware replay for real Codex, Claude Code, Antigravity, Cursor, Cline and OpenCode logs
- [x] Export a self-contained HTML review artifact
- [x] GitHub Actions smoke checks for tests, evals and frontend syntax
- [ ] Optional process and file-system correlation on Linux

## Contributing

Open an issue with a small redacted trace, expected normalized events and the user decision the view should support. Keep adapters deterministic and include an eval case for parser changes.

## License

MIT. See [LICENSE](LICENSE).
