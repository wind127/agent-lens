"""Operation identity, runner evidence and task boundaries. No command is executed."""
from __future__ import annotations

import json
import re
from collections import defaultdict
from hashlib import sha256

CALLS = {'file_read', 'file_write', 'tool_call', 'shell', 'subagent'}
_REVIEW = re.compile(r'复查|再(?:读|看|检查|确认)|重新(?:检查|阅读|读取|核对)|回顾|核验|复核|'
                     r'\b(?:recheck|reread|read again|double.check|review again)\b', re.I)
_RESEARCH = re.compile(r'调研|通读|全面(?:检查|审核|审查|审计)|只读|所有文件|'
                       r'\b(?:research|read.only|read (?:all|every)|full (?:review|audit))\b', re.I)
_RESUME = re.compile(r'^(?:继续[。！!]?|continue[.!]?|resume[.!]?|<task.notification>|'
                     r'<subagent_notification>|<environment_context>|<turn_aborted>)$', re.I)


def scope(event):
    meta = event.metadata
    branch = next((str(meta[k]) for k in ('branch_id', 'agent_path', 'subagent_id', 'agentId')
                   if meta.get(k)), '')
    return event.session_id, branch


def checkpoint(event):
    m = event.metadata
    return (m.get('record_role') in ('compacted', 'summary', 'context_compaction')
            or m.get('codex_type') == 'compacted' or m.get('antigravity_type') == 'CHECKPOINT')


def correlate(events):
    """Merge only replay copies with a stable call ID and matching payload."""
    seen, pending, replicas, pairs, patches = {}, {}, {}, {}, {}
    for i, event in enumerate(events):
        task = event.metadata.get('task_id') if event.metadata.get('notification') else None
        if not (event.parent_id or task) or event.kind not in CALLS | {'tool_result', 'error'}:
            continue
        key = scope(event), event.parent_id
        is_call = event.kind in CALLS
        value = [event.kind, event.tool, event.path, event.input] if is_call else [event.status, event.output]
        digest = sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, default=str).encode('utf8', 'replace')).digest()
        identity = ((scope(event), 'notification', str(task)) if task else key), is_call, digest
        if identity in seen:
            replicas[i] = seen[identity]
            continue
        seen[identity] = i
        if (event.metadata.get('record_role') == 'patch_apply_end' and key in pending
                and events[pending[key]].tool == 'apply_patch'):
            # Codex can emit both an edit receipt and a tool response for
            # one patch. Keep the receipt as a fallback when the log cuts off.
            patches[pending[key]] = i
        elif is_call:
            pending[key] = i
        elif key in pending:
            pairs[pending[key]] = i
            if not event.metadata.get('launch'):
                pending.pop(key)
    for call, receipt in patches.items():
        if call in pairs:
            primary = pairs[call]
            if events[receipt].status == 'error' and events[primary].status != 'error':
                pairs[call], replicas[primary] = receipt, receipt
            else:
                replicas[receipt] = primary
        else:
            pairs[call] = receipt
    return pairs, replicas


def task_groups(events, pairs, replicas):
    active, groups, at, branch_ids, named_turns = {}, [], {}, {}, {}
    original = {end: i for i, end in pairs.items()}
    for i, event in enumerate(events):
        k, m = scope(event), event.metadata
        turn = active.get(k)
        if i in original or i in replicas:
            turn = at.get(original.get(i, replicas.get(i)), turn)
        else:
            request = str(event.input).strip() if event.kind == 'prompt' else ''
            prompt = (event.kind == 'prompt' and not m.get('notification') and not checkpoint(event)
                      and not m.get('continuation') and not _RESUME.match(request)
                      and not request.startswith(('<task-notification>', '<subagent_notification>',
                                                  '<environment_context>', '<turn_aborted>', '# AGENTS.md instructions')))
            if turn is None and not prompt and event.kind not in CALLS:
                continue
            explicit = m.get('turn_id') if event.kind in CALLS or prompt else None
            changed = bool(explicit and k in named_turns and explicit != named_turns[k])
            if not turn or changed or (prompt and (turn['fragment'] or turn['called'])):
                named_turns.pop(k, None)
                branch = branch_ids.setdefault(k, len(branch_ids) + 1)
                active[k] = turn = dict(id=f'T{len(groups)+1}', indices=[], fragment=not prompt,
                                        branch=branch, research=False, recheck=False, called=False)
                groups.append(turn)
            if explicit:
                named_turns[k] = explicit
            if prompt:
                turn['research'] |= bool(_RESEARCH.search(request))
                turn['recheck'] |= bool(_REVIEW.search(request))
            if event.kind in CALLS:
                turn['called'] = True
        if turn is not None and i not in replicas:
            turn['indices'].append(i)
            at[i] = turn
    for turn in groups:
        turn.pop('called')
    return groups, at


def _runner_output(output):
    """Require a recognisable runner summary, including when a wrapper escaped newlines."""
    raw = str(output).replace('\\n', '\n').replace('\\r', '\r')
    unit = re.search(r'\bRan\s+(\d{1,9})\s+tests?\b(?:\s+in\s+[\d.]+s)?\s+(FAILED|OK)\b', raw)
    if unit:
        skipped = re.match(r'\s*\([^)]*skipped=[1-9]', raw[unit.end():])
        state = 'error' if unit[2] == 'FAILED' else 'unknown' if skipped else 'ok'
        return 'unittest', state, int(unit[1])
    pytest = re.search(r'(?im)^\s*=*\s*((?:\d{1,9} (?:failed|passed|skipped|errors?)(?:,\s*)?)+)'
                       r'(?:\s+in [\d.]+s)?\s*=*\s*$', raw)
    if pytest:
        return ('pytest', 'error' if re.search('failed|error', pytest[1]) else
                'unknown' if re.search(r'\b[1-9]\d* skipped\b', pytest[1]) else 'ok',
                sum(map(int, re.findall(r'\d+', pytest[1]))))
    node = re.search(r'(?im)^[#ℹ]\s*tests\s+(\d{1,9})\s*$[\s\S]{0,500}?^[#ℹ]\s*fail\s+(\d{1,9})\s*$', raw)
    if node:
        skipped = re.search(r'(?im)^[#ℹ]\s*(?:skipped|cancelled|todo)\s+[1-9]', raw[node.start():])
        return 'node --test', 'error' if int(node[2]) else 'unknown' if skipped else 'ok', int(node[1])
    return '', '', None


def test_runs(event, result, call):
    """A wrapper's successful exit cannot verify a non-final command in a batch."""
    ops = event.metadata.get('operations', ())
    tests = [x for x in ops if x['mode'] == 'test']
    pending = [x for x in ops if x['mode'] == 'dynamic' and not x.get('no_test')]
    if not (tests or pending):
        return []
    runner, verdict, count = _runner_output(result.output)
    if any(op.get('echo') for op in ops):
        runner, verdict, count = '', '', None
    if not tests and pending and runner and (call['index'] != call['end'] or result.output):
        hints = [op for op in pending if op.get('runner') == runner]
        target = hints[0].get('target') if len(hints) == 1 else ''
        tests = [dict(mode='test', order=None, target=target, runner=runner)]
    rows = []
    for op in tests:
        name = op['runner']
        paired = len(tests) == 1 and (runner == name or
                  runner == 'node --test' and name in ('npm test', 'pnpm test', 'yarn test'))
        chain = ops[-1] is op and op.get('conditional') == '&&' and call['status'] == 'ok'
        terminal = (len(ops) == 1 or chain) and op['order'] is not None
        state = call['status']
        if paired and count == 0 or re.search(r'(?i)command not found|is not recognized as|no module named (?:pytest|unittest)', str(result.output)[:600]):
            status = 'unknown'
        elif state in ('running', 'cancelled'):
            status = 'running' if state == 'running' else 'unknown'
        elif paired and verdict:
            status = verdict
        elif terminal and state in ('ok', 'error'):
            status = state
        else:
            status = 'unknown'
        # For a guarded command with no runner evidence, execution itself is unknown.
        if op.get('conditional') and not (paired or chain):
            continue
        rows.append(dict(index=call['index'], end=call['end'], order=op['order'], runner=name,
                         status=status, count=count if paired else None, turn=call['turn'],
                         target=op['target'], precision='call' if op['order'] is None else 'subcommand',
                         basis='runner' if paired else 'exit' if terminal else 'invocation'))
    return rows


def failure_kind(event, result, status, tests, unmatched):
    if status == 'cancelled':
        return 'cancelled'
    if status == 'error':
        output = str(result.output)[:2500]
        if any(t['status'] == 'error' and t['basis'] == 'runner' for t in tests):
            return 'test'
        if re.search(r'\b(?:timed out|timeout|deadline exceeded)\b|超时', output, re.I):
            return 'timeout'
        if re.search(r'\b(?:HTTP \S* ?[45]\d\d|service unavailable|rate limit|API error)\b', output, re.I):
            return 'service'
        if any(t['status'] == 'error' for t in tests):
            return 'test'
        return 'command' if event.kind == 'shell' else 'tool'
    return 'unpaired' if unmatched and status != 'running' else None


def delimit(events, groups, calls, tests, accesses):
    by_turn, checks, reads = defaultdict(list), defaultdict(list), defaultdict(list)
    for c in calls:
        by_turn[c['turn']].append(c)
    for check in tests:
        checks[check['turn']].append(check)
    for a in accesses:
        if a['mode'] == 'read' and a['counted']:
            reads[a['turn']].append(a)
    for turn in groups:
        tid = turn['id']
        edits, possible, ambiguous = [], [], set()
        confirmed = {t['index'] for t in checks[tid]}
        for call in by_turn[tid]:
            i = call['index']
            for op in events[i].metadata.get('operations', ()):
                if op.get('conditional') or op['mode'] == 'dynamic':
                    if i not in confirmed or op['mode'] == 'dynamic':
                        possible.append(i)
                elif op['mode'] == 'write':
                    edits.append((i, op['order']))
        first_edit = edits[0] if edits else None
        first_test = next(((r['index'], r['order']) for r in checks[tid]), None)
        cutoff = min((v for v in (first_edit, first_test) if v is not None),
                     key=lambda x: (x[0], x[1] if x[1] is not None else -1), default=None)

        def before(boundary):
            if boundary is None:
                return None, []
            paths, indices = {}, {}
            for row in reads[tid]:
                i, order = row['index'], row['order']
                if i > boundary[0] or (i < boundary[0] and row['end'] >= boundary[0]):
                    if i < boundary[0]:
                        ambiguous.add(i)
                    continue
                if i == boundary[0]:
                    if order is None or boundary[1] is None:
                        ambiguous.add(i)
                        continue
                    if order >= boundary[1]:
                        continue
                paths[row['path']] = True
                indices[i] = True
            return list(paths), list(indices)
        lead_paths, lead_indices = before(cutoff)
        pretest_paths, pretest_indices = before(first_test)
        uncertain = [i for i in possible if not cutoff or i <= cutoff[0]]
        turn.update(first_write=first_edit[0] if first_edit else None, first_test=first_test[0] if first_test else None,
                    first_write_order=first_edit[1] if first_edit else None,
                    first_test_order=first_test[1] if first_test else None,
                    lead_paths=lead_paths, lead_indices=lead_indices, pretest_paths=pretest_paths,
                    pretest_indices=pretest_indices, uncertain=bool(uncertain or ambiguous),
                    possible_indices=sorted(set(uncertain)), ambiguous_indices=sorted(ambiguous))
