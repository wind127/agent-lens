# Agent Lens · evaluation notes

## Deterministic suite

Run `python -m agent_lens eval` at the repository root. The [19 deterministic cases](cases.json) use fixed canonical, Codex, Antigravity, Cursor, Cline, OpenCode and AGENTS.md revision fixtures. Three cases compare the same [baseline](../examples/retest-before.jsonl) with different retests.

| Retest | First target | Second target | Comparable | Verified |
| --- | --- | --- | --- | --- |
| [All original cases](../examples/retest-after.jsonl) | same | same | yes | yes |
| [One case replaced](../examples/retest-swapped.jsonl) | changed | same | no | no |
| [One target omitted](../examples/retest-missing.jsonl) | same | missing | no | no |

The replacement keeps both passing counts and 92% coverage. The first target has **2 retained, 1 missing, 1 added**. Inspect `verification.checks[].cases` with `compare --json`. The negative examples pass the evaluation when Agent Lens withholds verification. See [case evidence and CLI exit codes](../docs/verification.md#check-the-executed-cases).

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
