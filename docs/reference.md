# Agent Lens internals and research notes

[English guide](../README.md) · [简体中文指南](../README.zh-CN.md)

## Architecture

```text
raw JSONL ──> adapters / normalizer ──> agent-lens/0.1 events
                                      ├─> analyzer ──> summary + recommendations
                                      └─> local HTTP server ──> static dashboard
```

Agent Lens uses only the Python standard library at runtime. That keeps installation small and makes the project easy to embed in CI or wrap around a new harness.

## From a trace to a retest

`context.insights.quality` and each turn's `quality` summarize acceptance and evidence gaps for one run. For a pair, read `verification.quality` and `verification.reasons`. A checklist can pass on its own while a comparison finds that a previously required check disappeared. Only `strict_reduction` describes the verified scope's comparable difference. The other metrics carry their own coverage. See [controlled retests](verification.md#run-controlled-retests).

单次运行与每轮的 `quality` 只根据当前记录判断。复测还会对照基线，核对原要求是否保留。跨场景批量结果按[预定配对和口径](verification.md#配对清单)分组。旧版结果缺少字段时，应使用原日志重算。离线报告会嵌入回放数据，包含路径、输入和输出。可点击步骤定位回放，点击规则来源查看文件与行号。

## Canonical event shape

```json
{"id":"e42","session_id":"run-7","ts":"2026-12-21T02:00:04Z","kind":"shell","name":"pytest","tool":"pytest","path":"","status":"ok","duration_ms":880,"tokens_in":0,"tokens_out":0,"input":{"command":"pytest -q"},"output":"1 passed","parent_id":"","source":"codex","metadata":{}}
```

Supported kinds include `prompt`, `assistant`, `tool_call`, `tool_result`, `file_read`, `file_write`, `shell`, `error` and `subagent`.

## Rule dependencies and call attribution

Run the [citation review](../examples/rule-review.jsonl) from a source checkout. Remove all three `--dependency-file` arguments to see just the links from [AGENTS.md](../examples/rule-project/AGENTS.md).

```bash
python -m agent_lens analyze examples/rule-review.jsonl --project examples/rule-project --dependency-file review/SKILL.md --dependency-file review/check.py --dependency-file review/settings.json --json
```

`analyze`, `report` and `serve` accept one project-relative or absolute in-project path per option. A file must also be reachable from a rule through permitted references. Resolve references relative to their source file. A standalone `--project path/to/AGENTS.md` binds only that file. Uploads and session switches need an explicit binding to use the startup project. No log or browser request can expand its allowlist. Local parsing neither executes scripts nor fetches remote links.

The shared limits are 512 KiB per file, 8 MiB and 256 files in total. The index stops at 8,192 edges and skips lines longer than 8,192 characters. Inspect `rule_dependencies.partial`, `limits` and each edge’s `status`. Directory inheritance and references are separate. Symbolic links, reparse points, unsafe paths and common credential filenames are blocked. Static recognition is conservative and cannot resolve arbitrary programs. Choose only files you trust.

Export an offline copy of the same example with explicit file permissions. Only the current trace under `--project` uses this list. The baseline gets no additional permission. Leave out `--after-project` when granting dependency access. The file includes replay content, so inspect it before sharing.

```bash
python -m agent_lens report examples/rule-review.jsonl --project examples/rule-project --dependency-file review/SKILL.md --dependency-file review/check.py --dependency-file review/settings.json --output rules.html
```

离线报告的依赖许可仅适用于 `--project` 绑定的当前日志，不传给基线。指定许可时请省略 `--after-project`。规则行只展示来源位置与关系，原始日志中已有的文件内容仍会随回放导出。

### Recording the cause of a call

A minimal trace can put this object in a call's `metadata`. The [sample](../examples/rule-review.jsonl) contains the earlier read with ID `rules`.

```json
{"trigger":{"kind":"rule","event_id":"rules","rule_ref":{"file":"AGENTS.md","line":1}}}
```

- Use a unique earlier event ID in the same session and branch. A rule trigger needs the returned rule line and the referenced operation. Use `condition_met: true` in call metadata for a satisfied condition. A filename match alone is a clue. Multiple references can be listed in `rule_ref`. Conflicting triggers leave the cause unknown.
- Give a user prompt `metadata.kind` of `task`, `followup` or `correction` and a `metadata.target` containing the path, paths or exact command. The first request defaults to `task`. Link a call in the same turn with the corresponding trigger kind and prompt ID. A `recovery` trigger needs a matching failure and retry. Use `metadata.delivery: true` with the deliverable path on assistant deliveries. A linked correction followed by several edits and one redelivery counts as one rework batch.
- Mark required reviews with `metadata.required_review: true` and record `metadata.injected_bytes` only for measured context injection. A script launch provides no evidence of its internal reads or model usage.

`attribution.calls` links each eligible call to zero-based event indices. Rule references use one-based node positions in `rule_dependencies.nodes` and one-based source lines. `by_reason` counts each eligible call once. `by_rule` reports shared call counts and keeps their resources out of individual rule subtotals. Read `totals` for observed resources and `coverage` for the confirmed fraction. Disk size, returned bytes, context injection, recorded tokens, charges and active time are independent. A missing measurement stays unknown. A trigger alone says nothing about the effect on quality.

`recovery_window` uses a ten-minute observation period per confirmed failure. Only complete windows in the same session contribute to the rate. A successful retry needs the same target and a result within that window. When the failed test run identifies cases, the successful rerun must include them. An equal count alone is insufficient. Incomplete windows are reported separately. A zero denominator gives `null`. Preflight and batch summaries pool counts across observed runs.

## 规则依赖与行为归因

从源码目录运行[上面的命令](#rule-dependencies-and-call-attribution)。在网页中查看同一份样例，可用 [README 的启动命令](../README.zh-CN.md#追踪规则与调用)。

**先区分扫描和实际读取。** 绑定目录时会扫描其中的 `AGENTS.md`。若只绑定一份全局 `AGENTS.md`，则只读该文件。要解析更多内容，在 `analyze`、`report` 或 `serve` 启动时逐个传入 `--dependency-file`。许可路径相对项目根目录，引用路径相对来源文件目录。每一级都需获准且能从规则追溯。导入或切换会话时须明确绑定启动项目，浏览器不能追加许可。未授权只表示分析器没有打开该文件，日志仍可能记录 Agent 实际读过它。

**查看依赖链。** 样例从规则第 1 行指向 [Skill](../examples/rule-project/review/SKILL.md)，再到[脚本](../examples/rule-project/review/check.py)和[配置](../examples/rule-project/review/settings.json)。只做静态分析，不执行脚本、不访问外链。目录继承与文件引用分列。动态路径、越界、未授权、循环和超限都有状态。链接、重解析点及常见凭据路径受限。静态识别不能穷举每种语言的表达式，只授权可信的具体文件。

规则与依赖共享单文件 512 KiB、总计 8 MiB、最多 256 个文件的上限。图最多保留 8192 条边，跳过超过 8192 个字符的行。检查 `partial`、`limits` 及每条边的 `status`，扫描不完整时不能断言不存在其他依赖。

**核对触发证据。** 在调用的 `metadata.trigger` 中记录主因和先前事件编号。规则触发要能对上已返回的规则行和操作目标。条件成立另记 `metadata.condition_met=true`。用户要求在提示中用 `metadata.kind` 区分任务、追加和纠正，用 `metadata.target` 记录路径或命令。通过 `metadata.delivery=true` 和交付目标关联修订。一次纠正引起三次写入并重新交付一次，返工计一次。缺少明确证据时保留未知，不能从文字相似推测用户态度。

**读懂统计。** 事件下标从 0 开始，规则节点序号和行号从 1 开始。归因覆盖率为已确认主因的调用数除以扣除执行前明确取消后的调用数。共享调用在主因与总计中只记一次，各规则行另列共享次数。文件体积、工具返回、明确注入的字节数、用量、费用和活动时长分开核对。必要复核可标 `metadata.required_review=true`。只有确实记录上下文注入时才填 `metadata.injected_bytes`。

恢复率使用完整的 10 分钟观察窗口。失败测试有用例标识时，成功重试应覆盖原用例，只有相同数量不够。两次失败都在 1 分钟后成功重试，但第二次只保留了 2 分钟的日志，结果为 1/1，另列 1 次观察不足。没有完整窗口时显示未知。预检和批量分析只汇总已观测的计数，未提交的复测仍然保留为缺失。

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
- [x] Task acceptance and grouped retests for software, academic writing, experiments and mixed tasks
- [x] Custom checklists and traceable rule dependencies
- [x] [Dedicated metrics for data analysis, literature review and office work](verification.md#evidence-for-three-scenario-methods)
- [ ] Long-term outcome comparisons and recommendations based on repeated trials
- [ ] Optional process and file-system correlation on Linux
