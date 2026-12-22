# Evidence and retests · 开销归因与复测

[English](#english) · [简体中文](#简体中文)

## English

From the source tree, run the commands below. The examples are synthetic. No model, key or network access is required.

```bash
python -m agent_lens serve --no-open --port 0 --file examples/retest-before.jsonl
python -m agent_lens diagnose examples/retest-before.jsonl --json
python -m agent_lens compare examples/retest-before.jsonl examples/retest-after.jsonl --json
python -m agent_lens report examples/retest-after.jsonl --before examples/retest-before.jsonl --output review.html
```

### Read the evidence

- **Scope.** `analyze --json` exposes `context.insights`. Each card, turn and session has `metrics` with `units`, `coverage`, `reasons` and zero-based `evidence` indices. Dashboard step labels start at 1. The original `context.findings` remains a bounded preview. `context.all_findings` holds the local set. Review selection may also include failures and gaps. The model sees grouped aliases with a snapshot ID. Unknown IDs, amounts and free-form claims cannot set the values. A suggestion cannot change a score or edit a file.
- **First action.** Within a user task and branch, compare the first observed edit operation and test launch. A failing run counts. Runner summaries take precedence over a successful pipe. If order is unclear, inspect `possible_indices` and `ambiguous_indices`. Missing boundaries produce null. A shell target is inferred from arguments. Confirm the result before claiming a file changed. A research task can legitimately read many files.
- **Rereads.** Count path operations and steps separately. A single step may read several files. After the first access, each read of the same normalized path in that session has one main reason. Check the earlier range, comparable output, intervening changes and review tags. Only verified matching fragments contribute UTF-8 bytes. A partial overlap cannot remove a whole call. Three identical 1,200-byte returns yield 2,400 later bytes. Reuse is conditional on freshness and no required review. Mixed, truncated or missing returns can make bytes unknowable even with many rereads.
- **Failures.** Signals are recorded events. Failed calls are correlated operations. A repeat within the same task requires the same failing target and no intervening correction or success. Incident count is failed calls minus these repeats, an operational grouping rather than a root-cause count. Recovery states divide failed calls into recovered, failed again and unknown. Unmatched results, API failures and cancellations have separate evidence. The score still uses the narrower consecutive retry definition in [audit.md](audit.md#english).
- **Time and usage.** Deduplicate by operation before summing. Intervals 0–4 s and 2–5 s give 7 s total and 5 s in union. A paired wall clock includes scheduling. Missing timings stay separate. Neither number predicts time saved. Cumulative snapshots 100, 100, 160 contribute 100, 0, 60. An explicit `counter_reset` starts a new counter. An unexplained drop stays below the high-water mark and is flagged. Cache counters remain separate. No proportional allocation to files or character conversion is used. A charge needs per-record `metadata.billing` with matching `model`, `rate_version`, `currency` of USD, `cache_relation` and `amount`. A cache conflict invalidates the charge. No rates or tokenizer are bundled.

### Verify the change

In **AI review**, choose a scope. Open the repeated read, inspect evidence and copy the suggestion. **Select retest session** opens another log in memory. **Set baseline** is optional. It replaces one browser record (`agent-lens-baseline-v1` on this origin) containing version, measurement definition, scope, target and condition fingerprints, check outcomes, step references and values. Clear it on shared machines. It contains no log text or keys. A fingerprint is a local match aid. Do not treat an edited baseline as trusted evidence.

The sample uses normalized event `metadata`. The prompt carries `task_goal` (or the exact user request), `code_start`, execution `model`, `permissions`, `cache_state` and `task_scale`. The finish carries `task_completed: true` and a `coverage` percentage from 0 to 100. Record real values in the exporting harness. Missing conditions, a missing target, reduced coverage, fewer tests or unconfirmed completion prevent a positive verdict. The same test targets must have explicit passing counts in both runs. Different executions of a suite with the same name and count may still contain different tests. Inspect the linked output.

`verification.metrics` uses before minus after. A negative value denotes an increase. A zero denominator or missing measurement has no percentage. Partial timings have no savings delta. Legacy `delta` remains after minus before. `retest-after.jsonl` has two fewer candidates and 240 ms less measured tool time. The latter is an observation for this pair. `retest-missing.jsonl` loses a test, so the result is inconclusive. Reanalyzing one log tests recognition only. Recompute both original logs with the same build when definitions change.

Project review rejects duplicate sessions and mirrors. Each recurrence counts independent supporting sessions once. Inspect sessions without the signal as counterexamples. `evaluation.matched_checks` covers checks only. `evaluation.verification` shows exclusions, valid pairs and the median and range of measured differences. A single pair cannot establish causation. Redact local reports before sharing.

## 简体中文

在源码目录执行上方四条命令。所有示例都是合成数据，无需接入模型。给 `diagnose` 加上 `--lang zh` 可查看中文说明。

### 核对证据

- **范围。** `analyze --json` 的 `context.insights` 给出问题、任务轮次和会话三级统计。`metrics` 中的 `units`、`coverage`、`reasons`、`evidence` 分别表示单位、覆盖、缺失原因和从 0 起算的事件索引。界面从 1 开始编号。`context.findings` 保留兼容预览，`context.all_findings` 提供本机全集。综合分析另纳入失败和数据缺口。模型按当前快照的匿名引用选择模板。数值由程序回填，建议不会改分或写文件。
- **起始边界。** 在同一次用户任务和执行分支内，分别定位首次修改操作和测试启动，按较早者截断前期读取。失败也算运行。管道最后一段成功时仍需核对测试输出。疑似操作见 `possible_indices`，组内顺序不明见 `ambiguous_indices`。没有可靠边界时返回空值。Shell 目标来自参数推断，需核对结果才能确认落盘。通读和调研可能确实需要大量阅读。
- **重读。** 一步读多文件时，路径分别计数，步骤只计一次。会话内同一路径的首次读取不计重读，其后每次只归一个主类。查看前后范围、返回、写入和复核标签。局部重叠只计已证实相同的 UTF-8 字节，不把整步列为可省。连续三次返回相同的 1,200 字节，后两次合计 2,400 字节。只有内容仍有效且没有复核要求时才考虑复用。批量混合、截断或缺失的输出无法据此换算浪费。
- **失败。** 原始信号按事件数，失败调用按配对去重后的操作数。同轮、同目标、期间无修改或成功复测的重复失败单列。失败调用减去这类重复得到独立故障组，根因还需核实。恢复、复测仍失败、恢复未知以失败调用为分母。未配对返回、API 异常和取消分别提供证据。运行评分沿用[连续同参重试](audit.md#简体中文)的较窄口径。
- **时间、用量和费用。** 先按操作去重。0–4 秒和 2–5 秒的工具耗时之和为 7 秒，并集为 5 秒。配对墙钟含调度等待，缺计时的调用单列，两种数字都不能直接作为可省时长。累计 100、100、160 分别贡献 100、0、60。显式 `counter_reset` 重新计数，原因不明的回落保留高水位并标记。缓存单列，不按文件分摊用量或按字符换算。费用要求逐项提供 `metadata.billing`，含匹配的 `model`、`rate_version`、美元 `currency`、`cache_relation` 和 `amount`。缓存口径冲突时不计费。程序不内置费率和分词器。

### 复测步骤

进入 **AI 分析** 选择范围，展开重复读取，查看证据并预览可复制的建议。点击 **选择复测会话** 即可在本地内存中解析另一份日志。**设为基线** 会替换本浏览器同源的 `agent-lens-baseline-v1`，仅保存版本、统计口径、范围、目标和条件指纹、检查结果、证据编号和指标，不保存原文或密钥。共享设备用完请清除。指纹仅用于匹配，不能证明基线未被修改。

示例采用标准化事件的 `metadata`。用户任务记录 `task_goal`（可回退到完全相同的用户请求）、代码起点 `code_start`、执行模型 `model`、工具权限 `permissions`、缓存条件 `cache_state` 和任务规模 `task_scale`。完成记录提供 `task_completed: true` 及 0–100 的覆盖率 `coverage`。请让采集端按实记录。条件不明、目标缺失、覆盖下降、测试减少或完成情况不明时不能确认有效。两次都需有相同目标的通过记录和测试数量。同名、同数量的测试仍可能更换内容，应核对原始输出。

`verification.metrics` 按优化前减优化后计算，负数表示增加。基数为 0 或缺测时无百分比。计时不全时不算减少量。旧字段 `delta` 仍为后减前。选择 `retest-after.jsonl` 可看到本次少读两次，实测工具用时之和减少 240 毫秒。选择 `retest-missing.jsonl` 则漏跑一组，尚不能确认优化有效。相同日志重算只能核对识别结果，统计口径变化时用同一构建重算两份原日志。

项目分析拒绝镜像和重复会话。每个会话只为同一问题投一次计数，同时列出没有该信号的会话供核对。`evaluation.matched_checks` 只表示测试匹配。`evaluation.verification` 提供排除原因、有效配对数和差值中位数与范围。单次观察无法证明因果。分享 HTML 报告前请先脱敏。
