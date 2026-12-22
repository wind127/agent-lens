# Trace evidence · 会话证据

[English](#english) · [简体中文](#简体中文)

## English

See [attribution and retest criteria](verification.md#english) for worked examples and the v0.10.0 schema.

**Units.** One input record can produce multiple events. The timeline merges a matched result and any background completion into the invocation. System metadata stays in a separate filter. A notification updates a task, and a real subagent remains a distinct operation. Compare `raw_records`, `events`, `tool_calls`, `tool_results` and `notifications` separately. The interface counts visible steps after pairing and system filtering. `raw_index` is zero-based. `step_index` is the provider's original ordinal. Evidence links use replay indices internally.

**Matching.** Explicit IDs are scoped to the session. For ID-less CLI frames the adapter uses the planner batch, type, ordered timestamps, serialized steps and compatible result headers. A missing or conflicting result can stay unmatched. A numbered batch still relies on the provider preserving order among indistinguishable operands. Only explicit errors or a command envelope can establish a command failure. DONE alone is inconclusive. The command rate is successes divided by successes plus errors. Cancellation and unknown outcomes are shown separately. An API error remains a failure signal even if a later retry succeeds.

**Files.** `accesses` records attempts, evidence source, status, range, prior read, edit and result. The path table counts candidate operations with known paths, excluding explicit failures, cancellations and pending calls. A shell operand shows static intent. A successful command cannot prove that every path was read. The source summaries count direct tools and shell operands separately. The combined table groups normalized paths from both sources. `--session-root` supplies a lexical working directory only. Without a known base, a relative path can remain separate from an absolute one. The raw invocation retains original spelling.

A successful intervening write takes precedence over range changes. Byte continuation, disjoint ranges, partial overlap, identical text and insufficient evidence are distinct. Identical text is a review signal. A changed media copy does not establish a change on disk. Local `analyze`, `serve` and `report` accept `--media-dir` for a trusted session's `.tempmediaStorage` directory. This optional check compares bounded image copies matching the session and directory. Browser uploads never read media paths. Dynamic scripts, glob expansion and unlogged side effects are outside the static analysis.

**Timing and recovery.** Use the planner for intent, Created At for tool start, Completed At or a task notification for observed completion. Replay is stable for equal timestamps. A missing time preserves source order. The tool activity measure is the union of measured intervals per session. The remaining time separates turn gaps, error-to-next-attempt gaps and unclassified time. These boundaries cannot measure thinking, sleep or actual human waiting. Phases use user requests, task-list updates and checkpoints. A success can support recovery after the same command, or after a missing file is read using a changed directory, matching basename and verification output. Inspect the linked operations for unrelated files with the same basename. Unknown evidence is separate from a failed follow-up.

**Scoring.** Let N count calls with known success or failure, R count consecutive repeated failures of identical requests without an intervening operation, G = N − R and F = failed calls − R. The score is `round(100 − 60 × F/G − 40 × R/N)`. The 60/40 split gives more weight to reliability than retry efficiency. This heuristic has no task-quality or billing interpretation. With no measured outcomes the UI shows a dash. The legacy numeric summary keeps its starting score and publishes a zero denominator. A recovered incident remains in history. The two-run revision fixture has one failed group in three before the change and none afterward. The earlier event-based formula reported a 17-point improvement. This formula gives 20.

**Tokens.** Input, output and unallocated totals use additive deltas. Codex thread snapshots supersede older counters. Claude Code and Cursor message fragments, Cline requests and OpenCode steps use available stable IDs. Equal totals without an ID cannot establish duplication. Antigravity assigns usage once per planner response and includes separately recorded CHECKPOINT values. Inspect `antigravity_fields` for raw sums before known duplicate suppression, `usage_rows` for individual contributions, and null for unavailable cache fields. The [Antigravity context documentation](https://www.antigravity.google/docs/cli/commands/context) describes checkpoint summaries. It does not establish that these transcript cache counts are included in input, or that checkpoint usage is independently billed. No prices are inferred.

**Scope and privacy.** Only an explicitly selected `--project` supplies current rule files. There is no reconstruction of historical instructions. Use a separate rules checkout with `--after-project` when available. Project comparisons accept one session per file, at least two baseline sessions and optional ordered pairs. Select only one export per session. The browser accepts up to 32 files per group within a 64 MiB request. Distinct sessions must share a problem before it appears as recurrent. The project review counts repeated failures of the same target within a task, even across read-only steps. An edit or success ends that sequence. Project aggregation uses all local findings. `omitted` counts findings beyond the compatibility preview. The model receives counts and numbered signals. HTML reports contain local trace details. Sanitize logs before sharing.

## 简体中文

v0.10.0 的计算示例和字段定义见[开销归因与复测标准](verification.md#简体中文)。

**计量单位。** 一条原始记录可展开为多个事件。时间线把已配对结果和后台完成通知归回原操作，系统元数据单独筛选。真实子 Agent 保留独立操作。原始记录、展开事件、工具调用、工具返回、后台通知和界面可见步骤分别计量。`raw_index` 从 0 开始，`step_index` 保留提供方的步骤编号。界面用回放索引定位。

**配对与失败。** ID 在会话内有效。无 ID 的 CLI 批次按规划边界、工具类型、时间顺序、步骤序号与结果头配对。缺失或冲突证据保留为未匹配。相同工具同秒返回时，有序批次仍依赖提供方按请求顺序写入。DONE 本身不能证明成功。命令成功率为成功次数除以成功与失败次数之和，取消和未知另列。API 错误保留原始次数。

**文件与复读。** 访问明细记录尝试、状态、来源、区间、前次读取和中间写入。路径表汇总有明确路径的候选操作，排除明确失败、取消和进行中的调用。Shell 静态目标只代表命令参数，无法证明每个文件实际读写成功。直接工具与命令内访问分列，合并表按规范路径归并。`--session-root` 仅用于路径计算，不打开目录。未指定工作目录时，相对路径与绝对路径可能无法合并。调用详情保留原拼写。

优先识别成功写入后的复核，再区分字节续读、不同区间、局部重叠、文本相同和证据不足。相同文本需要结合任务判断，媒体副本变化不能证明源文件被改。可对本地 `analyze`、`serve` 或 `report` 显式指定可信会话的 `--media-dir`，只核对对应 `.tempmediaStorage` 下符合命名、大小和路径限制的图片副本。浏览器上传不会触发本机媒体读取。动态脚本、通配符展开和未记录的磁盘行为无法完整推断。

**时间与恢复。** 规划时间只表示意图。工具优先采用 Created At、Completed At 或后台通知时间。同一时刻保留记录顺序，缺少时间时按原序回放。按会话合并实测工具区间，剩余时间分为轮次间隔、API 异常至下次尝试的间隔和未知时间。间隔无法证明实际等待或思考时长。按用户轮次、任务清单更新和压缩检查点分阶段。相同命令复跑成功，或缺失路径改为同名文件的新目录且成功返回核验输出，才提供恢复线索。仍需排查同名文件歧义。复验失败和证据不足分列。

**运行评分。** N 为明确成败的调用数，R 为连续同参重复失败次数，G = N − R，F = 失败调用数 − R。总分为 `round(100 − 60 × F/G − 40 × R/N)`。可靠性占 60 分，重试效率占 40 分。后续重复失败只计重试项，正常工具量和回读不扣分。没有可判定结果时界面显示横线，兼容字段保留起始分并标出零分母。已恢复事件仍保留失败历史。这个启发式分数不能判断任务质量。双运行样例优化前三组操作有一组失败，优化后全部成功。旧版按事件扣分得出提升 17 分，新公式为提升 20 分。

**Token。** 输入、输出和不可拆分用量按增量汇总。Codex 优先采用线程快照。Claude Code、Cursor、Cline 和 OpenCode 在有稳定消息、请求或步骤 ID 时合并同一记录的增量。无 ID 时不会仅凭数字相同去重。Antigravity 的规划响应只计一次，单独列出并计入 CHECKPOINT。`antigravity_fields` 为去重前日志字段合计，`usage_rows` 为逐条贡献。缺失的缓存字段保留为空。[官方上下文说明](https://www.antigravity.google/docs/cli/commands/context)介绍了检查点摘要，无法据此确认该日志的缓存是否包含在输入中，或压缩用量是否独立计费。

**范围与隐私。** `--project` 提供明确选择的当前规则快照，无法自动还原历史版本。可用 `--after-project` 指定修改后的规则目录。项目级分析按文件顺序配对任务，每个文件一条会话，至少两份基线，避免混入同一会话的镜像。浏览器每组最多 32 份，整个请求限 64 MiB。至少两个会话存在相同问题才列入跨会话建议。项目分析会统计同轮同目标的重复失败，允许中间穿插只读步骤。修改或成功后重新计数。汇总使用全部本机发现。`omitted` 表示超出兼容预览的条数。本地模型只接收统计和匿名信号。HTML 报告含日志详情，分享前务必脱敏。
