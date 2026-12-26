"""A static index of rule references. A reference never authorizes a read."""
from __future__ import annotations

import posixpath
import re
import stat
from pathlib import Path, PurePosixPath, PureWindowsPath
from urllib.parse import unquote

from . import instructions
from .instructions import Instructions


_MAX_EDGES = 8192
_MAX_LINE = 8192
_FORMATS = {
    'reference': 'md mdx markdown rst txt',
    'prompt': 'prompt jinja jinja2 j2',
    'script': 'py sh bash zsh ps1 psm1 cmd bat js mjs cjs ts rb pl',
    'config': 'json jsonc toml yaml yml cfg conf ini xml properties',
    'code': 'c h cpp hpp cc go rs java kt cs swift jsx tsx vue php sql css html',
}
_KINDS = {'.' + ext: kind for kind, extensions in _FORMATS.items() for ext in extensions.split()}
_PRIVATE = re.compile(
    r'(?:^|[._-])(?:env|secrets?|credentials?|passwords?|tokens?|cookies?|auth|oauth|private[-_]?key|'
    r'api[-_]?keys?|id_rsa|id_dsa|id_ed25519|id_ecdsa|netrc|npmrc|pypirc|ssh|aws|gnupg|kube|git|'
    r'docker|azure|pem|key|pfx|p12)(?:[._-]|$)', re.I)
_DEVICE = re.compile(r'^(?:con|prn|aux|nul|conin\$|conout\$|(?:lpt|com)[0-9¹²³])(?:\s*\.|$)', re.I)
_DYNAMIC = re.compile(r'[$*{}?]|%[^%]+%|\[[^]]+\]')
_CONDITION = re.compile(r'\b(?:if|when|unless|except|may|optional|only after|only for)\b|按需|如果|若|除非|当.+时|可选|必要时', re.I)


def _kind(path: Path) -> str:
    if path.name.casefold() == 'skill.md':
        return 'skill'
    kind = _KINDS.get(path.suffix.casefold(), 'unknown')
    if kind == 'reference' and re.search(r'(?:^|[/_.-])prompts?(?:[/_.-]|$)', path.as_posix(), re.I):
        return 'prompt'
    return kind


def _unsafe(part: str) -> bool:
    return (part.endswith(('.', ' ')) or any(ord(c) < 32 or c in '<>:"|~' for c in part)
            or bool(_DEVICE.match(part) or _PRIVATE.search(part)))


def _relative(root: Path, raw: str, source: str = '') -> tuple[Path | None, str]:
    """Normalize labels lexically, without probing paths from untrusted text."""
    raw = raw.replace('\\', '/')
    if raw.startswith('~'):
        return None, 'outside'
    if raw.startswith('//') or re.match(r'^[a-zA-Z][a-zA-Z0-9+.-]+:', raw):
        return None, 'remote'
    if _DYNAMIC.search(raw):
        return None, 'dynamic'
    path = Path(raw)
    if path.is_absolute():
        if not path.is_relative_to(root):
            return None, 'outside'
        path = path.relative_to(root)
    elif PureWindowsPath(raw).anchor:
        return None, 'outside'
    else:
        path = Path(source).parent / path
    name = Path(posixpath.normpath(path.as_posix()))
    if '..' in name.parts:
        return None, 'outside'
    if not name.parts or any(_unsafe(part) for part in name.parts):
        return None, 'unsafe'
    return name, ''


def _inspect(root: Path, relative: Path) -> tuple[str, int | None]:
    """Check each component before descending. Never follow a directory alias."""
    try:
        path = root
        if instructions.is_link(path.lstat()):
            return 'unsafe', None
        for part in relative.parts:
            path /= part
            info = path.lstat()
            if instructions.is_link(info):
                return 'unsafe', None
        if not stat.S_ISREG(info.st_mode) or info.st_nlink > 1 or path.resolve(strict=True) != path:
            return 'unsafe', None
        return '', info.st_size
    except FileNotFoundError:
        return 'missing', None
    except (OSError, ValueError, RuntimeError):
        return 'unsafe', None


def _permissions(root: Path, files: tuple[Path, ...]) -> set[Path]:
    names = set()
    for file in files:
        if '..' not in Path(file).parts:
            name, _ = _relative(root, str(file))
            if name:
                names.add(name)
    return names


def validate_allowed_files(root: Path, files: tuple[Path, ...]) -> tuple[Path, ...]:
    """Fail closed on invalid startup choices, without opening file contents."""
    if not files:
        return ()
    error = 'Choose existing, safe dependency files inside a bound project directory.'
    if not root or Path(root).as_posix().startswith('//'):
        raise ValueError(error)
    base = Path(root).absolute()
    if any(instructions._linked(parent) for parent in (*reversed(base.parents), base)) or not base.is_dir():
        raise ValueError(error)
    # Check the original ancestors first, including those cancelled by "..".
    base = base.resolve(strict=True)
    selected = {}
    for file in files:
        name, _ = _relative(base, str(file))
        if not name or '..' in Path(file).parts or _inspect(base, name)[0]:
            raise ValueError(error)
        selected[base / name] = None
    return tuple(selected)


# Match a whole link or literal first, so a hidden target cannot reappear as
# a plausible filename after a slash, scheme, variable or drive separator.
_TOKEN = re.compile(r"""\[[^\]\n]{0,512}\]\((?P<link>[^)\n]+)\)"""
                    r"""|(?P<remote>(?:[a-zA-Z][\w+.-]+://|//)[^\s"'`<>)]+)"""
                    r"""|(?P<quote>['"`])(?P<literal>[^'"`\n]+)(?P=quote)"""
                    r"""|(?P<paren>[()])"""
                    r"""|(?P<bare>[^\s'"`()<>,;=，。；、]+)""")
_COMMAND = re.compile(r'^(?:python(?:3(?:\.\d+)?)?|py|bash|sh|node|pwsh|powershell|cat|source|read|run|\.)(?:\s+)', re.I)
_COMPUTED = re.compile(r'(?:[+/]|\b(?:join|joinpath|resolve))\s*$', re.I)
_COMPUTED_SUFFIX = re.compile(r'\s*(?:[+/]|\.\s*\w+\s*\()')
_TITLE = re.compile(r"""\s+(?:"[^"]*"|'[^']*')$""")
_CLAUSE = re.compile(r'[;；。]|\.\s|\b(?:but|however)\b|'
                     r'(?:[,，]\s*|\b(?:and|or)\s+)(?=(?:and|or|if|when|never|read|run|do|skip|avoid)\b'
                     r'|如果|若|禁止|不要|不得|按需|必要时)', re.I)


def _tokens(line: str, stack: list[bool] | None):
    """Track computed-path calls across lines without evaluating expressions."""
    for match in _TOKEN.finditer(line):
        if paren := match['paren']:
            if stack is not None:
                if paren == '(':
                    prefix = line[max(0, match.start() - 160):match.start()]
                    stack.append(bool(stack and stack[-1] or _COMPUTED.search(prefix)))
                elif stack:
                    stack.pop()
            continue
        if match['remote']:
            yield match, match['remote']
            continue
        if link := match['link']:
            link = _TITLE.sub('', link.strip())
            if not link.startswith('#'):
                yield match, unquote(link.split('#')[0].strip().strip('<>'))
            continue
        value = (match['literal'] or match['bare']).strip()
        if stack is not None and match['literal']:
            prefix = line[max(0, match.start() - 160):match.start()]
            if ((stack and stack[-1]) or _COMPUTED.search(prefix)
                    or _COMPUTED_SUFFIX.match(line, match.end())):
                yield match, '$'  # Never treat a computed suffix as a literal path.
                continue
            if ' ' in value and not re.search(r'\b(?:open|Path|readFile)\s*\(\s*$', prefix):
                continue
        for word in (value.split()[1:] if _COMMAND.match(value) else [value]):
            word = word.rstrip('.').split('#')[0]
            path = PurePosixPath(word.replace('\\', '/'))
            if ('://' in word or path.suffix.casefold() in _KINDS
                    or ('/' in path.as_posix() and _DYNAMIC.search(word))
                    or ('.' in word or '/' in word) and _PRIVATE.search(path.name)
                    or (match['literal'] and path.suffix and path.suffix[1:].isalnum())):
                yield match, word


def _references(line: str, code: bool = False):
    for _, raw in _tokens(line, [] if code else None):
        yield raw


def _clauses(line: str, stack: list[bool] | None):
    """Divide text between targets only. Keep introductory conditions and lists together."""
    words, context = [], []
    end = 0
    for match, raw in _tokens(line, stack):
        gap = line[end:match.start()]
        if words and (boundary := _CLAUSE.search(gap)):
            context.append(gap[:boundary.start()])
            yield ' '.join(context), words
            gap = gap[boundary.end():]
            words, context = [], []
        context.append(gap)
        words.append(raw)
        end = match.end() - int(match[0].endswith('.'))
    if words:
        context.append(line[end:])
        yield ' '.join(context), words


def _node(name: Path, kind: str, status: str, size: int | None):
    return dict(id=name.as_posix(), path=name.as_posix(), kind=kind, status=status, bytes=size)


def _mark_cycles(edges: list[dict]):
    """Only a back edge is a cycle. Multiple references alone are not."""
    children = {}
    for edge in edges:
        if edge['relation'] == 'reference' and edge['status'] == 'parsed':
            children.setdefault(edge['source'], []).append(edge)
    active, visited = set(), set()

    def visit(source):
        active.add(source)
        for edge in children.get(source, ()):
            target = edge['target']
            if target in active:
                edge['status'] = 'cycle'
            elif target not in visited:
                visit(target)
        active.remove(source)
        visited.add(source)

    for source in children:
        if source not in visited:
            visit(source)


class _Graph:
    def __init__(self, project: Instructions, allowed_files: tuple[Path, ...]):
        self.root = project.root
        self.allowed = set() if project.single else _permissions(self.root, allowed_files)
        self.remaining_files, self.remaining_bytes = project.remaining()
        self.nodes = {}
        self.edges = []
        self.pending = []
        self.partial = project.partial
        self.limits = set()
        self.requirements = {}
        self.rules = {}
        for doc, scopes in instructions.scoped_rules(project):
            name = Path(doc['name'])
            status = 'limit' if doc['stats'].get('partial') else 'parsed'
            self.nodes[name] = _node(name, 'rule', status, doc['stats']['bytes'])
            self.rules[scopes[0]] = doc['name']
            self.pending.append((doc['name'], doc['lines'], scopes))

    def resolve(self, name: Path) -> dict:
        if name in self.nodes:
            return self.nodes[name]
        kind = _kind(name)
        status, size = 'unauthorized', None
        if name in self.allowed:
            status, size = _inspect(self.root, name)
            if not status:
                if kind == 'unknown' or name.name.casefold() == 'agents.md':
                    status = 'unsupported'
                elif not self.remaining_files or size > min(self.remaining_bytes, instructions._MAX_RULE_BYTES):
                    status = 'limit'
                else:
                    status = self.read(name, size)
        node = _node(name, kind, status, size if status == 'parsed' else None)
        self.nodes[name] = node
        return node

    def read(self, name: Path, size: int) -> str:
        self.remaining_files -= 1
        try:
            with (self.root / name).open('rb') as stream:
                data = stream.read(size)
            self.remaining_bytes -= len(data)
            if b'\x00' in data or len(data) != size:
                return 'unsupported'
            lines = data.decode('utf-8-sig').splitlines()
        except UnicodeError:
            return 'unsupported'
        except OSError:
            return 'unsafe'
        self.pending.append((name.as_posix(), lines, []))
        return 'parsed'

    def reference(self, source, scopes, number, raw, condition, negative):
        name, status = _relative(self.root, raw, source)
        target = override = None
        if name:
            node = self.resolve(name)
            status = node['status']
            if status != 'unsafe':
                target = node['id']
        if scopes and target and not condition:
            previous = next((self.requirements[p, name] for p in scopes[1:]
                             if (p, name) in self.requirements), None)
            if previous and previous[0] != negative:
                override = previous[1]
            self.requirements[scopes[0], name] = negative, dict(source=source, line=number)
        self.edges.append(dict(source=source, line=number, target=target, relation='reference',
                               condition=condition, status=status, negative=negative, overrides=override))
        if status != 'parsed':
            self.partial = True

    def collect(self):
        # Authorized documents join the queue exactly once. The shared file
        # budget also bounds the possible depth of the cycle check.
        for source, lines, scopes in self.pending:
            parent = next((self.rules[p] for p in scopes[1:] if p in self.rules), None)
            if parent:
                if len(self.edges) >= _MAX_EDGES:
                    self.limits.add('edges')
                    return
                self.edges.append(dict(source=source, line=1, target=parent, relation='inheritance',
                                       condition=None, status='parsed', negative=False, overrides=None))
            stack = [] if self.nodes[Path(source)]['kind'] in ('script', 'code') else None
            operator = ''
            for number, line in enumerate(lines, 1):
                if len(line) > _MAX_LINE:
                    self.limits.add('line_length')
                    operator = ''
                    continue
                if stack is not None:
                    # Carry only an unfinished operation, preserving the literal's line number.
                    if operator:
                        line = operator + ' ' + line.lstrip()
                    last = line.rstrip()[-1:]
                    operator = last if last in ('+', '/') else ''
                for clause, references in _clauses(line, stack):
                    condition = 'conditional' if _CONDITION.search(clause) else None
                    negative = bool(instructions._NEGATIVE.search(clause.casefold()))
                    for raw in references:
                        if len(self.edges) >= _MAX_EDGES:
                            self.limits.add('edges')
                            return
                        self.reference(source, scopes, number, raw, condition, negative)

    def scan(self) -> dict:
        self.collect()
        _mark_cycles(self.edges)
        return dict(nodes=[n for n in self.nodes.values() if n['status'] != 'unsafe'],
                    edges=self.edges, partial=self.partial or bool(self.limits), limits=sorted(self.limits))


def build_graph(project: Instructions, allowed_files: tuple[Path, ...] = ()) -> dict:
    """Follow explicit references from the bound rules, never from trace paths."""
    if not project.root:
        return dict(nodes=[], edges=[], partial=project.partial, limits=[])
    return _Graph(project, allowed_files).scan()
