"""Shared stdlib-only secret and credential detection/redaction patterns."""
import re

CREDENTIAL_VALUE_RE = re.compile(
    r'(?i)(?:(?<![a-z0-9])sk-[a-z0-9]{16,}|ghp_[a-z0-9]{16,}|figd_[a-z0-9_-]{16,}|bearer\s+[a-z0-9._-]{16,}|-----begin [a-z ]*private key-----)'
)

SECRET_TEXT_PATTERNS = (
    re.compile(r'\bfigd_[A-Za-z0-9_-]{12,}\b'),
    re.compile(r'\bgh[pousr]_[A-Za-z0-9]{16,}\b'),
    re.compile(r'\bsk-[A-Za-z0-9_-]{16,}\b'),
    re.compile(r'\bAKIA[0-9A-Z]{16}\b'),
    re.compile(r'\b(?:github_pat_|glpat-|npm_|xox[abprs]-|[rs]k_live_|AIza)[A-Za-z0-9_-]{16,}'),
    re.compile(r'\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}'),
    re.compile(r'\bBearer\s+[A-Za-z0-9._-]{16,}'),
    re.compile(r'-----BEGIN [A-Z ]*PRIVATE KEY-----'),
    re.compile(r'(?:^|[\s"\'])/Users/[^/\s]+'),
    re.compile(r'(?i)\b(?:password|passwd|secret|api[_-]?key|access[_-]?token|client[_-]?secret)\s*[:=]\s*\S+'),
)

SENSITIVE_PATH_RE = re.compile(
    r'(?:^|[\s"\'=:(])(?:/users/|/home/|/private/|/var/folders/|/tmp/|/etc/|[a-z]:[\\/]|file://|https?://|wss?://|data:)',
    re.IGNORECASE,
)

SECRET_QUERY_RE = re.compile(
    r'([?&](?:access_token|refresh_token|id_token|sync_token|local_sync_token|chat_token|token|api_key|apikey|key|secret|password|capability|bearer|auth)=)[^&#\s"\'<>]*',
    re.IGNORECASE,
)
HOME_PATH_RE = re.compile(r'(?:/Users/[^/\s"\'<>]+|/home/[^/\s"\'<>]+|[A-Za-z]:\\Users\\[^\\/\s"\'<>]+)')
BEARER_RE = re.compile(r'Bearer\s+[A-Za-z0-9._~+/=-]{6,}')
CREDENTIAL_ENV_RE = re.compile(
    r'(?:^|_)(?:TOKEN|SECRET|PASSWORD|PASSWD|API_?KEY|ACCESS_KEY|PRIVATE_KEY|CREDENTIAL|WEBHOOK)(?:$|_)',
    re.IGNORECASE,
)
