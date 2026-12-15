"""Secret redaction for all CLI output.

Secrets are redacted from structured output, console text, errors and local
history unless a command explicitly returns a documented one-time secret view
(API token issue, TOTP enrollment/recovery codes).
"""

from __future__ import annotations

import copy
import re
from collections.abc import Iterable
from typing import Any

REDACTED = "[REDACTED]"

SENSITIVE_KEY_PARTS = (
    "password",
    "passwd",
    "secret",
    "token",
    "authorization",
    "api_key",
    "apikey",
    "cookie",
    "webhook_url",
    "recovery_code",
    "backup_code",
    "credential",
    "totp",
)

# Keys that are already intentionally masked by the backend and should not be
# blanked further.
SAFE_KEY_SUFFIXES = ("_masked", "_configured", "_present", "_count")

JWT_RE = re.compile(r"eyJ[A-Za-z0-9_-]{6,}\.[A-Za-z0-9_-]{6,}\.[A-Za-z0-9_-]{6,}")
BEARER_RE = re.compile(r"(?i)(Bearer\s+)[A-Za-z0-9._~+/=-]{6,}")
QUERY_TOKEN_RE = re.compile(
    r"(?i)([?&](?:token|api_key|apikey|key|password|secret|auth)=)[^&#\s\"']+"
)
KV_SECRET_RE = re.compile(
    r"(?i)(\b(?:token|api[_-]?key|password|passwd|secret|authorization)\s*=\s*)"
    r"(\"[^\"]*\"|'[^']*'|[^\s,;\"'}]+)"
)
COLON_SECRET_RE = re.compile(
    r"(?i)(\b(?:token|api[_-]?key|password|passwd|secret|authorization):)"
    r"([A-Za-z0-9._~+/=-]{12,})"
)
WEBHOOK_RE = re.compile(
    r"(?i)(https?://(?:[^\s\"'/]*\.)?(?:discord(?:app)?\.com|hooks\.slack\.com|"
    r"outlook\.office\.com|mattermost[^\s\"'/]*)/[^\s\"']*(?:webhooks?|services)/)"
    r"[^\s\"']+"
)
JSON_PASSWORD_RE = re.compile(
    r'(?i)("(?:password|passwd|token|secret|api[_-]?key|authorization)"\s*:\s*)"(?:[^"\\]|\\.)*"'
)


class Redactor:
    def __init__(self, secrets: Iterable[str] | None = None):
        self._secrets: list[str] = []
        if secrets:
            for value in secrets:
                self.add_secret(value)

    def add_secret(self, value: Any) -> None:
        if not isinstance(value, str):
            return
        text = value.strip()
        if len(text) >= 4 and text not in self._secrets:
            self._secrets.append(text)
            self._secrets.sort(key=len, reverse=True)

    def redact_text(self, text: str) -> str:
        if not text:
            return text
        out = text
        for secret in self._secrets:
            if secret and secret in out:
                out = out.replace(secret, REDACTED)
        out = JWT_RE.sub("[REDACTED_JWT]", out)
        out = BEARER_RE.sub(r"\1" + REDACTED, out)
        out = WEBHOOK_RE.sub(r"\1" + REDACTED, out)
        out = QUERY_TOKEN_RE.sub(r"\1" + REDACTED, out)
        out = KV_SECRET_RE.sub(r"\1" + REDACTED, out)
        out = COLON_SECRET_RE.sub(r"\1" + REDACTED, out)
        out = JSON_PASSWORD_RE.sub(r'\1"' + REDACTED + '"', out)
        return out

    @staticmethod
    def _is_sensitive_key(key: Any) -> bool:
        lowered = str(key).lower()
        if any(lowered.endswith(suffix) for suffix in SAFE_KEY_SUFFIXES):
            return False
        if lowered in ("otp", "otp_secret", "secret", "uri"):
            return True
        return any(part in lowered for part in SENSITIVE_KEY_PARTS)

    def redact_obj(self, value: Any, *, allow_keys: Iterable[str] | None = None) -> Any:
        allowed = {str(k).lower() for k in (allow_keys or ())}
        return self._redact_obj(value, allowed, inside_allowed=False)

    def _copy_allowed(self, value: Any) -> Any:
        return copy.deepcopy(value)

    CONTAINER_KEYS = {"api_keys", "totp", "tokens", "keys"}

    def _redact_obj(self, value: Any, allowed: set[str], inside_allowed: bool) -> Any:
        if inside_allowed:
            return self._copy_allowed(value)
        if isinstance(value, dict):
            out: dict[Any, Any] = {}
            for key, item in value.items():
                lowered = str(key).lower()
                if self._is_sensitive_key(key):
                    if lowered in allowed:
                        out[key] = self._copy_allowed(item)
                    elif isinstance(item, (bool, int, float)) or item is None:
                        out[key] = item
                    elif lowered in self.CONTAINER_KEYS and isinstance(item, (list, dict)):
                        out[key] = self._redact_obj(item, allowed, False)
                    else:
                        out[key] = REDACTED
                    continue
                if lowered in allowed:
                    out[key] = self._copy_allowed(item)
                    continue
                out[key] = self._redact_obj(item, allowed, False)
            return out
        if isinstance(value, (list, tuple)):
            return [self._redact_obj(item, allowed, False) for item in value]
        if isinstance(value, str):
            return self.redact_text(value)
        return value


def default_redactor() -> Redactor:
    return Redactor()
