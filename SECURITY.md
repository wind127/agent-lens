# Security notes

Agent Lens reads local trace files that may contain prompts, credentials, source code and tool output. Treat trace files as sensitive data.

- The default server binds to `127.0.0.1`.
- The project has no telemetry or hosted collector.
- No model is called on page load or on save. The dashboard supports loopback HTTP and remote HTTPS services. Verify the destination before entering a key. Fetching models requests the catalog. Testing sends a fixed short chat message and may incur charges. Neither operation shares session data.
- Each remote review requires approval of a specific redacted payload. Approval expires after five minutes and covers one request. Switching settings invalidates pending approvals. Cloud review excludes rule excerpts. The CLI only uses local models. A local server may still log requests or forward them elsewhere.
- The local server can store up to 48 profiles in `~/.config/agent-lens/model.json`. Each profile binds its key to its provider and endpoint. Windows protects saved keys with user-scoped DPAPI. On POSIX keys are plaintext in an owner-only file (mode `0600`). Keep this file out of source control and shared backups. Only run the dashboard in a trusted local environment.
- Saving a retest baseline writes a single record to this browser's local storage for the dashboard origin. It contains measurements, step numbers and equality fingerprints. These fingerprints can reveal repeated tasks or recognizable inputs. Clear the baseline on shared computers. A local trace or baseline is an observation supplied by the user. Neither is an authenticated audit trail.
- The default request and copyable prompt contain anonymous identifiers, operation samples, findings and counters. Copied prompts can still reveal workflow patterns. Inspect them before sharing.
- Local AI review requires explicit opt-in after previewing original rule excerpts. The CLI equivalent is `--ai-include-rules`. Excerpts may contain private names, credentials or misleading instructions. Only use a model you trust. Model replies are rendered as text and do not run tools or edit files.
- Redact secrets before sharing a trace or opening an issue.
- Do not run an agent command from a trace. Agent Lens only parses and displays data.

Please report security issues privately through GitHub Security Advisories when available.
