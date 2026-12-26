"""Explicit cohorts only. Files, commands, project names and session IDs stay local."""
from __future__ import annotations

import hashlib
import json
from collections import Counter, defaultdict

from .analyze import analyze
from .context import _command
from .instructions import read_instructions
from .pairing import align
from .verification import cohort


def _identity(events):
    ids = {e.session_id for e in events}
    if not events or len(ids) != 1:
        raise ValueError('Select one nonempty session per file.')
    # A copied export under a new filename is not a new observation.
    content = [(e.kind, e.ts, e.tool, e.input, e.path, e.output) for e in events]
    digest = hashlib.sha256(json.dumps(content, sort_keys=True, ensure_ascii=False).encode()).digest()
    sid = ids.pop()
    if sid in ('transcript','transcript_full') and events[0].source=='antigravity':
        # Browser file pickers omit parent directories. Do not count the full
        # transcript and its simplified mirror as different sessions.
        sid = ('export',events[0].ts)
    return (events[0].source, sid),digest


def _group(events, scan):
    summary = analyze(events, scan, include_context=True)
    if not summary['tool_calls']:
        raise ValueError('One selected session contains no tool calls.')
    signals = defaultdict(list)
    checks = {t['target']: t['status'] for t in summary['tests'] if t['target']}
    for start,end in summary['repeated_failures']:
        event = events[start]
        key = _command(event) or json.dumps(event.input,sort_keys=True)
        signals['failed_retry',event.tool or event.kind,key].extend([start,end])
    # Only compare equal requests with equal returns inside one uninterrupted
    # turn. Never group all reads of the same filename or a binary placeholder.
    for finding in summary['context']['all_findings']:
        if finding['code'] != 'redundant_read':
            continue
        path = scan.relative(finding['path'])
        if path:
            signals['redundant_read',path,''].extend(finding['indices'])
    metrics = Counter(sessions=1, calls=summary['tool_calls'], failures=summary['failures'],
                      retries=len(summary['repeated_failures']), reads=sum(f['reads'] for f in summary['files']),
                      same_text=sum(a['reason']=='same_text' for a in summary['accesses']),
                      verified=sum(x=='ok' for x in checks.values()), omitted=summary['context']['omitted'])
    return metrics,signals,checks,summary['context']['insights']['baseline']


def _rule(code, name):
    if code=='failed_retry':
        return {'en':f'When {name} fails, inspect the exit code and first error. Change the failing condition before retrying once. Record the verification result.',
                'zh':f'{name} 失败后先核对退出码和首个错误，修正失败条件后再重试一次，并记录复验结果。'}
    return {'en':f'Reuse the last result for {name} within a turn. Read only missing ranges. Recheck after edits, compaction or uncertain freshness.',
            'zh':f'同一轮内复用 {name} 已返回的片段，只补读缺失范围。编辑、压缩上下文或版本不确定时重新核对。'}


def review_series(before, after, project, after_project=None, *, pair_plan=None):
    if len(before) < 2:
        raise ValueError('Select at least two distinct baseline sessions.')
    after = align(before, after, pair_plan)
    complete = bool(after) and all(trace is not None for trace in after)
    scans = [read_instructions(project), read_instructions(after_project or project)]
    if not all(scan.root for scan in scans):
        raise ValueError('Choose the trusted project for this comparison.')
    ids, hashes, stats, datasets = set(), set(), [], []
    baselines = []
    for traces, scan in zip((before,after),scans):
        dataset = []
        baselines.append([])
        total = Counter()
        for events in traces:
            if events is None:
                baselines[-1].append(None)
                dataset.append(({}, {}))
                continue
            sid, fingerprint = _identity(events)
            if sid in ids or fingerprint in hashes:
                raise ValueError('Duplicate session or export. Select distinct runs, not mirrors.')
            ids.add(sid)
            hashes.add(fingerprint)
            metrics, signals, checks, snapshot = _group(events, scan)
            baselines[-1].append(snapshot)
            total.update(metrics)
            dataset.append((signals,checks))
        stats.append(dict(total))
        datasets.append(dataset)
    groups, findings = [], []
    candidates = Counter(k for signals,_ in datasets[0] for k in signals)
    for key,n in candidates.most_common():
        if n<2:
            continue
        code,name,_ = key
        refs = [dict(session=i,indices=sorted(set(signals[key]))) for i,(signals,_) in enumerate(datasets[0],1) if key in signals]
        uid = 'E'+str(len(groups)+1)
        groups.append(dict(id=uid,code=code,target=name,evidence=refs,rule=_rule(code,name),
                           counterexamples=[i for i,(signals,_) in enumerate(datasets[0],1) if key not in signals],
                           verify={'en':'Compare the same task and test coverage in independent sessions.',
                                   'zh':'在独立会话中复做同一任务，核对相同测试和覆盖范围。'},
                           after_sessions=sum(key in signals for signals,_ in datasets[1]) if complete else None))
        findings.append(dict(id=uid,code=code,count=n,indices=[],rule_ids=[],sessions=[r['session'] for r in refs]))
    paired = []
    verification = cohort(*baselines)
    for idx,((_,old),(_,new)) in enumerate(zip(*datasets),1):
        passed = {k for k,v in old.items() if v=='ok'}
        matched = bool(passed) and all(new.get(k)=='ok' for k in passed) and all(v=='ok' for v in new.values())
        paired.append(dict(pair=idx, checks=len(passed), matched=matched,
                           verified=verification['pairs'][idx-1]['verified']))
    matched = sum(x['matched'] for x in paired)
    evaluation = dict(before=stats[0],after=stats[1] or None,
                      delta={k:stats[1][k]-v for k,v in stats[0].items()} if complete else None,
                      pairs=paired, verification=verification, matched_checks=matched,
                      comparable=verification['valid_pairs']==len(before),
                      rules=[dict(files=len(scan.documents),lines=sum(d['stats']['lines'] for d in scan.documents))
                             for scan in scans] if after_project else None)
    review = dict(metrics={**stats[0], 'rule_files':len(scans[0].documents)}, project_status='selected',
                  session_status='cohort', partial=any(s.partial for s in scans), chain=[], findings=findings,
                  omitted=stats[0]['omitted'], cohort=dict(sessions=len(before),matched=matched,delta=evaluation['delta']))
    return dict(groups=groups,evaluation=evaluation,review=review)
