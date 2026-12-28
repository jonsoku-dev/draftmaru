"""Secret resolution and redaction helpers for local metrics configuration."""
from __future__ import annotations

import os
from pathlib import Path
import re
import sys as _sys
from typing import Any
from urllib.parse import unquote

_TOOLS = Path(__file__).resolve().parents[1]
if str(_TOOLS) not in _sys.path:
    _sys.path.insert(0, str(_TOOLS))
import secret_patterns

_ENV_PATTERN = re.compile(r'\$\{([A-Za-z_][A-Za-z0-9_]*)\}')
_SECRET_QUERY = secret_patterns.SECRET_QUERY_RE
_HOME_PATH = secret_patterns.HOME_PATH_RE
_BEARER = secret_patterns.BEARER_RE
MAX_SECRET_FILE_BYTES = 16384


def redact_value(value: Any) -> str:
    """Strip credentials, tokens, and personal home paths from diagnostic text."""
    text = str(value)
    text = re.sub(r'([a-z][a-z0-9+.-]*://)[^/\s"\'<>]+@', r'\1', text, flags=re.IGNORECASE)
    text = _HOME_PATH.sub('[home]', text)
    text = _SECRET_QUERY.sub(r'\1[redacted]', text)
    text = _BEARER.sub('Bearer [redacted]', text)
    return text


def _read_private_secret_file(raw_path: str) -> str:
    path = Path(raw_path).expanduser().absolute()
    if path.is_symlink() or not path.is_file():
        raise ValueError('Secret file reference must be an existing regular file without symlinks')
    if os.name == 'posix':
        stat = path.stat()
        if stat.st_mode & 0o077 or stat.st_uid != os.getuid():
            raise ValueError('Secret file must have owner-only permissions (0600)')
    if path.stat().st_size > MAX_SECRET_FILE_BYTES:
        raise ValueError('Secret file exceeds 16 KiB limit')
    return path.read_text(encoding='utf-8').rstrip('\r\n')


class SecretResolver:
    """Resolve ${ENV_VAR} and file:/path references at send/auth time only."""

    def __init__(self, environ: dict[str, str] | None = None):
        self._environ = environ if environ is not None else os.environ

    def resolve(self, value: str) -> str:
        """Resolve secret references inside a configuration string."""
        if not isinstance(value, str):
            raise ValueError('Secret reference must be a string')
        if value.startswith('file:'):
            try:
                return _read_private_secret_file(value[5:])
            except OSError as exc:  # Callers report a ValueError. Anything else ends the thread of the sink.
                raise ValueError(f'Secret file cannot be read: {exc.strerror}') from None

        def replace_env(match: re.Match[str]) -> str:
            var = match.group(1)
            resolved = self._environ.get(var)
            if resolved is None or resolved == '':
                raise ValueError(f'Missing environment variable for secret reference: {var}')
            return resolved

        return _ENV_PATTERN.sub(replace_env, value)

    def resolve_headers(self, headers: dict[str, str] | None) -> dict[str, str]:
        """Resolve all header values without mutating the source mapping."""
        if not headers:
            return {}
        return {str(key): self.resolve(str(val)) for key, val in headers.items()}

    def inspect_refs(self, value: Any) -> list[dict[str, Any]]:
        """Inspect secret references in a config tree without ever returning secret values."""
        findings: list[dict[str, Any]] = []

        def walk(item: Any) -> None:
            if isinstance(item, dict):
                for val in item.values():
                    walk(val)
            elif isinstance(item, list):
                for val in item:
                    walk(val)
            elif isinstance(item, str):
                if item.startswith('file:'):
                    raw_path = item[5:]
                    try:
                        _read_private_secret_file(raw_path)
                        findings.append({'kind': 'file', 'ref': redact_value(raw_path), 'present': True, 'error': None})
                    except (OSError, ValueError) as exc:
                        findings.append({'kind': 'file', 'ref': redact_value(raw_path), 'present': False, 'error': redact_value(exc)})
                else:
                    for match in _ENV_PATTERN.finditer(item):
                        var = match.group(1)
                        present = bool(self._environ.get(var))
                        findings.append({
                            'kind': 'env',
                            'ref': var,
                            'present': present,
                            'error': None if present else f'Environment variable {var} is unset or empty',
                        })

        walk(value)
        return findings


# A bare random string without a key, a prefix or a known value stays. A check of its randomness would also remove the digests and
# IDs that the reports need. So callers pass the credentials that they read as `known`.
_PRIVATE_KEY = re.compile(
    r'-----BEGIN [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----.*?(?:-----END [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----|\Z)', re.DOTALL)
_URL = re.compile(r'\b[a-z][a-z0-9+.-]{0,31}://[^\s"\'<>]+', re.IGNORECASE)
_URL_SECRET_PARAM = re.compile(
    r'(?:^|[?&#;])(?:[a-z0-9_-]*(?:token|secret|password|passwd|signature|credential|api_?key|apikey)|sig|key|code|auth'
    r'|x-amz-[a-z-]+|x-goog-[a-z-]+|key-pair-id|policy|se|sp|sv|skoid|sktid)=', re.IGNORECASE)
_WEBHOOK = re.compile(
    r'\b((?:hooks\.slack(?:-gov)?\.com/(?:services|workflows|triggers)|discord(?:app)?\.com/api/webhooks)/)[^\s"\'<>]+',
    re.IGNORECASE)
_CREDENTIAL_HEADER = re.compile(
    r'\b((?:proxy-)?authorization|(?:set-)?cookie)["\']?[ \t]*+[:=][ \t]*+', re.IGNORECASE)
_AUTH_SCHEME = re.compile(r'["\']?(basic|bearer|token|digest|negotiate)[ \t]++', re.IGNORECASE)
_COOKIE_PAIR = re.compile(r'["\']?[!#$%&\'*+.^_`|~A-Za-z0-9-]{1,128}[ \t]*+=')
# Credentials carry a digit, base64 punctuation or inner capitals, unlike prose such as "Basic membership".
_SCHEME_CREDENTIAL = re.compile(
    r'\b((?i:bearer|basic))\s+(?=[A-Za-z0-9._~-]*[0-9+/=]|[A-Za-z0-9._~+/=-]+[A-Z])[A-Za-z0-9._~+/=-]{8,}')
_SEPARATOR = r'["\']?[ \t]*+[:=][ \t]*+'
_QUOTED_VALUE = r'"(?:\\.|[^"\\\r\n])*"|\'(?:\\.|[^\'\\\r\n])*\''
_VALUE = r'(?:' + _QUOTED_VALUE + r'|[^\s"\',;&<>{}]{6,})'
_SHORT_CREDENTIAL_ASSIGNMENT = re.compile(
    r'\b((?:(?:password|passwd|pwd|passphrase|api[_-]?key|access[_-]?key|비밀\s*번호)'
    r'["\']?\s*(?:=\s*|:\s*(?=[0-9]))|token\s*=\s*))[^\s"\',;&<>{}]+',
    re.IGNORECASE)
_CREDENTIAL_ASSIGNMENT = re.compile(
    r'\b([A-Za-z0-9_.-]{0,80}?(?:password|passwd|pwd|pass|passphrase|비밀\s*번호|secret|api[_-]?key|access[_-]?key|private[_-]?key'
    r'|credentials?|set-cookie|cookie|session[_-]?id)' + _SEPARATOR + r')' + _VALUE
    + r'|\b([A-Za-z0-9]{1,80}[_-]?token' + _SEPARATOR + r')' + _VALUE
    + r'|\b(token\s*=\s*|token["\']\s*:\s*)' + _VALUE,  # A bare "token:" is ordinary design-token prose.
    re.IGNORECASE)
_TOKEN_FORMATS = re.compile('|'.join((
    r'\bxox[abposr]-[A-Za-z0-9-]{10,}', r'\bxapp-[A-Za-z0-9-]{10,}', r'\bgh[pousr]_[A-Za-z0-9]{20,}',
    r'\bgithub_pat_[A-Za-z0-9_]{20,}', r'\bglpat-[A-Za-z0-9_-]{20,}', r'\bfigd_[A-Za-z0-9_-]{20,}',
    r'\bsk-[A-Za-z0-9_-]{20,}', r'\b[spr]k_(?:live|test)_[A-Za-z0-9]{10,}', r'\b(?:AKIA|ASIA)[0-9A-Z]{16}\b',
    r'\bAIza[0-9A-Za-z_-]{35}', r'\bnpm_[A-Za-z0-9]{36}',
    r'\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}',
)))
MIN_KNOWN_SECRET_CHARS = 8
REDACTED = '[redacted]'


def _redact_url(match: re.Match[str]) -> str:
    url = re.sub(r'^([a-z][a-z0-9+.-]*://)[^/?#@]+@', r'\1', match.group(0), flags=re.IGNORECASE)
    cut = min((index for index in (url.find('?'), url.find('#')) if index >= 0), default=-1)
    if cut >= 0 and _URL_SECRET_PARAM.search(unquote(url[cut:])):
        return url[:cut] + '?' + REDACTED
    return url


def _scrub_headers(text: str) -> str:
    lines = text.split('\n')
    for index, line in enumerate(lines):
        for match in _CREDENTIAL_HEADER.finditer(line):
            start = match.end()
            if start == len(line):
                continue
            scheme = ''
            if match.group(1).lower().endswith('cookie'):
                if not _COOKIE_PAIR.match(line, start):
                    continue
            elif named_scheme := _AUTH_SCHEME.match(line, start):
                scheme = named_scheme.group(1) + ' '
            lines[index] = line[:start] + scheme + REDACTED + ('\r' if line.endswith('\r') else '')
            break
    return '\n'.join(lines)


def _scrub_assignment(match: re.Match[str]) -> str:
    prefix = next(group for group in match.groups() if group is not None)
    value = match.group(0)[len(prefix):]
    quote = value[0] if value.startswith(('"', "'")) else ''
    return prefix + quote + REDACTED + quote


def scrub_secrets(text: str, known: tuple[str, ...] = ()) -> str:
    """Replace known credential values and common credential shapes; idempotent on its own output."""
    for secret in sorted({value for value in known if value}, key=len, reverse=True):
        if len(secret) >= MIN_KNOWN_SECRET_CHARS:
            text = text.replace(secret, REDACTED)
        else:
            text = re.sub(r'(?<!\w)' + re.escape(secret) + r'(?!\w)', REDACTED, text)
    text = _PRIVATE_KEY.sub('[redacted private key]', text)
    text = _URL.sub(_redact_url, text)
    text = _SECRET_QUERY.sub(r'\1' + REDACTED, text)
    text = _WEBHOOK.sub(r'\1' + REDACTED, text)
    text = _scrub_headers(text)
    text = _SCHEME_CREDENTIAL.sub(r'\1 ' + REDACTED, text)
    text = _CREDENTIAL_ASSIGNMENT.sub(_scrub_assignment, text)
    text = _SHORT_CREDENTIAL_ASSIGNMENT.sub(r'\1' + REDACTED, text)
    return _TOKEN_FORMATS.sub(REDACTED, text)
