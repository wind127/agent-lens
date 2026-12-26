"""Collect project instructions once and inspect rules on shared directory paths.

Only the explicitly selected project is scanned. Trace paths are labels, never
filesystem inputs. A project rule can be assessed even with no matching trace.
"""
from __future__ import annotations

import os
import posixpath
import re
import stat
from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path

_EXCLUDE = {'.git', '.hg', '.svn', '.agent-lens', 'node_modules', '.venv', 'venv',
            '__pycache__', '.tox', '.mypy_cache', 'build', 'dist', 'target'}
_MAX_RULE_BYTES = 512 * 1024
_MAX_PROJECT_BYTES = 8 * 1024 * 1024
_MAX_FILES = 256


@dataclass
class Instructions:
    root: Path | None
    documents: list[dict] = field(default_factory=list)
    partial: bool = False

    def relative(self, name: str) -> str | None:
        """Match only paths inside the selected tree, including Windows traces."""
        if not self.root or not name:
            return None
        candidate = posixpath.normpath(name.replace('\\', '/'))
        root = self.root.as_posix().rstrip('/')
        if os.name == 'nt':
            root, candidate = root.casefold(), candidate.casefold()
        if candidate.startswith(root + '/'):
            candidate = candidate[len(root) + 1:]
        if re.match(r'^(?:/|[a-zA-Z]:|~|\.\.(?:/|$))', candidate):
            return None
        return candidate


def _linked(path: Path) -> bool:
    try:
        info = path.lstat()
        return stat.S_ISLNK(info.st_mode) or bool(getattr(info, 'st_file_attributes', 0)
                                                 & getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0))
    except OSError:
        return True


def _candidates(project: Instructions, single: Path | None):
    if single:
        if single.name.casefold() == 'agents.md':
            yield single
        return

    def incomplete(_):
        project.partial = True

    for base, dirs, files in os.walk(project.root, onerror=incomplete):
        directory = Path(base)
        dirs[:] = sorted(d for d in dirs if d.casefold() not in _EXCLUDE and not _linked(directory / d))
        for name in sorted(files):
            if name.casefold() == 'agents.md':
                yield directory / name


def read_instructions(root: str | Path | Instructions | None) -> Instructions:
    if isinstance(root, Instructions):
        return root
    if not root:
        return Instructions(None)
    selected = Path(root)
    single = selected if selected.is_file() else None
    base = (selected.parent if single else selected).resolve()
    project = Instructions(base)
    remaining = _MAX_PROJECT_BYTES
    for file in _candidates(project, single):
        if not remaining or len(project.documents) >= _MAX_FILES:
            project.partial = True
            break
        try:
            if _linked(file) or not file.is_file() or not file.resolve().is_relative_to(base):
                project.partial = True
                continue
            limit = min(remaining, _MAX_RULE_BYTES)
            with file.open('rb') as stream:
                data = stream.read(limit)
                size = os.fstat(stream.fileno()).st_size
            remaining -= len(data)
            lines = data.decode('utf-8-sig', errors='replace').splitlines()
            stats = {
                'relative': file.resolve().relative_to(base).as_posix(),
                'sha256': sha256(data).hexdigest() if size == len(data) else None,
                'path': str(file if single else selected / file.relative_to(base)), 'bytes': size,
                'lines': len(lines), 'headings': sum(bool(re.match(r'^#{1,6}\s+', line)) for line in lines),
                'bullets': sum(bool(re.match(r'^\s*[-*+]\s+', line)) for line in lines),
                'score': max(0, min(100, 100 - max(0, len(lines)-80) * 0.35 - max(0, size-12000) / 400)),
            }
            if size > len(data):
                project.partial = stats['partial'] = True
            project.documents.append({'name': stats['relative'],
                                      'stats': stats, 'lines': lines})
        except (OSError, RuntimeError, ValueError):
            project.partial = True
    return project


# Match explicit test runners. Never treat a mention in "echo pytest" as a check.
_RUNNER = re.compile(
    r'^(?:(?:python(?:3(?:\.\d+)?)?|py)\s+-m\s+)?(pytest|unittest|jest|vitest|'
    r'(?:npm|pnpm|yarn|bun)\s+(?:run\s+)?test|node\s+--test|(?:cargo|go|mvn|gradle|dotnet)\s+test)(?=\s|$)', re.I)


def runner(command: str) -> str:
    if any(token in command.strip() for token in (';', '|', '&', '\n', '`', '$(')):
        return ''  # The final exit status may belong to a different command.
    match = _RUNNER.match(command.strip())
    return re.sub(r'\s+', ' ', match[1].casefold()).replace(' run ', ' ') if match else ''


def _rules(lines):
    fence = ''
    comment = False
    for number, raw in enumerate(lines, 1):
        line = raw.strip()
        if fence:
            if line.startswith(fence):
                fence = ''
            continue
        if comment:
            comment = '-->' not in line
            continue
        if line.startswith(('```', '~~~')):
            fence = line[:3]
            continue
        if '<!--' in line:
            comment = '-->' not in line
            line = line.partition('<!--')[0].strip()
        if not line or line.startswith(('#', '>', '|')) or len(line) > 2000:
            continue
        text = re.sub(r'^\s*(?:[-+*]|\d+[.)、])\s*', '', line).strip()
        key = re.sub(r'\s+', ' ', text.replace('**', '').replace('`', '').casefold()).strip(' .。；;')
        if len(key) >= 6:
            yield number, key, text


_NEGATIVE = re.compile(r"\b(?:never|not|don't|avoid|skip|no need to)\b|不要|不用|不必|禁止|避免|无需|不得|严禁|不应")
_BROAD = re.compile(
    r'\b(?:re[- ]?)?(?:read|load|scan|review)\s+(?:the\s+)?(?:all|every|whole|entire)\s+'
    r'(?:(?:related|project|source|repository|single|code)\s+){0,2}(?:files?|modules?|repo(?:sitory)?|codebase|docs?|project|directory)\b'
    r'|(?:读取|读完|通读|重读|扫描|加载|遍历).{0,10}(?:所有|全部|整个|全量|每个|每一个).{0,10}(?:文件|文档|仓库|代码|项目|模块)'
    r'|(?:全量|完整)(?:读取|重读|扫描|加载)(?:项目|仓库|代码库)')
_TEST = re.compile(r'\b(?:run|execute|skip|test with)\b|运行|执行|跑(?:完)?测试')
_CONDITIONAL = re.compile(r'\b(?:unless|except|may|optional|example|if needed|only when)\b|除非|可选|按需|例如|视情况')


def rule_samples(project: Instructions) -> list[dict]:
    """A small, previewable set of instruction lines from this exact scan.

    Interleave documents so that one long file cannot hide all child instructions.
    The user must review the sample before opting in. It can contain private text.
    """
    rows = []
    candidates = []
    scopes = {posixpath.dirname(doc['name']): f'R{i}' for i, doc in enumerate(project.documents, 1)}
    for index, doc in enumerate(project.documents, 1):
        lines = []
        folder = posixpath.dirname(doc['name'])
        parents = []
        while folder:
            folder = posixpath.dirname(folder)
            if folder in scopes:
                parents.append(scopes[folder])
        for number, _, _ in _rules(doc['lines']):
            text = doc['lines'][number - 1].strip()
            if len(text) > 240 or '<!--' in text:
                continue
            lines.append({'id': f'R{index}:{number}', 'file': doc['name'], 'line': number, 'text': text,
                          'ancestors': parents[:8]})
            if len(lines) == 16:
                break
        if lines:
            candidates.append(lines)
    remaining = 1800
    for position in range(16):
        for lines in candidates:
            if position < len(lines) and len(lines[position]['text']) <= remaining:
                rows.append(lines[position])
                remaining -= len(lines[position]['text'])
                if len(rows) == 16:
                    return rows
    return rows


def _spec(key: str, text: str) -> str:
    if not _TEST.search(key) or _CONDITIONAL.search(key):
        return ''
    for literal in re.findall(r'`([^`\n]+)`', text):
        if name := runner(literal):
            return name
    match = re.search(r'\b(?:run|execute|skip)\s+(.+)|(?:运行|执行)\s*(.+)', key)
    return runner((match[1] or match[2]).strip()) if match else ''


def instruction_findings(project: Instructions, emit):
    """Index normalized instruction lines by ancestor. Sibling rules do not overlap."""
    seen, checks, stacks = {}, {}, {}
    for doc in sorted(project.documents, key=lambda d: (d['name'].count('/'), d['name'])):
        file, stats = doc['name'], doc['stats']
        scope = posixpath.dirname(file)
        scope = scope.casefold() if os.name == 'nt' else scope
        parents = [scope]
        while parents[-1]:
            parents.append(posixpath.dirname(parents[-1]))
        ancestors = next((stacks[p] for p in parents[1:] if p in stacks), [])
        stack = stacks[scope] = ancestors + [(file, stats)]
        if stats['lines'] > 120 or stats['bytes'] > 16000:
            emit('large_rules', rules=[{'file': file, 'line': 1}], count=stats['bytes'])
        elif ancestors:
            lines = sum(data['lines'] for _, data in ancestors)
            size = sum(data['bytes'] for _, data in ancestors)
            # Flag the first cumulative threshold crossing on a branch just once.
            if (lines <= 120 and size <= 16000
                    and (lines + stats['lines'] > 120 or size + stats['bytes'] > 16000)):
                refs = [{'file': name, 'line': 1} for name, data in stack if data['lines']]
                emit('stacked_rules', rules=refs if len(refs) <= 6 else refs[:3] + refs[-3:], count=len(refs))
        broad = []
        for line, key, text in _rules(doc['lines']):
            ref = {'file': file, 'line': line}
            repeated = next((seen[p, key] for p in parents if (p, key) in seen), None)
            if repeated:
                emit('duplicate_rule', rules=[repeated, ref])
                continue
            seen[scope, key] = ref
            negative = bool(_NEGATIVE.search(key))
            if not negative and _BROAD.search(key) and not _CONDITIONAL.search(key):
                broad.append(ref)
            if tool := _spec(key, text):
                other = next((checks[p, tool] for p in parents if (p, tool) in checks), None)
                if other and other[0] != negative:
                    emit('rule_conflict', rules=[other[1], ref])
                checks[scope, tool] = negative, ref
        if broad:
            emit('broad_rule', rules=broad[:6], count=len(broad))
    return checks
