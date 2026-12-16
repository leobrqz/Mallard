import logging
import json
import math
import threading
import time
import typing as t

from jsonschema import validate
from jsonschema.exceptions import ValidationError

from app.classes.models.users import Users
from app.classes.helpers.helpers import Helpers
from app.classes.web.base_api_handler import BaseApiHandler

logger = logging.getLogger(__name__)
auth_log = logging.getLogger("auth")

PASSKEY_OPTIONS_RATE_LIMIT = 30
PASSKEY_VERIFY_RATE_LIMIT = 20
PASSKEY_RATE_LIMIT_WINDOW_SECONDS = 60
PASSKEY_RATE_LIMIT_MAX_KEYS = 2048


class FixedWindowRateLimiter:
    """Bounded in-memory fixed-window rate limiter keyed by client IP."""

    def __init__(
        self,
        limit: int,
        window_seconds: float,
        max_keys: int = 2048,
        clock: t.Optional[t.Callable[[], float]] = None,
    ):
        if limit < 1 or window_seconds <= 0 or max_keys < 1:
            raise ValueError("limit, window_seconds and max_keys must be positive")
        self.limit = int(limit)
        self.window_seconds = float(window_seconds)
        self.max_keys = int(max_keys)
        self._clock = clock or time.monotonic
        self._lock = threading.Lock()
        self._entries: t.Dict[str, t.Tuple[float, int]] = {}

    def _prune_expired(self, now: float) -> None:
        expired = [
            key
            for key, (window_start, _count) in self._entries.items()
            if now - window_start >= self.window_seconds
        ]
        for key in expired:
            del self._entries[key]

    def check(self, key: str) -> t.Tuple[bool, int]:
        """Record an attempt for ``key`` and report whether it is allowed.

        Returns:
            Tuple[bool, int]: ``(True, 0)`` when allowed, otherwise
            ``(False, retry_after)`` with seconds until the window resets.
        """
        now = self._clock()
        with self._lock:
            self._prune_expired(now)
            entry = self._entries.get(key)
            if entry is None:
                if len(self._entries) >= self.max_keys:
                    oldest = min(
                        self._entries,
                        key=lambda item: self._entries[item][0],
                    )
                    del self._entries[oldest]
                self._entries[key] = (now, 1)
                return True, 0
            window_start, count = entry
            if count >= self.limit:
                retry_after = self.window_seconds - (now - window_start)
                return False, max(1, math.ceil(retry_after))
            self._entries[key] = (window_start, count + 1)
            return True, 0

    def reset(self) -> None:
        """Forget all rate-limit windows."""
        with self._lock:
            self._entries.clear()

    def __len__(self) -> int:
        with self._lock:
            return len(self._entries)


_passkey_options_limiter = FixedWindowRateLimiter(
    PASSKEY_OPTIONS_RATE_LIMIT,
    PASSKEY_RATE_LIMIT_WINDOW_SECONDS,
    PASSKEY_RATE_LIMIT_MAX_KEYS,
)
_passkey_verify_limiter = FixedWindowRateLimiter(
    PASSKEY_VERIFY_RATE_LIMIT,
    PASSKEY_RATE_LIMIT_WINDOW_SECONDS,
    PASSKEY_RATE_LIMIT_MAX_KEYS,
)


def enforce_passkey_rate_limit(
    handler: BaseApiHandler, limiter: FixedWindowRateLimiter
) -> bool:
    """Rate-limit a passkey request by remote IP.

    Returns True when the request may proceed; otherwise writes a 429
    TOO_MANY_ATTEMPTS response with Retry-After and returns False.
    """
    allowed, retry_after = limiter.check(handler.get_remote_ip())
    if allowed:
        return True
    handler.set_header("Retry-After", str(retry_after))
    handler.finish_json(
        429,
        {
            "status": "error",
            "error": "TOO_MANY_ATTEMPTS",
            "error_data": "Too many passkey attempts. Try again shortly.",
        },
    )
    return False


passkey_login_options_schema = {
    "type": "object",
    "properties": {
        "username": {
            "type": "string",
            "maxLength": 20,
            "minLength": 3,
            "pattern": "^[a-zA-Z0-9_-]+$",
        },
    },
    "additionalProperties": False,
}

passkey_login_verify_schema = {
    "type": "object",
    "properties": {
        "challenge_id": {"type": "string"},
        "credential": {"type": "object"},
    },
    "required": ["challenge_id", "credential"],
    "additionalProperties": False,
}


class ApiAuthPasskeyLoginOptionsHandler(BaseApiHandler):
    def post(self):
        self.set_no_store_headers()
        if not enforce_passkey_rate_limit(self, _passkey_options_limiter):
            return
        if not self.controller.passkey.is_enabled():
            return self.finish_json(
                400,
                {
                    "status": "error",
                    "error": "PASSKEY_DISABLED",
                    "error_data": self.helper.translation.translate(
                        "passkey",
                        "disabled",
                        self.helper.get_setting("language"),
                    ),
                },
            )

        try:
            data = json.loads(self.request.body) if self.request.body else {}
        except json.decoder.JSONDecodeError as e:
            return self.finish_json(
                400, {"status": "error", "error": "INVALID_JSON", "error_data": str(e)}
            )

        try:
            validate(data, passkey_login_options_schema)
        except ValidationError as e:
            return self.finish_json(
                400,
                {
                    "status": "error",
                    "error": "INVALID_JSON_SCHEMA",
                    "error_data": str(e),
                },
            )

        username = data.get("username")

        result = self.controller.passkey.generate_authentication_options(username)

        # Always return options - don't reveal if user has passkeys or not
        # to prevent user enumeration. Auth will fail at verify step.
        return self.finish_json(
            200,
            {
                "status": "ok",
                "data": result,
            },
        )


class ApiAuthPasskeyLoginVerifyHandler(BaseApiHandler):
    def post(self):
        self.set_no_store_headers()
        if not enforce_passkey_rate_limit(self, _passkey_verify_limiter):
            return
        if not self.controller.passkey.is_enabled():
            return self.finish_json(
                400,
                {
                    "status": "error",
                    "error": "PASSKEY_DISABLED",
                    "error_data": self.helper.translation.translate(
                        "passkey",
                        "disabled",
                        self.helper.get_setting("language"),
                    ),
                },
            )

        try:
            data = json.loads(self.request.body)
        except json.decoder.JSONDecodeError as e:
            return self.finish_json(
                400, {"status": "error", "error": "INVALID_JSON", "error_data": str(e)}
            )

        try:
            validate(data, passkey_login_verify_schema)
        except ValidationError:
            return self.finish_json(
                401,
                {
                    "status": "error",
                    "error": "INCORRECT_CREDENTIALS",
                    "error_data": self.helper.translation.translate(
                        "login", "incorrect", self.helper.get_setting("language")
                    ),
                },
            )

        user_id = self.controller.passkey.verify_authentication(
            data["challenge_id"],
            data["credential"],
        )

        if not user_id:
            auth_log.error(f"Passkey authentication failed from {self.get_remote_ip()}")
            return self.finish_json(
                401,
                {
                    "status": "error",
                    "error": "INCORRECT_CREDENTIALS",
                    "error_data": self.helper.translation.translate(
                        "login", "incorrect", self.helper.get_setting("language")
                    ),
                },
            )

        user_data = Users.get_by_id(user_id)

        if not user_data.enabled:
            auth_log.error(
                f"Passkey login attempted for disabled user {user_id} "
                f"from {self.get_remote_ip()}"
            )
            return self.finish_json(
                403,
                {
                    "status": "error",
                    "error": "ACCOUNT_DISABLED",
                    "error_data": self.helper.translation.translate(
                        "login",
                        "accountDisabled",
                        self.helper.get_setting("language"),
                    ),
                },
            )

        token = self.controller.authentication.generate(
            user_id, {"mfa": True, "passkey": True}
        )

        user_data.last_ip = self.get_remote_ip()
        user_data.last_login = Helpers.get_time_as_string()
        user_data.save()

        self.controller.management.add_to_audit_log(
            user_id, "logged in via passkey", None, self.get_remote_ip()
        )

        auth_log.info(
            f"{user_data.username} authenticated via passkey "
            f"from {self.get_remote_ip()}"
        )

        expire_days = self.helper.get_setting("cookie_expire")
        if not expire_days:
            expire_days = "30"

        self.set_token_cookie(token, int(expire_days))

        return self.finish_json(
            200,
            {
                "status": "ok",
                "data": {
                    "token": token,
                    "user_id": str(user_id),
                },
            },
        )
