# Changelog

## 0.11.0rc1 · Local candidate / 本地候选版

- Prepare a single-scenario acceptance declaration in the browser. Include custom requirements without recording a decision. Match registered baselines and retests in one selection with [`--logs`](docs/verification.md#pair-plans). The report identifies a revision change even when a workflow step or rule stays at the same number.
- 可在浏览器登记单一场景的验收标准并追加自定义要求，声明不含判定结果。用 [`--logs`](docs/verification.md#配对清单) 一次导入已登记的基线和复测。流程步骤或规则行号未变时，报告指出发生变化的版本。

- Register a rule or workflow change and trace paired outcomes across time windows. Select calls, activity time, token usage or USD charges before collecting evidence. [Read the advice](docs/verification.md#decide-whether-to-keep-a-change) in the CLI, dashboard or standalone report. Rebuild saved baselines with `agent-lens/attributed-11` from the original logs.
- 支持预先登记规则或流程调整，按时间窗追踪配对结果。主指标可选调用次数、工具活动时长、Token 用量或美元费用。命令行、网页和离线报告按预定质量要求与目标给出[复测建议](docs/verification.md#判断是否保留调整)。请用原日志按 `agent-lens/attributed-11` 重建旧基线。

- Verify data analyses against reference values and required questions, literature reviews against source and claim checks, and office work against delivery and template requirements. [Six new synthetic comparisons](evals/README.md) cover improvements and omissions. Truncated declarations and incomplete final messages block verification. Rebuild saved baselines using the original logs.
- 数据分析核对参照值和必答问题，文献调研核对来源与论点，日常办公核对交付与模板规则。新增[六组正反对照](evals/README.md)。截断声明与不完整的完成消息阻止严格比较。请用原日志重建基线。

- Compare independent runs by scenario, requirements and measurement unit. Retain missing and failed pairs with reasons. Follow source lines and replay steps in offline reports. The [33 local evaluation cases](evals/README.md) include mixed tasks, replaced checks and relaxed tolerances.
- 复测按场景、要求和计量单位分组，保留缺交与失败配对及原因。命令行、网页和离线报告区分验收结果与主指标变化，支持从报告定位规则行和回放步骤。[33 项本地评测](evals/README.md)包含混合任务漏测、替换清单项和放宽实验容差等反例。

- Trace explicitly allowed [rule dependencies and call causes](docs/reference.md#rule-dependencies-and-call-attribution). Count shared calls once, keep required and concurrent reads out of reuse suggestions and measure recovery over complete ten-minute windows. Rebuild saved baselines from the original logs for `agent-lens/attributed-9`.
- 新增[规则依赖与行为归因](docs/reference.md#规则依赖与行为归因)。多条规则共用一次调用时只计一次。必要复核、并发读取不列为可复用候选。恢复率按完整的十分钟观察窗口计算。请用原日志按 `agent-lens/attributed-9` 重算旧基线。

- Compare manuscript revisions and computational experiments against declared requirements. Mixed tasks keep every applicable check. Code and undeclared logs retain test and coverage requirements. Recompute older baselines from the original logs. See [task-specific acceptance](docs/verification.md#task-specific-acceptance).
- 支持按声明的标准复测论文与计算实验。混合任务逐场景验收，代码任务与未声明场景的旧日志仍要求测试和覆盖率。旧基线需从原日志重算。详见[按场景验收](docs/verification.md#按场景验收)。

- Fix nested tool timing. Retest sessions or tasks without a finding. Use a [pair plan](docs/verification.md#pair-plans) for missing or reordered retests. Report differences by condition and check billing coverage and rates before comparing costs.
- 修复嵌套调用的活动时长计算。没有问题卡时也能复测会话或任务。[配对清单](docs/verification.md#配对清单)支持缺交和乱序复测。按运行条件分组，核对账单覆盖情况及费率后再计算费用差额。

- Match explicit full-file results by path, separate recovery evidence from script completion and compare optional acceptance checklists. Recompute older baselines before comparing.
- 按路径核对逐文件全文，区分故障恢复与外层脚本完成，支持比较可选验收清单。旧基线需用本版重算。
- Exclude Codex calls cancelled before dispatch from file and test counts.
- Codex 在执行前取消的调用不再计入读写和测试。

## 0.10.1 · 2026-12-26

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
