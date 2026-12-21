# Security notes

Agent Lens reads local trace files that may contain prompts, credentials, source code and tool output. Treat trace files as sensitive data.

- The default server binds to `127.0.0.1`.
- The project has no telemetry or hosted collector.
- Redact secrets before sharing a trace or opening an issue.
- Do not run an agent command from a trace. Agent Lens only parses and displays data.

Please report security issues privately through GitHub Security Advisories when available.
