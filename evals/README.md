# Agent Lens · evaluation notes

## Deterministic suite

Run `python -m agent_lens eval` at the repository root. The [34 deterministic cases](cases.json) use fixed canonical, Codex, Antigravity, Cursor, Cline, OpenCode and AGENTS.md revision fixtures. Three cases compare the same [baseline](../examples/retest-before.jsonl) with different retests.

| Retest | First target | Second target | Comparable | Verified |
| --- | --- | --- | --- | --- |
| [All original cases](../examples/retest-after.jsonl) | same | same | yes | yes |
| [One case replaced](../examples/retest-swapped.jsonl) | changed | same | no | no |
| [One target absent from the log](../examples/retest-missing.jsonl) | same | missing | no | no |

The [Node baseline](../tests/fixtures/node-counts-before.jsonl) and [truncated retest](../tests/fixtures/node-counts-partial.jsonl) list the same three case IDs. The retest avoids one repeated read but reports only two passes and zero failures. The third outcome is unknown, so the runs cannot support a savings claim.

In a legacy log, a missing target leaves the retest outcome unknown. An explicitly omitted, predeclared case fails acceptance, as in the [mixed task](../examples/mixed-omitted.jsonl).

The replacement keeps both passing counts and 92% coverage. The first target has **2 retained, 1 missing, 1 added**. Inspect `verification.checks[].cases` with `compare --json`. The negative examples pass the evaluation when Agent Lens withholds verification. See [case evidence and CLI exit codes](../docs/verification.md#check-the-executed-cases).

When a wheel installer hardlinks the bundled example rules, the built-in suite checks them against the installed wheel's file sizes and SHA-256 digests before evaluating temporary copies. Custom suites and normal project scans still skip hardlinked rules.

### Writing, experiment and mixed comparisons

These synthetic traces test the verification logic. A smaller observed value counts as a verified reduction only when both runs pass the same acceptance criteria and their conditions match.

| Baseline | Retest | Observed primary metric | Comparable | Verified reduction | Evidence |
| --- | --- | --- | --- | --- | --- |
| [Writing](../examples/writing-before.jsonl) | [Citation checked](../examples/writing-after.jsonl) | 3 → 1 candidate calls | Yes | 2 calls | The review covers the final claim and source. |
| [Writing](../examples/writing-before.jsonl) | [Citation check replaced](../examples/writing-replaced.jsonl) | 3 → 1 candidate calls | No | — | Both checklists have one passing item. A formatting check replaced the citation check (`spec_changed`). |
| [Experiment](../examples/experiment-before.jsonl) | [Fixed protocol](../examples/experiment-after.jsonl) | 1200 → 900 ms active time | Yes | 300 ms | Both observations, 9.5 and 10.5 points, meet the inclusive target of 10 ± 0.5. |
| [Experiment](../examples/experiment-before.jsonl) | [Wider tolerance](../examples/experiment-loosened.jsonl) | 1200 → 900 ms active time | No | — | The same results meet both protocols, but the tolerance rose to ±1.0 (`spec_changed`). |
| [Writing and code](../examples/mixed-before.jsonl) | [One test omitted](../examples/mixed-omitted.jsonl) | 3 → 1 candidate calls | No | — | Citation review passes and coverage stays at 92%. Only one of two required test targets ran (`required_cases`). |

The [explicitly skipped review](../examples/writing-omitted.jsonl) and [out-of-tolerance result](../examples/experiment-drift.jsonl) illustrate separate failures. In those examples the original criteria stay fixed.

### Analysis, literature and office comparisons

Each synthetic baseline has two independent retests with the same starting material and checklist. Both take less tool activity time (`activity_ms`). Only the retest that passes every check earns a verified reduction.

| Baseline | Retest | Activity | Verified reduction | Evidence |
| --- | --- | --- | --- | --- |
| [Analysis](../examples/analysis-before.jsonl) | [Reuse daily totals](../examples/analysis-after.jsonl) | 1200 → 800 ms | 400 ms | The regional table and East chart reuse one calculation. The ledger confirms 120 trips and 620.5 km. |
| [Analysis](../examples/analysis-before.jsonl) | [Skip a subgroup](../examples/analysis-omitted.jsonl) | 1200 → 750 ms | — | Both totals match, but the required East chart is missing (`question_omitted`). |
| [Literature](../examples/literature-before.jsonl) | [Merge duplicate searches](../examples/literature-after.jsonl) | 1100 → 900 ms | 200 ms | Both indexes, the second page and the cutoff update remain. The claim review records support, limitations and conflicting findings. |
| [Literature](../examples/literature-before.jsonl) | [Skip one index](../examples/literature-omitted.jsonl) | 1100 → 750 ms | — | The review covers 15 papers instead of 8, all from Canopy. Pavement was skipped (`source_omitted`). |
| [Office](../examples/office-before.jsonl) | [Automate the workbook](../examples/office-after.jsonl) | 1100 → 700 ms | 400 ms | The delivered workbook passes all three template checks without the baseline's return for correction. |
| [Office](../examples/office-before.jsonl) | [Leave the owner blank](../examples/office-omitted.jsonl) | 1100 → 700 ms | — | Stock rows, totals and delivery are confirmed. The required owner field is empty (`field_failed`). |

Run `python -m agent_lens compare examples/analysis-before.jsonl examples/analysis-after.jsonl --require-verified --json` to inspect a pair. For all three scenarios, the `after` retest exits 0. The `omitted` retest exits 1 and reports `verification.strict_reduction` as `null`. The suite passes when each result matches its expectation.

In a comparison case, `verification` requires `verified`, `comparable` and the ordered test target states in `cases`. Optionally assert `strict_reduction` (including `null` for a blocked comparison) and selected fields from `quality`, `acceptance` or `metric`. The metric comes from the row selected by `verification.focus`. For example, `"quality":{"after_state":"failed","reason_codes":["required_cases"]}` checks the retest verdict and its exact list of reason codes. Unknown fields and empty assertion objects fail the check.

### Retesting a workflow

1. Before collecting logs, record the task, starting revisions, model, permissions, cache state, scale, rule and dependency versions, primary metric and unit. Fix the required checks, inclusion criteria and planned pairs.
2. Change one factor per pair. Capture independent runs. Run the baseline first in one pair and the retest first in the next. Replaying a single export cannot supply a second observation.
3. Check comparability with `preflight --require-comparable`. Use `compare --require-verified` to require a decrease. Keep missing and excluded pairs in the count with their reasons. Report signed reductions within matching conditions and units.
4. Report real observations separately from the synthetic suite. Without authorized samples, report only the logic checks.

### Registered changes

The final three cases use the same [paired study procedure](../docs/verification.md#study-a-rule-or-workflow) as local preflight. The answers below apply only to the synthetic groups.

| Study | Evidence | Expected decision |
| --- | --- | --- |
| [Batch lookups](../examples/effects/plan.json) | Two pairs, opposite orders, 400 ms less per pair, both checks retained | `keep` |
| [Total spending](../examples/effects/rule-plan.json) | $2 + $2 + $2 becomes $1 + $1 + $5. The median saving is $1 and the total saving is −$1 | `unproven` |
| [Quality regression](../examples/effects/rule-regression-3.jsonl) | The new total is $3. Accuracy in pair 3 drops by three percentage points, one more than permitted | `restore` |

## Review rubric

| Dimension | Passing signal |
| --- | --- |
| Evidence completeness | Every input line becomes a normalized event or an explicit unparsed event |
| Attribution | Tool calls keep the tool name, path and status when present |
| Actionability | Repeated reads, failures and large instruction files produce a recommendation |
| Privacy | Default server binds only to localhost and does not call external services |
| Usability | Demo starts with one command and shows a useful first screen |
| Antigravity fidelity | User wrappers are stripped, planner tool calls are preserved and plain-text results remain visible |
| Replay fidelity | Event order and timestamp gaps are preserved in `/api/replay` and the CLI |
| Revision usefulness | A before/after run reports score, failures and AGENTS.md changes, with an explicit unknown state for incomplete scans |
| Shareable report | A single HTML file contains replay rows and optional AGENTS.md comparison without network assets |

## Current baseline

The [canonical demo](../examples/demo.jsonl) has 8 events, 1 failure record and one repeated file read. The Antigravity transcript fixture has 7 normalized events. The [revision example](../examples/revisions) moves from 80 to 100 (+20 points) with one fewer failure signal. One AGENTS.md file changes, losing 7 lines, 242 bytes and 5 bullets. These descriptive differences alone cannot verify a reduction.
