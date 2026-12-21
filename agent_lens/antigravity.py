"""Correlate Antigravity CLI envelopes without interpreting program output as status."""
from __future__ import annotations

import re
from collections import defaultdict

from .replay import _timestamp_ms as ms

_TASK = re.compile(r'(?:^|\[Message\] timestamp=(\S+) sender=(\S+) [^\n]*?content=)'
                   r'Task id "([^"\n]+)" (finished|was cancell?ed) with result:\s*')
_HEADER = re.compile(r'^(?:Created At: (\S+)\r?\n)?(?:Completed At: (\S+)\r?\n)?')
_TRUNC = re.compile(r"^The tool's output was truncated [^\n]*\n\s*Here is a preview with the middle of the output truncated:\s*")
_COMMAND = re.compile(r'^(?:Duration: [^\n]+\n)?Command exited with code (-?\d+)\.(?:\s|$)')
_SHAPES = {
    'read_file': r'(?:Showing (?:lines|binary|pages)|Partial read)',
    'edit_file': r'(?:Made \d+ replacement|Applied \d+ edits?)',
    'write_file': r'Created file\.',
    'manage_task': r'Task(?:: | ")',
    'update_steps': r'OK\s*$',
    'run_command': r'(?:Command exited with code|Tool is running as a background task)',
}


def body(text):
    return _TRUNC.sub('', _HEADER.sub('', str(text), count=1), count=1)


def envelope(raw, event):
    """Parse only the header. Never search a transcript body for exit codes."""
    m = event.metadata
    if raw.get("media"):
        m["media"] = True
    text = str(event.output)
    header = _HEADER.match(text)
    start, end = header.groups()
    status = str(raw.get('status', '')).lower()
    if raw.get('type') == 'SYSTEM_MESSAGE':
        task = _TASK.search(text)
        if not task or task[2] and task[2] != task[3]:
            return
        event.kind, event.name = 'tool_result', 'Task notification'
        event.parent_id = ''
        m.update(task_id=task[3], notification=True)
        if task[4] != 'finished':
            status = 'cancelled'
        end, text = task[1], text[task.end():]
    preview = body(text)
    launch = re.match(r'Tool is running as a background task with task id: (\S+)', preview)
    if launch:
        m.update(task_id=launch[1], launch=True)
    if ms(start) is not None:
        m['started_at'] = start
    if ms(end) is not None:
        m['completed_at'] = end
    m['shape'] = raw.get('tool_name') or next((k for k, pat in _SHAPES.items() if re.match(pat, preview)), '')
    code = raw.get('exit_code', raw.get('exitCode'))
    if re.fullmatch(r'-?\d{1,10}', str(code)):
        m['exit_code'] = int(code)
    if status in ('cancelled', 'canceled') or raw.get('cancelled'):
        event.status = 'cancelled'
    elif raw.get('is_error') or raw.get('isError') or raw.get('error') or m.get('exit_code') or status in ('failed','error','failure'):
        event.status = 'error'
    elif launch:
        event.status = 'running'
    elif 'exit_code' in m or status in ('success','ok','succeeded') or (m['shape'] and m['shape'] != 'run_command'):
        event.status = 'ok'
    else:
        event.status = 'unknown'


def _pair(call, result, basis):
    m = result.metadata
    result.parent_id = call.parent_id
    m.update(match_basis=basis, call_index=call.metadata['raw_index'])
    if call.kind == 'shell' and 'exit_code' not in m:
        text = str(result.output)
        if m.get('notification'):
            text = text[_TASK.search(text).end():]
        match = _COMMAND.match(body(text))
        if match and (m.get('started_at') or m.get('notification') or match.start() == 0 and text.startswith('Command exited')):
            m['exit_code'] = int(match[1])
            if result.status not in ('error', 'cancelled'):
                result.status = 'error' if m['exit_code'] else 'ok'
    if not m.get('notification'):
        call.metadata.update(planned_at=call.ts, time_basis='plan')
        if m.get('started_at'):
            call.ts = m['started_at']
            call.metadata['time_basis'] = 'Created At'
    end = m.get('completed_at')
    if end and (ms(call.ts) is None or ms(end) >= ms(call.ts)):
        result.ts = end
        m['time_basis'] = 'notification' if m.get('notification') else 'Completed At'
        if call.metadata.get('time_basis') == 'Created At':
            result.duration_ms = ms(end) - ms(call.ts)
            m['measured'] = True
    else:
        m['time_basis'] = 'record'
        if ms(call.ts) is not None and (ms(result.ts) or 0) < ms(call.ts):
            result.ts = call.ts
            m['time_basis'] = 'lower_bound'


def _batch(calls, results):
    # Without IDs, ordered matching requires a complete, compatible frame.
    # A unique shape may still resolve one operand in a partial frame.
    def fits(c, r):
        m = r.metadata
        start = ms(m.get('started_at') or r.ts)
        return (not m.get('shape') or c.tool.lower() == m['shape']) and (
            start is None or ms(c.ts) is None or start >= ms(c.ts))

    ordered = len(calls) == len(results) and all(fits(c, r) for c,r in zip(calls, results))
    times = [ms(r.metadata.get('started_at')) for r in results if r.metadata.get('started_at')]
    if ordered and times == sorted(times) and (len(calls) == 1 or all(r.metadata.get('shape') and r.metadata.get('started_at') for r in results)):
        for c, r in zip(calls, results):
            _pair(c, r, 'batch_order')
        return
    for r in results:
        possible = [c for c in calls if fits(c,r)]
        if len(possible) == 1 and sum(fits(possible[0], other) for other in results) == 1:
            _pair(possible[0], r, 'unique_shape')


def correlate(events):
    sessions = defaultdict(list)
    for e in events:
        if e.source == 'antigravity':
            sessions[e.session_id].append(e)
    for rows in sessions.values():
        calls, explicit, frames = defaultdict(list), defaultdict(list), defaultdict(lambda: [[], []])
        batch = None
        for e in rows:
            m = e.metadata
            role = m.get('antigravity_type')
            if role in ('USER_INPUT', 'CHECKPOINT', 'PLANNER_RESPONSE'):
                batch = m['raw_index']
            if m.get('record_role') == 'tool_call':
                calls[e.parent_id].append(e)
                frames[batch][0].append(e)
            if role == 'GENERIC':
                if e.parent_id:
                    explicit[e.parent_id].append(e)
                    e.parent_id = ''
                else:
                    frames[batch][1].append(e)
        used = set()
        for key, group in explicit.items():
            if len(calls[key]) == len(group) == 1:
                _pair(calls[key][0], group[0], 'id')
                used.add(key)
        for invocations, results in frames.values():
            _batch([c for c in invocations if c.parent_id not in used and len(calls[c.parent_id]) == 1], results)
        tasks = defaultdict(list)
        for e in rows:
            m = e.metadata
            if m.get('launch') and e.parent_id:
                tasks[m['task_id']].append(calls[e.parent_id][0])
        for e in rows:
            if e.metadata.get('notification'):
                group = tasks[e.metadata['task_id']]
                if len(group) == 1 and (ms(e.ts) or 0) >= (ms(group[0].ts) or 0):
                    _pair(group.pop(), e, 'task_id')
    # Preserve source ordinals. Completion can occur after a later invocation.
    if any(e.metadata.get('started_at') for e in events) and all(ms(e.ts) is not None for e in events):
        events.sort(key=lambda e: ms(e.ts))


def usage_record(raw, head, seen, index):
    from .schema import _first, _number, _token_counts

    role = head.metadata.get("antigravity_type")
    if role in ("CHECKPOINT", "PLANNER_RESPONSE"):
        usage = raw["usage"] if isinstance(raw.get("usage"), dict) else raw
        uid = _first(raw, "response_id", "step_index", default=index)
        key = (head.session_id, role, str(uid))
        prior = seen.setdefault(key, {})
        for name, value in zip(("tokens_in", "tokens_out"), _token_counts(raw)):
            setattr(head, name, max(0, value - prior.get(name, 0)))
            prior[name] = max(prior.get(name, 0), value)
        for name in ("cache_read_tokens", "cache_write_tokens"):
            if usage.get(name) is not None:
                value = _number(usage[name])
                head.metadata[name] = max(0, value - prior.get(name, 0))
                prior[name] = max(prior.get(name, 0), value)
        head.metadata["usage_role"] = role
        head.metadata["usage_missing"] = [k for k in ("input_tokens","output_tokens","cache_read_tokens") if usage.get(k) is None]
    if head.source == "claude_code" and isinstance(raw.get("message"),dict):
        msg = raw["message"]
        usage = msg.get("usage")
        if isinstance(usage, dict):
            key = (head.session_id, "claude", str(msg.get("id") or raw.get("requestId") or index))
            prior = seen.setdefault(key, {})
            for field, name in (("cache_read_input_tokens","cache_read_tokens"), ("cache_creation_input_tokens","cache_write_tokens")):
                if field in usage and field not in prior:
                    head.metadata[name] = prior[field] = _number(usage[field])


def verify_media(path, events, directory):
    """Opt-in, local file input only. Never open a path supplied by a record."""
    from hashlib import sha256
    from pathlib import Path
    import json

    root = Path(directory).resolve(strict=True)
    if root.name != '.tempmediaStorage' or root.parent.name != path.parents[2].name:
        raise ValueError('Select the session media directory for this transcript.')
    evidence = {e.metadata.get('raw_index'): e for e in events if e.metadata.get('media')}
    with path.open(encoding='utf-8-sig') as stream:
        for i, line in enumerate(stream):
            if i not in evidence:
                continue
            items = json.loads(line).get('media')
            if not isinstance(items, list) or len(items) != 1 or not isinstance(items[0], dict):
                continue
            declared = Path(str(items[0].get('uri', '')))
            if declared.parent != root or not re.fullmatch(r'media_[a-fA-F0-9]{32}\.(png|jpg|jpeg|webp|gif)', declared.name):
                continue
            f = root / declared.name
            try:
                if f.is_symlink() or f.resolve() != f or not f.is_file() or f.stat().st_size > 64*1024**2:
                    continue
                evidence[i].metadata['media_digest'] = sha256(f.read_bytes()).hexdigest()
            except OSError:
                continue
