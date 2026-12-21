"""Evidence-first context review. Indices always point into the original replay."""
from __future__ import annotations

import json
import os
import posixpath
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Iterable

from .context_text import CHECKS, wording
from .file_access import literal_exec_command
from .instructions import Instructions, instruction_findings, runner
from .schema import Event, execution_failed

_CALLS = {'file_read', 'file_write', 'shell', 'tool_call', 'subagent'}
_SUCCESS = {'ok', 'success', 'completed', 'succeeded', 'done'}
_PRIORITY = {'high': 0, 'medium': 1, 'positive': 2, 'info': 3}
_LIMIT = 50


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
            and 'exec_command' in value):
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
    pending, results = {}, {}
    for i, event in enumerate(events):
        key = event.session_id, event.parent_id
        if event.kind in _CALLS and event.parent_id:
            pending[key] = i
        elif event.kind in ('tool_result', 'error') and event.parent_id and key in pending:
            results[pending[key]] = i
            if not event.metadata.get('launch'):
                pending.pop(key)
    return results


def _sample(values, limit=6):
    if len(values) <= limit:
        return values
    return values[:limit // 2] + values[-(limit // 2):]


@dataclass
class Read:
    end: int
    request: bytes
    response: bytes | None
    indices: list[int]
    chars: int = 0


def _session(events, indices, pairs, failures, project, checks, emit, metrics, samples, session):
    reads, retries, failed_tests, touched, verified = {}, {}, {}, {}, {}
    lead, aliases, requests = {}, {}, {}
    exploring = True
    last_failure = -1
    last_read, last_edit = {}, {}

    def finish_reads(item, path):
        if item and len(item.indices) >= (2 if item.response else 3):
            code = 'redundant_read' if item.response else 'unconfirmed_read'
            emit(code, indices=_sample(item.indices), path=path, count=len(item.indices))
            metrics['repeated_chars'] += item.chars

    def finish_attempts(attempts):
        if len(attempts) >= 2:
            emit('failed_retry', indices=_sample(attempts), count=len(attempts))

    def reset(*, turn=False):
        nonlocal exploring
        for attempts, _ in retries.values():
            finish_attempts(attempts)
        retries.clear()
        if turn:
            if len(lead) >= 12:
                emit('read_frontload', indices=_sample(list(dict.fromkeys(lead.values()))), count=len(lead))
            lead.clear()
            exploring = True
            for path, item in reads.items():
                finish_reads(item, path)
            reads.clear()
            failed_tests.clear()
            last_read.clear()
            last_edit.clear()

    for i in indices:
        call = events[i]
        if call.kind == 'prompt' or call.metadata.get('record_role') == 'compacted':
            reset(turn=True)
            continue
        if call.kind not in _CALLS:
            if i in failures:
                last_failure = i
            continue
        end = pairs.get(i, i)
        result = events[end]
        failed = i in failures or end in failures
        output = result.output
        if result.metadata.get('antigravity_type') == 'GENERIC':
            from .antigravity import body
            output = body(output)
            if 'Showing binary file' in output[:160] or 'truncated' in str(result.output)[:160]:
                output = ''
        ok = not failed and (result.status.casefold() in _SUCCESS or execution_failed(output) is False)
        command = _command(call)
        test = runner(command)
        paths = list(dict.fromkeys(call.metadata.get('read_paths', [])))
        writes = list(dict.fromkeys(call.metadata.get('write_paths', [])))
        request = _digest([call.kind, call.tool or call.name, call.path, call.input])
        # Record aliases alone retain the ordering and identity of repeated operations.
        samples[i] = {
            'step': i + 1, 'session': session, 'type': 'test' if test else call.kind,
            'call': requests.setdefault(request, len(requests) + 1),
            'result': 'failed' if failed else 'ok' if ok else 'unknown',
            'read': [aliases.setdefault(p, len(aliases) + 1) for p in paths[:4]],
            'write': [aliases.setdefault(p, len(aliases) + 1) for p in writes[:4]],
        }
        if test or writes:
            exploring = False
        if failed:
            last_failure = i
            if call.input or call.path or command:
                attempts, previous_end = retries.get(request, ([], -1))
                if previous_end < i:
                    attempts.append(i)
                retries[request] = (attempts, end)
            if test:
                failed_tests[request] = i, end
            continue
        if request in retries:
            finish_attempts(retries.pop(request)[0])
        if test and ok:
            verified[test] = i
            if request in failed_tests:
                attempt, completed = failed_tests.pop(request)
                for path, (edit, done, read) in reversed(last_edit.items()):
                    if read is not None and completed < read < edit and done < i:
                        emit('verified_recovery', indices=[attempt, read, edit, i], path=path)
                        break
        if writes:
            reset()
        for path in paths:
            if exploring:
                lead.setdefault(path, i)
            previous = reads.get(path)
            last_read[path] = (i, end)
            # A multi-file result cannot be attributed to just one file.
            content = _read_text(output, shell=call.kind in ('shell', 'tool_call')) if len(paths) == 1 else None
            response = _digest(content) if content else None
            same = (previous and previous.end < i and previous.end >= last_failure
                    and previous.request == request and previous.response == response)
            if same:
                previous.indices.append(i)
                previous.end = end
                if content:
                    previous.chars += len(content)
            else:
                finish_reads(previous, path)
                reads[path] = Read(end, request, response, [i])
        for path in writes:
            finish_reads(reads.pop(path, None), path)
            read, read_end = last_read.pop(path, (None, -1))
            last_edit[path] = (i, end, read if read_end < i else None)
            if (relative := project.relative(path)) is not None:
                touched[relative] = (i, end)
    reset(turn=True)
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
        'sessions': len(groups), 'calls': sum(summary['kinds'].get(k, 0) for k in _CALLS),
        'reads': sum(f['reads'] for f in summary['files']), 'writes': sum(f['writes'] for f in summary['files']),
        'paths': len(summary['files']), 'rereads': summary['reread_count'], 'repeated_chars': 0,
        'rule_files': len(project.documents), 'rule_bytes': sum(f['bytes'] for f in summary['agents_md']),
    }
    buckets, issues = defaultdict(list), Counter()
    total = 0

    def emit(code, *, indices=None, rules=None, path='', count=1):
        nonlocal total
        area, severity = CHECKS[code][:2]
        total += 1
        if severity in ('high', 'medium'):
            issues[area] += 1
        if len(buckets[code]) < _LIMIT:
            buckets[code].append({'code': code, 'area': area, 'severity': severity, 'count': count,
                                  'indices': indices or [], 'rules': rules or [], 'path': path})

    checks = defaultdict(dict)
    expectations = instruction_findings(project, emit)
    for (scope, tool), expectation in expectations.items():
        checks[scope][tool] = expectation
    pairs, failures, samples = _pairs(events), set(summary['failure_indices']), {}
    for n, indices in enumerate(groups.values(), 1):
        _session(events, indices, pairs, failures, project, checks, emit, metrics, samples, n)
    # One retry storm should not hide every file and rule signal in either preview.
    categories = sorted(buckets, key=lambda code: _PRIORITY[CHECKS[code][1]])
    shown = [buckets[code][i] for i in range(_LIMIT) for code in categories if i < len(buckets[code])][:_LIMIT]
    rule_ids = {doc['name']: i for i, doc in enumerate(project.documents, 1)}
    for n, item in enumerate(shown, 1):
        item['id'] = f'E{n}'
        item['text'] = wording(item['code'], item['count'])
        item['rule_ids'] = [f"R{rule_ids[ref['file']]}:{ref['line']}" for ref in item['rules']]
    # Keep the actual evidence and context around it within a bounded model prompt.
    keys = _sample(sorted(samples), 16)
    for item in shown:
        keys.extend(item['indices'])
    # Read operations in a rule's subtree provide context, not proof of causation.
    broad = {}
    for item in shown:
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
        'findings': shown, 'omitted': total - len(shown), 'chain': span,
    }
