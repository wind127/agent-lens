# Contributing to Agent Lens

Thanks for helping make agent work easier to review.

## A good contribution

- Keep the default experience local-first and dependency-light.
- Add a small redacted fixture when changing an adapter.
- Add or update an eval case when changing scoring behavior.
- Keep raw evidence accessible from every summary view.

## Development

```bash
python -m unittest discover -s tests -v
node --test tests/review.test.js tests/registration.test.cjs
python -m agent_lens eval
python -m agent_lens compare examples/revisions/before.jsonl examples/revisions/after.jsonl --before-project examples/revisions/before-project --after-project examples/revisions/after-project
python -m agent_lens report examples/revisions/after.jsonl --output review.html --before examples/revisions/before.jsonl --before-project examples/revisions/before-project --after-project examples/revisions/after-project
python -m agent_lens serve --file examples/demo.jsonl --no-open
```

The browser regression test uses a local Chrome installation, a temporary demo server and synthetic records. Install Playwright Core for this test only. Set `AGENT_LENS_BROWSER=msedge` to run it in Edge.

```bash
npm install --prefix .agent-lens/browser --ignore-scripts --no-save playwright-core@1.60.0
NODE_PATH="$PWD/.agent-lens/browser/node_modules" node --test tests/dashboard.browser.cjs
```

## Pull requests

Describe the user decision your change supports, the event formats covered and the commands you ran.

