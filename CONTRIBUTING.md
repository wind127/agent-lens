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
node --test tests/review.test.js
python -m agent_lens eval
python -m agent_lens compare examples/revisions/before.jsonl examples/revisions/after.jsonl --before-project examples/revisions/before-project --after-project examples/revisions/after-project
python -m agent_lens report examples/revisions/after.jsonl --output review.html --before examples/revisions/before.jsonl --before-project examples/revisions/before-project --after-project examples/revisions/after-project
python -m agent_lens serve --file examples/demo.jsonl --no-open
```

## Pull requests

Describe the user decision your change supports, the event formats covered and the commands you ran.

