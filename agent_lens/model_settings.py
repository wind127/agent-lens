"""Server-side dashboard profiles. A saved endpoint never inherits another endpoint's key."""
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
_FIELDS = {'provider', 'base_url', 'model', 'api_key', 'clear_key', 'revision', 'name', 'profile_id'}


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
    """One active selection, multiple named profiles, versioned across tabs. Discovery and tests are transient."""

    def __init__(self, initial: LocalModel, *, path=None, load_saved=True):
        self.path = Path(path) if path is not None else Path.home() / '.config' / 'agent-lens' / 'model.json'
        self._lock = threading.RLock()
        self._revision = secrets.token_urlsafe(18)
        self._initial = initial
        self.client = initial
        self._active, self._profiles = '', {}
        try:
            active, profiles = self._load()
        except (OSError, ValueError, TypeError, KeyError, RecursionError, AdvisorError):
            # Keep startup usable without silently overwriting unreadable credentials.
            self._unreadable = self.path.is_symlink() or self.path.exists()
        else:
            self._unreadable = False
            self._profiles = profiles
            if load_saved and active:
                self._active, self.client = active, profiles[active][0]

    def _load(self):
        if self.path.is_symlink() or self.path.parent.is_symlink():
            raise ValueError
        info = self.path.stat()
        if info.st_size > 1024 * 1024 or (os.name != 'nt' and (info.st_uid != os.getuid() or info.st_mode & 0o077)):
            raise ValueError
        record = json.loads(self.path.read_text(encoding='utf-8'))
        if not isinstance(record, dict):
            raise ValueError
        # The active record stays compatible with v0.9. No replacement until an explicit save.
        if 'version' not in record:
            record['id'] = secrets.token_urlsafe(12)
        elif record['version'] != 2:
            raise ValueError
        if not record.get('id') and record.get('others') == []:
            return '', {}
        records = [record] + record.get('others', [])
        profiles = {}
        for row in records:
            if not isinstance(row, dict) or not re.fullmatch(r'[\w-]{16}', row['id']) or row['id'] in profiles:
                raise ValueError
            profiles[row['id']] = self._decode(row)
        return record['id'], profiles

    def _decode(self, record):
        initial = self._initial
        provider, base, model = record['provider'], record['base_url'], record['model']
        endpoint = _endpoint(provider, base)
        if not model and endpoint.startswith('https://'):
            raise ValueError
        inherited = record.get('inherit_key') is True
        if inherited:
            if provider != 'local':
                raise ValueError
            # A temporary startup override must not hide unrelated profiles or
            # carry its environment secret to a different saved destination.
            key = initial._key if endpoint == initial.endpoint else ''
        elif os.name == 'nt':
            key = ''
            if record.get('protected_key'):
                raw = base64.b64decode(record['protected_key'], validate=True)
                key = _dpapi(raw, (provider + '\n' + endpoint).encode(), decrypt=True).decode()
        else:
            key = record['key']
        if not isinstance(key, str):
            raise ValueError
        client = _client(provider, endpoint, model, key)
        return client, inherited, self._name(record.get('name', ''), key)

    @staticmethod
    def _name(name, key):
        if (not isinstance(name, str) or len(name) > 50 or (name and not name.isprintable())
                or (key and (key == name or len(key) >= 8 and key in name))):
            raise AdvisorError('invalid_profile')
        return name.strip()

    @staticmethod
    def _encode(identifier, profile):
        client, inherited, name = profile
        record = dict(id=identifier, name=name, provider=client.provider, base_url=client.endpoint, model=client.model)
        if inherited:
            record['inherit_key'] = True
        elif os.name == 'nt':
            if client._key:
                binding = (client.provider + '\n' + client.endpoint).encode()
                record['protected_key'] = base64.b64encode(_dpapi(client._key.encode(), binding)).decode()
        else:
            record['key'] = client._key
        return record

    def _save(self, active, profiles):
        if self._unreadable:
            raise AdvisorError('save_failed')
        if len(profiles) > 48:
            raise AdvisorError('profile_limit')
        try:
            record = self._encode(active, profiles[active]) if active else {}
            record['version'] = 2
            record['others'] = [self._encode(k, v) for k, v in profiles.items() if k != active]
            _store(self.path, record)
        except (ValueError, OSError):
            raise AdvisorError('save_failed') from None
        self._active, self._profiles = active, profiles
        self.client = profiles[active][0] if active else self._initial
        self._revision = secrets.token_urlsafe(18)
        return self.public()

    @staticmethod
    def _summary(client):
        return dict(provider=client.provider, base_url=client.endpoint, model=client.model,
                    has_key=bool(client._key), cloud=client.cloud)

    def public(self):
        with self._lock:
            profiles = [dict(id=k, name=name, **self._summary(client))
                        for k, (client, _, name) in self._profiles.items()]
            return dict(**self._summary(self.client), revision=self._revision, presets=PRESETS.copy(),
                        profile_id=self._active, profiles=profiles)

    def handle(self, op, data):
        if op == 'settings' and data == {}:
            return self.public()
        if (op not in ('activate', 'remove', 'discover', 'test', 'save') or not isinstance(data, dict)
                or data.keys() - _FIELDS or type(data.get('clear_key', False)) is not bool
                or any(not isinstance(v, str) for k, v in data.items() if k != 'clear_key')):
            raise AdvisorError('invalid_request')
        with self._lock:
            if self._revision != data.get('revision'):
                raise AdvisorError('settings_changed')
            pid = data.get('profile_id', self._active)
            if pid and pid not in self._profiles:
                raise AdvisorError('invalid_profile')
            if op in ('activate', 'remove'):
                if not pid or set(data) != {'profile_id', 'revision'}:
                    raise AdvisorError('invalid_request')
                if op == 'activate':
                    return self._save(pid, self._profiles)
                profiles = self._profiles.copy()
                del profiles[pid]
                active = self._active if self._active in profiles else next(iter(profiles), '')
                return self._save(active, profiles)

            provider, model = data.get('provider', ''), data.get('model', '').strip()
            endpoint = _endpoint(provider, data.get('base_url', ''))
            key, clear = data.get('api_key', ''), data.get('clear_key', False)
            if clear and key:
                raise AdvisorError('invalid_key')
            if not model and (op == 'test' or (op == 'save' and endpoint.startswith('https://'))):
                raise AdvisorError('invalid_model')
            current, inherit, name = self._profiles.get(pid, (self._initial, bool(self._initial._key), ''))
            inherited = False
            if provider != current.provider or endpoint != current.endpoint:
                pid, name = '', ''  # A new destination always creates a separate profile.
            elif not key and not clear and (pid or 'profile_id' not in data):
                key, inherited = current._key, inherit
            if not key and provider not in ('local', 'custom') and not (clear and op == 'save'):
                raise AdvisorError('key_required')
            client = _client(provider, endpoint, model, key)
            if op == 'save':
                pid = pid or secrets.token_urlsafe(12)
                name = self._name(data.get('name', name), key)
                return self._save(pid, {**self._profiles, pid: (client, inherited, name)})
        # No lock during network operations. The request has its own immutable selection.
        if op == 'discover':
            return {'models': _discover(client)}
        return _probe(client)
