# Agent Lens

**English** · [简体中文](README.zh-CN.md) · [PyPI](https://pypi.org/project/agent-lens-replay/) · [v0.11.0 release](https://github.com/wind127/agent-lens/releases/tag/v0.11.0) · [Quick start](#start-in-under-a-minute) · [Try a retest](#verify-an-improvement) · [Model settings](#model-settings) · [Cloud approval](#approve-a-cloud-review) · [Compare sessions](#compare-project-sessions)

**Did your coding agent fix the failing test or just stop running it?** Replay the tool calls locally, then compare two runs to see what changed after an `AGENTS.md` edit.

<p align="center"><img src="docs/dashboard.png" alt="Agent Lens shows the auth test failing at 16:00:04, a second read of src/auth.py, a patch and a passing test at 16:00:08 (UTC+08:00)" width="100%"></p>

**Four seconds from failure to green.** At 16:00:04 the test expects 401 but gets 200. The agent rereads `src/auth.py`, patches the guard and reruns the same test at 16:00:08.

<a id="start-in-under-a-minute"></a>

## Quick start

Give this to a coding assistant, or run the commands below with Git and Python 3.10+. The demo uses a bundled trace and needs no API key.

```text
Run the bundled example from https://github.com/wind127/agent-lens locally without selecting my sessions or calling a model, verify the failed auth test and its passing rerun on the dashboard and return the local URL.
```

```bash
git clone https://github.com/wind127/agent-lens
cd agent-lens
python -m agent_lens serve --file examples/demo.jsonl --port 0 --no-open
```

Open the local URL printed in the terminal. On the timeline, find `pytest tests/test_auth.py -q`. The first run reports `expected 401, got 200`. Four seconds later, the same command reports `1 passed`. Stop the server with Ctrl+C.

Works with **Codex, Claude Code, Antigravity, Cursor, Cline and OpenCode**. No API key is needed to inspect evidence or compare runs. For a second opinion, [switch between saved models](#model-settings) and [inspect each cloud request](#approve-a-cloud-review) before sending it.

<details>
<summary>Install without Git via PyPI or uv</summary>

Both options use the same bundled trace. In Bash, `sample` prints its path. Start the server only if that file exists.

```bash
python -m pip install agent-lens-replay
trace="$(agent-lens sample)" && test -f "$trace" &&
  agent-lens serve --file "$trace" --port 0 --no-open
```

Or use [uv](https://docs.astral.sh/uv/) without a separate install.

```bash
trace="$(uvx --from agent-lens-replay agent-lens sample)" && test -f "$trace" &&
  uvx --from agent-lens-replay agent-lens serve --file "$trace" --port 0 --no-open
```

Open the printed URL and check the same two test runs. The comparisons below use `examples/` paths from a source checkout.

</details>

**Inspect your own latest session only when you choose.** After stopping the demo, run `python -m agent_lens serve` from a checkout or `agent-lens serve` after a PyPI install. Omitting `--file` enables local session discovery.

<details>
<summary>Install the v0.11.0 wheel without Git</summary>

Version 0.11.0 includes the acceptance form, registered log import and rule studies. To install this exact version from PyPI, run the following commands.

```bash
python -m pip install "agent-lens-replay==0.11.0"
trace="$(python -m agent_lens sample)" && test -f "$trace" &&
  python -m agent_lens serve --file "$trace" --port 0 --no-open
```

[PyPI](https://pypi.org/project/agent-lens-replay/0.11.0/#files) lists file hashes. Run `python -m agent_lens sample` to locate the installed examples. Run commands that use `examples/` paths from the repository root.

</details>

[![Local-first](https://img.shields.io/badge/privacy-local--first-007f72?style=flat-square)](#privacy) [![PyPI](https://img.shields.io/pypi/v/agent-lens-replay?style=flat-square&color=2b7a4b)](https://pypi.org/project/agent-lens-replay/) [![Python](https://img.shields.io/badge/python-3.10%2B-3265bc?style=flat-square)](#start-in-under-a-minute) [![MIT](https://img.shields.io/badge/license-MIT-536579?style=flat-square)](LICENSE) [![Tests](https://github.com/wind127/agent-lens/actions/workflows/test.yml/badge.svg)](https://github.com/wind127/agent-lens/actions/workflows/test.yml)

### Try six retests

Run these six synthetic pairs from the current source checkout. No API key is needed. See the release notes for the features in a published version.

```bash
python -m agent_lens compare examples/writing-before.jsonl examples/writing-after.jsonl --require-verified
python -m agent_lens compare examples/experiment-before.jsonl examples/experiment-after.jsonl --require-verified
python -m agent_lens compare examples/retest-before.jsonl examples/retest-after.jsonl --require-verified
python -m agent_lens compare examples/analysis-before.jsonl examples/analysis-after.jsonl --require-verified
python -m agent_lens compare examples/literature-before.jsonl examples/literature-after.jsonl --require-verified
python -m agent_lens compare examples/office-before.jsonl examples/office-after.jsonl --require-verified
```

| Scenario | Evidence checked | Result for this pair |
|---|---|---|
| Academic writing | Citation review covers the final draft | Candidate calls 3 → 1 |
| Scientific experiments | Same protocol, both trials within tolerance | Active tool time 1200 → 900 ms |
| Software development | Test targets and cases retained, coverage stays at 92% | Candidate calls 2 → 0 |
| Data analysis | Both reference values and both questions checked | Active time 1200 → 800 ms, duplicate computations 1 → 0 |
| Literature review | Both sources searched and the claim reviewed | Active time 1100 → 900 ms, duplicate searches 1 → 0 |
| Office work | Delivery accepted and three template rules passed | Active time 1100 → 700 ms, rework batches 1 → 0 |

In the last three retests, replace `-after.jsonl` with `-omitted.jsonl`. Each run is faster but misses a [subgroup](examples/analysis-omitted.jsonl), a [source](examples/literature-omitted.jsonl) or a [required field](examples/office-omitted.jsonl). Each command explains the omission and exits 1. These results apply only to the synthetic pairs.

[Custom checks and missing tests](#retest-by-task) · [Trace rule sources](#product-direction) · [Retest procedure](docs/verification.md#verify-the-change)

### Should you keep the change?

From this source checkout, compare two ways to verify the same two citations. `--logs` uses the registered pair ID and side in each initial request. Files can be in any order.

```sh
python -m agent_lens preflight --logs examples/effects/after-2.jsonl examples/effects/before-1.jsonl examples/effects/before-2.jsonl examples/effects/after-1.jsonl --effect-plan examples/effects/plan.json --require-comparable
```

| Synthetic retest | Observation | Recommendation |
| --- | --- | --- |
| Batch the lookups | Both pairs save 400 ms each, with both citations checked | Keep within the tested conditions |
| Remove one rule to lower total spending | The median saving is $1 per pair, but spending rises from $6 to $7 | Total saving unproven |
| Lower costs with a quality loss | Spending falls from $6 to $3. Accuracy drops from 98% to 95% in one pair, beyond the two-point tolerance | Restore the rule |

[Try the cost and quality counterexamples](docs/verification.md#decide-whether-to-keep-a-change). Trace the advice to rule lines, workflow steps and checks. Agent Lens leaves your rules and configuration untouched.

## Verify an improvement

**Before the run**, open **AI review → Plan task acceptance**. Pick a scenario and a primary metric. For writing, enter the draft revision and each citation's ID, artifact, scope and criterion. Add any custom checks. Download `evaluation.json` and have your recorder include its `metadata.evaluation` in the first user request. The form stays in this tab. It cannot backfill old logs or certify outcomes.

**After the run**, start the dashboard with `--project`. For a registered study, open **Project · compare sessions**, check **Match registered logs in one selection** and choose the logs and effect plan. Missing retests remain unknown. For ordinary logs use the separate baseline and follow-up pickers. [Try both modes](docs/verification.md#pair-plans).

**Could the agent have skipped two of its three reads?** In this synthetic example the agent read the same 40 lines of `src/config.py` three times. Each reread returned the same 1,200 bytes, for 2,400 duplicate bytes in total. Nothing in the trace required another check.

```bash
python -m agent_lens serve --no-open --port 0 --file examples/retest-before.jsonl
```

1. Open the printed URL and choose **AI review**. Select the full session or a task. **See evidence** opens the original calls and results. Return to the same place in the review.
2. Preview **Copy suggestion**. Reuse the complete excerpt while it is current. Read again after edits, missing output or context loss, and always keep required checks.
3. Click **Select retest session** and open [retest-after.jsonl](examples/retest-after.jsonl). Use **Set baseline** if you want to return later. This saves one baseline in this browser at the same host and port. **Clear baseline** removes it.

With no findings, choose **Retest full session** or **Retest task** to compare the metric selected in the log. It defaults to candidate calls. You can also select tool activity time, tokens or billed USD. Verification confirms a decrease in the selected metric. Preserving quality requires independent evidence. Cost differences require complete, comparable [billing records](docs/verification.md#reading-the-result).

| [Inspect the repeated reads](docs/context-review.png) | [Check the rerun](docs/retest.png) |
| --- | --- |
| [![Local review shows the repeated lines, two candidate calls, 2,400 bytes and a reusable suggestion](docs/context-review.png)](docs/context-review.png) | [![Two fewer calls, both test targets passing and coverage unchanged at 92 percent](docs/retest.png)](docs/retest.png) |

| Observed in this pair | Before | After |
| --- | ---: | ---: |
| Reads of the same excerpt | 3 | 1 |
| Combined tool time | 1,660 ms | 1,420 ms |
| Passing test targets | 2 of 2 | 2 of 2 |
| Passing cases across both targets | 6 | 6 |
| Test coverage | 92% | 92% |

**Check a single log first.** Run `python -m agent_lens preflight --before examples/retest-before.jsonl` to see missing fields and unresolved rereads. Add `--json` for per-turn counts. Preflight reads only the selected files and omits prompts, commands, paths and session IDs. See [local preflight](docs/verification.md#local-preflight).

Run `python -m agent_lens preflight --before examples/checklist-before.jsonl --after examples/checklist-after.jsonl` to try [batch reads](docs/verification.md#batch-reads-and-review-context) and [acceptance checklists](docs/verification.md#acceptance-checklists). The example shows how a run with fewer calls can omit a required check.

**Can six passing tests hide a missing case?** Select [retest-swapped.jsonl](examples/retest-swapped.jsonl) from the current source tree. Both commands still report `3 passed` and coverage stays at 92%. The first target replaced `test_fallback` with `test_extra_option`. Agent Lens reports **2 retained, 1 missing, 1 added** and leaves the improvement unconfirmed.

```bash
python -m agent_lens compare examples/retest-before.jsonl examples/retest-swapped.jsonl
```

Add `--require-verified` to exit 1 unless the pair verifies a reduction. The example above exits 1 with this flag. Substitute [retest-after.jsonl](examples/retest-after.jsonl) to get 0. Capture verbose pytest or unittest results, or attach `metadata.test_ids` to each normalized result event. A passing count alone cannot identify the cases.

In [retest-missing.jsonl](examples/retest-missing.jsonl) one baseline target has no record. Retest acceptance is unknown. Open [retest-unknown.jsonl](examples/retest-unknown.jsonl) as the main trace to inspect incomplete output.

The 240 ms difference describes these two runs. Neither log attributes tokens or charges to the reads. The baseline stores fingerprints, scope, evidence references and measurements, without log text or keys. Reanalyzing a single log tests recognition only. [See the measurement and comparison rules](docs/verification.md#english).

## What you can review

Run the authentication example from the first screenshot in the repository root.

```bash
python -m agent_lens serve --file examples/rollout-auth.jsonl --project examples/project --port 0
```

1. **Find a session.** Click the session title at the top. Choose **All agents** to search local logs by title, model, file name or ID. Keep the example selected for this walkthrough. Each browser tab remembers your last session for each agent. **Refresh** rescans the list and reloads the selected log.
2. **Inspect the failure.** Select the red cross in **Activity**. The **Timeline** pairs commands with results. Expand **Raw record** for the original details. Choose **System** to see setup records.
3. **Collapse all.** Open another step, then click **Collapse all** beside the timeline search box. It closes every expanded step and nested record in one click. Your search, filters, page and replay position stay in place.
4. **Follow a file.** Open **Files** and choose `src/auth.py` to see two reads and one change. Drag the slider to see the **Last access** time change as you replay. **Flow** shows how the steps connect.

**Match the replay to your logs.** The clock uses your browser’s local time by default (UTC+08:00 in the screenshot). Click the time zone beside the date to switch to UTC. Runs that cross midnight show dates on the axis. Records without timestamps show their sequence numbers. In busy sessions, hover over a group of bars to see its time range and click to inspect the steps.

| Search across local sessions | Inspect token usage |
| --- | --- |
| ![A search for login finds example sessions from Codex and Claude Code](docs/session-search.png) | ![Codex reports 2,688 input tokens including 1,536 cached tokens, plus 384 output tokens](docs/token-usage.png) |

Click the token count to see the breakdown. In this Codex example, **2,688 input + 384 output = 3,072 tokens**. The 1,536 cached tokens are already included in input. The numbers describe the session. They don’t tell you the cost or how many tokens a specific file used.

### Inspect a specific run

Use **Open trace** or drop a UTF-8 JSONL, NDJSON, JSON or Cursor TXT file onto the dashboard. The local server parses files up to 64 MiB in memory for the current tab. For larger files use `--file`. Use `--project` to bind the initial trace to a trusted rules directory. Bind other traces explicitly in **AGENTS.md**.

```bash
python -m agent_lens discover
python -m agent_lens analyze path/to/session.jsonl --project path/to/repo
python -m agent_lens serve --file path/to/session.jsonl --project path/to/repo
```

### Replay a real run

```bash
python -m agent_lens replay path/to/session.jsonl --speed 10
python -m agent_lens replay path/to/session.jsonl --speed 0 --json
```

Terminal replay follows observed operation times, keeps record order when timestamps are missing and shortens long pauses. Use `--speed 0` to skip waits. Add `--normalized events.jsonl --json` to `analyze` to save the normalized stream and print a JSON summary.

## AI review

### Model settings

Open **Model settings** in the upper right. The session header identifies the model that did the work. You can pick another model to review it.

**Switch models without retyping keys.** Choose **+ New profile** for each account, even when two accounts use the same URL. Give it a recognizable name. Saving activates it. Use the profile selector in **AI review** or project analysis to switch back. Switching invalidates previous approval. Preview the new destination before sending.

![Choose a saved review profile beside Preview cloud review](docs/model-switch.png)

1. **Choose a provider.** Use a local server such as Ollama or LM Studio, a preset for DeepSeek, OpenAI or Qwen, or a custom OpenAI-compatible API. Check the base URL before entering a key. For Qwen, match your key to its region or workspace.
2. **Choose a chat model.** Enter an API key if required, then click **Fetch models** to query the provider. If it does not expose a catalog, type the model ID directly. A listed model may not support chat.
3. **Test and save.** **Test connection** sends a short fixed message with no trace data. The provider may charge for it. **Save settings** applies the profile to both session and project reviews and restores it on restart. Saving makes no model request.

| Model settings | Cloud approval |
| --- | --- |
| ![Named DeepSeek profile with the key hidden, model picker and connection test](docs/model-settings.png) | ![Redacted messages, destination and an unchecked approval box before a cloud review](docs/cloud-approval.png) |

The screenshots show four example profiles and a synthetic session. `example-chat` is a placeholder. Use a model ID from your provider.

### Approve a cloud review

1. Open **AI review**, optionally choose a finding, then click **Preview cloud review**. For a project, [compare sessions](#compare-project-sessions) first and use the preview button under the recurring findings.
2. Verify the destination and model. Read **Messages** or switch to **Full JSON** to inspect the entire request body. Counts, anonymous IDs and sampled actions can reveal workflow patterns. Raw prompts, commands, paths, tool output and `AGENTS.md` excerpts are excluded. The API key is sent separately for authentication.
3. Check the approval box and click **Send once** to allow one request. The provider may charge for it. **Cancel** sends no analysis data. Approval expires after five minutes. A retry or a settings change requires a fresh preview.

<details>
<summary>Endpoints, stored keys and switching providers</summary>

- **Local** uses HTTP on a loopback address with an explicit port. Try `http://127.0.0.1:11434/v1` for Ollama or `http://127.0.0.1:1234/v1` for LM Studio.
- **Custom** accepts local HTTP or remote HTTPS. Enter the API base, such as `https://gateway.example/v1`. Agent Lens appends `/models` or `/chat/completions`.
- Store up to **48 profiles** in `~/.config/agent-lens/model.json`. Older single-profile files remain readable. An explicit save writes the new format. Leave the key blank to reuse it for the selected profile at the same provider and URL. Changing either creates a separate profile with no inherited key. To clear a key, select **Remove saved key** and save. Removing a profile requires confirmation.
- Windows protects the stored key with DPAPI. On POSIX systems the file contains the key in plaintext and is restricted to the owner. See [security notes](SECURITY.md). The CLI review commands remain local.

</details>

### Review a session

**Was the second read useful?** Open **AI review** on the auth walkthrough. The failed test, reread, edit and passing retest form a useful sequence. In the checkout example below, two identical reads return the same text, the same test fails twice and the trace ends after an edit. Click **#5** to inspect the failure or **AGENTS.md:3** to see the broad reading rule.

```bash
python -m agent_lens serve --file examples/context-review.jsonl --project examples/context-project --port 0
```

Local checks start with the full session, independent of the replay cursor. Select a task to narrow the evidence. Use `--project` to include a trusted rules directory. They flag repeated output, unchanged retries, missing test evidence, broad reading rules, duplicates, conflicting test instructions and large stacks of nested instructions. A missing log entry does not prove that a check was skipped. Findings do not change the replay score.

- **Without a model**, inspect the linked evidence or choose **Copy redacted prompt**. You decide where to paste it.
- **With a local model**, select a saved profile or click **Find local models**, then **Run AI review**. A single request can return up to three priorities or none. Focusing on one item allows at most one suggestion. The app checks references and fills values from the current snapshot. Local results stay available if validation fails.
- **To review rule wording with a local model**, select **Preview AGENTS.md excerpts**. Inspect the text and explicitly opt in before running the model. At most 16 lines and 1,800 characters are included.

<details>
<summary>Local model setup and command-line examples</summary>

Use a trusted OpenAI-compatible chat server on this computer, such as [Ollama](https://docs.ollama.com/api/openai-compatibility), [LM Studio](https://lmstudio.ai/docs/developer/openai-compat) or [llama.cpp](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md). The default endpoint is `http://127.0.0.1:11434/v1`. For another port, add `--ai-base-url http://127.0.0.1:1234/v1`. The CLI accepts loopback HTTP only. An explicit `serve --ai-base-url` or `serve --ai-model` temporarily overrides the saved dashboard profile. No model is bundled or downloaded by Agent Lens.

```bash
python -m agent_lens diagnose --project .
python -m agent_lens diagnose examples/context-review.jsonl --project examples/context-project --json
python -m agent_lens diagnose examples/context-review.jsonl --project examples/context-project --focus E3 --prompt
python -m agent_lens diagnose examples/context-review.jsonl --project examples/context-project --ai-model YOUR_MODEL_ID
```

Replace `YOUR_MODEL_ID` with the local server's model ID. Add `--lang zh` for Simplified Chinese. The CLI contacts a model only with `--ai-model`. To include original rule excerpts add `--ai-include-rules` to that command. Use `--focus E3` to review just the matching evidence. The dashboard also accepts `AGENT_LENS_AI_MODEL`. Both commands support `AGENT_LENS_AI_BASE_URL` and the optional server-side `AGENT_LENS_AI_KEY`.

Local selection groups related findings and sends counters, up to 12 groups and at most 48 sampled actions with anonymous IDs. The review shows coverage and omissions. Raw log paths, prompts, commands, outputs and original rules are excluded. The copyable prompt always uses this mode. A local server can still forward data, so check its settings first. A failed model call leaves the local findings available.

</details>

## Trace evidence

**Did the fix work?** Open **Evidence** and follow the timestamps from the failed command to the correction and the passing check. In this synthetic Antigravity session, reading `out/run.log` fails and the corrected path `out/check/run.log` returns the check results. A separate API error stays visible.

```bash
python -m agent_lens serve --file tests/fixtures/antigravity-cli.jsonl --port 0
```

<p align="center"><img src="docs/evidence.png" alt="Antigravity trace with six calls, six results, two background notices and links from a missing file error to its verification" width="100%"></p>

- **Reconcile the counts.** One record can contain multiple events. The timeline groups paired results and background completions with the original call. Expand unmatched records to inspect missing evidence.
- **Find the work.** Filter by phase or read category. Check the direct file operations and inferred shell targets separately. Of 45 seconds in this example, 10 are covered by measured tool activity. The remaining 35 are unclassified.
- **Check the scope.** Evidence covers the whole session. During replay the overview follows the cursor. Return to the end to see the full score and token breakdown.

## Compare project sessions

**Does the same problem keep coming back?** Select two or more distinct sessions from one project. Agent Lens groups recurring failed retries and repeated reads, links each finding to session and step numbers, and suggests specific `AGENTS.md` edits. You can ask your configured model to prioritize anonymous findings. Cloud review uses the same preview and approval step.

```bash
python -m agent_lens serve --file examples/series-before-1.jsonl --project examples/context-project --port 0
```

Open **AI review → Project · compare sessions**. Choose both `series-before-*.jsonl` files as the baseline and both `series-after-*.jsonl` files as follow-ups. Check the order, then click **Analyze selected sessions**.

<p align="center"><img src="docs/project-review.png" alt="Two matched pairs show tool calls falling from 12 to 6, two passing checks in each group and suggested rules for exec_command and src/router.py" width="100%"></p>

Tool calls fall from **12 to 6**. The dashboard shows **Matched check signals 2/2** and **Comparable pairs 0/2**. The passing test targets match, but these older examples lack case IDs, the starting revision and cache state. Expand a pair for the reasons. With comparable runs, the report shows the median and range of the paired differences.

<details>
<summary>Run the project comparison in a terminal</summary>

```bash
python -m agent_lens project-review --project examples/context-project --before examples/series-before-1.jsonl examples/series-before-2.jsonl --after examples/series-after-1.jsonl examples/series-after-2.jsonl
```

Omit `--after` to look for recurring problems first. Comparisons default to list order. For missing or reordered retests, add [`--pair-plan pairs.json`](docs/verification.md#pair-plans) to `preflight` or `project-review`. Missing runs remain unknown. Results are grouped by matching conditions.

Inspect original pair numbers, valid counts and exclusions in `evaluation.verification`. The `matched_checks` count tracks test targets and `matched_acceptance` tracks scenario acceptance. Comparability also requires matching run conditions. See [pair plans](docs/verification.md#pair-plans) and [metric definitions](docs/audit.md#english).

</details>

## Compare an AGENTS.md revision

Keep the task, model and code as similar as possible. Save the logs and project folders from both runs, then compare them. Try the included pair first.

```bash
python -m agent_lens compare examples/revisions/before.jsonl examples/revisions/after.jsonl --before-project examples/revisions/before-project --after-project examples/revisions/after-project
```

| Example | Before | After | Change |
| --- | ---: | ---: | ---: |
| Review score | 80 | 100 | +20 |
| Failure signals | 1 | 0 | −1 |

The snapshots show **1 modified file**, 7 lines and 242 bytes shorter. Agent Lens compares relative paths and content fingerprints, so it also detects edits that keep the same byte count. A partial scan leaves the change unknown. These traces lack the case evidence needed to verify an improvement. A single comparison cannot establish that the rules caused the score change.

### Export a shareable HTML report

```bash
python -m agent_lens report examples/revisions/after.jsonl --output review.html --before examples/revisions/before.jsonl --before-project examples/revisions/before-project --after-project examples/revisions/after-project
```

Open `review.html` offline to review the replay, summary, recommendations and comparison. Omit the before/after options for a single run. Check and redact sensitive content before sharing.

## Supported harnesses

| Agent | Local input | What the adapter reads |
| --- | --- | --- |
| Codex | `~/.codex/sessions/YYYY/MM/DD/rollout-*.jsonl` | Session metadata, calls, results, patches, MCP calls and token counts |
| Claude Code | `~/.claude/projects/<project-slug>/<session-uuid>.jsonl` | Content blocks, paired tools, durations, usage and subagent metadata |
| Antigravity | `~/.gemini/antigravity*/brain/<conversation-id>/.system_generated/logs/` | Planner, file, command, web search and error records |
| Cursor | `~/.cursor/projects` | JSONL and text transcripts, including file operations |
| Cline | VS Code global storage or `~/.cline/data/tasks` | UI messages, API history, tools, paths and errors |
| OpenCode | Local data, config and cache directories | JSONL sessions with prompts, tools, results and timing |

The session picker uses local file metadata and indexes, including Codex’s session index and read-only thread metadata, and Claude Code’s session index. It parses a log when selected. Untitled sessions show a short ID. In **Evidence**, copy the full ID or set a local alias. Aliases stay in this browser at the same host and port. Missing models appear as **Not recorded**.

## Evaluate and iterate

```bash
python -m agent_lens eval
```

The [34 deterministic cases](evals/README.md) cover replay, necessary rereads, retries, rule changes and task acceptance. Negative cases include replaced citation checks, relaxed tolerances, omitted tests and incomplete Node test summaries. They run without a model.

<details>
<summary>How to interpret the score, rereads and token counts</summary>

- **Review score.** Subtract 60 times the failed group fraction and 40 times the failed retry fraction from 100, then round. Later failures in an identical sequence enter only the retry term. Tool volume, rereads and API errors have no penalty. When there are no known outcomes, the dashboard shows a dash. Reanalyze older logs with the same analyzer version before comparing scores.
- **Failure signals.** Status, exit codes and output patterns help locate problems. A passing rerun may be essential. Check the actual result before judging task success. Elapsed time includes idle periods.
- **Rereads.** Each further read of a normalized path in a session counts. One step can reread several files. Agent Lens recognizes file tools and commands such as `Get-Content`, `cat` and `sed`. It skips explicit failures and paths mentioned only in passing. A continuation, an overlapping range and a check after an edit have different labels. Identical output alone cannot establish waste. Dynamic paths, wildcards and reads inside scripts may be missed.
- **Codex tokens.** Agent Lens counts increases in `token_usage_record` thread totals, including context compaction. It falls back to usage deduplicated by response ID. Older `token_count` logs use changes in cumulative totals or individual increments.
- **Antigravity tokens.** Each planner response contributes once. Separately logged checkpoint usage is included. Missing cache counts stay unknown. The log may leave the relationship between cached and input tokens unspecified.

</details>

## Privacy

The server listens on `127.0.0.1`. Agent Lens sends no telemetry. Raw logs stay local. Optional cloud reviews send only the [evidence you approve](#approve-a-cloud-review). Logs and exported reports may contain prompts, credentials, source code or tool output. Inspect them before sharing. Use [preflight](docs/verification.md#pair-plans) to inspect counts and evidence gaps without content or identifiers. Patterns can still identify a run. Reports and full JSON may include rule paths, criteria and raw events.

## Product direction

### Trace rules and calls

Open the [synthetic citation review](examples/rule-review.jsonl) from a source checkout. In **Project instructions**, expand **Rule dependencies** and **Call evidence**. The files below are authorized for this server only.

```bash
python -m agent_lens serve --file examples/rule-review.jsonl --project examples/rule-project --dependency-file review/SKILL.md --dependency-file review/check.py --dependency-file review/settings.json
```

Of five calls, three have rule triggers, one follows the task and one has an unknown cause. The script references a configuration file, but the trace contains no read of that file. The required final check returns 29 identical bytes and remains outside the reuse count. See [permissions and attribution](docs/reference.md#rule-dependencies-and-call-attribution).

### Retest by task

**Custom checklist.** The [handover baseline](examples/custom-before.jsonl) and [retest](examples/custom-after.jsonl) declare `other` with the `custom` method. A reviewer checks the delivery date against the approved schedule. Scope, revision and digest must identify the reviewed final note.

```bash
python -m agent_lens compare examples/custom-before.jsonl examples/custom-after.jsonl --require-verified
```

**Mixed task.** This command exits 1. The manuscript check passes and code coverage remains at 92%. Only one of two test targets ran, which blocks comparison.

```bash
python -m agent_lens compare examples/mixed-before.jsonl examples/mixed-omitted.jsonl --require-verified
```

Other negative cases [replace a citation check](examples/writing-replaced.jsonl), [skip a review](examples/writing-omitted.jsonl), [relax tolerance](examples/experiment-loosened.jsonl) or [miss the target](examples/experiment-drift.jsonl). Undeclared logs keep legacy code checks. All six scenarios have their own checks. Data analysis, literature review and office work also support older custom-only lists. Establish a new baseline after changing a method or criterion. See [scenario evidence](docs/verification.md#evidence-for-three-scenario-methods). Use a [registered study](docs/verification.md#study-a-rule-or-workflow) for comparisons across time windows.

[Design proposal](docs/superpowers/specs/2026-12-26-general-agent-evaluation.md) · [Metric definitions](docs/superpowers/specs/2026-12-26-evaluation-metrics.md) · [Implementation plan](docs/superpowers/plans/2026-12-26-general-agent-evaluation.md) (in Chinese)

[Adapter reference and research notes](docs/reference.md) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [Changelog](CHANGELOG.md) · [MIT license](LICENSE)
