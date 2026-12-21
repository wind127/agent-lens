# Agent Lens · evaluation notes

## Smoke suite

The smoke suite uses a fixed canonical trace and checks event count, failures and repeated-read detection. It exists to prevent visual work from silently breaking the analyzer.

## Review rubric

| Dimension | Passing signal |
| --- | --- |
| Evidence completeness | Every input line becomes a normalized event or an explicit unparsed event |
| Attribution | Tool calls keep the tool name, path and status when present |
| Actionability | Repeated reads, failures and large instruction files produce a recommendation |
| Privacy | Default server binds only to localhost and does not call external services |
| Usability | Demo starts with one command and shows a useful first screen |

## Current baseline

The included demo has 8 events, 1 failure record and one repeated file read. The analyzer should report a score below 100 and recommend both retry/repetition review and focused failure handling.
