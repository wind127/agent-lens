from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Iterable

from .schema import Event


def _short(path: str) -> str:
    return path.replace('\\', '/').split('/')[-1] if path else ''


def _read_agents(root: str | Path | None) -> list[dict[str, Any]]:
    if not root:
        return []
    root = Path(root)
    if root.is_file():
        candidates = [root] if root.name.lower() == 'agents.md' else []
    else:
        try:
            candidates = list(root.rglob('AGENTS.md')) + list(root.rglob('agents.md'))
        except OSError:
            candidates = []
    out = []
    seen = set()
    for path in candidates:
        key = str(path.resolve())
        if key in seen:
            continue
        seen.add(key)
        try:
            text = path.read_text(encoding='utf-8', errors='replace')
            lines = text.splitlines()
            headings = sum(1 for line in lines if re.match(r'^#{1,6}\s+', line))
            bullets = sum(1 for line in lines if re.match(r'^\s*[-*+]\s+', line))
            out.append({
                'path': str(path), 'bytes': path.stat().st_size, 'lines': len(lines),
                'headings': headings, 'bullets': bullets,
                'score': max(0, min(100, 100 - max(0, len(lines)-80) * 0.35 - max(0, path.stat().st_size-12000) / 400)),
            })
        except OSError:
            pass
    return out


def _event_text(e: Event) -> str:
    pieces = [e.name, e.tool, str(e.input), str(e.output), e.path]
    return ' '.join(pieces).lower()


def _failure_signal(value: Any) -> bool:
    if isinstance(value, dict):
        if value.get('is_error') is True or value.get('isError') is True:
            return True
        for key in ('error', 'exception', 'stderr'):
            candidate = value.get(key)
            if candidate not in (None, '', False, [], {}):
                return True
        return any(_failure_signal(item) for key, item in value.items() if key not in {'is_error', 'isError'})
    if isinstance(value, list):
        return any(_failure_signal(item) for item in value)
    if isinstance(value, str):
        return bool(re.search(r'\b(error|failed|failure|exception|traceback)\b', value.lower()))
    return False


def analyze(events: Iterable[Event], project_root: str | Path | None = None) -> dict[str, Any]:
    events = list(events)
    tools = Counter(e.tool or e.name for e in events if e.kind in {'tool_call','file_read','file_write','shell','subagent'} and (e.tool or e.name))
    files = Counter(e.path for e in events if e.path)
    kinds = Counter(e.kind for e in events)
    failures = [e for e in events if e.kind == 'error' or str(e.status).lower() in {'error','failed','failure'} or _failure_signal(e.input) or _failure_signal(e.output)]
    reads = [e for e in events if e.kind == 'file_read']
    writes = [e for e in events if e.kind == 'file_write']
    shells = [e for e in events if e.kind == 'shell']
    read_counts = Counter(e.path for e in reads if e.path)
    repeated_reads = [(p, n) for p, n in read_counts.items() if n > 1]
    repeated_tools = [(name, n) for name, n in tools.items() if n >= 3]
    total_tokens = sum(e.tokens_in + e.tokens_out for e in events)
    output_chars = sum(len(str(e.output)) for e in events)
    success_ratio = 1 if not failures else max(0, 1 - len(failures) / max(1, len(events)))
    duplicate_penalty = min(22, sum(n - 1 for _, n in repeated_reads) * 2.5)
    retry_penalty = min(18, sum(n - 2 for _, n in repeated_tools) * 1.5)
    score = round(max(0, min(100, 100 * success_ratio - duplicate_penalty - retry_penalty)))
    agents = _read_agents(project_root)
    recommendations: list[dict[str, str]] = []
    if repeated_reads:
        p, n = sorted(repeated_reads, key=lambda x: -x[1])[0]
        recommendations.append({'severity': 'medium', 'title': '合并重复读取', 'detail': f'{_short(p)} 在本次运行中被读取 {n} 次。可把稳定事实提炼进更短的项目索引或缓存。'})
    if repeated_tools:
        name, n = sorted(repeated_tools, key=lambda x: -x[1])[0]
        recommendations.append({'severity': 'medium', 'title': '检查重试环', 'detail': f'{name} 出现 {n} 次。先确认前一次结果是否已足够，再决定是否再次调用。'})
    if failures:
        recommendations.append({'severity': 'high', 'title': '优先修复失败步骤', 'detail': f'发现 {len(failures)} 个失败或错误信号。将失败原因作为下一轮上下文，避免盲目重复。'})
    if agents:
        largest = max(agents, key=lambda x: x['bytes'])
        if largest['lines'] > 120 or largest['bytes'] > 16000:
            recommendations.append({'severity': 'high', 'title': '瘦身 AGENTS.md', 'detail': f'{_short(largest["path"])} 有 {largest["lines"]} 行、{largest["bytes"]} bytes。把低频背景移到 docs，并保留可执行规则。'})
        else:
            recommendations.append({'severity': 'low', 'title': '保持规则聚焦', 'detail': '当前 AGENTS.md 体量在建议范围内。继续用可验证的命令和边界表达规则。'})
    if not any(e.kind in {'shell','file_write'} for e in events):
        recommendations.append({'severity': 'low', 'title': '补充效果证据', 'detail': '运行中未观察到 shell 或写入动作。若这是只读任务，可忽略，否则建议加入测试或产物验证。'})
    if not recommendations:
        recommendations.append({'severity': 'low', 'title': '证据完整', 'detail': '暂未发现明显的重复、失败或上下文膨胀信号。'})
    return {
        'schema_version': 'agent-lens/0.1',
        'events': len(events), 'sessions': len({e.session_id for e in events}),
        'kinds': dict(kinds), 'tools': [{'name': n or 'unknown', 'count': c} for n,c in tools.most_common()],
        'files': [{'path': p, 'count': c, 'reads': sum(1 for e in reads if e.path == p), 'writes': sum(1 for e in writes if e.path == p)} for p,c in files.most_common()],
        'repeated_reads': [{'path': p, 'count': n} for p,n in sorted(repeated_reads, key=lambda x:-x[1])],
        'failures': len(failures), 'success_ratio': round(success_ratio, 3), 'rationality_score': score,
        'tokens': total_tokens, 'output_chars': output_chars, 'agents_md': agents, 'recommendations': recommendations,
    }


def compare(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    keys = ('rationality_score', 'events', 'tokens', 'failures', 'output_chars')
    delta = {k: after.get(k, 0) - before.get(k, 0) for k in keys}
    delta['score_delta'] = delta['rationality_score']
    delta['fewer_events'] = delta['events'] < 0
    before_agents = _agents_rollup(before)
    after_agents = _agents_rollup(after)
    agent_delta = {key: after_agents[key] - before_agents[key] for key in ('files', 'bytes', 'lines', 'headings', 'bullets', 'focus_score')}
    delta['agents_md'] = agent_delta
    return {
        'before': before,
        'after': after,
        'delta': delta,
        'agents_md': {'before': before_agents, 'after': after_agents, 'delta': agent_delta},
    }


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


