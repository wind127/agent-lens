"""Evidence-first context review. Indices always point into the original replay."""
from __future__ import annotations

import json
import os
import posixpath
import re
from collections import Counter, defaultdict
from hashlib import sha256
from pathlib import Path
from typing import Iterable

from .context_text import CHECKS, wording
from .file_access import literal_exec_command
from .instructions import Instructions, instruction_findings
from .schema import Event

_CALLS = {'file_read', 'file_write', 'shell', 'tool_call', 'subagent'}
_PRIORITY = {'high': 0, 'medium': 1, 'positive': 2, 'info': 3}
_LIMIT = 50


def apply_call_exclusions(summary):
    """Keep the underlying duplicate bytes, but only flag reusable whole calls."""
    excluded = {c['index']: 'requested_review' if c['recheck'] else 'mixed_batch'
                for c in summary['attribution']['calls'] if not c['candidate']}
    for read in summary['accesses']:
        if read.get('candidate') and read['index'] in excluded:
            read['candidate'] = False
            read['tags'].append(excluded[read['index']])


def diagnose(events: Iterable[Event], project: str | Path | Instructions | None = None) -> dict:
    from .analyze import analyze
    return analyze(events, project, include_context=True)['context']


def _digest(value):
    # Used only for local equality checks. Neither values nor digests go to a model.
    if not isinstance(value, str):
        value = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'))
    return sha256(value.encode('utf-8', errors='replace')).digest()


def _command(event):
    if event.kind not in ('shell', 'tool_call'):
        return ''
    value = event.input
    if (isinstance(value, str) and (event.tool or event.name).lower() in ('exec', 'functions.exec')
            and ('exec_command' in value or 'load(' in value or event.source == 'codex')):
        return literal_exec_command(value)
    if isinstance(value, dict):
        value = value.get('CommandLine') or value.get('command') or value.get('cmd') or value.get('shell_command')
    if isinstance(value, list) and all(isinstance(s, str) for s in value):
        if len(value) >= 3 and value[-2].lower() in ('-c', '-lc', '-command'):
            return value[-1]
        return ' '.join(value)
    return value if isinstance(value, str) else ''


_SHELL_HEADER = re.compile(
    r'^(?:script completed[^\n]*\n(?:wall time:[^\n]*\n)?output:\s*\n)?'
    r'(?:(?:chunk id|wall time|original token count):[^\n]*\n)*'
    r'(?:process exited with code 0|exit code:\s*0)\s*\n'
    r'(?:(?:wall time|original token count):[^\n]*\n)*output:[ \t]*\r?\n?', re.I)


def _read_text(output, *, shell=False, depth=0):
    """Compare returned text, not variable command headers or generic acknowledgements."""
    if depth > 4:
        return None
    if isinstance(output, list):
        parts = [_read_text(part, shell=shell, depth=depth + 1) for part in output]
        return '\n'.join(parts) if parts and all(parts) else None
    if isinstance(output, dict):
        if (output.get('complete', True) is not True or output.get('truncated') or output.get('error')
                or output.get('status') in ('error', 'failed', 'failure', 'cancelled', 'canceled')):
            return None
        for key in ('stdout', 'output', 'content', 'text'):
            if key in output:
                return _read_text(output[key], shell=shell, depth=depth + 1)
        return None
    if not isinstance(output, str):
        return None
    if shell:
        if output.lstrip().startswith('{') and '"exit_code"' in output:
            try:
                envelope = json.loads(output)
            except (ValueError, RecursionError):
                envelope = None
            if isinstance(envelope, dict) and 'output' in envelope and 'exit_code' in envelope:
                return _read_text(envelope['output'], depth=depth + 1)
        output = _SHELL_HEADER.sub('', output, count=1)
    if output.strip().casefold() in ('', 'ok', 'done', 'success', 'process exited with code 0', 'exit code: 0'):
        return None
    return output


def _pairs(events):
    from .boundaries import correlate
    return correlate(events)[0]


def _sample(values, limit=6):
    if len(values) <= limit:
        return values
    return values[:limit // 2] + values[-(limit // 2):]


def _turn(events, turn, calls, tests, accesses, project, checks, emit, metrics, samples, session):
    """Use exactly the same eligible operations and runner outcomes as the ledger."""
    failed_tests, touched, verified = {}, {}, {}
    paths_seen, aliases, requests, last_read, last_edit = {}, {}, {}, {}, {}
    confirmed, unknown = {}, {}

    def finish_reads(path):
        if matching := confirmed.pop(path, []):
            emit('redundant_read', indices=matching, path=path, count=len(matching))
        uncertain = unknown.pop(path, [])
        if len(uncertain) >= 3:
            emit('unconfirmed_read', indices=uncertain, path=path, count=len(uncertain))

    for i in turn['indices']:
        if i not in calls:
            continue
        call, operation = events[i], calls[i]
        end = operation['end']
        failed = operation['status'] == 'error'
        paths = {a['path']: a for a in accesses[i] if a['mode'] == 'read'}
        writes = list(dict.fromkeys(a['path'] for a in accesses[i] if a['mode'] == 'write'))
        request = _digest([call.kind, call.tool or call.name, call.path, call.input])
        samples[i] = {
            'step': i + 1, 'session': session, 'type': 'test' if tests[i] else call.kind,
            'call': requests.setdefault(request, len(requests) + 1),
            'result': 'failed' if failed else 'ok' if operation['status'] == 'ok' else 'unknown',
            'read': [aliases.setdefault(p, len(aliases) + 1) for p in list(paths)[:4]],
            'write': [aliases.setdefault(p, len(aliases) + 1) for p in writes[:4]],
        }
        for test in tests[i]:
            target = test['target']
            if test['status'] == 'error' and target:
                failed_tests[target] = i, end, test['count']
            elif test['status'] == 'ok':
                verified[test['runner']] = i
                if target in failed_tests:
                    attempt, completed, count = failed_tests[target]
                    if count and (test['count'] or 0) < count:
                        continue
                    failed_tests.pop(target)
                    for path, (edit, done, read) in reversed(last_edit.items()):
                        if read is not None and completed < read < edit and done < i:
                            emit('verified_recovery', indices=[attempt, read, edit, i], path=path)
                            break
        for path, row in paths.items():
            paths_seen.setdefault(path, i)
            prior = last_read.get(path)
            last_read[path] = (i, end, request)
            if not prior or prior[0] != row['previous']:
                continue
            if row['candidate'] and row['reason'] == 'same_text':
                confirmed.setdefault(path, [prior[0]]).append(i)
                metrics['repeated_chars'] += row['duplicate_chars'] or 0
            elif row['reason'] == 'unknown' and not row['tags'] and request == prior[2]:
                if path in confirmed:
                    finish_reads(path)
                unknown.setdefault(path, [prior[0]]).append(i)
            else:
                finish_reads(path)
        for path in writes:
            finish_reads(path)
            read, read_end, _ = last_read.pop(path, (None, -1, None))
            last_edit[path] = (i, end, read if read_end < i else None)
            if (relative := project.relative(path)) is not None:
                touched[relative] = (i, end)
    for path in sorted(confirmed.keys() | unknown.keys()):
        finish_reads(path)
    if not turn['research'] and not turn['uncertain']:
        if len(turn['lead_paths'] or []) >= 12:
            emit('read_frontload', indices=turn['lead_indices'], count=len(turn['lead_paths']))
        elif turn['fragment'] and turn['lead_paths'] is None and len(paths_seen) >= 12:
            # Keep the historical info code for clients browsing partial logs,
            # but label it as an observation with no boundary or overhead claim.
            emit('read_frontload', indices=_sample(list(dict.fromkeys(paths_seen.values()))),
                 count=len(paths_seen), fragment=True)

    # Closest rule wins. A nested opt-out must not trigger a missing-test finding.
    gaps = {}
    for path, (i, end) in touched.items():
        directory = posixpath.dirname(path)
        covered = set()
        while True:
            for test, (negative, ref) in checks.get(directory, {}).items():
                if test in covered:
                    continue
                covered.add(test)
                if not negative and verified.get(test, -1) <= end:
                    gaps[ref['file'], ref['line']] = i, path, ref
            if not directory:
                break
            directory = posixpath.dirname(directory)
    for i, path, ref in gaps.values():
        emit('verification_gap', indices=[i], rules=[ref], path=path)


def audit(events: list[Event], project: Instructions, summary: dict) -> dict:
    groups = defaultdict(list)
    for i, event in enumerate(events):
        groups[event.session_id].append(i)
    metrics = {
        'sessions': len(groups), 'calls': summary['tool_calls'],
        'reads': sum(f['reads'] for f in summary['files']), 'writes': sum(f['writes'] for f in summary['files']),
        'paths': len(summary['files']), 'rereads': summary['reread_count'], 'repeated_chars': 0,
        'rule_files': len(project.documents), 'rule_bytes': sum(f['bytes'] for f in summary['agents_md']),
    }
    buckets, issues = defaultdict(list), Counter()
    total = 0

    def emit(code, *, indices=None, rules=None, path='', count=1, fragment=False):
        nonlocal total
        area, severity = CHECKS[code][:2]
        total += 1
        if severity in ('high', 'medium'):
            issues[area] += 1
        buckets[code].append({'code': code, 'area': area, 'severity': severity, 'count': count,
                              'indices': indices or [], 'rules': rules or [], 'path': path, 'fragment': fragment})

    checks = defaultdict(dict)
    expectations = instruction_findings(project, emit)
    for (scope, tool), expectation in expectations.items():
        checks[scope][tool] = expectation
    calls = {c['index']: c for c in summary['calls']}
    attempts = {}
    for previous, current in summary['repeated_failures']:
        group = attempts.pop(previous, [previous])
        group.append(current)
        attempts[current] = group
    for group in attempts.values():
        emit('failed_retry', indices=group, count=len(group))
    tests, accesses, samples = defaultdict(list), defaultdict(list), {}
    for test in summary['tests']:
        tests[test['index']].append(test)
    for access in summary['accesses']:
        if access['counted']:
            accesses[access['index']].append(access)
    for turn in summary['turns']:
        _turn(events, turn, calls, tests, accesses, project, checks, emit, metrics, samples, turn['branch'])
    # One retry storm should not hide every file and rule signal in either preview.
    categories = sorted(buckets, key=lambda code: _PRIORITY[CHECKS[code][1]])
    all_findings = [buckets[code][i] for i in range(max(map(len, buckets.values()), default=0))
                    for code in categories if i < len(buckets[code])]
    shown = all_findings[:_LIMIT]
    rule_ids = {doc['name']: i for i, doc in enumerate(project.documents, 1)}
    for n, item in enumerate(all_findings, 1):
        item['id'] = f'E{n}'
        item['text'] = wording('fragment_reads' if item['fragment'] else item['code'], item['count'])
        item['rule_ids'] = [f"R{rule_ids[ref['file']]}:{ref['line']}" for ref in item['rules']]
    # Keep all cited operations locally. The advisor separately budgets the outgoing prompt.
    keys = _sample(sorted(samples), 16)
    for item in all_findings:
        keys.extend(item['indices'])
    keys.extend(summary['failure_indices'])
    for pair in summary['retries']:
        keys.extend(pair)
    for row in summary['recoveries']:
        keys.extend(row[k] for k in ('index', 'fix', 'verification') if k in row)
    # Read operations in a rule's subtree provide context, not proof of causation.
    broad = {}
    for item in all_findings:
        if item['code'] == 'broad_rule':
            scope = posixpath.dirname(item['rules'][0]['file'])
            broad[scope.casefold() if os.name == 'nt' else scope] = item
    if broad:
        for index, event in enumerate(events):
            for path in event.metadata.get('read_paths', []):
                relative = project.relative(path)
                if relative is None:
                    continue
                directory = posixpath.dirname(relative)
                while True:
                    if directory in broad and index in samples:
                        refs = broad[directory]['indices']
                        if len(refs) < 4 and index not in refs:
                            refs.append(index)
                            keys.append(index)
                    if not directory:
                        break
                    directory = posixpath.dirname(directory)
    span = [samples[i] for i in sorted(set(keys)) if i in samples]
    return {
        'schema': 'agent-lens/context/1', 'metrics': metrics,
        'project': project.root.name if project.root else '', 'partial': project.partial,
        'session_status': ('insufficient' if not metrics['calls'] else 'review'
                           if issues['chain'] or issues['files'] else 'clear'),
        'project_status': ('not_selected' if not project.root else 'review' if issues['rules'] else
                           'partial' if project.partial else 'missing' if not project.documents else 'clear'),
        'issues': sum(issues.values()), 'issue_counts': dict(issues),
        'findings': shown, 'all_findings': all_findings, 'omitted': total - len(shown), 'chain': span,
    }
