"""Call-level attribution from a local ledger. Never open trace or graph paths."""
from __future__ import annotations

import os
import posixpath
import re
from collections import Counter, defaultdict, deque
from dataclasses import replace

from .accounting import Accountant
from .activity import _confirmed_failure
from .boundaries import _REVIEW, scope, user_request
from .context import _command, _read_text
from .dependencies import _clauses, _CONDITION
from .evidence import _TRUNCATED, _file_returns, returned_before
from .file_access import _path
from .instructions import _NEGATIVE


_REASONS = ('rule', 'task', 'followup', 'correction', 'recovery', 'unknown')
_SCRIPT = re.compile(r"""(?:python(?:3)?|py|node|bash|sh|pwsh(?: -File)?)\s+["']?([\w./\\-]+)["']?""", re.I)


def _items(value):
    return value if isinstance(value, list) else [value]


def _bytes(value):
    return value if type(value) is int and value >= 0 else None


def _observed(values):
    known = [x for x in values if x is not None]
    return sum(known) if known else None


def _returned(event, result, reads):
    """Keep complete batch contents tied to paths. Never flatten a mixed return."""
    if any(e.metadata.get('truncated') or e.metadata.get('media') for e in (event,result)):
        return {}
    if reads and all(a.get('attributed') for a in reads):
        return _file_returns(event, result, event.metadata['operations']) or {}
    if reads and (len(reads) != 1 or not reads[0].get('comparable_return')
                  or reads[0].get('evidence') != 'text'):
        return {}
    output = result.output
    if isinstance(output, dict) and (output.get('truncated') or output.get('complete',True) is not True
                                     or output.get('error') or 'files' in output):
        return {}
    text = _read_text(output, shell=event.kind in ('shell','tool_call'))
    if not text or _TRUNCATED.search(text):
        return {}
    return {reads[0]['path'] if reads else '': text}


def _directory(event, inherited):
    args = event.input if isinstance(event.input, dict) else {}
    base = event.metadata.get('cwd') or inherited
    base = base if isinstance(base, str) else ''
    return _path(args.get('workdir') or args.get('cwd'), base, directory=True) or base


def _prompt_matches(source, event, paths, source_dir, call_dir):
    target = source.metadata.get('target') or source.path
    if not target:
        return False
    command = _command(event).strip()
    if command:
        return isinstance(target, str) and target.strip() == command and source_dir == call_dir
    required = {_path(p, source_dir) for p in _items(target)}
    return bool(paths and '' not in paths and paths <= required)


def _complete(row):
    return (row['counted'] and row['mode'] == 'read' and row['status'] == 'ok'
            and row.get('comparable_return') and row.get('interval') is None)


class _Rules:
    """Resolve only graph-listed references, retaining ordinals in public rows."""
    def __init__(self, graph, project):
        self.project = project
        nodes = graph.get('nodes', ())
        self.number = {self.key(n['id']): i for i,n in enumerate(nodes, 1)}
        self.rules = {self.key(n['id']) for n in nodes if n['kind'] == 'rule'}
        self.sources = {self.key(n['id']) for n in nodes if n['kind'] in ('rule','skill','prompt')}
        self.size = _observed(_bytes(n.get('bytes')) for n in nodes if n['kind'] == 'rule')
        self.targets = defaultdict(set)
        self.lines = {}
        self.documents = {}
        self.conditional = set()
        self.blocked = defaultdict(set)
        self.depth = {p:0 for p in self.rules}
        children = defaultdict(set)
        for edge in graph.get('edges', ()):
            if edge['relation'] != 'reference':
                continue
            src, target = self.key(edge['source']), self.key(edge.get('target'))
            line = edge['line']
            if parent := edge.get('overrides'):
                parent_ref = self.key(parent['source']), parent['line']
                self.blocked[parent_ref, target].add(posixpath.dirname(src))
            if edge.get('negative'):
                continue
            if src in self.sources:
                self.lines.setdefault((src,line), set())
                if edge.get('condition'):
                    self.conditional.add(((src,line),target))
            if not target or target not in self.number:
                continue
            children[src].add(target)
            if src in self.sources:
                self.targets[target].add((src,line))
                self.lines[src,line].add(target)
        queue = deque(self.rules)
        while queue:
            src = queue.popleft()
            for target in children[src]:
                if target not in self.depth:
                    self.depth[target] = self.depth[src]+1
                    queue.append(target)
        if project:
            for document in project.documents:
                src = self.key(document['name'])
                self.documents[src] = document['lines']

    def key(self, path):
        if not isinstance(path,str) or not path:
            return ''
        if self.project and self.project.root:
            path = self.project.relative(path)
            if not path:
                return ''
        path = posixpath.normpath(path.replace('\\','/'))
        if re.match(r'^(?:/|[a-zA-Z]:|~|\.\.(?:/|$))', path):
            return ''
        return path.casefold() if os.name == 'nt' else path

    def call_paths(self, event, reads, directory):
        paths = {self.key(r['path']) for r in reads if r['mode']=='read' and 'conditional' not in r['tags']}
        if script := _SCRIPT.fullmatch(_command(event).strip()):
            paths.add(self.key(_path(script[1], directory)))
        return paths - {''}

    def references(self, event, reads, directory):
        refs = defaultdict(set)
        for path in self.call_paths(event, reads, directory):
            for ref in self.targets.get(path, ()):
                folder = posixpath.dirname(ref[0])
                if ref[0] in self.rules and folder and not path.startswith(folder+'/'):
                    continue
                if not any(path.startswith(p+'/') for p in self.blocked.get((ref,path), ())):
                    refs[ref].add(path)
        return refs

    def matches_line(self, ref, lines):
        source, line = ref
        if not lines or not 0 < line <= len(lines) or source not in self.depth:
            return False
        observed = lines[line-1].strip()
        if not observed:
            return False
        if source in self.documents:
            expected = self.documents[source]
            return line <= len(expected) and observed == expected[line-1].strip()
        return bool(self.observed_targets(ref, observed) & self.lines.get(ref, set()))

    def observed_targets(self, ref, observed, *, conditional=False):
        parent = posixpath.dirname(ref[0])
        return {self.key(posixpath.join(parent, name)) for clause, names in _clauses(observed, None)
                if not _NEGATIVE.search(clause.casefold()) and (not conditional or _CONDITION.search(clause))
                for name in names}

    def validate(self, ref, lines, paths, event):
        if not self.matches_line(ref, lines):
            return False
        if (any((ref,path) in self.conditional for path in paths)
                and event.metadata.get('condition_met') is not True):
            return False
        source, line = ref
        if source in self.documents:
            return True
        return self.observed_match(ref, lines[line-1], paths, event)

    def observed_match(self, ref, observed, paths, event):
        if (event.metadata.get('condition_met') is not True
                and self.observed_targets(ref, observed, conditional=True) & paths):
            return False
        return bool(self.observed_targets(ref, observed) & paths)

    def reference(self, item):
        if isinstance(item,dict) and type(item.get('line')) is int:
            ref = self.key(item.get('file')), item['line']
            if ref in self.lines:
                return ref


def recorded_rule_matches(event, reads, source, line, text):
    """Check the archived instruction and observed targets without consulting the live project."""
    rules = _Rules({}, None)
    ref = rules.key(source), line
    paths = rules.call_paths(event, reads, _directory(event, ''))
    return bool(ref[0] and paths and rules.observed_match(ref, text, paths, event))


def _without_position(event):
    return replace(event, metadata={k:v for k,v in event.metadata.items() if k != 'raw_index'})


class _Sources:
    def __init__(self, events, summary, rules):
        self.events = events
        self.rules = rules
        self.turn = {i:t['id'] for t in summary['turns'] for i in t['indices']}
        self.recheck = {t['id'] for t in summary['turns'] if t['recheck']}
        self.access = defaultdict(list)
        self.loaded = defaultdict(dict)
        self.returned = {}
        self.ends = {c['index']:c['end'] for c in summary['calls']}
        self.unmatched = set(summary['unmatched'])
        self.directories = {}
        self.starts = {j:i for i,j in self.ends.items()}
        self.conflicts = defaultdict(set)
        self.reviews = set()
        for copy, original in summary['replicas'].items():
            prior, replay = events[original].metadata, events[copy].metadata
            if 'trigger' in replay and replay['trigger'] != prior.get('trigger'):
                self.conflicts[original].add(copy)
            if replay.get('required_review') is True:
                self.reviews.add(original)
        failures = {t['end'] for t in summary['tests'] if t['basis']=='runner' and t['status']=='error'}
        self.recoveries = {(source, r['fix']) for r in summary['recoveries']
                           if 'fix' in r and r.get('basis') in ('same_command','same_test')
                           and (r['end'] in failures or _confirmed_failure(events[r['end']]))
                           for source in (r['index'],r['end'])}
        self.counts = Counter()
        for row in summary['accesses']:
            self.access[row['index']].append(row)
        for i,j in self.ends.items():
            reads = [r for r in self.access[i] if r['mode']=='read']
            contents = _returned(events[i],events[j],reads)
            self.returned[i] = _observed(len(s.encode('utf8','replace')) for s in contents.values())
            for row in reads:
                if not _complete(row) or row['path'] not in contents:
                    continue
                path = rules.key(row['path'])
                depth = rules.depth.get(path)
                if depth is not None:
                    self.counts[min(2,depth)] += 1
                if path in rules.depth and path in rules.sources:
                    lines = contents[row['path']].lstrip('\ufeff').splitlines()
                    self.loaded[i][path] = self.loaded[j][path] = lines
        self.lookup = {}
        self.prompts = {}
        seen = set()
        roots = {}
        for i, event in enumerate(events):
            if i in summary['replicas']:
                continue
            branch = scope(event)
            meta = event.metadata
            if (isinstance(meta.get('cwd'), str) and (event.source == 'antigravity'
                    or meta.get('record_role') in ('session_meta','turn_context'))):
                roots[branch] = meta['cwd']
            self.directories[i] = _directory(event, roots.get(branch, ''))
            if event.id:
                key = branch, event.id
                if key in self.lookup:
                    previous = self.lookup[key]
                    if previous is not None and _without_position(event) == _without_position(events[previous]):
                        continue
                    self.lookup[key] = None
                else:
                    self.lookup[key] = i
            if user_request(event):
                kind = event.metadata.get('kind', 'task' if branch not in seen else None)
                if kind in ('task','correction','followup'):
                    self.prompts[i] = kind
                seen.add(branch)

    def classify(self, call):
        i, end = call['index'],call['end']
        event = self.events[i]
        paths = {r['path'] for r in self.access[i]}
        matched = self.rules.references(event,self.access[i],self.directories[i])
        linked, candidates, valid = set(), set(), set()
        indices = {i,end}
        copies = self.conflicts.get(i, set()) | self.conflicts.get(end, set())
        indices.update(copies)
        invalid = i in self.unmatched or call['status'] in ('running','unknown','cancelled')
        review = False
        for source_index in sorted(indices):
            meta = self.events[source_index].metadata
            for t in _items(meta.get('trigger', [])):
                if not isinstance(t,dict) or t.get('kind') not in _REASONS[:-1]:
                    invalid = True
                    continue
                kind, key = t['kind'], t.get('event_id')
                candidates.add(kind)
                index = self.lookup.get((scope(event),key)) if isinstance(key,str) else None
                if index is None or index >= i or not returned_before(
                        self.events, self.starts.get(index,index), self.ends.get(index,index), i):
                    invalid = True
                    continue
                indices.add(index)
                if kind == 'rule':
                    refs = {self.rules.reference(x) for x in _items(t.get('rule_ref'))}
                    loaded = self.loaded[index]
                    found = {r for r in refs if r in matched
                             and self.rules.validate(r, loaded.get(r[0]), matched[r], event)}
                    review |= any(_REVIEW.search(loaded[p][n-1]) for p,n in found)
                    linked.update(found)
                    ok = bool(found) and found == refs
                elif kind == 'recovery':
                    ok = (index,i) in self.recoveries
                else:
                    ok = (self.prompts.get(index) == kind and self.turn.get(index) == call['turn']
                          and _prompt_matches(self.events[index], event, paths, self.directories[index], self.directories[i]))
                if ok:
                    valid.add(kind)
                else:
                    invalid = True
        conflict = len(candidates)>1 or bool(copies)
        reason = next(iter(valid)) if len(valid)==1 and not invalid and not conflict else 'unknown'
        evidence = ('conflict' if conflict else 'confirmed' if reason!='unknown'
                    else 'clue' if matched or candidates or invalid else 'unknown')
        rules = [dict(node=self.rules.number[p],line=n,confirmed=reason=='rule' and (p,n) in linked)
                 for p,n in sorted(matched)]
        recheck = (call['turn'] in self.recheck or any(j in self.reviews or
                   self.events[j].metadata.get('required_review') is True for j in (i,end))
                   or reason == 'rule' and review)
        return dict(reason=reason,evidence=evidence,rules=rules,events=sorted(indices),
                    clues=sorted(candidates),recheck=recheck)


def _rework(sources, rows):
    """One independent redelivery after linked edits, never one per autosave."""
    edits = defaultdict(list)
    for row in rows:
        i = row['index']
        if row['reason'] == 'correction':
            notes = [j for j in row['events'] if sources.prompts.get(j)=='correction']
            paths = {r['path'] for r in sources.access[i] if r['mode']=='write'
                     and r['counted'] and r['status']=='ok'}
            edits[row['end']].append((notes,paths))
    delivered, pending, batches = defaultdict(dict), defaultdict(set), []
    for i,event in enumerate(sources.events):
        branch = scope(event)
        for notes, paths in edits.get(i, ()):
            for path in paths:
                # Anonymous deliveries can only be paired with another anonymous delivery.
                target = path if path in delivered[branch] else None
                before = delivered[branch].get(target)
                if before is not None and any(j > before for j in notes):
                    pending[branch].add(target)
        if (event.kind=='assistant' and event.metadata.get('delivery') is True
                and event.status in ('ok','success','completed','done','')):
            target = event.metadata.get('target') or event.path
            current = {_path(t, sources.directories[i]) for t in _items(target)} if target else {None}
            if pending[branch] & current:
                batches.append(i)
                pending[branch].difference_update(current)
            for path in current:
                delivered[branch][path] = i
    return batches


def _resources(account, indices):
    metrics = account.metrics(indices, 'issue')
    result = {k:metrics[k] for k in ('reads','duplicate_bytes','tool_ms','activity_ms','tokens','cost')}
    result.update({k:metrics['coverage'][k] for k in ('measured','timed','usage')})
    usage = [account.usage[i] for i in metrics['evidence']['tokens']]
    for name,key in (('input_tokens','input'), ('output_tokens','output'), ('cache_read_tokens','read'),
                     ('cache_write_tokens','write'), ('unsplit_tokens','unsplit')):
        result[name] = _observed(r[key] for r in usage if name not in _items(r['missing'])
                                 and key not in _items(r['missing']))
    return result


def _group(account, rows, *, exclusive=False):
    # Linked lines share an identity, not a budget. Never split or invoice a shared call twice.
    shared = sum(r['shared'] for r in rows)
    selected = [r for r in rows if not exclusive or not r['shared']]
    data = _resources(account, [r['index'] for r in selected])
    data.update(calls=len(rows), shared_calls=shared, sessions=len({r['session'] for r in rows}),
                candidate_calls=sum(r['candidate'] for r in selected),
                return_bytes=_observed(r['return_bytes'] for r in selected),
                injected_bytes=_observed(r['injected_bytes'] for r in selected))
    return data


def _by_rule(account, sources, rows):
    linked, missing = defaultdict(list), Counter()
    loaded = defaultdict(list)
    for index, documents in sources.loaded.items():
        if index in sources.ends:
            for path, lines in documents.items():
                loaded[path].append(lines)
    for row in rows:
        for ref in row['rules']:
            key = ref['node'],ref['line']
            if ref['confirmed']:
                linked[key].append(row)
            elif row['reason'] == 'unknown':
                missing[key] += 1
    output = []
    for (path,line), targets in sources.rules.lines.items():
        key = sources.rules.number[path],line
        confirmed = linked[key]
        state = 'triggered' if confirmed else 'unknown'
        if not confirmed and not missing[key] and targets and any(
                sources.rules.matches_line((path,line), lines) for lines in loaded[path]):
            state = 'not_triggered'
        output.append(dict(node=key[0], line=line, state=state, missing=missing[key],
                           **_group(account, confirmed, exclusive=True)))
    return output


def attribute(events, summary: dict, graph: dict, *, project=None) -> dict:
    """Assign one main reason per eligible call, preserving separate review and reuse evidence."""
    account = Accountant(events,summary)
    account.usage = {i:r for i,r in account.usage.items()
                     if r['basis'] in ('record','response','replay') and r['role']!='CHECKPOINT'}
    sources = _Sources(events, summary, _Rules(graph,project))
    sessions, numbers, rows = {}, Counter(), []
    for call in summary['calls']:
        i,j = call['index'],call['end']
        event, result = events[i],events[j]
        session = sessions.setdefault(event.session_id,len(sessions)+1)
        numbers[call['turn']] += 1
        if call.get('cancelled_before_dispatch'):
            continue
        row = sources.classify(call)
        reads = account.access[i]
        candidate = bool(reads and not row['recheck'] and call['status'] in ('ok','unknown')
                         and sources.returned[i] is not None
                         and len(reads)==len(event.metadata.get('operations', ()))
                         and all(r['candidate'] and r.get('comparable_return') for r in reads))
        injected = _bytes(result.metadata.get('injected_bytes', event.metadata.get('injected_bytes')))
        row.update(session=session,turn=call['turn'],call=numbers[call['turn']],index=i,end=j,
                   candidate=candidate, shared=sum(r['confirmed'] for r in row['rules'])>1,
                   return_bytes=sources.returned[i], injected_bytes=injected,
                   **_resources(account,[i]))
        rows.append(row)
    groups = {reason:_group(account,[r for r in rows if r['reason']==reason]) for reason in _REASONS}
    unknown, eligible = groups['unknown']['calls'], len(rows)
    attempts = len(summary['calls'])
    coverage = dict(attempts=attempts,cancelled_before_dispatch=attempts-eligible,eligible=eligible,
                    confirmed=eligible-unknown,unknown=unknown,rate=(eligible-unknown)/eligible if eligible else None)
    totals = _group(account, rows)
    totals.update(rule_bytes=sources.rules.size,rule_reads=sources.counts[0],
                  direct_reads=sources.counts[1],indirect_reads=sources.counts[2])
    prompts = Counter(sources.prompts.values())
    batches = _rework(sources, rows)
    return dict(calls=rows,by_reason=groups,by_rule=_by_rule(account,sources,rows),totals=totals,
                coverage=coverage,corrections=prompts['correction'],followups=prompts['followup'],
                rework=len(batches),rework_indices=batches)
