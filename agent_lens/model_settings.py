"""Server-side dashboard profile. A saved endpoint never inherits another endpoint's key."""
from __future__ import annotations

import base64
import json
import os
import re
import secrets
import tempfile
import threading
from pathlib import Path
from urllib.parse import urlsplit

from . import advisor
from .advisor import AdvisorError, LocalModel

PRESETS = {
    'local': advisor.DEFAULT_URL,
    'deepseek': 'https://api.deepseek.com/v1',
    'openai': 'https://api.openai.com/v1',
    'qwen': 'https://dashscope.aliyuncs.com/compatible-mode/v1',
    'custom': '',
}
_QWEN = re.compile(
    r'https://(?:dashscope(?:-intl|-us)?|[a-z0-9-]+\.(?:cn-beijing|cn-hongkong|us-east-1|'
    r'ap-southeast-1|ap-northeast-1|eu-central-1)\.maas)\.aliyuncs\.com/compatible-mode/v1')
_FIELDS = {'provider', 'base_url', 'model', 'api_key', 'clear_key', 'revision'}


def _endpoint(provider, address):
    if (provider not in PRESETS or not address or len(address) > 1024
            or not re.fullmatch(r'[A-Za-z0-9._:~/\[\]-]+', address)):
        raise AdvisorError('invalid_endpoint')
    try:
        url = urlsplit(address)
        host, port = url.hostname, url.port
    except ValueError:
        raise AdvisorError('invalid_endpoint') from None
    if not host or port == 0 or any(seg in ('.', '..') for seg in url.path.split('/')):
        raise AdvisorError('invalid_endpoint')
    if ':' not in host and (len(host) > 253 or any(
            not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', label) for label in host.split('.'))):
        raise AdvisorError('invalid_endpoint')
    authority = (f'[{host}]' if ':' in host else host) + (f':{port}' if port else '')
    if url.netloc.lower() != authority:
        raise AdvisorError('invalid_endpoint')
    path = url.path.rstrip('/')
    if url.scheme == 'http':
        if (provider not in ('local', 'custom') or not port or host not in ('127.0.0.1', 'localhost', '::1')
                or (provider == 'local' and path not in ('', '/v1'))):
            raise AdvisorError('invalid_endpoint')
        return f'http://{authority}{path or "/v1"}'
    if url.scheme != 'https' or provider == 'local':
        raise AdvisorError('invalid_endpoint')
    endpoint = f'https://{authority}{path}'
    if (provider == 'custom' or endpoint == PRESETS[provider] or
            (provider == 'qwen' and _QWEN.fullmatch(endpoint)) or
            (provider == 'deepseek' and endpoint == 'https://api.deepseek.com')):
        return endpoint
    raise AdvisorError('invalid_endpoint')


def _dpapi(raw, binding, *, decrypt=False):
    """Protect a key for this Windows user and bind it to the selected service."""
    import ctypes as c
    from ctypes import wintypes as w

    class Blob(c.Structure):
        _fields_ = [('size', w.DWORD), ('data', c.c_void_p)]

    def blob(data):
        return Blob(len(data), c.cast(c.c_char_p(data), c.c_void_p))

    crypt = c.WinDLL('crypt32', use_last_error=True)
    operation = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    operation.argtypes = (c.POINTER(Blob), c.c_void_p, c.POINTER(Blob), c.c_void_p,
                          c.c_void_p, w.DWORD, c.POINTER(Blob))
    operation.restype = w.BOOL
    release = c.WinDLL('kernel32').LocalFree
    release.argtypes = (c.c_void_p,)
    release.restype = c.c_void_p
    out = Blob()
    # CRYPTPROTECT_UI_FORBIDDEN, user scope, no prompt or plaintext fallback.
    if not operation(blob(raw), None, blob(binding), None, None, 1, out):
        raise c.WinError(c.get_last_error())
    try:
        return c.string_at(out.data, out.size)
    finally:
        c.memset(out.data, 0, out.size)
        release(out.data)


def _store(path, record):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.parent.is_symlink() or (os.name != 'nt' and path.parent.stat().st_mode & 0o022):
        raise OSError('unsafe directory')
    # mkstemp is exclusive and owner-only on POSIX. Replace only after a full write.
    fd, temp_name = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(record, f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp_name, path)
    finally:
        Path(temp_name).unlink(missing_ok=True)


class _Cloud:
    """Cloud calls must pass through the dashboard's explicit consent path."""
    cloud = True

    def __init__(self, provider, endpoint, model, key):
        self.provider, self.endpoint, self.model, self._key = provider, endpoint, model, key

    def models(self):
        return [self.model]

    def review(self, *args, **kwargs):
        raise AdvisorError('consent_required')

    def _request(self, path, body=None):
        if not self._key and self.provider != 'custom':
            raise AdvisorError('key_required')
        return advisor.request(self.endpoint, path, body, key=self._key)


def _client(provider, endpoint, model, key):
    if not isinstance(model, str) or (model and not advisor._MODEL_ID.fullmatch(model)):
        raise AdvisorError('invalid_model')
    if key and (not re.fullmatch(r'[!-~]{1,2048}', key) or key == model or
                (len(key) >= 8 and (key in model or key in endpoint))):
        raise AdvisorError('invalid_key')
    if endpoint.startswith('https://'):
        return _Cloud(provider, endpoint, model, key)
    client = LocalModel('http://' + urlsplit(endpoint).netloc, model, key=key)
    client.provider, client.endpoint = provider, endpoint
    return client


def _discover(client):
    # Always fetch the live list, even if the saved model is pinned.
    try:
        response = client._request('models')
    except AdvisorError as exc:
        if client.provider != 'qwen' or str(exc) not in ('model_error', 'unsupported_format'):
            raise
        return _qwen_models(client)
    if not isinstance(response, dict) or not isinstance(response.get('data'), list):
        raise AdvisorError('invalid_response')
    return _model_ids(response['data'], 'id', client._key)


def _model_ids(rows, field, key):
    return sorted({name for row in rows if isinstance(row, dict)
                   and isinstance(name := row.get(field), str)
                   and advisor._MODEL_ID.fullmatch(name)
                   and not (key and (key == name or (len(key) >= 8 and key in name)))})


def _qwen_models(client):
    """DashScope workspaces may expose the native catalog only, on the same origin."""
    base = client.endpoint.removesuffix('/compatible-mode/v1') + '/api/v1'
    rows = []
    for page in range(1, 6):
        path = f'models?capabilities=TG&page_size=100&page_no={page}'
        data = advisor.request(base, path, key=client._key)
        output = data.get('output') if isinstance(data, dict) else None
        if not isinstance(output, dict) or not isinstance(output.get('models'), list):
            raise AdvisorError('invalid_response')
        rows.extend(output['models'])
        total = output.get('total')
        if not output['models'] or not isinstance(total, int) or len(rows) >= total:
            break
    return _model_ids(rows, 'model', client._key)


def _probe(client):
    # A fixed, bounded chat request checks generation access without session data.
    body = {'model': client.model, 'messages': [{'role': 'user', 'content': 'Reply only OK.'}],
            'stream': False}
    body['max_completion_tokens' if client.provider == 'openai' else 'max_tokens'] = 32
    if client.provider == 'deepseek':
        body['thinking'] = {'type': 'disabled'}
    if client.provider == 'qwen':
        body['enable_thinking'] = False
    response = client._request('chat/completions', body)
    try:
        text = response['choices'][0]['message']['content']
    except (IndexError, KeyError, TypeError):
        raise AdvisorError('invalid_response') from None
    if not isinstance(text, str) or not text.strip():
        raise AdvisorError('invalid_response')
    return {'ok': True}


class Settings:
    """One active profile, versioned across tabs. Discovery and tests are transient."""

    def __init__(self, initial: LocalModel, *, path=None, load_saved=True):
        self.path = Path(path) if path is not None else Path.home() / '.config' / 'agent-lens' / 'model.json'
        self._lock = threading.RLock()
        self._revision = secrets.token_urlsafe(18)
        self.client, self._inherited = initial, bool(initial._key)
        if not load_saved:
            return  # An explicit local startup override must win over saved cloud settings.
        try:
            self.client, self._inherited = self._load(initial)
        except (OSError, ValueError, TypeError, KeyError, RecursionError, AdvisorError):
            # Keep the dashboard usable if a profile cannot be read on this machine.
            # Don't overwrite it until the next explicit save.
            pass

    def _load(self, initial):
        if self.path.is_symlink() or self.path.parent.is_symlink():
            raise ValueError
        info = self.path.stat()
        if info.st_size > 32768 or (os.name != 'nt' and (info.st_uid != os.getuid() or info.st_mode & 0o077)):
            raise ValueError
        record = json.loads(self.path.read_text(encoding='utf-8'))
        provider, base, model = record['provider'], record['base_url'], record['model']
        endpoint = _endpoint(provider, base)
        if not model and endpoint.startswith('https://'):
            raise ValueError
        inherited = record.get('inherit_key') is True
        if inherited:
            if provider != 'local' or endpoint != initial.endpoint:
                raise ValueError
            key = initial._key
        elif os.name == 'nt':
            key = ''
            if record.get('protected_key'):
                raw = base64.b64decode(record['protected_key'], validate=True)
                key = _dpapi(raw, (provider + '\n' + endpoint).encode(), decrypt=True).decode()
        else:
            key = record['key']
        if not isinstance(key, str):
            raise ValueError
        return _client(provider, endpoint, model, key), inherited

    def _save(self, client, inherited):
        record = dict(provider=client.provider, base_url=client.endpoint, model=client.model)
        try:
            if inherited:
                record['inherit_key'] = True
            elif os.name == 'nt':
                if client._key:
                    binding = (client.provider + '\n' + client.endpoint).encode()
                    record['protected_key'] = base64.b64encode(_dpapi(client._key.encode(), binding)).decode()
            else:
                record['key'] = client._key
            _store(self.path, record)
        except (ValueError, OSError):
            raise AdvisorError('save_failed') from None
        self.client, self._inherited = client, inherited
        self._revision = secrets.token_urlsafe(18)
        return self.public()

    def public(self):
        with self._lock:
            client = self.client
            return dict(provider=client.provider, base_url=client.endpoint, model=client.model,
                        has_key=bool(client._key), cloud=client.cloud, revision=self._revision,
                        presets=PRESETS.copy())

    def handle(self, op, data):
        if op == 'settings' and data == {}:
            return self.public()
        if (op not in ('discover', 'test', 'save') or not isinstance(data, dict)
                or data.keys() - _FIELDS or type(data.get('clear_key', False)) is not bool
                or any(not isinstance(v, str) for k, v in data.items() if k != 'clear_key')):
            raise AdvisorError('invalid_request')
        provider, model = data.get('provider', ''), data.get('model', '').strip()
        endpoint = _endpoint(provider, data.get('base_url', ''))
        key, clear = data.get('api_key', ''), data.get('clear_key', False)
        if clear and key:
            raise AdvisorError('invalid_key')
        if not model and (op == 'test' or (op == 'save' and endpoint.startswith('https://'))):
            raise AdvisorError('invalid_model')
        with self._lock:
            if self._revision != data.get('revision'):
                raise AdvisorError('settings_changed')
            inherited = False
            if (not key and not clear and provider == self.client.provider and endpoint == self.client.endpoint):
                key, inherited = self.client._key, self._inherited
            if not key and provider not in ('local', 'custom') and not (clear and op == 'save'):
                raise AdvisorError('key_required')
            client = _client(provider, endpoint, model, key)
            if op == 'save':
                return self._save(client, inherited)
        # No lock during network operations. The request has its own immutable selection.
        if op == 'discover':
            return {'models': _discover(client)}
        return _probe(client)
