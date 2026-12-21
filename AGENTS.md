# Agent Lens repository rules

- Keep changes scoped to the requested feature.
- Run `python -m unittest discover -s tests -v` before claiming success.
- Run `python -m agent_lens eval` when changing parsing or scoring.
- Keep the default workflow local-first and free of telemetry.
- Add a redacted fixture for a new harness format.
