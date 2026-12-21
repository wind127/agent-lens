# Agent Lens · evaluation notes

## Smoke suite

The smoke suite uses fixed canonical and Antigravity transcript fixtures. It checks event counts, failure detection and repeated-read detection. It exists to prevent parser or visual work from silently breaking the evidence model.

## Review rubric

| Dimension | Passing signal |
| --- | --- |
| Evidence completeness | Every input line becomes a normalized event or an explicit unparsed event |
| Attribution | Tool calls keep the tool name, path and status when present |
| Actionability | Repeated reads, failures and large instruction files produce a recommendation |
| Privacy | Default server binds only to localhost and does not call external services |
| Usability | Demo starts with one command and shows a useful first screen |
| Antigravity fidelity | User wrappers are stripped, planner tool calls are preserved and plain-text results remain visible |

## Current baseline

The included demo has 8 events, 1 failure record and one repeated file read. The Antigravity fixture has 7 normalized events, including a file read, a shell call, an error and a sub-agent report.
