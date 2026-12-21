# Agent Lens · evaluation notes

## Deterministic suite

The suite uses fixed canonical, Codex, Claude Code, Antigravity, Cursor, Cline, OpenCode and AGENTS.md revision fixtures. It checks event counts, failure detection, repeated-read detection, timestamp replay and before/after deltas. It exists to prevent parser or visual work from silently breaking the evidence model.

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
| Revision usefulness | A before/after run reports score, failures and AGENTS.md structure deltas |
| Shareable report | A single HTML file contains replay rows and optional AGENTS.md comparison without network assets |

## Current baseline

The included demo has 8 events, 1 failure record and one repeated file read. The Codex fixture covers rollout records and nested token usage. The Claude Code fixture covers tool pairing and turn duration. The Antigravity fixture has 7 normalized events, including a file read, a shell call, an error and a sub-agent report. The revision fixture records a 17-point score improvement alongside a 7-line AGENTS.md reduction.
