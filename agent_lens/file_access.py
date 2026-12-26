"""Conservative file access evidence from log inputs. Never execute trace text or open paths."""
from __future__ import annotations

import ast
import json
import ntpath
import posixpath
import re
from collections import defaultdict
from hashlib import sha256
from typing import Iterable

from .instructions import runner
from .schema import Event


def _path(value, cwd, *, directory=False):
    """Resolve against the recorded working directory, not the dashboard's OS or cwd."""
    if not isinstance(value, str) or not value or value in ('-', '/dev/null'):
        return ''
    if not directory and (value in ('.', '..') or value.endswith(('/', '\\'))):
        return ''
    if (not value.strip() or re.search(r'[\x00-\x1f*?$`{}]|://|[<>|]|%[^%]+%', value)
            or value.strip(' \'"(),;=[]') == '' or value.count('(') != value.count(')')):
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
    r"""(?<!\S)\d*>&\d+|&&|\|\||[;|&\n(),=<>]|(?:\\ |[^\s'"();|&,=<>])+"""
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


def _op(ops, mode, **fields):
    ops.append(dict(mode=mode, order=len(ops), **fields))


def _test(words, cwd, ops, conditional=False):
    name = runner(' '.join(words))
    if (not name or not words or any(ch.isspace() for ch in words[0]) or
            any(w in ('--version', '--help', '-h', '--collect-only', '--listTests') for w in words)):
        return False
    # Match the actual target and cwd. Keep case and argument boundaries. An
    # unresolved parameter cannot establish recovery even if its spelling repeats.
    identity = json.dumps([cwd, words, name])
    target = '' if any(re.search(r'[$`{}]', w) for w in words) else sha256(identity.encode()).hexdigest()
    _op(ops, 'test', runner=name, target=target, conditional=conditional)
    return True


def _python(code, cwd, ops, depth):
    """Only unconditional, top-level, literal Python calls. No eval or imports from the trace."""
    if len(code) > 100_000:
        return
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError, RecursionError, OverflowError):
        return
    for line in tree.body:
        node = getattr(line, 'value', None)
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        fn, obj = node.func.attr, node.func.value
        if isinstance(obj, ast.Name) and node.args:
            arg = node.args[0]
            if obj.id == 'subprocess' and fn in ('run', 'call', 'check_output', 'check_call', 'Popen'):
                if isinstance(arg, (ast.List, ast.Tuple)) and all(
                        isinstance(x, ast.Constant) and isinstance(x.value, str) for x in arg.elts):
                    _test([x.value for x in arg.elts], cwd, ops)
                elif isinstance(arg, ast.Constant) and isinstance(arg.value, str) and depth < 3:
                    _shell(arg.value, cwd, ops, depth+1)
                else:
                    _op(ops, 'dynamic')
        if (isinstance(obj, ast.Call) and isinstance(obj.func, ast.Name) and obj.func.id == 'Path'
                and len(obj.args) == 1 and isinstance(obj.args[0], ast.Constant)):
            if fn in ('write_text', 'write_bytes', 'read_text', 'read_bytes'):
                _op(ops, fn.split('_')[0], path=_path(obj.args[0].value, cwd))


def _shell(command, cwd, ops, depth=0):
    """Record operations in lexical order. Conditional branches are not proof of execution."""
    if not isinstance(command, str) or depth >= 4:
        _op(ops, 'dynamic')
        return
    # Consume here-strings as one token. Only the interpreter in the pipeline
    # runs the body. Literal examples and comments must never create operations.
    ps_script = re.compile(r"""(?ms)^[ \t]*@(['"])\s*\n(.*?)^\1@[ \t]*\|[ \t]*python(?:3)?[ \t]+-""")
    py_script = re.compile(r"""(?ms)^[ \t]*python(?:3)?\s+-\s*<<-?\s*['"]?(\w+)['"]?\s*\n(.*?)^\1\s*$""")
    scripts = []

    def replace(m):
        scripts.append(m[2])
        return f'__script_{len(scripts)}'
    command = ps_script.sub(replace, py_script.sub(replace, command))
    command = re.split(r"""(?m)^\s*@['"]\s*$|<<-?\s*['"]?\w+""", command, maxsplit=1)[0]
    command = re.sub(r'(?s)<#.*?#>', '', command)
    variables = {}
    words = []
    redirect = False
    conditional = ''
    for match in _SHELL.finditer(command + '\n'):
        token = match[0]
        if token.isdigit() and command[match.end():match.end()+1] == '>':
            continue
        if token.startswith('#') or token == ',' or re.fullmatch(r'\d*>&\d+', token):
            continue
        if token not in (';', '|', '&', '&&', '||', '\n', '(', ')', '<', '>'):
            if token.startswith(("'", '"')):
                if not words and not redirect and command[:match.start()].rstrip().endswith('('):
                    words.append('__quoted_value__')
                token = token[1:-1]
            if redirect:
                _op(ops, 'write', path=_path(token, cwd))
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
        name = ntpath.basename(variables.get(name, name)).lower().removesuffix('.exe')
        guarded, conditional = conditional, token if token in ('&&', '||') else ''
        before = len(ops)
        if name in ('cd', 'set-location') and args:
            cwd = _path(variables.get(args[-1], args[-1]), cwd, directory=True) or cwd
        elif name in ('sh', 'bash', 'zsh', 'pwsh', 'powershell'):
            if len(args) >= 2 and args[-2].lower() in ('-c', '-lc', '-command'):
                _shell(args[-1], cwd, ops, depth+1)
        elif (name in ('set-content', 'add-content', 'out-file', 'tee', 'tee-object', 'touch', 'apply_patch')
              or name == 'new-item' and any(a.lower() in ('-itemtype', '-type') and
                     args[n+1].lower() == 'file' for n,a in enumerate(args[:-1]))):
            flags = [a.lower() for a in args]
            index = next((flags.index(k)+1 for k in ('-path','-literalpath','-filepath') if k in flags), 0)
            value = args[index] if index < len(args) and not args[index].startswith('-') else ''
            _op(ops, 'write', path=_path(variables.get(value, value), cwd))
        elif name in _READERS:
            for arg in _operands(name, args, variables):
                _op(ops, 'read', path=_path(arg, cwd))
        elif name.startswith('__script_') and scripts and name[9:].isdigit() and len(name) < 16:
            index = int(name[9:]) - 1
            if 0 <= index < len(scripts):
                _python(scripts[index], cwd, ops, depth)
        elif name.startswith('python') and args[:1] == ['-c'] and len(args) >= 2:
            _python(args[1], cwd, ops, depth)
        elif name.startswith('$') or name in ('iex', 'invoke-expression'):
            _op(ops, 'dynamic')
        else:
            args = [variables.get(a, a) for a in args]
            words_for_check = [name, *args]
            if name in ('npx', 'uv', 'poetry') and args:
                words_for_check = args[1:] if args[0] == 'run' else args
            _test(words_for_check, cwd, ops, guarded)
        if len(ops) == before:
            _op(ops, 'other', echo=name in ('echo', 'write-output', 'printf', 'write-host'))
        if guarded:
            for op in ops[before:]:
                op['conditional'] = guarded


# Lex literals before inspecting JS tool calls. A patch containing "tools.exec_command"
# must not be parsed as an actual invocation. Ignore dynamic JS and shell interpolation.
_JS_TOKEN = re.compile(
    r"""//[^\n]*|/\*[\s\S]*?\*/|"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'|"""
    r"""`(?:[^`\\]|\\.)*`|[\w$]+|[^\s]"""
)
_PATCH = re.compile(r'(?m)^\*\*\* (?:Add|Update|Delete) File: (.+)$')


def _literal(tokens, index, stored, variables):
    if tokens[index:index + 3] == ['String', '.', 'raw']:
        literal = tokens[index + 3]
        return literal[1:-1] if literal.startswith('`') and tokens[index + 4] != '+' else ''
    if tokens[index:index + 2] == ['load', '(']:
        return stored.get(tokens[index + 2][1:-1], '')
    literal = tokens[index]
    if tokens[index + 1] in ('+', '.', '['):
        return ''
    if not literal.startswith(('"', "'", '`')):
        return variables.get(literal, '')
    try:
        if literal.startswith('"'):
            return json.loads(literal)
        return re.sub(r"""\\([ntr\\'"`])""", lambda m: {'n': '\n', 't': '\t', 'r': '\r'}.get(m[1], m[1]),
                      literal[1:-1])
    except ValueError:
        return ''


def _javascript(code, cwd, stored, ops):
    commands = []
    tokens = [m[0] for m in _JS_TOKEN.finditer(code) if not m[0].startswith(('//', '/*'))]
    tokens += [''] * 14
    variables = {}
    parallel = bool(re.search(r'\bPromise\.(?:all|race|allSettled|any)\s*\(', code))
    literal = lambda index: _literal(tokens, index, stored, variables)
    # A function definition in a script is not an invocation. Keep known trivial
    # command wrappers separate from the commands later passed to them.
    skip = 0
    wrappers = set()
    for i in range(len(tokens) - 14):
        if i < skip:
            continue
        if tokens[i] in ('const', 'let', 'var') and tokens[i+2] == '=':
            variables[tokens[i+1]] = literal(i+3)
        if tokens[i:i+2] == ['=', '>'] or tokens[i] == 'function':
            level = 0
            skip = i+1
            while skip < len(tokens)-14:
                if tokens[skip] in ('{', '(', '['):
                    level += 1
                elif tokens[skip] in ('}', ')', ']'):
                    level -= 1
                    if level < 0 or (level == 0 and tokens[skip] == '}'):
                        break
                elif tokens[skip] in (';', ',') and level < 1:
                    break
                skip += 1
            start = max(0, i-12)
            if 'exec_command' in tokens[i:skip] and 'cmd' in tokens[i:skip]:
                for j in range(start, i):
                    if tokens[j] in ('const', 'let', 'var'):
                        wrappers.add(tokens[j+1])
            continue
        if tokens[i:i+2] == ['store', '('] and tokens[i+3] == ',':
            stored[tokens[i+2][1:-1]] = literal(i+4)
        elif tokens[i] in wrappers and tokens[i+1] == '(':
            commands.append(literal(i+2))
            _shell(commands[-1] or None, cwd, ops)
        elif tokens[i:i+4] == ['eval', '(', 'load', '('] and tokens[i+5:i+8] == [')', ')', '(']:
            wrapper = stored.get(tokens[i+4][1:-1], '')
            folder = re.search(r"""workdir\s*:\s*load\(['"](\w+)['"]\)""", wrapper)
            directory = stored.get(folder[1], '') if folder else ''
            root = _path(directory, cwd, directory=True) or cwd
            arg = literal(i+8)
            if re.search(r'WriteAll(?:Text|Bytes)|Set-Content|\.write_(?:text|bytes)\(', wrapper, re.I):
                _op(ops, 'write', path=_path(arg, root))
            elif 'tools.exec_command(' in wrapper and re.search(r'\bcmd\b', wrapper):
                commands.append(arg)
                _shell(arg or None, root, ops)
            else:
                # Excerpts can omit the wrapper definition. Its argument is a
                # hint only, requiring a paired runner result for confirmation.
                possible = []
                _shell(arg, root, possible)
                check = next((op for op in possible if op['mode'] == 'test'), {})
                _op(ops, 'dynamic', runner=check.get('runner', ''), target=check.get('target', ''),
                    no_test=bool(arg and not check))
        elif tokens[i:i+2] == ['tools', '.'] and tokens[i+3] == '(':
            tool = tokens[i+2]
            if tool == 'apply_patch':
                names = _PATCH.findall(literal(i+4))
                for name in names or ['']:
                    _op(ops, 'write', path=_path(name.strip(), cwd))
            elif tool == 'exec_command':
                args = {}
                if tokens[i+4] == '{':
                    for j in range(i+5, len(tokens) - 12):
                        if tokens[j] in ('}', '{'):
                            break
                        name = tokens[j].strip('"\'')
                        if name in ('cmd', 'workdir', 'cwd'):
                            args[name] = literal(j+2) if tokens[j+1] == ':' else variables.get(name)
                directory = args.get('workdir') or args.get('cwd') or ''
                commands.append(args.get('cmd'))
                _shell(commands[-1] or None, _path(directory, cwd, directory=True) or cwd, ops)
    if parallel:
        for op in ops:
            op['order'] = None
    return commands


def literal_exec_command(code: str) -> str:
    """Extract a single literal nested command. A batch has no unambiguous exit status."""
    ops = []
    commands = _javascript(code, '', {}, ops)
    if any(x['mode'] == 'write' for x in ops) or len(commands) != 1 or not commands[0] or '$' in commands[0]:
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
    from .boundaries import scope

    events = list(events)
    excluded_calls = {(scope(e), e.parent_id) for e in events
                      if e.parent_id and e.kind in ('tool_result', 'error')
                      and (is_failure(e) or e.status in ('cancelled', 'canceled'))}
    directories = {}
    stores = defaultdict(dict)
    for e in events:
        sid = scope(e)
        if (e.source == 'antigravity' or e.metadata.get('record_role') in ('session_meta', 'turn_context')) and isinstance(e.metadata.get('cwd'), str):
            directories[sid] = e.metadata['cwd']
        if e.kind not in ('shell', 'tool_call', 'file_read', 'file_write'):
            e.metadata.pop('read_paths', None)
            e.metadata.pop('write_paths', None)
            continue
        reads = e.metadata['read_paths'] = []
        writes = e.metadata['write_paths'] = []
        ops = e.metadata['operations'] = []
        excluded = (e.status in ('pending', 'running', 'cancelled', 'canceled')
                    or is_failure(e) or (sid, e.parent_id) in excluded_calls)
        cwd = directories.get(sid, session_root or '')
        if isinstance(e.input, dict):
            directory = e.input.get('workdir') or e.input.get('cwd')
            cwd = _path(directory, cwd, directory=True) or cwd
        name = (e.tool or e.name).lower()
        if name in ('write_stdin', 'functions.write_stdin', 'wait', 'functions.wait', 'update_steps'):
            e.metadata.update(attempt_reads=[], attempt_writes=[])
            continue
        if e.kind in ('file_read', 'file_write') or name in ('read_file', 'read', 'view_file', 'write_file', 'write'):
            paths = writes if e.kind == 'file_write' or name in ('write_file', 'write') else reads
            original = [v for v in _direct(e) if _path(v, cwd)]
            e.metadata['display_paths'] = original
            for v in _direct(e) or ['']:
                _op(ops, 'write' if paths is writes else 'read', path=_path(v, cwd))
            if e.source == 'antigravity':
                e.path = original[0] if original else ''
        elif name in ('exec', 'functions.exec') and (isinstance(e.input, str)
                or isinstance(e.input, dict) and isinstance(e.input.get('code'), str)):
            script = e.input if isinstance(e.input, str) else e.input['code']
            if name == 'functions.exec' or e.source == 'codex' or 'tools.' in script or 'load(' in script:
                _javascript(script, cwd, stores[sid], ops)
            else:
                _shell(script, cwd, ops)
        elif e.kind == 'shell' or isinstance(e.input, dict):
            if command := _command(e.input):
                _shell(command, cwd, ops)
        reads.extend(op['path'] for op in ops if op['mode'] == 'read' and op['path'])
        writes.extend(op['path'] for op in ops if op['mode'] == 'write' and op['path'])
        e.metadata.update(attempt_reads=list(reads), attempt_writes=list(writes))
        if excluded:
            reads.clear()
            writes.clear()
