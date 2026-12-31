# Evidence and retests · 开销归因与复测

[English](#english) · [简体中文](#简体中文)

## English

From the source tree, run the commands below. The examples are synthetic. No model, key or network access is required.

```bash
python -m agent_lens serve --no-open --port 0 --file examples/retest-before.jsonl
python -m agent_lens diagnose examples/retest-before.jsonl --json
python -m agent_lens compare examples/retest-before.jsonl examples/retest-after.jsonl --json --require-verified
python -m agent_lens compare examples/retest-before.jsonl examples/retest-swapped.jsonl
python -m agent_lens report examples/retest-after.jsonl --before examples/retest-before.jsonl --output review.html
```

### Read the evidence

- **Scope.** `analyze --json` exposes `context.insights`. Each card, turn and session has `metrics` with `units`, `coverage`, `reasons` and zero-based `evidence` indices. Dashboard step labels start at 1. The original `context.findings` remains a bounded preview. `context.all_findings` holds the local set. Review selection may also include failures and gaps. The model sees grouped aliases with a snapshot ID. Unknown IDs, amounts and free-form claims cannot set the values. A suggestion cannot change a score or edit a file.
- **First action.** Within a user task and branch, compare the first observed edit operation and test launch. A failing run counts. Runner summaries take precedence over a successful pipe. If order is unclear, inspect `possible_indices` and `ambiguous_indices`. Missing boundaries produce null. A shell target is inferred from arguments. Confirm the result before claiming a file changed. A research task can legitimately read many files.
- **Rereads.** Count path operations and steps separately. A single step may read several files. After the first access, each read of the same normalized path in that session has one main reason. Check the earlier range, comparable output, intervening changes and review tags. Only verified matching fragments contribute UTF-8 bytes. A partial overlap cannot remove a whole call. Three identical 1,200-byte returns yield 2,400 later bytes. Reuse is conditional on freshness and no required review. Mixed, truncated or missing returns can make bytes unknowable even with many rereads.
- **Failures.** Signals are recorded events. Failed calls are correlated operations. A repeat within the same task requires the same failing target and no intervening correction or success. Incident count is failed calls minus these repeats, an operational grouping rather than a root-cause count. Recovery states divide failed calls into recovered, failed again and unknown. Unmatched results, API failures and cancellations have separate evidence. The score still uses the narrower consecutive retry definition in [audit.md](audit.md#english).
- **Time and usage.** Deduplicate by operation before summing. Intervals 0–4 s and 2–5 s give 7 s total and 5 s in union. A paired wall clock includes scheduling. Missing timings stay separate. Neither number predicts time saved. Cumulative snapshots 100, 100, 160 contribute 100, 0, 60. An explicit `counter_reset` starts a new counter. An unexplained drop stays below the high-water mark and is flagged. Cache counters remain separate. No proportional allocation to files or character conversion is used. A charge needs per-record `metadata.billing` with matching `model`, `rate_version`, `currency` of USD, `cache_relation` and `amount`. A cache conflict invalidates the charge. No rates or tokenizer are bundled.

### Verify the change

**Current source checkout.** A declared task uses the checks in [task-specific acceptance](#task-specific-acceptance). Code and undeclared logs use the original test and coverage checks. An invalid declaration blocks verification. There is no automatic switch to a less demanding method.

In **AI review**, choose **Retest full session** or **Retest task** even if there are no findings. Both follow the primary metric declared at the start of the task. To check one finding, open its own retest control. A saved baseline retains that choice. **Select retest session** opens another log in memory. **Set baseline** is optional. It replaces one browser record (`agent-lens-baseline-v1` on this origin) containing version, measurement definition, scope, target and condition fingerprints, check outcomes, step references and values. Clear it on shared machines. It contains no log text or keys. A fingerprint is a local match aid. Do not treat an edited baseline as trusted evidence.

The code example uses normalized event `metadata`. The prompt carries `task_goal` (or the exact user request), `code_start`, execution `model`, `permissions`, `cache_state` and `task_scale`. The finish carries `task_completed: true` and a `coverage` percentage from 0 to 100. Record real values in the exporting harness. Both runs must match on the task conditions and test targets, confirm completion and show no drop in coverage.

#### Task-specific acceptance

Declare `metadata.evaluation` on the initial user prompt. Use one independent session or one task turn per side. Match the goal, execution model, permissions, cache conditions and task scale. Finish with one successful assistant event declaring `metadata.task_completed: true`. A terminal flag on a prompt, an unresolved failure or evidence borrowed from another turn cannot establish completion. Compare matching turns when a log contains several tasks.

- Set `scenarios` to a nonempty list. Map each entry to its required method in `profiles`. For example, `{"writing":["writing"],"experiment":["experiment"]}` requires both methods. An additional `custom` method can add requirements. Fix the same input revision and acceptance criteria on both sides.
- `primary_metric` defaults to `candidate_calls`. Use `activity_ms` for the union of active tool intervals. All calls then need timing evidence. Differences are baseline minus retest. A positive `strict_reduction` requires comparable runs. If the evidence is insufficient the field is null. The `quality` object reports acceptance separately. Use a registered quality metric to check preservation across pairs.
- **Code** uses `code_start`, identified test targets, complete case IDs and coverage. Optional `evaluation.test_ids` fixes required cases even if both runs omit the same one. Code checks also apply to mixed tasks. A recorded starting revision and identified test target conflict with declaring only a non-code task. Conflicting revision records cannot remove the code checks.
- **Writing** uses `input_revision` and at least one requirement with `id`, `scenario`, `criterion`, `artifact` and `scope`. See [before](../examples/writing-before.jsonl), [after](../examples/writing-after.jsonl) and [skipped](../examples/writing-omitted.jsonl). Use `kind: "citation"` for a check of source identity and support for the claim. An explicit review kind must match the requirement. For a single citation, an explicit boolean `supported` must agree with `passed`. A batch result in `review.rate` does not establish support for an individual citation. Use the [registered batch rate](#decide-whether-to-keep-a-change) to assess the fixed sample. The analyzer cannot assess the manuscript itself.
- **Experiments** require `input_revision` and a fixed `protocol` covering dataset revision, parameters, environment, randomness, metric, unit, target, absolute tolerance and repetitions. Each trial needs a distinct `run_id` within the task, one paired tool result and a finite measurement. [The baseline](../examples/experiment-before.jsonl) and [retest](../examples/experiment-after.jsonl) both meet the inclusive 9.5–10.5 interval. [A 10.6 result](../examples/experiment-drift.jsonl) blocks verification even though tool time drops by 300 ms.
- **Data analysis, literature review and office work** use [their own methods](#evidence-for-three-scenario-methods). Use `other` with `custom` for a general checklist. For a task with writing and code, retain both native methods, the starting material and the starting code revision.

For each review-based requirement, record the review request and result with a unique shared `parent_id`. The final `acceptance_checks` item must match the requirement and link to the earlier result via `evidence_ref`. The result's `metadata.review` gives the source (`human` or `tool`), requirement, decision and reviewed artifact, revision, scope and digest. Match these to the final `metadata.deliverables`. A different revision can reuse a check only when the collector's digest proves the reviewed content and its dependencies are unchanged. The examples use illustrative fingerprints. Missing or stale evidence is unknown. An explicit skip or negative decision fails the check.

Inspect `context.insights.scenario_metrics` in the local analysis for ratios, units, missing evidence and zero-based event references. Preflight carries only category names, counts and fixed reasons. Its summary cannot substitute for a new paired log.

#### Evidence for three scenario methods

A truncated task declaration or completion cannot establish acceptance. A notification cannot close the task. Recreate older baselines from the original logs.

Give each scenario its own method, for example `"profiles":{"analysis":["analysis"]}`. Supply `input_revision` and at least one requirement of each kind below for the selected scenario. Each requirement uses the same `id`, `scenario`, `artifact`, `scope` and `criterion` fields as writing. The completion must cite the latest valid review of that requirement and artifact scope with the same digest. A bare pass flag cannot override a missing or contradictory measurement.

| Scenario | Required evidence | How to read an omission |
|---|---|---|
| [Data analysis](../examples/analysis-before.jsonl) | Each `question` fixes `data_scope`, `method` and `output_kind`. Repeat these on the review. Each `value` fixes an independent `reference_id`, numeric `reference`, `unit` and nonnegative `abs_tol`. Record the measured `value`, unit and reference ID on the review. | The [missing subgroup](../examples/analysis-omitted.jsonl) leaves 2/2 checked numbers within tolerance and just 1/2 questions answered. Accuracy uses checked values as its denominator. Check recorded coverage too. |
| [Literature review](../examples/literature-before.jsonl) | Each `source` fixes `database`, `topic`, `filters`, `window` and `cutoff`. The reviewed result must also include matching `metadata.search`. For each `claim`, record boolean decisions on `traceable`, `supported`, `limitations` and `conflicts`. True means the respective check passed. | The [omitted source](../examples/literature-omitted.jsonl) leaves coverage at 1/2 despite more hits. Count one database only when all its required topics pass. Report claims passed, failed and pending separately. These logs cannot establish paper recall. |
| [Office work](../examples/office-before.jsonl) | Each `delivery` and `format` names an artifact and versioned `template`. Repeat the template on the review. For delivery, record separate `content_ok` and `delivered` booleans. For format, both records specify `rule_type` as `required_field`, `table`, `layout` or `export`. | The [missing field](../examples/office-omitted.jsonl) leaves delivery at 1/1 and compliance at 2/3. A required rule failure blocks verification. |

For an additional check, include `custom` alongside the native method and add a `kind: "custom"` requirement. Existing custom-only lists remain separate and have no native metrics. A native requirement cannot become a custom check by changing only the method. Changing a method, input version or criterion requires a new baseline.

**Activity evidence** comes from successful paired tool results. Inspect the [analysis](../examples/analysis-after.jsonl), [search](../examples/literature-after.jsonl) and [office](../examples/office-after.jsonl) retests for complete records.

- `metadata.computation` identifies the input revision, logic, parameters and environment. `metadata.search` adds the query, page number and result count to the declared search scope. Mark `valid` explicitly. Set `invalidated` when a cached result expired before dispatch. Only a normal request with a previously returned, valid matching result can count as a repeat. Review, reproduction and sampling are excluded. Pagination, updates and expansions are shown separately.
- `metadata.redelivery` records `batch_id`, template, reason and kind. Only `return` counts as rework. Autosaves are excluded. New requests and template changes have separate batch counts. Confirm a complete return log with `redelivery_log_complete: true` on the final event.
- A missing task boundary, unmatched request or incomplete recorded activity can leave the count unknown. Entirely unmarked operations cannot be identified from tool names. A zero count covers the recorded scope only.

### Local preflight

Run `python -m agent_lens preflight --before examples/retest-before.jsonl --json` to inspect one log locally. Add `--after examples/retest-after.jsonl --require-comparable` to check a pair. By default, batch comparisons require the same number of files on both sides in matching order. Use a [pair plan](#pair-plans) for missing or reordered retests. Duplicate sessions and mirrored exports are rejected. This gate accepts comparable runs even if the metric is flat. Use `compare --require-verified` to require a decrease.

The preflight output contains counts, fixed labels and missing fields, omitting log text, file names, identifiers and timestamps. A rare activity pattern can still be identifying. Review the output before sharing. Only preflight has this restricted output. Ordinary reports can contain raw text. Per-turn rereads count earlier reads across the session. A command with multiple operations can leave the content of each read unknown. A completed outer script with a failure signal may have an inner error or a quoted diagnostic.

Matched Codex start and end IDs group mid-turn replies without dropping the added instructions. Without matching markers, the analyzer uses prompt and call boundaries. Native Git and policy records are clues only. A recorded HEAD may omit working tree changes. A turn ending does not establish acceptance.

Codex calls cancelled before dispatch remain in the call count and pairing audit. An exact, unwrapped `aborted before dispatch` result with no conflicting status increments `cancelled_before_dispatch`. It contributes no file operations, tests or successful recovery.

#### Run controlled retests

1. Before collecting results, list the tasks and planned pairs, material and acceptance versions, primary metric and unit, required checks, model, permissions, cache and scale. Record the exact rule and dependency versions. The log alone cannot prove that files or runtime conditions stayed unchanged.
2. Change one factor per pair. For multiple pairs alternate which variant runs first. Keep baseline and retest labels tied to the variants. Use new independent runs. Replaying, copying or reanalyzing one log cannot establish savings.
3. Keep failed and missing runs in the plan. A flat pair with complete evidence passes `preflight --require-comparable` and fails `compare --require-verified`. Inspect the selected issue separately from the full task. A missing target gives an unknown change.
4. Report [synthetic regression cases](../evals/README.md) separately from authorized real measurements. [Changed checks](../examples/writing-replaced.jsonl), [looser tolerance](../examples/experiment-loosened.jsonl) and [missing tests](../examples/mixed-omitted.jsonl) block strict comparison. See a complete [custom baseline](../examples/custom-before.jsonl) and [retest](../examples/custom-after.jsonl).

#### Pair plans

**Registered runs in one selection.** In **AI review → Plan task acceptance**, choose a scenario, a primary metric and the exact material revision or test IDs. Download the declaration. Merge `metadata.evaluation` into the initial user request via your recorder, preserving conditions and the [effect registration](#study-a-rule-or-workflow). This single-scenario form does not create a study design, log or review. Record each actual outcome separately. Mixed tasks still need all applicable profiles.

For a registered study, check **Match registered logs in one selection** under project comparison. Choose the effect plan and the mixed logs. The dashboard accepts up to 32 files per side and 64 MiB for the entire request. CLI equivalent from the repository root, also supported by `project-review --project examples/project` with the same `--logs` and `--effect-plan` options.

```sh
python -m agent_lens preflight --logs examples/effects/after-2.jsonl examples/effects/before-1.jsonl examples/effects/before-2.jsonl examples/effects/after-1.jsonl --effect-plan examples/effects/plan.json --require-comparable
```

Use normalized JSONL, NDJSON or a JSON array with an explicit `session_id` on every event. The only `metadata.effect` must accompany the declaration on the initial request. The plan digest, pair, task, change, side, target and versions must agree. The importer uses plan order and rejects duplicate keys, repeated sides and orphan retests. Missing runs remain visible. Keep `--logs` separate from `--before`, `--after` and `--pair-plan`. A successful `--require-comparable` confirms ordinary comparability and the expected pair count. Check `effects.recommendations` for evidence linking the change to the registered conditions and outcome.

**Explicit labels.**

For `preflight` or `project-review`, add `--pair-plan pairs.json`. In the dashboard, expand **Pairing and effect plans** and select the JSON file. Supply one unique label per file on each side, in the order shown. For three baselines A, B, C and two retests C, A, save this file.

```json
{"before":["A","B","C"],"after":["C","A"]}
```

The results follow baseline order. Pairs 1 and 3 are checked against their own retests. Pair 2 stays unknown and blocks `--require-comparable`. With no retests, use `"after":[]` and omit `--after`. The plan grants no file access. Duplicate labels, unmatched retest labels and reused runs are rejected. Only selected runs are analyzed. Labels do not appear in the preflight results.

Read `groups` in preflight or `evaluation.verification.groups` in project review. Each group lists baseline positions with matching conditions, checks and billing basis. Multiple groups have no combined median. Missing runs never count as zero. With missing retests the two raw totals cover different sets of sessions.

Group by baseline conditions, scenario and method mapping, material and criteria versions, protocol, test targets and case IDs, primary metric and unit, and billing basis. `all_pairs` lists planned positions, `pairs` the valid subset and `excluded` the rest with reasons. The median and range use comparable pairs only and keep increases negative. An empty group has no estimate. Each secondary metric has its own evidence count. The test-target match denominator is `code_pairs`. Acceptance uses all planned pairs.

`matched_checks` requires at least one known passing baseline target, all such targets retained and all identified retest targets passing. An extra passing target can still match this signal. Strict comparison also checks target equality, case IDs and coverage. When active time is primary, secondary reread differences describe the whole selected scope. To check savings on a specific file or range, select that issue and verify the same target. A group charge total requires every planned pair and matching currency, rates and cache accounting.

#### Study a rule or workflow

[The example design](../examples/effects/plan.json) compares separate source lookups with one batch lookup. Both runs check both citations. Each of the two independent pairs saves 400 ms of tool activity in this synthetic example. The second pair runs the new method first. The [file selection](../examples/effects/pairs.json) lists the retests in reverse order.

```sh
python -m agent_lens plan-id examples/effects/plan.json
python -m agent_lens preflight --before examples/effects/before-1.jsonl examples/effects/before-2.jsonl --after examples/effects/after-2.jsonl examples/effects/after-1.jsonl --pair-plan examples/effects/pairs.json --effect-plan examples/effects/plan.json --effect-report workflow.html
```

1. Before collecting logs, register the eligible tasks and pair IDs. Each pair references a change, the expected model, permissions, cache state and task scale (also `code_start` for code), and a window. Give windows explicit time zones in chronological, non-overlapping order. Include the start and exclude the end. Do not add IDs to the design after observing outcomes.
2. Each change identifies one task, the scenarios and affected requirement IDs, a target, at least two repetitions and a resource metric and statistic. Change only `rule_revision` or `workflow_revision`. Keep `dependencies_revision` fixed. Set `triggered` on each side. Use a positive rule line for a triggered rule or a positive step number for a workflow. Set the quality metric, direction and absolute tolerance in advance. A tolerance of 0.02 allows two percentage points. A missing guardrail leaves quality preservation unknown.
3. Use `plan-id` to obtain the identifier for the full design. Record it as `metadata.effect.plan_digest` on the initial request, alongside the pair, task, change, side, actual revisions and `changed_targets`. See the [baseline](../examples/effects/before-1.jsonl) and [retest](../examples/effects/after-1.jsonl). This binds the reported design to the run. It cannot authenticate the exporter or prove when the plan was created.
4. In the final message record `metadata.effect_trace` with `target`, `triggered`, `requirement_ids` and `call_refs` pointing to actual invocation event IDs. Workflow calls carry `workflow_revision`, `step_id` and `requirement_ids`. A rule call uses `metadata.trigger` with `kind: "rule"`, the unique `event_id` of a prior complete read and `rule_ref` with `file` and `line`. The read records `metadata.rule_revision`. For an intentionally removed rule explicitly record `triggered: false` and an empty call list. Silence is insufficient. The recorded instruction must name the observed file or script. A prohibition cannot prove a trigger. Conditional instructions require `metadata.condition_met: true` on the call. Each supporting operation must finish before the corresponding review starts, unless the operation is the review itself.
5. [Match registered logs](#pair-plans) with the effect plan or select both files in **Pairing and effect plans** for manual pairing. A new output path is required for `--effect-report`. The standalone page links windows to numbered pairs and evidence steps. File paths, plan labels, prompts and raw results stay out of this page. The separate single-run `report` command includes raw replay data.

Read `effects` in preflight or `evaluation.verification.effects` in project review. Each planned pair contributes one transition. Unknown includes missing baselines and retests. Only comparable pairs contribute to resource differences. A recovered process failure or a newly documented check does not establish an accuracy increase. Compare within each group and version pair. Empty windows remain empty. A shift in the cold/warm cache mix can reverse a pooled median without changing either group's performance. Local version aliases follow plan order. A single pair supports an observation only.

#### Decide whether to keep a change

Choose `metadata.evaluation.primary_metric` on the opening request and use the same `resource.metric` in the design. Choose `total` to reduce spending across all planned pairs or `median` for a typical pair. Positive differences mean less resource use. Agent Lens keeps the selected target even if another number looks better.

- For `tokens`, declare a positive integer `metadata.usage_expected_records` independently of the observed usage rows. Use one model and a consistent `cache_relation` (`included`, `separate` or `none`). Count normalized input, output and unsplit tokens once. Cache counters do not add a second copy of the same input. Partial usage, conflicting counters and uncertain resets block a strict token comparison.
- For `cost`, supply the independent `metadata.billing_expected_records` count and itemized USD charges described below. A duration or usage decrease cannot fill in a missing bill.
- Choose a [scenario rate](../agent_lens/effect_plan.py) such as `citation_accuracy`, or register `review_rate` for a specific check. In the [rule example](../examples/effects/rule-plan.json) the reviewer checks a fixed set of 100 citations. The [record](../examples/effects/rule-before-1.jsonl) links the review to the final artifact and includes `metadata.review.rate` with `count`, `total` and `population`. The denominator must match `required`. Both runs must use the same population and definition.

```sh
python -m agent_lens preflight --before examples/effects/rule-before-1.jsonl examples/effects/rule-before-2.jsonl examples/effects/rule-before-3.jsonl --after examples/effects/rule-after-1.jsonl examples/effects/rule-after-2.jsonl examples/effects/rule-after-3.jsonl --pair-plan examples/effects/rule-pairs.json --effect-plan examples/effects/rule-plan.json --effect-report cost.html
```

The median saving is $1. Total spending rises from $6 to $7, so this study shows no saving on its chosen target. Replace `rule-after-3.jsonl` with [`rule-regression-3.jsonl`](../examples/effects/rule-regression-3.jsonl) and choose a fresh output file. The new total is $3, but one pair falls from 98/100 to 95/100. That exceeds the allowed drop of two percentage points (`tolerance: 0.02`).

Read `effects.recommendations` for each group. A failed retest or quality loss linked to the change takes priority and calls for restoring the prior version. The study retains failures even when a session has no tool calls. If the link is missing, collect evidence before acting on a particular version. With too few pairs or only one run order, collect more observations. Keep the change within that group only when both orders are represented, the planned repetitions are complete, the quality checks hold and the chosen target improves. Advice includes rollback information. Agent Lens does not edit the workflow or rules.

#### Reading the result

- `strict_reduction` is baseline minus retest for the selected metric when comparable. A negative value means an increase. Missing evidence gives `null`. `verified` records a confirmed decrease on that metric. Without a registered quality comparison, `quality_preserved` remains unknown. A reduction alone cannot establish that a rule improved the work.
- Tool activity counts the union of timed intervals per session. Calls explicitly cancelled before dispatch count as attempts only. Exclude them from activity and timing coverage. A 100–200 ms call nested in a 0–1000 ms call leaves 1000 ms of activity. Recompute older snapshots from the original logs with measurement definition `agent-lens/attributed-11`. Required reviews and concurrent reads still contribute to observed reads. They cannot count as reusable calls. See [call attribution](reference.md#rule-dependencies-and-call-attribution).
- A cost difference requires complete evidence. The exporter must supply a positive integer `metadata.billing_expected_records` for the selected session or turn, independently of the observed charges. Multiple declarations in that scope must agree. Do not infer this count from tool calls. The baseline stores expected, usage and billed counts, a decimal subtotal and a fingerprint of model, rate version, currency and cache accounting. Missing records, inconsistent terms or unknown cache conditions block the difference. A reported subtotal may still be available.
- Project review shows the median and range of per-pair charge differences. An incomplete group can report a subset median and range only. If three bills change from $2 each to $1, $1 and $5, the median saving is $1 but total spend rises from $6 to $7. Do not extrapolate a subset to the whole batch.

#### Batch reads and review context

For a normalized `file_read` with `status: "ok"`, supply the entire text of each file in a separate result. A paired `tool_result` can carry the output instead.

```json
{"kind":"file_read","status":"ok","input":{"paths":["a.md","b.md"]},"output":{"files":[{"path":"b.md","content":"Second","complete":true},{"path":"a.md","content":"First","complete":true}]}}
```

Use one unique path per file. The order may differ. Only set `complete` to true for an entire file. Range requests, missing or duplicate names, empty text, errors, truncation and ambiguous output stay unconfirmed. The analyzer never splits combined stdout into files. `attributed_reads` counts linked reads. A matching file in a mixed batch retains its duplicate byte count, but only a fully reusable batch counts as one candidate call.

For each unconfirmed reread, `unknown_context` records the first matching marker in this order — concurrent calls, different turn, requested review, edit, restored context, recovery, conditional operation, then `no_marker`. Start with turns high in `unknown_without_marker`. These counts prioritize manual review and do not establish waste.

`recovery_evidence` separates confirmed recovery (`confirmed`), other successful activity in the turn (`other_success`), wrapper completion alone (`wrapper_only`) and no later success in the turn (`none`). A completed script alone cannot confirm the inner command succeeded.

#### Acceptance checklists

Try `python -m agent_lens preflight --before examples/checklist-before.jsonl --after examples/checklist-after.jsonl`. The [baseline](../examples/checklist-before.jsonl) and [retest](../examples/checklist-after.jsonl) both list two checks. One was replaced, so the task cannot be verified.

For a legacy checklist, on one successful `assistant` completion, set `metadata.task_completed` to true and supply `metadata.acceptance_checks` as a nonempty list such as `[{"id":"check-links","passed":true}]`. Use stable unique IDs and Boolean results. If either log supplies checks, both must pass all checks and retain the baseline IDs. Reordering and additions are fine. Preflight prints only states and counts. Checklists can help review documentation tasks. Strict code comparisons still require executed tests, case lists and coverage. Recompute older baselines under the current measurement definition before comparing.

### Check the executed cases

For each attempt, keep one recognizable runner summary and the full case list on the result event. If the tool call and result are separate events, put the evidence on the paired result. Capture individual lines from `pytest -v` or `python -m unittest -v`, or supply `metadata.test_ids` alongside the summary. For example, the first result in [retest-before.jsonl](../examples/retest-before.jsonl) includes these fields.

```json
{
  "output": "3 passed in 0.65s",
  "metadata": {
    "test_ids": ["tests/test_config.py::test_blank", "tests/test_config.py::test_override", "tests/test_config.py::test_fallback"]
  }
}
```

Use a unique, nonempty string for each executed case, including its parameter ID. The list length must match the executed count. Exclude pytest warnings and deselected cases. When verbose lines and metadata are both present, their IDs must agree. A summary alone, repeated IDs, multiple summaries or a partial list cannot verify the run. Matching IDs cannot detect a rewritten assertion under the same name.

For `node --test`, keep the `tests`, `pass` and `fail` totals and supply `metadata.test_ids`. Every test must pass. A nonzero failure count fails the check. Missing or conflicting totals, skips, cancellations and pending tests leave the result unknown. Reanalyze both logs before comparing with a saved baseline from an earlier analyzer.

Within each target, cases may change order or grow in number. The final passing attempt must include every case seen in earlier attempts, and the retest must retain every baseline case. The baseline stores fingerprints of case IDs. In `compare --json`, inspect `verification.checks[].cases` for the state and the `retained`, `removed` and `added` counts. In [retest-swapped.jsonl](../examples/retest-swapped.jsonl), both targets still pass three tests at 92% overall coverage. The first target shows **2 retained, 1 missing, 1 added**. Item 3 in the baseline is missing, so the pair is ineligible.

By default, a completed `compare` exits 0 even when the result is inconclusive. Add `--require-verified` to exit 1 unless `verification.verified` is true. The CLI requires a comparable pair and a measured decrease in the selected metric. With this flag, `retest-after.jsonl` exits 0 and `retest-swapped.jsonl` exits 1. The same rule applies with `--json`.

### Compare rule snapshots and measurements

Pass the two saved project directories or rule files to `compare` with `--before-project` and `--after-project`. The command reads them at comparison time. It compares relative paths and SHA-256 fingerprints in `agents_md.snapshots`, counting modified, added and removed files. An unselected or partial scan, or two empty scans, yield `unknown`. A snapshot describes files on disk. It cannot establish which rules the agent followed and is separate from the retest verdict.

`verification.metrics` uses before minus after. A negative value denotes an increase. A zero denominator or missing measurement has no percentage. Partial timings have no savings delta. Legacy `delta` remains after minus before. `retest-after.jsonl` has two fewer candidates and 240 ms less measured tool time. The latter is an observation for this pair. In `retest-missing.jsonl` an entire baseline target is absent. The retest result is unknown. A confirmed omission of a predeclared case fails acceptance. Reanalyzing one log tests recognition only.

**Older baselines.** Recompute both original logs with the same build and replace the saved baseline when the analyzer version or measurement definition changes. Reanalysis cannot restore case IDs that were never recorded. Collect fresh runs if only counts remain.

Project review rejects duplicate sessions and mirrors. Each recurrence counts independent supporting sessions once. Inspect sessions without the signal as counterexamples. `evaluation.matched_checks` covers checks only. `evaluation.verification` shows exclusions, valid pairs and the median and range of measured differences. A single pair cannot establish causation. Redact local reports before sharing.

## 简体中文

在源码目录运行上方命令。所有示例都是合成数据，无需接入模型。给 `diagnose` 或 `compare` 加上 `--lang zh` 可查看中文证据说明。

### 核对证据

- **范围。** `analyze --json` 的 `context.insights` 给出问题、任务轮次和会话三级统计。`metrics` 中的 `units`、`coverage`、`reasons`、`evidence` 分别表示单位、覆盖、缺失原因和从 0 起算的事件索引。界面从 1 开始编号。`context.findings` 保留兼容预览，`context.all_findings` 提供本机全集。综合分析另纳入失败和数据缺口。模型按当前快照的匿名引用选择模板。数值由程序回填，建议不会改分或写文件。
- **起始边界。** 在同一次用户任务和执行分支内，分别定位首次修改操作和测试启动，按较早者截断前期读取。失败也算运行。管道最后一段成功时仍需核对测试输出。疑似操作见 `possible_indices`，组内顺序不明见 `ambiguous_indices`。没有可靠边界时返回空值。Shell 目标来自参数推断，需核对结果才能确认落盘。通读和调研可能确实需要大量阅读。
- **重读。** 一步读多文件时，路径分别计数，步骤只计一次。会话内同一路径的首次读取不计重读，其后每次只归一个主类。查看前后范围、返回、写入和复核标签。局部重叠只计已证实相同的 UTF-8 字节，不把整步列为可省。连续三次返回相同的 1,200 字节，后两次合计 2,400 字节。只有内容仍有效且没有复核要求时才考虑复用。批量混合、截断或缺失的输出无法据此换算浪费。
- **失败。** 原始信号按事件数，失败调用按配对去重后的操作数。同轮、同目标、期间无修改或成功复测的重复失败单列。失败调用减去这类重复得到独立故障组，根因还需核实。恢复、复测仍失败、恢复未知以失败调用为分母。未配对返回、API 异常和取消分别提供证据。运行评分沿用[连续同参重试](audit.md#简体中文)的较窄口径。
- **时间、用量和费用。** 先按操作去重。0–4 秒和 2–5 秒的工具耗时之和为 7 秒，并集为 5 秒。配对墙钟含调度等待，缺计时的调用单列，两种数字都不能直接作为可省时长。累计 100、100、160 分别贡献 100、0、60。显式 `counter_reset` 重新计数，原因不明的回落保留高水位并标记。缓存单列，不按文件分摊用量或按字符换算。费用要求逐项提供 `metadata.billing`，含匹配的 `model`、`rate_version`、美元 `currency`、`cache_relation` 和 `amount`。缓存口径冲突时不计费。程序不内置费率和分词器。

### 复测步骤

**当前源码**　显式声明任务后可以[按场景验收](#按场景验收)。代码场景和没有声明的旧日志沿用测试与覆盖率检查。无效声明会阻止严格比较。

进入 **AI 分析**，即使没有问题卡，也可以选择 **复测完整会话** 或 **复测任务**。两个入口都使用任务起点声明的主指标。只想跟踪某个问题时，从对应问题卡进入。保存后重新打开会沿用所选范围和目标。点击 **选择复测会话** 即可在本地内存中解析另一份日志。**设为基线** 会替换本浏览器同源的 `agent-lens-baseline-v1`，仅保存版本、统计口径、范围、目标和条件指纹、检查结果、证据编号和指标，不保存原文或密钥。共享设备用完请清除。指纹仅用于匹配，不能证明基线未被修改。

代码示例采用标准化事件的 `metadata`。用户任务记录 `task_goal`（可回退到完全相同的用户请求）、代码起点 `code_start`、执行模型 `model`、工具权限 `permissions`、缓存条件 `cache_state` 和任务规模 `task_scale`。完成记录提供 `task_completed: true` 及 0–100 的覆盖率 `coverage`。请让采集端按实记录。两次运行的任务条件、测试目标都要匹配，均需确认完成，覆盖率也不能下降。

#### 按场景验收

在起始用户请求的 `metadata.evaluation` 中声明任务。每侧选一个独立会话或一个任务轮次。两侧目标、模型、工具权限、缓存条件及任务规模须一致。使用唯一的成功助手消息记录 `metadata.task_completed: true`。请求中的完成标志、未确认恢复的失败或其他轮次的核查结果不能证明任务完成。一个会话包含多个任务时，请选择对应轮次。

- **声明任务。** `scenarios` 是非空场景列表，`profiles` 逐一指定验收方法。例如 `{"writing":["writing"],"experiment":["experiment"]}` 要求同时核对写作与实验。可追加 `custom` 和对应要求。两侧起始材料与验收标准须一致。
- **选择主指标。** `primary_metric` 默认取 `candidate_calls`（候选调用次数）。比较整个会话或轮次时，任一侧存在无法核对的重读（包括复测新增的重读），只展示已识别的候选数，严格减量留空。单个问题仍按所选目标核对。若指定 `activity_ms`（工具活动区间并集），所有调用都要有完整的计时证据。可比时 `strict_reduction` 为基线减复测，证据不足时留空。分别查看 `quality` 中的验收结果与主指标变化。跨配对判断质量是否保持，需预先登记质量约束。
- **软件开发。** 声明 `code`，保留 `code_start`、必要测试目标、完整用例和覆盖率。可用 `evaluation.test_ids` 预定必要用例，防止两次都漏跑同一用例。代码与写作混合时须保留两类要求，同时提供代码起点与材料版本。日志同时有代码起点和已识别的测试目标时，仅声明非代码任务会触发范围冲突。多条代码起点记录互相矛盾时也不能免除代码验收。
- **论文写作。** 声明 `writing`、`input_revision` 与非空的 `requirements`。每个要求包含 `id`、`scenario`、`criterion`、`artifact`、`scope`。核查来源身份及论点支持关系时加 `kind: "citation"`。对照[初次运行](../examples/writing-before.jsonl)、[完整复测](../examples/writing-after.jsonl)和[明确跳过核查](../examples/writing-omitted.jsonl)。如果核查记录另写了 `kind`，应与要求一致。单条引文的布尔值 `supported` 应与 `passed` 一致。批量记录 `review.rate` 无法证明某条引文是否支持论点，需用[预先登记的核查比例](#判断是否保留调整)评价固定样本。工具无法自行判断引文正确性。
- **计算实验。** 声明 `experiment`、`input_revision` 和固定的 `protocol`。后者包括数据版本、参数、环境、随机性策略、指标、单位、目标值、绝对容差和重复次数。每次试验须有任务内唯一的 `run_id`，用配对工具结果记录一次有限数值测量。[基线](../examples/experiment-before.jsonl)和[复测](../examples/experiment-after.jsonl)都符合 9.5–10.5 的闭区间。[结果为 10.6](../examples/experiment-drift.jsonl) 时，即便耗时少了 300 毫秒也不能确认改进。
- **其他场景。** 数据分析、文献调研和日常办公使用[各自的验收方法](#三种专属验收的证据)。通用清单可声明 `other` 并绑定 `custom`。自定义要求不能代替其他场景的必要检查。

每个依赖核查记录的要求都使用唯一的 `parent_id` 配对请求与核查结果。完成消息的 `acceptance_checks` 逐项通过 `evidence_ref` 指向此前的核查结果。结果的 `metadata.review` 指明来源（`human` 或 `tool`）、对应要求、决定、产物、版本、受检范围及指纹。与最终 `metadata.deliverables` 核对。若版本变化，只有采集方记录的综合指纹能证明受检内容及其依赖未变时，才可沿用旧证据。示例指纹仅用于演示。缺记录或证据过期为未知，明确跳过或核查不合格为失败。

在本地分析结果的 `context.insights.scenario_metrics` 查看比例、单位、缺测原因及从零开始的事件索引。预检仅保留类别、计数和固定提示。单份预检摘要无法替代独立复测日志。

#### 三种专属验收的证据

截断的任务声明或完成消息都不能证明验收通过，通知也不能代替完成消息。请用原日志重新生成旧基线。

场景绑定同名方法，例如 `"profiles":{"analysis":["analysis"]}`。固定 `input_revision`，每种必需的 `kind` 至少声明一项。各项沿用写作要求的 `id`、`scenario`、`artifact`、`scope` 和 `criterion`。相同要求、产物、范围及内容指纹下，完成清单须引用最新有效核查。只写“通过”无法弥补缺测或矛盾。

| 场景 | 必查项与记录 | 如何判断遗漏 |
|---|---|---|
| [数据分析](../examples/analysis-before.jsonl) | `question` 指定数据范围 `data_scope`、方法 `method` 和产物类型 `output_kind`，核查记录须对应。`value` 指定独立参照标识 `reference_id`、参照值 `reference`、单位 `unit` 和非负绝对容差 `abs_tol`。核查记录给出实测 `value`、单位和参照标识。 | [遗漏子组](../examples/analysis-omitted.jsonl)时，已核对数值仍有 2/2 一致，问题覆盖只有 1/2。准确性以实际核对值为分母，同时查看已核对数与应核对数。 |
| [文献调研](../examples/literature-before.jsonl) | `source` 预定 `database`、`topic`、`filters`、`window` 和 `cutoff`，核查结果应附匹配的 `metadata.search`。每条 `claim` 用布尔值核实来源可追溯性 `traceable`、原文支持 `supported`、局限 `limitations` 与冲突证据 `conflicts`。真值表示该项核查达标。 | [漏检来源](../examples/literature-omitted.jsonl)时，命中更多，来源覆盖仍只有 1/2。同一数据库的必查主题全部通过才计一次覆盖。论点分别列出通过、失败和待核实数，无法据此推断文献召回率。 |
| [日常办公](../examples/office-before.jsonl) | `delivery` 与 `format` 均指定产物及带版本的 `template`，核查记录需匹配。交付分别核实内容 `content_ok` 和送达状态 `delivered`。格式要求和核查均注明 `rule_type`，取 `required_field`、`table`、`layout` 或 `export`。 | [漏填必填项](../examples/office-omitted.jsonl)时，交付 1/1，格式合规 2/3。任何必过规则失败都会阻止严格比较。 |

要追加自定义要求，在同名方法旁添加 `custom`，并声明 `kind: "custom"` 的必查项。原有纯自定义清单单独比较，不产生专属指标。只改方法名不能让专属要求降级为自定义项。方法、输入版本或标准变化后需重建基线。

**行为统计**读取已配对且成功的工具结果。可对照完整的[分析复测](../examples/analysis-after.jsonl)、[检索复测](../examples/literature-after.jsonl)和[办公复测](../examples/office-after.jsonl)。

- `metadata.computation` 区分输入版本、处理逻辑、参数与环境。`metadata.search` 在来源范围外分别记录检索式、页码与结果数。显式标示结果是否有效 `valid`，已知调用前缓存失效时标记 `invalidated`。只有发起普通请求时已有匹配且仍有效的结果，才可能计为重复。必要复核、独立复现和抽样另行排除，翻页、更新和扩大检索范围单列。
- `metadata.redelivery` 记录 `batch_id`、模板、退回原因和类型。按批次去重，只有 `return` 计为返工。自动保存不计，新要求与新模板另列。最终事件用 `redelivery_log_complete: true` 确认退回记录完整。
- 任务边界缺失、调用未配对或活动记录不完整时，次数可能为未知。整段活动标记漏记时，不能仅凭工具名识别。零次仅说明已记录范围内未观察到重复。

### 本地预检

```bash
python -m agent_lens preflight --before examples/retest-before.jsonl --lang zh
python -m agent_lens preflight --before examples/retest-before.jsonl --after examples/retest-after.jsonl --json --require-comparable
```

单条会话可检查缺失字段、重读和失败信号。批量比较默认按顺序匹配两侧等量文件。存在缺交或顺序变化时可使用[配对清单](#配对清单)。重复会话和镜像会被拒绝。`--require-comparable` 要求所有配对可比，指标持平也能通过。若需确认下降，请用 `compare --require-verified`。

预检输出只含计数、固定类别和字段名，省略日志正文、文件名、会话标识和时间戳。少见的活动模式仍可能被识别，分享前请复核。普通报告和普通比较可能包含原文。逐轮重读按整条会话中此前读过的路径计数。一次调用读取多个文件或执行多条操作时，无法把完整输出归给单个文件。外层脚本已完成时，失败信号可能来自内部操作，也可能来自引用的错误文本。

Codex 的开始和结束记录有匹配轮次编号时，中途答复归入原轮次，新增要求仍参与任务匹配。边界缺失时沿用请求与调用记录划分。原生提交号和权限策略只提供线索，无法证明工作区没有未提交改动或实际授权完全相同。轮次结束也无法证明任务已经验收。

Codex 在执行前取消的调用仍保留在调用总数和配对记录里。仅当返回值为独立的 `aborted before dispatch` 且无冲突状态时，计入 `cancelled_before_dispatch`。此类调用不计为文件读写、测试或恢复成功。

#### 受控复测

1. 先列出纳入的任务和配对、材料与验收标准版本、主指标与单位、必查项、模型、权限、缓存条件及任务规模。另行固定并记录规则及各级依赖版本。仅凭日志无法证明文件和运行环境始终相同。
2. 每对只改一个因素。多对轮换两种方案的执行顺序，基线与复测标签始终对应各自方案。每次独立运行。回放、复制、重算同一份日志都不能证明节省。
3. 失败和缺交仍保留在计划内。证据充分但指标持平时，`preflight --require-comparable` 返回 0，`compare --require-verified` 返回 1。选中问题只核对同一目标，目标缺失时变化为未知。
4. [合成评测](../evals/README.md)仅用于核对判断逻辑，真实效果须另用获准的独立配对评估。[替换引文核查](../examples/writing-replaced.jsonl)、[放宽容差](../examples/experiment-loosened.jsonl)、[混合任务漏测](../examples/mixed-omitted.jsonl)都会阻止严格比较。另见自定义清单的[基线](../examples/custom-before.jsonl)与[复测](../examples/custom-after.jsonl)。

#### 配对清单

**一次选取已登记日志。** 在 **AI 分析 → 登记任务验收标准** 选场景、主指标，填写起始材料版本或用例编号。下载声明后，由采集端将 `metadata.evaluation` 合入首次用户请求，保留运行条件和[效果登记信息](#评估规则或工作流)。表单仅生成单场景的标准。效果计划需另行制定，运行日志和验收结论按实际发生情况记录。混合任务仍须明确所有适用场景。

打开项目分析，勾选 **一次选取日志，按登记编号配对**，选取效果计划及对应的全部日志。网页每侧最多 32 份文件，整个请求最多 64 MiB。以下命令在源码根目录运行。`project-review --project examples/project` 同样支持下列 `--logs` 和 `--effect-plan` 参数。

```sh
python -m agent_lens preflight --logs examples/effects/after-2.jsonl examples/effects/before-1.jsonl examples/effects/before-2.jsonl examples/effects/after-1.jsonl --effect-plan examples/effects/plan.json --require-comparable --lang zh
```

使用规范化 JSONL、NDJSON 或 JSON 数组，每条事件明确记录 `session_id`。唯一的 `metadata.effect` 和验收声明须位于同一条首次用户请求中。计划指纹、配对编号、任务、变更、所属方案、目标和版本均须匹配。按计划顺序配对，拒绝重复键、同侧重复和无基线的复测。缺交的运行仍会显示。`--logs` 与 `--before`、`--after`、`--pair-plan` 分开使用。`--require-comparable` 通过只说明常规配对可比且数量符合计划。是否符合登记条件、能否将结果关联到变更，还需查看 `effects.recommendations`。

**手动指定编号。**

`preflight` 和 `project-review` 都可加 `--pair-plan pairs.json`。网页在项目分析中展开 **配对清单与效果计划**，选择同一份 JSON 文件。按两侧实际选中文件的显示顺序分别填写编号。基线依次为 A、B、C，只提交了 C、A 的复测时，清单写成下面这样。

```json
{"before":["A","B","C"],"after":["C","A"]}
```

结果按基线顺序显示。第 1、3 对分别核对 A、C，第 2 对保留为未知，`--require-comparable` 返回 1。尚未提交任何复测时可填 `"after":[]` 并省略 `--after`。编号只负责匹配，不会触发文件读取，也不会出现在预检结果中。任一侧编号重复、复测找不到基线或同一次运行被复用时，工具会拒绝比较。

在预检的 `groups` 或项目分析的 `evaluation.verification.groups` 中查看每组对应的基线序号。任务条件、测试、验收清单或计费口径不同的配对分组展示，跨组不计算统一中位数。未交复测不按零计算，此时两侧原始总量覆盖的会话不同，不能直接相减。

分组依据为基线条件、场景与验收方法映射、材料与标准版本、实验协议、测试目标和用例、主指标与单位以及计费口径。`all_pairs` 列出全部预定序号，`pairs` 列出可比序号，`excluded` 保留其余序号和原因。中位数和范围只用可比配对，负值表示用量上升，无可比配对时留空。各次要指标分别报告有证据的样本数。测试目标匹配以适用代码验收的配对数 `code_pairs` 为分母，场景验收匹配以全部计划配对为分母。

`matched_checks` 要求基线至少有一个已识别且通过的测试目标，这些目标在复测中全部保留，且复测已识别的目标全部通过。新增通过的目标仍可计入这项匹配。严格比较还会核对目标集合是否相同、用例是否保留及覆盖率变化。主指标为活动时长时，次要的重读差值反映整个所选范围的计数变化。要核对特定文件或范围的减量，请选中对应问题并核对同一目标。整组费用还要求全部预定配对可比，币种、费率和缓存计费方式一致且记录完整。

#### 评估规则或工作流

[合成计划](../examples/effects/plan.json)比较逐条查询来源与批量查询来源。两次都核查两条引文，两组独立配对的工具活动时长都减少了 400 ms。第二组先试新流程。[配对清单](../examples/effects/pairs.json)按倒序列出复测文件。

```sh
python -m agent_lens plan-id examples/effects/plan.json
python -m agent_lens preflight --before examples/effects/before-1.jsonl examples/effects/before-2.jsonl --after examples/effects/after-2.jsonl examples/effects/after-1.jsonl --pair-plan examples/effects/pairs.json --effect-plan examples/effects/plan.json --effect-report workflow-zh.html --lang zh
```

1. 运行前登记适用任务和配对编号。每对指定变更、时间窗以及模型、权限、缓存和任务规模，编程任务还要指定 `code_start`。时间窗必须带时区，按时间排序且不能重叠，包含起点、不含终点。看到结果后再追加编号会改变计划指纹。
2. 每项变更登记任务、场景、受影响的必查项、目标、最少重复次数（至少两对）、资源指标和统计方式。只改 `rule_revision` 或 `workflow_revision` 中的一项，保持 `dependencies_revision` 不变。两侧各自预定是否触发，触发规则时给出正整数行号，工作流给出正整数步骤号。事先选定质量指标、方向和容许退化幅度。容差 0.02 表示两个百分点。没有质量约束时，质量保持为未知。
3. 用 `plan-id` 计算整份计划的指纹。任务起始消息的 `metadata.effect` 记录 `plan_digest`、配对编号、任务编号、变更编号、所属方案、实际版本及 `changed_targets`。参见[基线](../examples/effects/before-1.jsonl)和[复测](../examples/effects/after-1.jsonl)。指纹用于核对日志与计划的一致性，无法鉴定采集端身份及实际登记时间。
4. 完成消息的 `metadata.effect_trace` 记录 `target`、`triggered`、`requirement_ids` 和实际调用事件编号 `call_refs`。工作流调用须标明 `workflow_revision`、`step_id` 和 `requirement_ids`。规则调用的 `metadata.trigger` 指明 `kind: "rule"`，用 `event_id` 指向此前完整读取规则的唯一事件，用 `rule_ref` 的 `file`、`line` 定位文件和行。读取事件要有 `metadata.rule_revision`。按计划移除规则时，复测明确记录 `triggered: false` 和空调用列表，不能根据日志沉默推断未触发。规则行须指向实际读取的文件或执行的脚本。禁止性要求不能证明触发，条件要求还需在调用中记录 `metadata.condition_met: true`。支持核查的调用应在对应核查开始前返回，调用本身就是该次核查时除外。
5. 选择效果计划[按登记编号配对](#配对清单)，或在 **配对清单与效果计划** 中指定两份文件手动配对。用 `--effect-report` 指定新 HTML 文件，可从时间窗定位配对和证据步骤。此页面省略路径、计划标签、提示词及原始返回内容。单次 `report` 命令生成的报告仍含原始回放数据。

查看预检中的 `effects` 或项目分析中的 `evaluation.verification.effects`。每对预定任务都计入验收状态转变，未交基线或复测记为未知。资源差异只统计可比配对。补做曾跳过的核查或补齐日志都不能单独证明准确率提高。同一分组、同一版本对内比较，空窗不补值，版本用计划中的顺序代号表示。冷热缓存占比改变会使混合中位数反转，应分别观察各组表现。单对结果只说明本次观察。

#### 判断是否保留调整

在初始请求的 `metadata.evaluation.primary_metric` 中预选主指标，效果计划的 `resource.metric` 应与它一致。关注整组支出时选 `total`，关注典型单次时选 `median`。减量为正表示消耗下降。即使其他指标改善，也不会事后更换目标。

- **Token 用量**（`tokens`）要求采集端用正整数 `metadata.usage_expected_records` 独立声明应有的用量记录数。模型和缓存口径 `cache_relation`（`included`、`separate` 或 `none`）应保持一致。归一化后的输入、输出和未拆分用量各计一次，缓存计数不重复计入输入。记录不全、计数冲突或无法判断是否重置时，不计算严格减量。
- **费用**（`cost`）要求独立声明 `metadata.billing_expected_records` 并提供逐项美元账单，具体条件见下文。时长或 Token 下降不能补足缺失账单。
- 质量约束可选 `citation_accuracy` 等[场景指标](../agent_lens/effect_plan.py)，也可为指定检查登记 `review_rate`。[规则示例](../examples/effects/rule-plan.json)固定核查 100 条引文。[核查记录](../examples/effects/rule-before-1.jsonl)关联终稿，并在 `metadata.review.rate` 中写入计数 `count`、分母 `total` 和样本标识 `population`。分母应等于计划中的 `required`，两次核查的样本与标准须一致。

```sh
python -m agent_lens preflight --before examples/effects/rule-before-1.jsonl examples/effects/rule-before-2.jsonl examples/effects/rule-before-3.jsonl --after examples/effects/rule-after-1.jsonl examples/effects/rule-after-2.jsonl examples/effects/rule-after-3.jsonl --pair-plan examples/effects/rule-pairs.json --effect-plan examples/effects/rule-plan.json --lang zh --effect-report cost-zh.html
```

这组配对的费用减量中位数为 1 美元，总支出从 6 增至 7 美元，未达到预定的总费用目标。把 `rule-after-3.jsonl` 换成同目录的 [`rule-regression-3.jsonl`](../examples/effects/rule-regression-3.jsonl)，并指定新的输出文件。此时总费用降至 3 美元，但有一对的引文准确率从 98/100 降到 95/100，降幅超过允许的 2 个百分点（`tolerance: 0.02`）。

逐组查看 `effects.recommendations`。已关联变更的复测未通过必查项或质量退化时，优先建议恢复原方案。即使会话没有执行工具，计划仍保留其中的失败或未知结果。无法确认与变更的关联时，先补证据。重复次数不足或运行顺序单一时建议继续观察。只有两种顺序都出现、预定配对齐全、质量符合约束且主目标改善，才建议在该组条件下保留调整。建议包含恢复原版本的依据，不会自动修改工作流或规则。

#### 如何解读结果

- `strict_reduction` 只在可比时给出所选指标的基线值减复测值。负数表示增加，证据不足时为 `null`。`verified` 表示确认该指标下降。未登记质量比较时，`quality_preserved` 为未知。不能仅凭指标下降断言规则改善了成果。
- 工具活动时长按会话求区间并集。执行前明确取消的调用只计入尝试，不进入活动时长和计时覆盖率分母。0–1000 毫秒的操作中嵌套 100–200 毫秒的调用，活动时长仍为 1000 毫秒。旧快照请用原日志和 `agent-lens/attributed-11` 口径重算。必要复核和并发读取仍保留在读取记录中，不列为可复用候选。详见[规则依赖与行为归因](reference.md#规则依赖与行为归因)。
- 费用差额要求完整账单。采集端应在所选会话或轮次内用正整数 `metadata.billing_expected_records` 独立声明应计记录数。重复声明须一致，不能用工具调用数或现有账单条数反推。基线保存应计、用量和实计记录数、十进制小计及模型、费率版本、币种和缓存计费方式的组合指纹。缺记录、口径冲突或缓存条件未知时保留可核实的小计，差额留空。
- 项目分析分别显示每对费用减量的中位数和范围。只有组内全部预定配对都可比且计费证据完整时，才计算该组总额。三笔账单从每笔 2 美元变为 1、1、5 美元，典型单次少花 1 美元，总费用却从 6 增至 7 美元。子集结果不能外推到全部计划任务。

#### 多文件读取和复查背景

按[逐文件示例](#batch-reads-and-review-context)记录成功的 `file_read`。在 `input.paths` 列出路径，按文件将 `path`、`content` 和 `complete` 写入 `output.files`，也可以把输出放在配对的 `tool_result` 上。路径须一一对应，顺序可不同。仅在确实返回全文时写 `complete: true`。范围请求、缺项、重名、空文本、报错、截断或混合输出均不做逐文件推断。工具不会按顺序拆分命令行输出。

`attributed_reads` 统计成功关联到单个文件的读取次数。一次调用中只有部分文件可复用时，保留相同字节数，整次调用不计入可减少次数。对无法核对的重读，`unknown_context` 按并发、跨轮、要求复查、发生修改、恢复上下文、故障复查、条件执行的顺序取首个匹配项。其余计入 `no_marker`。可先核对 `unknown_without_marker` 较高的轮次，不能据此断定浪费。

`recovery_evidence` 区分已确认恢复（`confirmed`）、同轮有其他成功操作（`other_success`）、只见外层脚本完成（`wrapper_only`）和同轮未见后续成功（`none`）。仅有脚本完成提示时，无法确认内部命令是否成功。

#### 验收清单

运行 `python -m agent_lens preflight --before examples/checklist-before.jsonl --after examples/checklist-after.jsonl --lang zh`。[基线](../examples/checklist-before.jsonl)和[复测](../examples/checklist-after.jsonl)各有两项验收，复测替换了其中一项，因此不能确认改进。

旧式清单在唯一一条成功的 `assistant` 完成记录中，同时写入 `metadata.task_completed: true` 和非空的 `metadata.acceptance_checks`，例如 `[{"id":"check-links","passed":true}]`。每项使用稳定且唯一的标识和布尔结果。任一侧提供清单时，两侧均须全部通过，且复测须保留基线所有条目。允许调整顺序或新增条目。预检只展示状态和数量。文档任务可据此复核验收范围。严格比较代码任务仍需测试结果、用例清单和覆盖率。比较旧基线前请用本版重新分析两份日志。

### 核对实际执行的用例

每次尝试都要保留一份可识别的测试摘要和完整用例清单。工具调用与结果分开记录时，请将证据放在配对的返回事件上。可以保留 `pytest -v` 或 `python -m unittest -v` 的逐条结果，也可以像[基线示例](../examples/retest-before.jsonl)那样，在摘要旁附上 `metadata.test_ids`。字段示例见[英文说明](#check-the-executed-cases)。

使用 `node --test` 时，请保留 `tests`、`pass` 和 `fail` 三项统计，并提供 `metadata.test_ids`。每项测试都必须通过。失败数大于零时判为失败。统计缺失或矛盾，或存在跳过、取消、待办项时，结果记为未知。比较旧版保存的基线前，请用当前版本重新分析两份日志。

为每个实际执行的用例提供唯一、非空的字符串标识，保留参数化用例的参数标识。清单长度要与实际执行数量一致，pytest 的警告和未选中的用例不计入。若同时提供详细输出和元数据，两份清单也要一致。只剩摘要、标识重复、混入多份摘要或清单不完整时，均不能确认有效。同一标识下的断言是否被改写，仍需另行检查。

同一目标内可以调整顺序、增加用例。最后一次通过时，必须包含此前尝试过的所有用例，复测还须保留基线用例。基线只保存用例标识的指纹。`compare --json` 的 `verification.checks[].cases` 包含状态及保留、缺少、新增数量，字段依次是 `retained`、`removed`、`added`。

```bash
python -m agent_lens compare examples/retest-before.jsonl examples/retest-swapped.jsonl --lang zh
```

[替换用例的反例](../examples/retest-swapped.jsonl)中，两组各有 3 个通过，整体覆盖率仍是 92%。第一组**保留 2 个用例，缺少 1 个，新增 1 个**，漏了基线清单的第 3 项，因此不能判定优化有效。

默认情况下，`compare` 正常完成就返回 0。加上 `--require-verified` 后，只有两次运行可比且所选主指标实测下降，才会得到 `verification.verified = true` 并返回 0。以上反例加此参数会返回 1，改用 `retest-after.jsonl` 则返回 0。搭配 `--json` 时退出码规则相同。

### 对比规则快照与测量结果

用 `--before-project` 和 `--after-project` 分别指定两次保存的项目目录或规则文件。`compare` 在对比时读取文件，按相对路径和 SHA-256 指纹统计修改、新增与移除数量。任一侧未选择、扫描不完整或两边都没有规则文件时，`agents_md.snapshots.state` 为 `unknown`。快照只反映磁盘上的文件变化，无法证明助手实际遵循了哪些规则。复测判定与快照状态相互独立。

`verification.metrics` 按优化前减优化后计算，负数表示增加。基数为 0 或缺测时无百分比。计时不全时不算减少量。旧字段 `delta` 仍为后减前。选择 `retest-after.jsonl` 可看到本次少读两次，实测工具用时之和减少 240 毫秒。选择 `retest-missing.jsonl` 时，一组基线测试没有对应记录，复测验收为未知。若已确认漏跑事先声明的用例，则判定验收失败。相同日志重算只能核对识别结果。

**旧版基线。** 分析器版本或统计口径变化后，请用同一版本重算两份原始日志并替换已保存的基线。若原日志只记录了数量，重算也无法补回用例标识，需要重新采集。

项目分析拒绝镜像和重复会话。每个会话只为同一问题投一次计数，同时列出没有该信号的会话供核对。`evaluation.matched_checks` 只表示测试匹配。`evaluation.verification` 提供排除原因、有效配对数和差值中位数与范围。单次观察无法证明因果。分享 HTML 报告前请先脱敏。
