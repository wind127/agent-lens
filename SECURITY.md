# Security notes

Agent Lens reads local trace files that may contain prompts, credentials, source code and tool output. Treat trace files as sensitive data.

- The default server binds to `127.0.0.1`.
- The project has no telemetry or hosted collector.
- The optional AI review accepts only explicitly configured or discovered models on a loopback HTTP server. No model is called on page load. A local server can log requests or forward them elsewhere. Check its settings before connecting.
- The default request and copyable prompt contain anonymous identifiers, operation samples, findings and counters. Copied prompts can still reveal workflow patterns. Inspect them before sharing.
- The dashboard requires explicit opt-in after previewing original rule excerpts. The CLI equivalent is `--ai-include-rules`. Excerpts may contain private names, credentials or misleading instructions. Only use a model you trust. Model replies are rendered as text and do not run tools or edit files.
- Redact secrets before sharing a trace or opening an issue.
- Do not run an agent command from a trace. Agent Lens only parses and displays data.

Please report security issues privately through GitHub Security Advisories when available.
