"""Conservative file access evidence from log inputs. Never execute trace text or open paths."""
from __future__ import annotations

import json
import ntpath
import posixpath
import re
from collections import defaultdict
from typing import Iterable

from .schema import Event


def _path(value, cwd, *, directory=False):
    """Resolve against the recorded working directory, not the dashboard's OS or cwd."""
    if not isinstance(value, str) or not value or value in ('-', '/dev/null'):
        return ''
    if not directory and (value in ('.', '..') or value.endswith(('/', '\\'))):
        return ''
    if re.search(r'[\x00-\x1f*?$`]|://|[<>|]', value):
        return ''
    if value.startswith(('~/', '~\\')):
        cwd = ''
    windows = bool(ntpath.splitdrive(value)[0] or ntpath.splitdrive(cwd)[0] or '\\' in value)
    if windows:
        return ntpath.normcase(ntpath.normpath(ntpath.join(cwd, value)))
    return posixpath.normpath(posixpath.join(cwd, value))


# Only inspect literal argument positions. Quoted command examples, patterns, comments
# and script bodies are not commands. A single compound invocation can read many files.
_SHELL = re.compile(
    r"""(?m)#[^\n]*|"(?:[^"`\\]|\\.|`.)*"|'(?:[^']|'')*'|"""
    r"""[;|&\n(),=<>]|(?:\\ |[^\s'"();|&,=<>])+"""
)
_READERS = {'get-content', 'gc', 'cat', 'type', 'head', 'tail', 'bat', 'less', 'more', 'nl',
            'select-string', 'sls', 'grep', 'rg', 'sed', 'awk'}
_VALUE_FLAGS = {'-encoding', '-totalcount', '-readcount', '-head', '-tail', '-first', '-last',
                '-delimiter', '-stream', '-filter', '-include', '-exclude', '-erroraction', '-ea',
                '-pattern', '-context', '-errorvariable', '-nlines', '--lines', '--bytes',
                '--color', '-g', '--glob', '-t', '--type', '-e', '--regexp', '--expression'}


def _operands(name, args, variables):
    if name == 'rg' and '--files' in args:
        return
    search = name in ('grep', 'rg', 'sed', 'awk')
    ps_search = name in ('select-string', 'sls')
    expect_pattern = search
    explicit_path = False
    args = iter(args)
    for word in args:
        flag = word.lower()
        if flag.startswith('-'):
            explicit_path = flag in ('-path', '-literalpath')
            if flag in ('-e', '--regexp', '--expression'):
                expect_pattern = False
            if (flag in _VALUE_FLAGS or (name in ('head', 'tail') and flag in ('-n', '-c'))
                    or (search and word in ('-A', '-B', '-C', '-m'))):
                next(args, None)
            continue
        if ps_search and not explicit_path:
            continue
        if expect_pattern:
            expect_pattern = False
            continue
        value = variables.get(word, word)
        if search and not posixpath.splitext(value)[1]:
            continue  # Directory searches don't identify the files read.
        yield value


def _shell(command, cwd, *, nested=False, writes=None):
    if not isinstance(command, str):
        return
    # Do not tokenize scripts piped via here-strings or here-docs as shell commands.
    command = re.split(r"""(?m)^\s*@['"]\s*$|<<-?\s*['"]?\w+""", command, maxsplit=1)[0]
    variables = {}
    words = []
    redirect = False
    for match in _SHELL.finditer(command + '\n'):
        token = match[0]
        if token.isdigit() and command[match.end():match.end()+1] == '>':
            continue  # File descriptor in e.g. 2>/dev/null.
        if token.startswith('#') or token == ',':
            continue
        if token not in (';', '|', '&', '\n', '(', ')', '<', '>'):
            if token.startswith(("'", '"')):
                token = token[1:-1]
            if redirect and writes is not None:
                if path := _path(token, cwd):
                    writes.append(path)
                redirect = False
                continue
            words.append(token.replace('\\ ', ' '))
            continue
        redirect = token == '>'
        if not words:
            continue
        if len(words) >= 3 and words[1] == '=':
            key, _, *words = words
            variables.pop(key, None)
            if len(words) == 1:
                variables[key] = words[0]
                words = []
                continue
        name, *args = words
        words = []
        name = ntpath.basename(name).lower().removesuffix('.exe')
        if name in ('cd', 'set-location') and args:
            cwd = _path(variables.get(args[-1], args[-1]), cwd, directory=True) or cwd
        elif not nested and name in ('sh', 'bash', 'zsh', 'pwsh', 'powershell'):
            if len(args) >= 2 and args[-2].lower() in ('-c', '-lc', '-command'):
                yield from _shell(args[-1], cwd, nested=True, writes=writes)
        elif name in ('set-content','add-content','out-file','tee') and writes is not None:
            flags = [a.lower() for a in args]
            index = next((flags.index(k)+1 for k in ('-path','-literalpath','-filepath') if k in flags), 0)
            if index < len(args) and not args[index].startswith('-'):
                if path := _path(variables.get(args[index], args[index]), cwd):
                    writes.append(path)
        elif name in _READERS:
            for arg in _operands(name, args, variables):
                if path := _path(arg, cwd):
                    yield path


# Lex literals before inspecting JS tool calls. A patch containing "tools.exec_command"
# must not be parsed as an actual invocation. Ignore dynamic JS and shell interpolation.
_JS_TOKEN = re.compile(
    r"""//[^\n]*|/\*[\s\S]*?\*/|"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'|"""
    r"""`(?:[^`\\]|\\.)*`|[\w$]+|[^\s]"""
)
_PATCH = re.compile(r'(?m)^\*\*\* (?:Add|Update|Delete) File: (.+)$')


def _literal(tokens, index, stored):
    if tokens[index:index + 3] == ['String', '.', 'raw']:
        literal = tokens[index + 3]
        return literal[1:-1] if literal.startswith('`') and tokens[index + 4] != '+' else ''
    if tokens[index:index + 2] == ['load', '(']:
        return stored.get(tokens[index + 2][1:-1], '')
    literal = tokens[index]
    if not literal.startswith(('"', "'", '`')) or tokens[index + 1] == '+':
        return ''
    try:
        if literal.startswith('"'):
            return json.loads(literal)
        return re.sub(r"""\\([ntr\\'"`])""", lambda m: {'n': '\n', 't': '\t', 'r': '\r'}.get(m[1], m[1]),
                      literal[1:-1])
    except ValueError:
        return ''


def _javascript(code, cwd, stored, reads, writes):
    commands = []
    tokens = [m[0] for m in _JS_TOKEN.finditer(code) if not m[0].startswith(('//', '/*'))]
    tokens += [''] * 10  # Sentinel look-ahead for truncated records.
    for i in range(len(tokens) - 10):
        if tokens[i:i+2] == ['store', '('] and tokens[i+3] == ',':
            stored[tokens[i+2][1:-1]] = _literal(tokens, i+4, stored)
        elif tokens[i:i+4] == ['eval', '(', 'load', '('] and tokens[i+5:i+8] == [')', ')', '(']:
            # Codex often stores a small reusable exec_command wrapper with a workdir.
            wrapper = stored.get(tokens[i+4][1:-1], '')
            if 'tools.exec_command(' in wrapper and re.search(r'\bcmd\b', wrapper):
                key = re.search(r"""workdir\s*:\s*load\(['"](\w+)['"]\)""", wrapper)
                directory = stored.get(key[1], '') if key else ''
                commands.append(_literal(tokens, i+8, stored))
                reads.extend(_shell(commands[-1], _path(directory, cwd, directory=True) or cwd))
        elif tokens[i:i+2] == ['tools', '.'] and tokens[i+3] == '(':
            tool = tokens[i+2]
            if tool == 'apply_patch':
                patch = _literal(tokens, i+4, stored)
                writes.extend(p for name in _PATCH.findall(patch) if (p := _path(name.strip(), cwd)))
            elif tool == 'exec_command' and tokens[i+4] == '{':
                args = {}
                for j in range(i+5, len(tokens) - 6):
                    if tokens[j] in ('}', '{'):
                        break
                    if tokens[j+1] == ':' and tokens[j].strip('"\'') in ('cmd', 'workdir', 'cwd'):
                        args[tokens[j].strip('"\'')] = _literal(tokens, j+2, stored)
                directory = args.get('workdir') or args.get('cwd') or ''
                commands.append(args.get('cmd'))
                reads.extend(_shell(commands[-1], _path(directory, cwd, directory=True) or cwd))
    return commands


def literal_exec_command(code: str) -> str:
    """Extract a single literal nested command. A batch has no unambiguous exit status."""
    writes = []
    commands = _javascript(code, '', {}, [], writes)
    if writes or len(commands) != 1 or not commands[0] or '$' in commands[0]:
        return ''
    return commands[0]


def _command(payload):
    cmd = payload
    if isinstance(payload, dict):
        cmd = payload.get('CommandLine') or payload.get('cmd') or payload.get('command') or payload.get('shell_command')
    if isinstance(cmd, list) and cmd and all(isinstance(w, str) for w in cmd):
        if len(cmd) >= 3 and cmd[-2].lower() in ('-c', '-lc', '-command'):
            return cmd[-1]
        return ' '.join("'" + word.replace("'", "''") + "'" for word in cmd)
    return cmd


def _direct(event):
    payload = event.input
    name = (event.tool or event.name).lower().replace('_', '-')
    if name in ('glob', 'list-dir', 'list-directory', 'list directory', 'web-search', 'websearch',
                'list-files', 'listfiles', 'search', 'search-files', 'searchfiles'):
        return []
    if isinstance(payload, list):
        return [entry.get('path') if isinstance(entry, dict) else entry for entry in payload]
    if isinstance(payload, dict):
        if (name in ('rg', 'grep') or 'search' in name) and not posixpath.splitext(event.path)[1]:
            return []
        for key in ('paths', 'Paths', 'files', 'file_paths', 'Path', 'AbsolutePath', 'TargetFile', 'path', 'file_path', 'filePath', 'filename', 'file', 'relative_path'):
            if payload.get(key):
                value = payload[key]
                return value if isinstance(value, list) else [value]
        if event.metadata.get('record_role') == 'patch_apply_end':
            return list(payload)
        if payload.get('cwd') == event.path or 'search' in name or name in ('grep', 'rg'):
            return []
    if 'patch' in name:
        if isinstance(payload, dict):
            payload = payload.get('patch') or payload.get('input')
        if isinstance(payload, str) and payload.lstrip().startswith('*** Begin Patch'):
            return _PATCH.findall(payload)
    return [event.path]


def annotate_file_access(events: Iterable[Event], session_root='') -> None:
    """Mark each evidenced operation once, on the invocation, in session order."""
    from .analyze import is_failure

    events = list(events)
    failed = {(e.session_id, e.parent_id) for e in events
              if e.parent_id and e.kind in ('tool_result', 'error') and is_failure(e)}
    directories = {}
    stores = defaultdict(dict)
    for e in events:
        sid = e.session_id
        if (e.source == 'antigravity' or e.metadata.get('record_role') in ('session_meta', 'turn_context')) and isinstance(e.metadata.get('cwd'), str):
            directories[sid] = e.metadata['cwd']
        if e.kind not in ('shell', 'tool_call', 'file_read', 'file_write'):
            e.metadata.pop('read_paths', None)
            e.metadata.pop('write_paths', None)
            continue
        reads = e.metadata['read_paths'] = []
        writes = e.metadata['write_paths'] = []
        excluded = e.status in ('pending', 'running','cancelled','canceled') or is_failure(e) or (sid, e.parent_id) in failed
        cwd = directories.get(sid, session_root or '')
        if isinstance(e.input, dict):
            directory = e.input.get('workdir') or e.input.get('cwd')
            cwd = _path(directory, cwd, directory=True) or cwd
        name = (e.tool or e.name).lower()
        if e.kind in ('file_read', 'file_write') or name in ('read_file', 'read', 'view_file', 'write_file', 'write'):
            paths = writes if e.kind == 'file_write' or name in ('write_file', 'write') else reads
            original = [v for v in _direct(e) if _path(v, cwd)]
            e.metadata['display_paths'] = original
            paths.extend(_path(v, cwd) for v in original)
            if e.source == 'antigravity':
                e.path = original[0] if original else ''
        elif name in ('exec', 'functions.exec') and isinstance(e.input, str) and ('tools.' in e.input or 'load(' in e.input):
            _javascript(e.input, cwd, stores[sid], reads, writes)
        elif e.kind == 'shell' or isinstance(e.input, dict):
            reads.extend(_shell(_command(e.input), cwd, writes=writes))
        e.metadata.update(attempt_reads=list(reads), attempt_writes=list(writes))
        if excluded:
            reads.clear()
            writes.clear()
