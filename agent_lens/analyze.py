from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any, Iterable

from .schema import Event, error_signal, execution_failed
from .instructions import Instructions, read_instructions


def _short(path: str) -> str:
    return path.replace('\\', '/').split('/')[-1] if path else ''


def is_failure(event: Event) -> bool:
    """Use the same signals for the score and the clickable failed steps."""
    status = event.status.lower()
    if event.status in ('cancelled','canceled') or event.metadata.get('antigravity_type') == 'GENERIC' or event.metadata.get('notification'):
        return status == 'error'
    if event.kind == 'error' or status in {'error', 'failed', 'failure'}:
        return True
    if event.kind in {'prompt', 'assistant', 'unknown'}:
        return False
    if event.kind == 'tool_result' and isinstance(event.input, dict):
        if event.input.get('is_error') is True or event.input.get('isError') is True:
            return True
    if event.kind in {'shell', 'tool_result', 'tool_call'}:
        outcome = execution_failed(event.output)
        if outcome is not None:
            return outcome
    if status in {'ok', 'success', 'completed', 'succeeded', 'done'}:
        return False
    return error_signal(event.output)


def analyze(events: Iterable[Event], project_root: str | Path | Instructions | None = None, *,
            include_context: bool = False, dependency_files: tuple[Path, ...] = (),
            _rule_graph: dict | None = None) -> dict[str, Any]:
    events = list(events)
    kinds = Counter(e.kind for e in events)
    failures = [i for i, event in enumerate(events) if is_failure(event)]
    # A command can read several files. Count operations, and keep the step
    # indices separately so that one command still appears once in the timeline.
    if any('operations' not in e.metadata for e in events
           if e.kind in {'file_read', 'file_write', 'shell', 'tool_call'}):
        from .file_access import annotate_file_access
        annotate_file_access(events)
    from .evidence import collect, usage
    ledger = collect(events, set(failures))
    initial = set(failures)
    failures = sorted(initial | {c['end'] for c in ledger['calls'] if c['status']=='error'
                                       and c['index'] not in initial})
    read_counts, write_counts, reads = Counter(), Counter(), Counter()
    repeated_steps = set()
    for a in ledger['accesses']:
        if not a['counted']:
            continue
        path, i = a['path'], a['index']
        if a['mode'] == 'write':
            write_counts[path] += 1
            continue
        key = (events[i].session_id, path)
        reads[key] += 1
        read_counts[path] += 1
        if reads[key] > 1:
            repeated_steps.add(i)
    repeated_steps = sorted(repeated_steps)
    files = read_counts + write_counts
    repeated_reads = [(p, n) for (_, p), n in reads.items() if n > 1]
    reread_count = sum(n - 1 for _, n in repeated_reads)
    from .activity import activity, recovery, recovery_window
    ledger.update(activity(events, ledger), recoveries=recovery(events,ledger))
    ledger['recovery_window'] = recovery_window(events, ledger)
    token_usage, usage_rows = usage(events, ledger.get('replicas', {}))
    output_chars = sum(len(str(e.output)) for e in events)
    completed = [c for c in ledger['calls'] if c['status'] in ('ok','error')]
    failed_calls = [c for c in completed if c['status']=='error']
    success_ratio = 1 - len(failed_calls)/len(completed) if completed else None
    # Count the first failure once. Only subsequent identical consecutive failures
    # cost a retry deduction. No volume, reread or provider outage penalty.
    retry_count = len(ledger['retries'])
    incidents = len(failed_calls) - retry_count
    groups = len(completed) - retry_count
    cost = 60 * incidents / max(1, groups)
    stalls = 40 * retry_count / max(1, len(completed))
    score = round(100 - cost - stalls)
    ledger['recovery_counts'] = dict(Counter(r['state'] for r in ledger['recoveries']))
    ledger['score_parts'] = dict(incidents=incidents, groups=groups, retry_count=retry_count,
                                 failure_cost=round(cost,3), retry_cost=round(stalls,3),
                                 denominator=len(completed), evidence=[c['index'] for c in failed_calls])
    instructions = read_instructions(project_root)
    agents = [doc['stats'] for doc in instructions.documents]
    recommendations: list[dict[str, str]] = []
    if retry_count:
        recommendations.append({'severity': 'medium', 'title': '检查连续失败', 'detail': f'{retry_count} 次相同请求连续失败。先检查错误，再修改参数。'})
    if failures:
        recommendations.append({'severity': 'high', 'title': '优先修复失败步骤', 'detail': f'发现 {len(failures)} 个失败或错误信号。将失败原因作为下一轮上下文，避免盲目重复。'})
    if agents:
        largest = max(agents, key=lambda x: x['bytes'])
        if largest['lines'] > 120 or largest['bytes'] > 16000:
            recommendations.append({'severity': 'high', 'title': '瘦身 AGENTS.md', 'detail': f'{_short(largest["path"])} 有 {largest["lines"]} 行、{largest["bytes"]} bytes。把低频背景移到 docs，并保留可执行规则。'})
        else:
            recommendations.append({'severity': 'low', 'title': '保持规则聚焦', 'detail': '当前 AGENTS.md 体量在建议范围内。继续用可验证的命令和边界表达规则。'})
    # Declared tasks have their own verdict and evidence gaps. A shell command
    # or a file write is neither required nor sufficient to satisfy them.
    declared = any('evaluation' in event.metadata for event in events)
    if not declared and not write_counts and not kinds['shell']:
        recommendations.append({'severity': 'low', 'title': '补充效果证据', 'detail': '运行中未观察到 shell 或写入动作。若这是只读任务，可忽略，否则建议加入测试或产物验证。'})
    if not declared and not recommendations:
        recommendations.append({'severity': 'low', 'title': '证据完整', 'detail': '暂未发现明显的重复、失败或上下文膨胀信号。'})
    result = {
        'schema_version': 'agent-lens/0.1',
        'events': len(events), 'sessions': len({e.session_id for e in events}),
        'kinds': dict(kinds), **ledger,
        'files': [{'path': p, 'count': c, 'reads': read_counts[p], 'writes': write_counts[p]} for p,c in files.most_common()],
        'repeated_reads': [{'path': p, 'count': n} for p,n in sorted(repeated_reads, key=lambda x:-x[1])],
        'reread_count': reread_count, 'reread_indices': repeated_steps,
        'failures': len(failures), 'failure_indices': failures, 'success_ratio': round(success_ratio, 3) if completed else None, 'rationality_score': score,
        'tokens': sum(token_usage[k] for k in ('input_tokens','output_tokens','unsplit_tokens')),
        'token_usage': token_usage, 'usage_rows': usage_rows,
        'output_chars': output_chars, 'agents_md': agents, 'recommendations': recommendations,
        'rule_scan': 'partial' if instructions.partial else 'complete' if instructions.root else 'not_selected',
    }
    # A cohort can reuse a graph computed once from its trusted project snapshot.
    # Neither event paths nor metadata supply filenames for the scanner.
    from .dependencies import build_graph
    from .attribution import attribute
    graph = build_graph(instructions, dependency_files) if _rule_graph is None else _rule_graph
    result['rule_dependencies'] = graph
    result['attribution'] = attribute(events, result, graph, project=instructions)
    from .context import apply_call_exclusions, audit
    apply_call_exclusions(result)
    if include_context:
        result['context'] = audit(events, instructions, result)
        from .insights import insights
        result['context']['insights'] = insights(events, result)
        # Only the local rule view gets the cited lines. The model receives aliases instead.
        references = {(ref['file'], ref['line']) for finding in result['context']['findings']
                      for ref in finding['rules']}
        references.update((edge['source'], edge['line']) for edge in graph['edges']
                          if edge['relation'] == 'reference')
        for doc in instructions.documents:
            doc['stats']['references'] = [
                {'line': number, 'excerpt': line.strip()[:240]}
                for number, line in enumerate(doc['lines'], 1) if (doc['name'], number) in references]
            doc['stats']['relative'] = doc['name']
    return result


def compare(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    keys = ('rationality_score', 'events', 'tokens', 'failures', 'output_chars', 'tool_calls', 'reread_count', 'raw_records')
    delta = {k: after.get(k, 0) - before.get(k, 0) for k in keys}
    delta['score_delta'] = delta['rationality_score']
    delta['fewer_events'] = delta['events'] < 0
    before_agents = _agents_rollup(before)
    after_agents = _agents_rollup(after)
    agent_delta = {key: after_agents[key] - before_agents[key] for key in ('files', 'bytes', 'lines', 'headings', 'bullets', 'focus_score')}
    delta['agents_md'] = agent_delta
    result = {
        'before': before,
        'after': after,
        'delta': delta,
        'agents_md': {'before': before_agents, 'after': after_agents, 'delta': agent_delta,
                      'snapshots': _rule_changes(before, after)},
    }
    if all('insights' in s.get('context', {}) for s in (before, after)):
        from .verification import verify
        result['verification'] = verify(*(s['context']['insights']['baseline'] for s in (before, after)))
    return result


def _rule_changes(before, after):
    """Compare selected files, without inferring which rules the agent followed."""
    if any(s.get('rule_scan') != 'complete' for s in (before, after)):
        return {'state': 'unknown'}
    old, new = ({r['relative']: r['sha256'] for r in s['agents_md']} for s in (before, after))
    if not (old or new):
        return {'state': 'unknown'}
    edited = sum(old[k] != new[k] for k in old.keys() & new.keys())
    return dict(state='same' if old == new else 'changed', modified=edited,
                added=len(new.keys() - old.keys()), removed=len(old.keys() - new.keys()))


def _agents_rollup(summary: dict[str, Any]) -> dict[str, Any]:
    entries = summary.get('agents_md') or []
    return {
        'files': len(entries),
        'bytes': sum(int(item.get('bytes', 0) or 0) for item in entries),
        'lines': sum(int(item.get('lines', 0) or 0) for item in entries),
        'headings': sum(int(item.get('headings', 0) or 0) for item in entries),
        'bullets': sum(int(item.get('bullets', 0) or 0) for item in entries),
        'focus_score': round(sum(float(item.get('score', 0) or 0) for item in entries) / len(entries), 2) if entries else 0,
    }


def write_report(summary: dict[str, Any], path: str | Path) -> None:
    Path(path).write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')
