from __future__ import annotations

import argparse
import json
import sys
import webbrowser
from pathlib import Path

from . import DATA_ROOT
from .advisor import AdvisorError, LocalModel, evidence, prompt
from .analyze import analyze, compare
from .context import diagnose
from .instructions import read_instructions, rule_samples
from .schema import dump_events, load_events
from .discover import discover, latest
from .presentation import LEGACY, RULE_STATES, comparison_lines, method_lines, metric_lines, single_lines
from .replay import replay_json, replay_terminal
from .report import export_report


def _dependency_option(parser):
    parser.add_argument('--dependency-file', type=Path, action='append', default=[],
                        help='allow one referenced text file under --project (repeatable, relative to project root)')


def _allowed_files(args):
    if not args.dependency_file:
        return ()
    if not args.project:
        raise ValueError('--dependency-file requires a project directory selected with --project.')
    from .dependencies import validate_allowed_files
    return validate_allowed_files(Path(args.project), tuple(args.dependency_file))


def _protect_traces(output, *inputs):
    if output and Path(output).exists():
        if any(source and Path(output).samefile(source) for source in inputs):
            raise ValueError('Choose a separate output file to preserve the original trace.')


def cmd_analyze(args: argparse.Namespace) -> int:
    _protect_traces(args.normalized, args.file)
    allowed = _allowed_files(args)
    events = load_events(args.file, args.source, media_dir=args.media_dir, session_root=args.session_root)
    summary = analyze(events, args.project, include_context=True, dependency_files=allowed)
    if args.normalized:
        dump_events(events, args.normalized)
    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        score = '工具执行评分' if args.lang == 'zh' else 'Tool execution score'
        print(f"Agent Lens · {len(events)} events · {score} {summary['rationality_score']}/100")
        info = summary['context']['insights']
        for line in single_lines(info, args.lang):
            print(line)
        for line, indices in metric_lines(info, args.lang):
            print(line, ' '.join(f'#{i + 1}' for i in indices))
        tool_text = ", ".join([str(x["name"]) + " x" + str(x["count"]) for x in summary["tools"][:8]]) or "none"
        print("Tools: " + tool_text)
        print(f"Files: {len(summary['files'])} · failures: {summary['failures']} · tokens: {summary['context']['insights']['metrics']['tokens']}")
        print(f"Records {summary['raw_records']} · calls {summary['tool_calls']} · results {summary['tool_results']} · notifications {summary['notifications']}")
        for key in ('commands','file_sources','token_usage','activity','score_parts'):
            print(key, json.dumps(summary[key], ensure_ascii=False))
        graph = summary['rule_dependencies']
        print(f"Dependencies · {len(graph['nodes'])} nodes · {len(graph['edges'])} links"
              + (' · partial' if graph['partial'] else ''))
        for edge in graph['edges']:
            print(f"  {edge['source']} L{edge['line']} → {edge['target'] or '?'}"
                  f" · {edge['relation']} · {edge['status']}")
        attribution = summary['attribution']
        coverage = attribution['coverage']
        ratio = f"{coverage['confirmed']}/{coverage['eligible']}" if coverage['eligible'] else 'unknown'
        print(f"Confirmed causes · {ratio} · {coverage['unknown']} unknown"
              f" · {coverage['cancelled_before_dispatch']} cancelled before dispatch")
        print('Calls by cause', json.dumps({k: v['calls'] for k, v in attribution['by_reason'].items()}))
        for row in attribution['by_rule']:
            path = graph['nodes'][row['node'] - 1]['path']
            print(f"  {RULE_STATES[row['state']][args.lang]} · {path} L{row['line']}"
                  f" · {row['calls']} calls · {row['missing']} unknown")
        print('Recovery window', json.dumps(summary['recovery_window']))
        for rec in summary['recommendations']:
            print(f"- [{rec['severity']}] {rec['title']}: {rec['detail']}")
    return 0


def cmd_eval(args: argparse.Namespace) -> int:
    from .evals import run_evaluation
    result = run_evaluation(Path(args.cases))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result['passed'] else 1


def _model_options(parser):
    parser.add_argument('--ai-model', help='model ID on the local chat server')
    parser.add_argument('--ai-base-url', help='loopback OpenAI-compatible base URL (default http://127.0.0.1:11434/v1)')


def _print_review(review, lang):
    zh = lang == 'zh'
    m = review['metrics']
    print('Agent Lens · ' + ('上下文诊断' if zh else 'Context review'))
    if zh:
        print(f"{m['calls']} 次调用 · 读取 {m['reads']} 次 · 写入 {m['writes']} 次 · "
              f"{m['rule_files']} 份 AGENTS.md · {review['issues']} 项待核查")
    else:
        print(f"{m['calls']} calls · {m['reads']} reads · {m['writes']} writes · "
              f"{m['rule_files']} AGENTS.md files · {review['issues']} to review")
    if info := review.get('insights'):
        failures = info['failures']
        if zh:
            print(f"失败信号 {failures['signals']} · 失败调用 {failures['failed_calls']} · 已恢复 {failures['recovered']} · 恢复未知 {failures['unknown']}")
        else:
            print(f"Failure signals {failures['signals']} · failed calls {failures['failed_calls']} · recovered {failures['recovered']} · recovery unknown {failures['unknown']}")
        for card in info['cards'][:3]:
            print(f"[{card['id']}] " + ' '.join(card[k][lang] for k in ('title', 'what', 'impact', 'action', 'verify')))
    if m['repeated_chars']:
        print(f"重复返回文本共 {m['repeated_chars']:,} 个字符。" if zh else
              f"Repeated output contained {m['repeated_chars']:,} characters.")
    if review['project_status'] in ('missing', 'not_selected'):
        print('未找到或未选择项目规则，无法评估规则覆盖。' if zh else
              'Project rules are missing or not selected. Instruction coverage is unknown.')
    if review['partial']:
        print('部分规则未能完整扫描。' if zh else 'The instruction scan is incomplete.')
    if not m['calls']:
        print('没有工具调用可供分析。' if zh else 'No tool calls available to review.')
    labels = {'high': '优先检查', 'medium': '待核查', 'info': '提示', 'positive': '建议保留'}
    for item in review['findings']:
        refs = [f'#{i + 1}' for i in item['indices']]
        refs += [f"{rule['file']}:{rule['line']}" for rule in item['rules']]
        if item['path']:
            refs.append(item['path'])
        text = item['text'][lang]
        severity = labels[item['severity']] if zh else item['severity']
        print(f"\n[{item['id']} · {severity}] {text['title']}  {' · '.join(refs)}")
        print(f"  {text['observation']}\n  → {text['action']}")
    if review['omitted']:
        print(f"+{review['omitted']} " + ('项未展示' if zh else 'more observations omitted'))
    if response := review.get('ai'):
        print(f"\nAI · {response['model']} · " + ('建议须核实' if zh else 'Verify these suggestions'))
        if not response['advice']:
            print('暂无优先建议，请核对本机证据。' if zh else 'No priority suggestion. Check local evidence.')
        for item in response['advice']:
            verify = '复验' if zh else 'Verify'
            ref = item['id']
            if rule := item.get('rule'):
                ref += f" · {rule['file']}:{rule['line']}"
            print(f"[{ref}] {item['reason']}\n  → {item['change']}\n  {verify} · {item['verify']}")


def cmd_diagnose(args: argparse.Namespace) -> int:
    if not args.file and not args.project:
        raise ValueError('Pass a trace file, --project, or both.')
    if args.project:
        selected = Path(args.project)
        if not selected.is_dir() and not (selected.is_file() and selected.name.casefold() == 'agents.md'):
            raise ValueError('Pass a project directory or an AGENTS.md file.')
    if args.prompt and (args.ai_model or args.json):
        raise ValueError('Use --prompt without --ai-model or --json.')
    if args.ai_include_rules and not (args.ai_model and args.project):
        raise ValueError('Use --ai-include-rules only with --project and --ai-model.')
    events = load_events(args.file, args.source) if args.file else []
    scan = read_instructions(args.project)
    review = diagnose(events, scan)
    if args.focus and not (args.prompt or args.ai_model):
        raise ValueError('Use --focus with --prompt or --ai-model.')
    if args.focus and args.focus not in {f['id'] for f in review['insights']['cards']}:
        raise ValueError('Unknown evidence ID for this snapshot.')
    if args.prompt:
        print(prompt(evidence(review, args.focus), args.lang))
        return 0
    if args.ai_model:
        try:
            excerpts = rule_samples(scan) if args.ai_include_rules else ()
            review['ai'] = LocalModel(args.ai_base_url, args.ai_model).review(
                evidence(review, args.focus), args.lang, excerpts=excerpts)
        except AdvisorError as exc:
            review['ai_error'] = str(exc)
            message = (f'本地模型分析未完成（{exc}），已保留本地检查结果。' if args.lang == 'zh' else
                       f"Local model unavailable ({exc}). Local findings retained.")
            print(message, file=sys.stderr)
    if args.json:
        print(json.dumps(review, ensure_ascii=False, indent=2))
    else:
        _print_review(review, args.lang)
    return int('ai_error' in review)


def cmd_plan_id(args):
    from .effect_plan import validate
    from .pairing import load_plan
    print(validate(load_plan(args.plan, effects=True)))
    return 0


def _effect_options(p):
    source = p.add_mutually_exclusive_group(required=True)
    source.add_argument('--before', nargs='+', help='one or more baseline logs')
    source.add_argument('--logs', nargs='+', action='extend', help='mixed registered logs, matched using --effect-plan')
    p.add_argument('--effect-plan', help='registered study design, separate from file labels')
    p.add_argument('--effect-report', help='save an offline outcome report as a new HTML file')


def _effect_report(args, data):
    if args.effect_report:
        from .report import write_effect_report
        write_effect_report(data, args.effect_report, args.lang)


def _selection(args):
    from .pairing import load_plan, registered_runs
    if args.logs and (args.after or args.pair_plan or not args.effect_plan):
        raise ValueError('--logs requires --effect-plan and cannot use --after or --pair-plan.')
    design = load_plan(args.effect_plan, effects=True)
    if not args.logs:
        return args.before, args.after, load_plan(args.pair_plan), design

    def traces():
        for i, path in enumerate(args.logs, 1):
            try:
                yield load_events(path, registered=True)
            except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError, RecursionError, OverflowError):
                raise ValueError(f'Log {i} could not be read.') from None
    return (*registered_runs(traces(), design), design)


def cmd_preflight(args: argparse.Namespace) -> int:
    from .preflight import preflight, render
    if args.require_comparable and not args.after and not args.pair_plan and not args.logs:
        raise ValueError('--require-comparable needs a matched --after list.')
    before, after, labels, design = _selection(args)
    data = preflight(before, after, pair_plan=labels, effect_plan=design, loaded=bool(args.logs))
    _effect_report(args, data['effects'])
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        render(data, args.lang)
    return int(args.require_comparable and (data['comparable'] != data['pairs']
               or data['effects']['planned'] not in (None, data['pairs'])))


def cmd_compare(args: argparse.Namespace) -> int:
    before_events = load_events(args.before, args.before_source)
    after_events = load_events(args.after, args.after_source)
    before_summary = analyze(before_events, args.before_project or args.project, include_context=True)
    after_summary = analyze(after_events, args.after_project or args.project, include_context=True)
    result = compare(before_summary, after_summary)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        delta = result['delta']
        agents = result['agents_md']['delta']
        pair = result['verification']
        lang = args.lang
        zh = lang == 'zh'

        def show(value, suffix=''):
            return str(value) + suffix if value is not None else ('未知' if zh else 'Unknown')

        if pair['verified']:
            print('本次复测已验证目标指标下降' if zh else 'Verified in this pair')
        else:
            print('尚不能确认优化有效' if zh else 'Improvement unconfirmed')
        if pair['quality_preserved'] is None:
            print('成果质量是否保持仍未知。验证结论只适用于所选指标。' if zh else
                  'Quality preservation is unknown. Verification applies to the selected metric only.')
        for line in comparison_lines(pair, lang):
            print(line)
        info = after_summary['context']['insights']
        if info['baseline']['task']['mode'] == 'legacy':
            print(LEGACY[lang])
        for reason in pair['reasons']:
            print('- ' + reason[lang])
        methods = list(method_lines(info['baseline']['task'], lang))
        if methods:
            print('复测记录 · ' if zh else 'Retest record · ', ' / '.join(methods), sep='')
            for line, _ in metric_lines(info, lang):
                print('  ' + line)
        for i, check in enumerate(pair['checks'], 1):
            title = f'测试 {i}' if zh else f'Test {i}'
            print(f"{title} · {show(check['before_count'])} → {show(check['after_count'])} · {check['cases']['label'][lang]}")
        snapshot = result['agents_md']['snapshots']
        if snapshot['state'] == 'unknown':
            print('未取得两份完整的规则快照。' if zh else 'No complete pair of rule snapshots.')
        else:
            labels = ('修改', '新增', '移除') if zh else ('modified', 'added', 'removed')
            print('AGENTS.md · ' + ' · '.join(f'{name} {snapshot[key]}' for name, key in
                                             zip(labels, ('modified', 'added', 'removed'))))
            lines, size, score = ('行数', '字节数', '聚焦度') if zh else ('Lines', 'Bytes', 'Focus')
            print(f"{lines} {agents['lines']:+d} · {size} {agents['bytes']:+d} · {score} {agents['focus_score']:+.2f}")
        print('单次对比无法证明规则修改是变化原因。' if zh else 'One pair cannot establish the effect of a rule edit.')
        score, events, failures = ('工具执行评分', '事件', '失败') if zh else ('Tool execution score', 'Events', 'Failures')
        print(f"{score} {before_summary['rationality_score']}/100 → {after_summary['rationality_score']}/100 "
              f"({delta['score_delta']:+d}) · {events} {before_summary['events']} → {after_summary['events']} "
              f"· {failures} {before_summary['failures']} → {after_summary['failures']}")
        change = '减少量' if zh else 'reduction'
        for row in pair['metrics']:
            print(f"{row['label'][lang]} ({row['unit']}) {show(row['before'])} → {show(row['after'])} · "
                  f"{change} {show(row['delta'])} · {row['coverage'][lang]}")
        for rec in after_summary['recommendations']:
            print(f"- [{rec['severity']}] {rec['title']}: {rec['detail']}")
    return int(args.require_verified and not result['verification']['verified'])


def cmd_replay(args: argparse.Namespace) -> int:
    events = load_events(args.file, args.source)
    if args.json:
        print(replay_json(events))
    else:
        replay_terminal(events, speed=args.speed, max_gap=args.max_gap)
    return 0


def cmd_report(args: argparse.Namespace) -> int:
    _protect_traces(args.output, args.after, args.before)
    if args.dependency_file and args.after_project:
        raise ValueError('Use --project for the current report when selecting dependency files.')
    allowed = _allowed_files(args)
    after_events = load_events(args.after, args.after_source, session_root=args.session_root,media_dir=args.media_dir)
    after_summary = analyze(after_events, args.after_project or args.project, include_context=True,
                            dependency_files=allowed)
    comparison = None
    if args.before:
        before_events = load_events(args.before, args.before_source)
        before_summary = analyze(before_events, args.before_project or args.project, include_context=True)
        comparison = compare(before_summary, after_summary)
    output = export_report(args.output, after_events, after_summary, comparison, args.title)
    print(f"Wrote {output} · {len(after_events)} events · Tool execution score {after_summary['rationality_score']}/100")
    if comparison and comparison['agents_md']['snapshots']['state'] != 'unknown':
        print(f"AGENTS.md lines {comparison['agents_md']['delta']['lines']:+d} · bytes {comparison['agents_md']['delta']['bytes']:+d}")
    return 0


def cmd_discover(args: argparse.Namespace) -> int:
    rows = [{'path': str(x.path), 'harness': x.harness, 'size': x.size, 'mtime': x.mtime} for x in discover(args.home, args.limit)]
    print(json.dumps(rows, ensure_ascii=False, indent=2))
    return 0


def cmd_series(args):
    from .series import review_series
    before, after, labels, design = _selection(args)
    if not args.logs:
        before, after = [load_events(p) for p in before], [load_events(p) for p in after]
    result = review_series(before, after, args.project, args.after_project, pair_plan=labels, effect_plan=design)
    _effect_report(args, result['evaluation']['verification']['effects'])
    if args.ai_model:
        try:
            result['ai'] = LocalModel(args.ai_base_url, args.ai_model).review(evidence(result['review']),args.lang)
        except AdvisorError as exc:
            result['ai_error'] = str(exc)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return int('ai_error' in result)


def cmd_serve(args: argparse.Namespace) -> int:
    from .server import serve
    allowed = _allowed_files(args)
    candidate = latest() if not args.file else None
    path = Path(args.file) if args.file else (candidate.path if candidate else DATA_ROOT / 'examples' / 'demo.jsonl')
    if candidate:
        print(f'Auto-discovered {candidate.harness} trace: {candidate.path}')
    advisor = LocalModel(args.ai_base_url, args.ai_model) if args.ai_base_url or args.ai_model else None
    serve(path, args.project, args.port, open_browser=not args.no_open, source=args.source,
          media_dir=args.media_dir, session_root=args.session_root, advisor=advisor, dependency_files=allowed)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog='agent-lens', description=(
        'Analyze AI agent behavior, evaluate rules and optimize workflows locally. '
        'Compare software, writing, experiments, data analysis, literature reviews, office work and custom checklists.'))
    sub = parser.add_subparsers(dest='command', required=True)
    p = sub.add_parser('analyze', help='analyze a JSONL trace')
    p.add_argument('--lang', choices=('en', 'zh'), default='en', help='language for scenario and acceptance evidence')
    _dependency_option(p)
    p.add_argument('--media-dir', help='explicit trusted session .tempmediaStorage for local image comparison')
    p.add_argument('--session-root',help='recorded working directory for path comparison only, never opened')
    p.add_argument('file'); p.add_argument('--project', help='project root containing AGENTS.md'); p.add_argument('--source', default='auto'); p.add_argument('--normalized'); p.add_argument('--json', action='store_true'); p.set_defaults(func=cmd_analyze)
    p = sub.add_parser('plan-id', help='validate a study design and print the identifier to record before each run')
    p.add_argument('plan')
    p.set_defaults(func=cmd_plan_id)
    p = sub.add_parser('project-review',help='compare explicitly paired sessions from one project')
    _effect_options(p)
    p.add_argument('--project',required=True)
    p.add_argument('--after-project')
    p.add_argument('--after',nargs='+',default=[])
    p.add_argument('--pair-plan', help='JSON label lists matching the selected before and after files')
    p.add_argument('--lang',choices=['zh','en'],default='en')
    _model_options(p)
    p.set_defaults(func=cmd_series)
    p = sub.add_parser('discover', help='find local agent JSONL traces')
    p.add_argument('--home'); p.add_argument('--limit', type=int, default=40); p.set_defaults(func=cmd_discover)
    p = sub.add_parser('serve', help='open the local visual dashboard')
    _dependency_option(p)
    p.add_argument('--media-dir', help='explicit trusted session .tempmediaStorage for local image comparison')
    p.add_argument('--session-root',help='recorded working directory for path comparison only, never opened')
    _model_options(p)
    p.add_argument('--file'); p.add_argument('--project'); p.add_argument('--source', default='auto'); p.add_argument('--port', type=int, default=8765); p.add_argument('--no-open', action='store_true'); p.set_defaults(func=cmd_serve)
    p = sub.add_parser('diagnose', help='review context use, tool chains and AGENTS.md with optional local AI')
    p.add_argument('file', nargs='?', help='trace file (optional for a project-only review)')
    p.add_argument('--project', help='project root or AGENTS.md to review')
    p.add_argument('--source', default='auto')
    p.add_argument('--lang', choices=('en', 'zh'), default='en')
    p.add_argument('--json', action='store_true', help='include machine-readable evidence')
    p.add_argument('--prompt', action='store_true', help='print an anonymous review prompt without calling a model')
    p.add_argument('--focus', default='', metavar='E1', help='focus the prompt or local model on one evidence ID')
    p.add_argument('--ai-include-rules', action='store_true',
                   help='include up to 16 original AGENTS.md lines in the local model request (off by default)')
    _model_options(p)
    p.set_defaults(func=cmd_diagnose)
    p = sub.add_parser('eval', help='run the built-in quality checks')
    p.add_argument('--cases', default=str(DATA_ROOT / 'evals' / 'cases.json')); p.set_defaults(func=cmd_eval)
    p = sub.add_parser('preflight', help='inspect selected logs without printing content, paths or identities')
    _effect_options(p)
    p.add_argument('--after', nargs='+', default=[], help='optional retests in baseline order unless using --pair-plan')
    p.add_argument('--pair-plan', help='JSON label lists matching the selected before and after files')
    p.add_argument('--lang', choices=['en', 'zh'], default='en')
    p.add_argument('--json', action='store_true', help='include per-turn counts and evidence gaps')
    p.add_argument('--require-comparable', action='store_true', help='exit 1 unless every pair is comparable')
    p.set_defaults(func=cmd_preflight)
    p = sub.add_parser('compare', help='check task acceptance and compare the selected metric across independent runs')
    p.add_argument('before', help='before JSONL trace')
    p.add_argument('after', help='after JSONL trace')
    p.add_argument('--project', help='shared project root containing AGENTS.md')
    p.add_argument('--before-project', help='project root or AGENTS.md used for the before run')
    p.add_argument('--after-project', help='project root or AGENTS.md used for the after run')
    p.add_argument('--before-source', default='auto')
    p.add_argument('--after-source', default='auto')
    p.add_argument('--json', action='store_true')
    p.add_argument('--lang', choices=['en', 'zh'], default='en', help='language for comparison evidence')
    p.add_argument('--require-verified', action='store_true', help='exit 1 unless this pair verifies a reduction')
    p.set_defaults(func=cmd_compare)
    p = sub.add_parser('replay', help='replay a real JSONL trace with timestamp-aware pacing')
    p.add_argument('file')
    p.add_argument('--source', default='auto')
    p.add_argument('--speed', type=float, default=10.0, help='playback multiplier, use 0 for no waiting')
    p.add_argument('--max-gap', type=float, default=5.0, help='maximum wait between events in seconds')
    p.add_argument('--json', action='store_true', help='print replay timing metadata as JSON')
    p.set_defaults(func=cmd_replay)
    p = sub.add_parser('report', help='export a local HTML report containing raw replay data',
                       description='Dependency permissions apply only to the current trace under --project.')
    _dependency_option(p)
    p.add_argument('after', help='after/current trace')
    p.add_argument('--output', required=True, help='output .html path')
    p.add_argument('--project', help='project root containing AGENTS.md')
    p.add_argument('--after-project', help='project root for the after run')
    p.add_argument('--before', help='optional before trace for a comparison section')
    p.add_argument('--before-project', help='project root for the before run')
    p.add_argument('--source', dest='after_source', help='adapter source for the after trace')
    p.add_argument('--after-source', default='auto')
    p.add_argument('--before-source', default='auto')
    p.add_argument('--session-root')
    p.add_argument('--media-dir')
    p.add_argument('--title', default='Agent Lens review')
    p.set_defaults(func=cmd_report)
    p = sub.add_parser('sample', help='print the sample trace path'); p.set_defaults(func=lambda _: (print(DATA_ROOT / 'examples' / 'demo.jsonl') or 0))
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    except KeyboardInterrupt:
        return 130

if __name__ == '__main__':
    sys.exit(main())
