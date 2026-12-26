# Changelog

## Unreleased

- Check selected logs with `preflight` without displaying their text. Keep mid-turn replies within matching Codex turn markers.
- 新增 `preflight` 本地预检，按轮次输出统计并隐藏日志原文。Codex 轮次标记配对时，中途答复归入原轮次。

- Check the executed cases for each test target in a retest. Matching counts alone leave the result unconfirmed. Recompute saved baselines from the original logs.
- Compare selected AGENTS.md snapshots by content and use `compare --require-verified` to check the verdict in scripts. See the [verification guide](docs/verification.md).
- 复测会逐项核对实际执行的用例。仅有通过数量时保留指标差值，无法确认改进。旧基线需要用原日志重算。
- 可按文件内容比较两份 AGENTS.md 快照。脚本可用 `compare --require-verified` 检查复测结论，详见[验证指南](docs/verification.md#简体中文)。

## 0.10.0 · 2026-12-22

- Review task boundaries, test failures and recoveries alongside reread reasons, measured time, usage and missing evidence. Follow a finding back to its call and result.
- Inspect, copy and retest local suggestions. Compare checked tasks with a saved browser baseline or independent project pairs. See [the measurement guide](docs/verification.md).
- Save named model profiles and switch in the review panel. Remote review still requires a fresh, single-use approval. A model can select up to three evidence-backed suggestions or return none.
- Keep saved profiles visible when the startup address changes. An environment key applies only to the matching local endpoint.
- Wrap the project comparison status on narrow screens with wide or enlarged text.
- 修正包装命令、分段读取、复测恢复和累计用量的识别。按问题、轮次与会话核对证据，在本机保存基线并检查复测质量。
- 支持保存多套模型配置，在分析页快速切换。云端分析仍需预览和单次授权。模型可选择零至三项有证据的建议。
- 修复临时更改启动地址后已保存配置消失的问题。环境变量中的密钥只用于匹配的本地地址。
- 修复窄屏或大字体下项目复测状态标签超出页面的问题。

## 0.9.0 · 2026-12-22

- Added **Model settings** to the dashboard. Choose a local server, DeepSeek, OpenAI, Qwen or a custom OpenAI-compatible endpoint. Fetch the catalog, enter a model ID, test a fixed message and save one active profile.
- Added a redacted preview for session and project reviews. Inspect the destination, messages and complete JSON before approving one cloud request. Approval expires after five minutes. Canceling, changing settings or using the approval invalidates it.
- Raw logs and rule excerpts stay out of cloud requests. The browser never receives stored keys. Windows uses user-scoped DPAPI and POSIX uses an owner-only configuration file.
- Added browser and backend coverage for persistence, profile switching, redaction, cancellation, concurrent approvals and the exact request sent. Updated both guides and walkthrough screenshots.

## 0.8.0 · 2026-12-21

- Open **Evidence** to trace calls, results, background notices, read ranges, token contributions and failure recovery back to the original steps. Filter the replay by phase and distinguish measured tool time from gaps.
- Compare multiple sessions in **AI review** or with `agent-lens project-review`. Identify recurring retries and rereads, get targeted `AGENTS.md` suggestions and check whether the same tests still pass. A local model can prioritize anonymized signals.
- Separate direct file operations from inferred shell targets. Distinguish continued reads and post-edit checks from identical output. Correct call matching, command outcomes, operation timestamps and token accounting across the adapters.
- Show session IDs, browser-local aliases and explicit rule bindings. The new score uses known outcomes and repeated failures. Reanalyze older logs with the same version before comparing scores.
- Updated the English and Simplified Chinese guides and dashboard screenshots. Added synthetic regression fixtures and browser checks.

## 0.7.0 · 2026-12-21

- Added **AI review** and `agent-lens diagnose`. Inspect repeated reads, failed retries, helpful retests and overlapping `AGENTS.md` instructions with links to replay steps and rule lines.
- Review anonymous evidence with a local chat model or copy a redacted prompt. Preview and explicitly include rule excerpts to review their wording. Model suggestions are separate from the replay score.
- Added a checkout walkthrough and four deterministic evaluation cases for context engineering.

## 0.6.0 · 2026-12-21

- The dashboard now shows the time of day on the replay axis, timeline, flow and findings. Switch between local time and UTC without moving the replay or closing open records.
- Cross-midnight runs show dates, repeated hours show their UTC offsets, and subsecond runs show milliseconds. Records without a timestamp keep their sequence number.
- Redesigned the dashboard with a new activity chart, score panel and session header. Short runs show connected steps. Dense activity appears in clickable groups with time ranges, failures and rereads.
- Added **Last access** in Files. Drag the replay slider to see when the agent last read or wrote a path up to that point.
- Updated the English and Simplified Chinese walkthroughs and screenshots. Added browser tests for clock changes, seeking, dense traces and missing timestamps.

## 0.5.0 · 2026-12-21

- Rebuilt the local dashboard around the activity chart, a searchable timeline, file counts, connected steps and an `AGENTS.md` audit. The interface supports English, Simplified Chinese, light and dark themes.
- Added in-memory file opening and drag and drop in the active tab. Tool calls and results appear together, with system records and full details available on demand.
- Fixed misleading failure counts from prompt and setup text, missing timestamps in replay and horizontal overflow from long log entries.
- Added a searchable session picker with per-tab Agent selection, model labels and manual refresh.
- Added a breakdown of input, output and cached tokens. Codex usage reconciliation now handles repeated snapshots and context compaction.
- Linked repeated reads to specific steps across file tools and recognized shell commands. Failed reads and incidental path mentions are excluded.
- Added **Collapse all** to close open steps and nested records together while keeping the current filters, replay position and page.
- Bundled the example traces and evaluation data with the Python wheel. Added English and Simplified Chinese walkthroughs and a browser regression test.

## 0.4.0 · 2026-12-21

- Added dedicated Cursor, Cline and OpenCode adapters with native discovery roots and redacted real-format fixtures.
- Added a self-contained HTML report export with timestamp-aware replay, recommendations and optional before/after `AGENTS.md` comparison.
- Added CLI coverage and documentation for report sharing and all six supported harness families.

## 0.3.0 · 2026-12-21

- Added dedicated Codex rollout and Claude Code transcript adapters with tool-call pairing, duration metadata and token de-duplication.
- Added timestamp-aware replay in the CLI and local dashboard, including play, pause, step, reset and speed controls.
- Added `agent-lens compare` for before/after run evaluation and AGENTS.md size, structure and focus deltas.
- Added redacted real-format fixtures and a deterministic AGENTS.md revision evaluation case.

## 0.2.0 · 2026-12-21

- Added a dedicated Antigravity transcript adapter for `USER_INPUT`, `PLANNER_RESPONSE`, file actions, command actions, sub-agent reports and error steps.
- Added Antigravity discovery for `~/.gemini/antigravity*` brain transcript roots and derivative CLI layouts.
- Made English the default homepage language with a Simplified Chinese toggle.
- Added bilingual About copy and translated dashboard labels, flow view and AGENTS.md audit.
- Restored GitHub Actions checks for Python tests, deterministic evaluation, JavaScript syntax and package compilation.

## 0.1.0 · 2026-12-21

- Added local JSONL normalization for canonical, Claude Code-style and Codex-style records.
- Added timeline, flow and AGENTS.md views.
- Added deterministic rationality signals and recommendations.
- Added CLI commands for serving, analyzing, normalizing and evaluating traces.
- Added unit tests, fixtures and GitHub Actions smoke checks.
