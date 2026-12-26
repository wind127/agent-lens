"""Local, text-free paired observations. No identification by display ID alone."""
from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from statistics import median

from . import __version__
from .accounting import METRICS, bi
from .boundaries import user_request
from .case_evidence import case_fingerprints, check_cases

DEFINITION = 'agent-lens/attributed-4'
CONDITIONS = {
    'goal': bi('Task goal', '任务目标'),
    'code_start': bi('Starting revision', '代码起点'),
    'model': bi('Execution model', '执行模型'),
    'permissions': bi('Tool permissions', '工具权限'),
    'cache_state': bi('Cache conditions', '缓存条件'),
    'task_scale': bi('Task size', '任务规模'),
}


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'),
                                     ensure_ascii=False).encode('utf8', 'replace')).hexdigest()


def _number(x):
    return type(x) in (int, float) and 0 <= x <= 1e18


def _recorded(value):
    """Matching placeholders cannot establish a shared experiment condition."""
    if isinstance(value, str):
        return value.strip().casefold() not in {
            '', 'unknown', 'n/a', 'redacted', '[redacted]', '<redacted>', '未知', '已脱敏'
        }
    if isinstance(value, (list, dict)):
        parts = value.values() if isinstance(value, dict) else value
        return bool(value) and all(_recorded(part) for part in parts)
    return value is not None


def _focus(card, index):
    code = card['code']
    metric = ('candidate_calls' if code in ('redundant_read', 'repeat_return') else
              'failed_calls' if code in ('execution_failure', 'failed_retry') else None)
    return dict(code=code, indices=card['indices'], metric=metric,
                target=index.get(card['indices'][0]) if metric and card['indices'] else None)


def baseline(events, summary, indices, metrics, cards, turn=''):
    rows = [events[i] for i in indices]
    selected = set(indices)
    by_condition = defaultdict(list)
    for e in rows:
        for field in CONDITIONS:
            value = e.metadata.get(field)
            if field == 'goal':
                value = e.metadata.get('task_goal') or (e.input if user_request(e) else None)
            if _recorded(value):
                by_condition[field].append(fingerprint(value))
    conditions = {}
    for key, values in by_condition.items():
        if key == 'goal' or len(set(values)) == 1:
            conditions[key] = fingerprint(values if key == 'goal' else values[0])
    checks = {}
    test_keys = {}
    observed = defaultdict(set)
    incomplete = set()
    for t in summary.get('tests', []):
        if t['index'] in selected:
            key = fingerprint((t['runner'], t.get('target')))
            test_keys[t['index']] = key
            prior = checks.get(key, {})
            largest = max(prior.get('required', 0), t.get('count') or 0)
            ids, problem = case_fingerprints(events[t['end']], t)
            # A later run may restore a subset, but cannot erase an unknown attempt.
            if ids is None:
                incomplete.add(key)
            else:
                observed[key].update(ids)
            if ids and (key in incomplete or len(ids) != len(observed[key])):
                ids, problem = None, 'invalid'
            checks[key] = dict(status=t['status'], count=t.get('count'), required=largest, steps=[t['index'], t['end']],
                               case_ids=ids, case_issue=problem, known=bool(t.get('target')))
    completions = [e.metadata['task_completed'] for e in rows if 'task_completed' in e.metadata]
    coverage = [e.metadata['coverage'] for e in rows if 'coverage' in e.metadata]
    # Keep a count per semantic target including targets without a current warning.
    # A missing file or test is not evidence of zero redundant work on that target.
    targets, index = {}, {}
    for a in summary['accesses']:
        if a['index'] not in selected or not a['counted'] or a['mode'] != 'read':
            continue
        key = fingerprint(('read', a['path'], a.get('interval')))
        index[a['index']] = key
        item = targets.setdefault(key, dict(count=0, unknown=False))
        item['count'] += int(bool(a.get('candidate')))
        item['unknown'] |= a['reason'] == 'unknown' or not events[a['end']].output
    for c in summary['calls']:
        i = c['index']
        if i in selected:
            key = test_keys.get(i) or fingerprint((c['name'], events[i].input, events[i].path))
            index.setdefault(i, key)
            item = targets.setdefault(key, dict(count=0, unknown=False))
            item['count'] += int(c['status']=='error')
            item['unknown'] |= c['status'] not in ('ok', 'error')
    content = [(e.ts, e.kind, e.input, e.tool, e.path, e.output) for e in rows]
    return dict(version=__version__, definition=DEFINITION, scope='turn' if turn else 'session', turn=turn,
                identity=fingerprint(sorted({e.session_id for e in rows})), log=fingerprint(content),
                single=len({e.session_id for e in rows}) == 1, conditions=conditions,
                unparsed=any(e.kind == 'unknown' and e.name == 'Unparsed line' for e in rows),
                outstanding=sum(1 for r in summary['recoveries'] if r['index'] in selected and r['state'] != 'recovered'),
                completed=all(x is True for x in completions) if completions else None,
                coverage=coverage[-1] if coverage and _number(coverage[-1]) and coverage[-1] <= 100 else None,
                checks=checks, issues={c['id']: _focus(c, index) for c in cards},
                targets=targets, evidence=metrics['evidence'], measured=metrics['coverage'],
                metrics={k: metrics[k] for k in METRICS if not k.startswith('savable_') and k!='duplicate_tokens'})


def _rows(before, after, mode):
    rows = []
    for key, (unit, label) in METRICS.items():
        if key.startswith('savable_') or key == 'duplicate_tokens':
            continue
        a, b = (s['metrics'].get(key) for s in (before, after))
        if not all(x is None or _number(x) for x in (a, b)):
            raise ValueError('Invalid metric')
        delta = None if a is None or b is None or mode=='reanalysis' else round(a-b, 10)
        percent = round(100*delta/a, 2) if a and delta is not None else None
        counts = [len(s['evidence'].get(key, [])) for s in (before, after)]
        desc = bi(f'Evidence steps {counts[0]} → {counts[1]}', f'证据步骤 {counts[0]} → {counts[1]}')
        if delta is None:
            desc = bi('Definitions differ or values missing', '口径不同或存在缺测')
        elif key in ('tool_ms','activity_ms'):
            text = ' → '.join(f"{n}/{s['metrics']['calls']}" for n,s in zip(counts,(before,after)))
            desc = bi('Timed calls ' + text, '已计时调用 ' + text)
            if any(n != s['metrics']['calls'] for n,s in zip(counts,(before,after))):
                delta = percent = None
                desc = bi('Incomplete timing ' + text, '计时不全 ' + text)
        rows.append(dict(id=key, unit=unit, label=label, before=a, after=b, delta=delta, percent=percent, coverage=desc))
    return rows


def verify(before, after, issue=None):
    """Check independent conditions and quality before interpreting a decrease."""
    reasons = []
    mode = 'rerun'
    if before['definition'] != after['definition'] or before['version'] != after['version']:
        mode = 'reanalysis'
        reasons.append(bi('Recompute both logs with this analyzer. Recognition changes are not savings.',
                          '请用本版重算两份日志，识别变化不能计为实际节省。'))
    elif before['log'] == after['log'] or before['identity'] == after['identity']:
        mode = 'same_log'
        reasons.append(bi('Same session or copied log. Choose an independent run.', '同一会话或镜像，请选择独立复测。'))
    if before['scope'] != after['scope'] or not all(x['single'] is True for x in (before, after)):
        reasons.append(bi('Select two single sessions or matching turns.', '请选择两个独立会话或对应的任务轮次。'))
    if before.get('unparsed') or after.get('unparsed'):
        reasons.append(bi('A log has unparsed records. Check the original export.',
                          '日志含无法解析的记录，请核对原始导出。'))
    for key, label in CONDITIONS.items():
        a,b = (s['conditions'].get(key) for s in (before,after))
        if not a or not b or a != b:
            reasons.append(bi(label['en'] + (' differs.' if a and b else ' missing.'),
                              label['zh'] + ('不同。' if a and b else '缺失。')))
    if not all(x['completed'] is True for x in (before, after)):
        reasons.append(bi('Both runs must record task completion.', '缺少两次任务均完成的证据。'))
    if after.get('outstanding'):
        reasons.append(bi('The rerun has failures without a confirmed recovery.', '复测仍有未确认恢复的失败调用。'))
    a,b = before['coverage'], after['coverage']
    if not (_number(a) and _number(b)) or b < a:
        reasons.append(bi('Coverage missing or lower.', '测试覆盖信息不完整或覆盖下降。'))
    checks = []
    required = before['checks']
    if not required or set(required) != set(after['checks']):
        reasons.append(bi('Required test targets missing or changed.', '必要测试目标缺失或发生变化。'))
    for i, key in enumerate(dict.fromkeys([*required, *after['checks']]), 1):
        old, new = (s['checks'].get(key, {}) for s in (before, after))
        n, m = old.get('count'), new.get('count')
        cases = check_cases(old, new)
        checks.append(dict(target='Test '+str(i)+' · '+key[:8], before=old.get('status','missing'),
                           after=new.get('status','missing'), before_count=n, after_count=m, cases=cases,
                           before_indices=old.get('steps',[]), after_indices=new.get('steps',[])))
        if not (old.get('known') and new.get('known') and old.get('status') == new.get('status') == 'ok'
                and _number(n) and _number(m) and 0 < n <= m
                and n >= old['required'] and m >= new['required']):
            reasons.append(bi(f'Test {i} missing, failed, reduced or unconfirmed.', f'测试 {i} 缺失、未通过、数量减少或无法核实。'))
        elif cases['state'] == 'changed':
            reasons.append(bi(f"Test {i} omitted {cases['removed']} baseline case(s).",
                              f"测试 {i} 缺少 {cases['removed']} 个基线用例。"))
        elif cases['state'] not in ('same', 'expanded'):
            reasons.append(bi(f'Test {i} lacks a reliable case list.', f'测试 {i} 缺少可核对的完整用例清单。'))
    rows = _rows(before, after, mode)
    metric = 'candidate_calls'
    if not issue:
        for ref in before['issues'].values():
            if ref['metric'] != metric:
                continue
            if any(s['targets'].get(ref['target'], {}).get('unknown', True) for s in (before,after)):
                reasons.append(bi('A baseline read target or complete return is missing.',
                                  '缺少基线对应的读取目标或完整返回。'))
                break
    if issue:
        focus = before['issues'][issue]
        metric = focus['metric']
        if metric:
            prior, current = (x['targets'].get(focus['target']) for x in (before, after))
            if not prior or not current or prior['unknown'] or current['unknown']:
                reasons.append(bi('The same operation or range cannot be checked.', '无法核对相同操作或读取范围。'))
            else:
                x,y = prior['count'], current['count']
                if not _number(x) or not _number(y):
                    raise ValueError
                rows.insert(0, dict(id='target', label=bi('Selected target · '+METRICS[metric][1]['en'],
                                  '所选目标 · '+METRICS[metric][1]['zh']), unit='call', before=x, after=y,
                                  delta=x-y if mode=='rerun' else None,
                                  percent=round(100*(x-y)/x, 2) if x and mode=='rerun' else None,
                                  coverage=bi('Same operation or range', '同一操作或范围')))
                metric = 'target'
        else:
            reasons.append(bi('This finding needs a manual evidence check.', '此提示需要人工核对，不能以数量下降判定有效。'))
    comparable = not reasons
    improved = any(r['id']==metric and r['delta'] is not None and r['delta']>0 for r in rows)
    if comparable and not improved:
        reasons.append(bi('No measured decrease in the target metric.', '所选指标没有可核实的下降。'))
    return dict(mode=mode, focus=metric, comparable=comparable, verified=comparable and improved,
                before_coverage=before['coverage'], after_coverage=after['coverage'],
                before_completed=before['completed'], after_completed=after['completed'],
                reasons=reasons, checks=checks, metrics=rows, before_turn=before['turn'], after_turn=after['turn'])


def cohort(before, after):
    pairs = [verify(a, b) for a, b in zip(before, after)]
    valid = [pair for pair in pairs if pair['comparable']]
    values = defaultdict(list)
    for pair in valid:
        for row in pair['metrics']:
            if row['delta'] is not None:
                values[row['id']].append(row['delta'])
    return dict(pairs=pairs, valid_pairs=len(valid), total_pairs=len(pairs),
                metrics=[dict(id=k, unit=METRICS[k][0], label=METRICS[k][1],
                              median=median(v), min=min(v), max=max(v), n=len(v)) for k,v in values.items()])
