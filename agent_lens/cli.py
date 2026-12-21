from __future__ import annotations

import argparse
import json
import sys
import webbrowser
from pathlib import Path

from .analyze import analyze
from .schema import dump_events, load_events
from .discover import discover, latest


def _root() -> Path:
    return Path(__file__).resolve().parent.parent


def cmd_analyze(args: argparse.Namespace) -> int:
    events = load_events(args.file, args.source)
    summary = analyze(events, args.project)
    if args.normalized:
        dump_events(events, args.normalized)
    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        print(f"Agent Lens · {len(events)} events · score {summary['rationality_score']}/100")
        tool_text = ", ".join([str(x["name"]) + " x" + str(x["count"]) for x in summary["tools"][:8]]) or "none"
        print("Tools: " + tool_text)
        print(f"Files: {len(summary['files'])} · failures: {summary['failures']} · tokens: {summary['tokens']}")
        for rec in summary['recommendations']:
            print(f"- [{rec['severity']}] {rec['title']}: {rec['detail']}")
    return 0


def cmd_eval(args: argparse.Namespace) -> int:
    from .evals import run_evaluation
    result = run_evaluation(Path(args.cases))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result['passed'] else 1


def cmd_discover(args: argparse.Namespace) -> int:
    rows = [{'path': str(x.path), 'harness': x.harness, 'size': x.size, 'mtime': x.mtime} for x in discover(args.home, args.limit)]
    print(json.dumps(rows, ensure_ascii=False, indent=2))
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    from .server import serve
    candidate = latest() if not args.file else None
    path = Path(args.file) if args.file else (candidate.path if candidate else _root() / 'examples' / 'demo.jsonl')
    if candidate:
        print(f'Auto-discovered {candidate.harness} trace: {candidate.path}')
    url = serve(path, args.project or Path.cwd(), args.port, open_browser=not args.no_open)
    print(f"Agent Lens running at {url}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog='agent-lens', description='Visualize and evaluate AI coding agent traces locally.')
    sub = parser.add_subparsers(dest='command', required=True)
    p = sub.add_parser('analyze', help='analyze a JSONL trace')
    p.add_argument('file'); p.add_argument('--project', help='project root containing AGENTS.md'); p.add_argument('--source', default='auto'); p.add_argument('--normalized'); p.add_argument('--json', action='store_true'); p.set_defaults(func=cmd_analyze)
    p = sub.add_parser('discover', help='find local agent JSONL traces')
    p.add_argument('--home'); p.add_argument('--limit', type=int, default=40); p.set_defaults(func=cmd_discover)
    p = sub.add_parser('serve', help='open the local visual dashboard')
    p.add_argument('--file'); p.add_argument('--project'); p.add_argument('--port', type=int, default=8765); p.add_argument('--no-open', action='store_true'); p.set_defaults(func=cmd_serve)
    p = sub.add_parser('eval', help='run the built-in quality checks')
    p.add_argument('--cases', default=str(_root() / 'evals' / 'cases.json')); p.set_defaults(func=cmd_eval)
    p = sub.add_parser('sample', help='print the sample trace path'); p.set_defaults(func=lambda _: (print(_root() / 'examples' / 'demo.jsonl') or 0))
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except KeyboardInterrupt:
        return 130

if __name__ == '__main__':
    sys.exit(main())





