from __future__ import annotations

import argparse
import json
import sys
import webbrowser
from pathlib import Path

from .analyze import analyze, compare
from .schema import dump_events, load_events
from .discover import discover, latest
from .replay import replay_json, replay_terminal
from .report import export_report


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


def cmd_compare(args: argparse.Namespace) -> int:
    before_events = load_events(args.before, args.before_source)
    after_events = load_events(args.after, args.after_source)
    before_summary = analyze(before_events, args.before_project or args.project)
    after_summary = analyze(after_events, args.after_project or args.project)
    result = compare(before_summary, after_summary)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        delta = result['delta']
        agents = result['agents_md']['delta']
        print(f"Agent Lens · before {before_summary['rationality_score']}/100 → after {after_summary['rationality_score']}/100 ({delta['score_delta']:+d})")
        print(f"Events: {before_summary['events']} → {after_summary['events']} · failures: {before_summary['failures']} → {after_summary['failures']} · tokens: {before_summary['tokens']} → {after_summary['tokens']}")
        print(f"AGENTS.md: {agents['lines']:+d} lines · {agents['bytes']:+d} bytes · focus {agents['focus_score']:+.2f}")
        for rec in after_summary['recommendations']:
            print(f"- [{rec['severity']}] {rec['title']}: {rec['detail']}")
    return 0


def cmd_replay(args: argparse.Namespace) -> int:
    events = load_events(args.file, args.source)
    if args.json:
        print(replay_json(events))
    else:
        replay_terminal(events, speed=args.speed, max_gap=args.max_gap)
    return 0


def cmd_report(args: argparse.Namespace) -> int:
    after_events = load_events(args.after, args.after_source)
    after_summary = analyze(after_events, args.after_project or args.project)
    comparison = None
    if args.before:
        before_events = load_events(args.before, args.before_source)
        before_summary = analyze(before_events, args.before_project or args.project)
        comparison = compare(before_summary, after_summary)
    output = export_report(args.output, after_events, after_summary, comparison, args.title)
    print(f"Wrote {output} · {len(after_events)} events · score {after_summary['rationality_score']}/100")
    if comparison:
        print(f"AGENTS.md lines {comparison['agents_md']['delta']['lines']:+d} · bytes {comparison['agents_md']['delta']['bytes']:+d}")
    return 0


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
    url = serve(path, args.project or Path.cwd(), args.port, open_browser=not args.no_open, source=args.source)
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
    p.add_argument('--file'); p.add_argument('--project'); p.add_argument('--source', default='auto'); p.add_argument('--port', type=int, default=8765); p.add_argument('--no-open', action='store_true'); p.set_defaults(func=cmd_serve)
    p = sub.add_parser('eval', help='run the built-in quality checks')
    p.add_argument('--cases', default=str(_root() / 'evals' / 'cases.json')); p.set_defaults(func=cmd_eval)
    p = sub.add_parser('compare', help='compare two runs and their AGENTS.md revisions')
    p.add_argument('before', help='before JSONL trace')
    p.add_argument('after', help='after JSONL trace')
    p.add_argument('--project', help='shared project root containing AGENTS.md')
    p.add_argument('--before-project', help='project root or AGENTS.md used for the before run')
    p.add_argument('--after-project', help='project root or AGENTS.md used for the after run')
    p.add_argument('--before-source', default='auto')
    p.add_argument('--after-source', default='auto')
    p.add_argument('--json', action='store_true')
    p.set_defaults(func=cmd_compare)
    p = sub.add_parser('replay', help='replay a real JSONL trace with timestamp-aware pacing')
    p.add_argument('file')
    p.add_argument('--source', default='auto')
    p.add_argument('--speed', type=float, default=10.0, help='playback multiplier, use 0 for no waiting')
    p.add_argument('--max-gap', type=float, default=5.0, help='maximum wait between events in seconds')
    p.add_argument('--json', action='store_true', help='print replay timing metadata as JSON')
    p.set_defaults(func=cmd_replay)
    p = sub.add_parser('report', help='export a self-contained shareable HTML review report')
    p.add_argument('after', help='after/current trace')
    p.add_argument('--output', required=True, help='output .html path')
    p.add_argument('--project', help='project root containing AGENTS.md')
    p.add_argument('--after-project', help='project root for the after run')
    p.add_argument('--before', help='optional before trace for a comparison section')
    p.add_argument('--before-project', help='project root for the before run')
    p.add_argument('--source', dest='after_source', help='adapter source for the after trace')
    p.add_argument('--after-source', default='auto')
    p.add_argument('--before-source', default='auto')
    p.add_argument('--title', default='Agent Lens review')
    p.set_defaults(func=cmd_report)
    p = sub.add_parser('sample', help='print the sample trace path'); p.set_defaults(func=lambda _: (print(_root() / 'examples' / 'demo.jsonl') or 0))
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except KeyboardInterrupt:
        return 130

if __name__ == '__main__':
    sys.exit(main())





