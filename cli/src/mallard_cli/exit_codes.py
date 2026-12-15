"""Deterministic CLI exit codes and structured errors."""

from __future__ import annotations

from typing import Any, Optional

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_USAGE = 2
EXIT_AUTH = 3
EXIT_NOT_FOUND = 4
EXIT_CONFLICT = 5
EXIT_TIMEOUT = 6
EXIT_PARTIAL = 7

EXIT_CODES = {
    "success": {"code": 0, "description": "Command completed successfully."},
    "usage": {
        "code": 2,
        "description": "Invalid usage, validation failure, missing --yes, or refused --dry-run.",
    },
    "auth_permission": {
        "code": 3,
        "description": "Missing/expired credentials, disabled account, permission denial, or rate limit.",
    },
    "not_found": {"code": 4, "description": "The requested resource was not found."},
    "conflict_offline": {
        "code": 5,
        "description": "Conflict, offline/unavailable target server, conflicting resource state, or user cancellation.",
    },
    "timeout": {"code": 6, "description": "The operation timed out."},
    "partial_unknown": {
        "code": 7,
        "description": "Network failure, upstream/internal error, external service failure, or interrupted/partial stream.",
    },
}


class MallardError(Exception):
    """Base structured error rendered to stderr with a deterministic exit code."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "ERROR",
        exit_code: int = EXIT_ERROR,
        http_status: Optional[int] = None,
        details: Any = None,
        hint: Optional[str] = None,
    ):
        super().__init__(message)
        self.message = message
        self.code = code
        self.exit_code = exit_code
        self.http_status = http_status
        self.details = details
        self.hint = hint

    def to_dict(self) -> dict:
        out: dict[str, Any] = {
            "code": self.code,
            "message": self.message,
            "exit_code": self.exit_code,
        }
        if self.http_status is not None:
            out["http_status"] = self.http_status
        if self.hint:
            out["hint"] = self.hint
        if self.details is not None:
            out["details"] = self.details
        return out


class UsageError(MallardError):
    def __init__(self, message: str, *, code: str = "USAGE", hint: str | None = None):
        super().__init__(message, code=code, exit_code=EXIT_USAGE, hint=hint)


class ConfigError(MallardError):
    def __init__(self, message: str, *, code: str = "CONFIG_ERROR", hint: str | None = None):
        super().__init__(message, code=code, exit_code=EXIT_ERROR, hint=hint)


class AuthError(MallardError):
    def __init__(
        self,
        message: str,
        *,
        code: str = "AUTH_REQUIRED",
        http_status: int | None = None,
        details: Any = None,
        hint: str | None = None,
    ):
        super().__init__(
            message,
            code=code,
            exit_code=EXIT_AUTH,
            http_status=http_status,
            details=details,
            hint=hint,
        )


class NotFoundError(MallardError):
    def __init__(
        self,
        message: str,
        *,
        code: str = "NOT_FOUND",
        http_status: int | None = 404,
        details: Any = None,
        hint: str | None = None,
    ):
        super().__init__(
            message,
            code=code,
            exit_code=EXIT_NOT_FOUND,
            http_status=http_status,
            details=details,
            hint=hint,
        )


class ConflictError(MallardError):
    def __init__(
        self,
        message: str,
        *,
        code: str = "CONFLICT",
        http_status: int | None = 409,
        details: Any = None,
        hint: str | None = None,
    ):
        super().__init__(
            message,
            code=code,
            exit_code=EXIT_CONFLICT,
            http_status=http_status,
            details=details,
            hint=hint,
        )


class TimeoutErrorCli(MallardError):
    def __init__(self, message: str, *, code: str = "TIMEOUT", details: Any = None):
        super().__init__(
            message,
            code=code,
            exit_code=EXIT_TIMEOUT,
            details=details,
        )


class PartialError(MallardError):
    def __init__(
        self,
        message: str,
        *,
        code: str = "NETWORK_ERROR",
        http_status: int | None = None,
        details: Any = None,
        hint: str | None = None,
    ):
        super().__init__(
            message,
            code=code,
            exit_code=EXIT_PARTIAL,
            http_status=http_status,
            details=details,
            hint=hint,
        )


class ApiError(MallardError):
    """Error returned by the Mallard/Crafty HTTP API."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "API_ERROR",
        http_status: int | None = None,
        details: Any = None,
        hint: str | None = None,
    ):
        if code in {
            "DEFAULT_POLICY",
            "SERVER_RUNNING",
            "BACKUP_IN_PROGRESS",
            "NO_BACKUP_POLICY",
            "SPARK_ALREADY_RUNNING",
            "CONFIRMATION_REQUIRED",
            "CANCELLED",
        }:
            exit_code = EXIT_CONFLICT
        elif http_status in (401, 403, 429) or code in {
            "NOT_AUTHORIZED",
            "INCORRECT_CREDENTIALS",
            "ACCOUNT_DISABLED",
            "PASSWORD_AUTH_DISABLED",
            "TOO_MANY_ATTEMPTS",
            "SERVER_LIMIT_REACHED",
            "INVALID_TOKEN",
            "LOGIN_FAILED",
        }:
            exit_code = EXIT_AUTH
        elif http_status == 404 or code in {"NOT_FOUND", "SERVER_NOT_FOUND", "PLUGIN_NOT_FOUND"}:
            exit_code = EXIT_NOT_FOUND
        elif http_status in (409, 423, 507) or code in {"SERVER_OFFLINE", "SERVER_NOT_READY"}:
            exit_code = EXIT_CONFLICT
        elif http_status == 408 or code in {"BRIDGE_TIMEOUT"}:
            exit_code = EXIT_TIMEOUT
        elif http_status in (400, 405, 413, 415, 422) and code not in {"BRIDGE_UNAVAILABLE"}:
            exit_code = EXIT_USAGE
        elif http_status in (500, 502, 503, 504) or code in {
            "BRIDGE_UNAVAILABLE",
            "MODRINTH_UNAVAILABLE",
            "MODRINTH_ERROR",
            "DISCORD_TEST_FAILED",
            "PLUGIN_DOWNLOAD_FAILED",
        }:
            exit_code = EXIT_TIMEOUT if http_status == 504 else EXIT_PARTIAL
        else:
            exit_code = EXIT_PARTIAL
        super().__init__(
            message,
            code=code,
            exit_code=exit_code,
            http_status=http_status,
            details=details,
            hint=hint,
        )


def confirmation_required(message: str, *, hint: str | None = None) -> UsageError:
    return UsageError(
        message,
        code="CONFIRMATION_REQUIRED",
        hint=hint or "Re-run with --yes in a non-interactive session (or --dry-run to preview).",
    )


def cancelled(message: str = "Operation cancelled by user") -> ConflictError:
    return ConflictError(message, code="CANCELLED", http_status=None)
