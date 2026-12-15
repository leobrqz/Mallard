"""Per-command execution context: API access, server resolution, safety gates."""

from __future__ import annotations

import json
import os
import sys
from typing import Any, Optional

from .client import MallardClient
from .config import RuntimeContext
from .exit_codes import (
    ApiError,
    AuthError,
    ConflictError,
    MallardError,
    NotFoundError,
    UsageError,
    cancelled,
    confirmation_required,
)
from .output import Writer
from .redact import Redactor
from .registry import CommandSpec


class DryRunPlan(Exception):
    """Internal signal carrying a dry-run request preview."""

    def __init__(self, plan: dict[str, Any]):
        super().__init__("dry-run")
        self.plan = plan


def stdin_is_interactive() -> bool:
    """Return True only for a real interactive terminal (not NUL/pipe/redirect)."""
    try:
        if not sys.stdin.isatty():
            return False
    except Exception:
        return False
    if os.name == "nt":
        # Python on Windows reports isatty() == True for the NUL device; confirm
        # the stdin handle is actually a console with GetConsoleMode.
        try:
            import ctypes
            import msvcrt

            handle = msvcrt.get_osfhandle(sys.stdin.fileno())
            mode = ctypes.c_ulong()
            return bool(ctypes.windll.kernel32.GetConsoleMode(handle, ctypes.byref(mode)))
        except Exception:
            return False
    return True


class Context:
    def __init__(
        self,
        runtime: RuntimeContext,
        client: MallardClient,
        spec: CommandSpec,
        writer: Writer,
        redactor: Redactor,
        args: Any,
    ):
        self.runtime = runtime
        self.client = client
        self.spec = spec
        self.writer = writer
        self.redactor = redactor
        self.args = args
        self._servers_cache: Optional[list[dict[str, Any]]] = None
        self._resolved_server: Optional[str] = None

    # ------------------------------------------------------------------ API
    def get(self, path: str, *, params: Optional[dict[str, Any]] = None, **kwargs: Any) -> Any:
        return self.client.get(path, params=params, **kwargs)

    def post(
        self,
        path: str,
        *,
        json_body: Any = None,
        params: Optional[dict[str, Any]] = None,
        **kwargs: Any,
    ) -> Any:
        return self.client.post(path, json_body=json_body, params=params, **kwargs)

    def patch(
        self,
        path: str,
        *,
        json_body: Any = None,
        params: Optional[dict[str, Any]] = None,
        **kwargs: Any,
    ) -> Any:
        return self.client.patch(path, json_body=json_body, params=params, **kwargs)

    def delete(
        self,
        path: str,
        *,
        json_body: Any = None,
        params: Optional[dict[str, Any]] = None,
        **kwargs: Any,
    ) -> Any:
        return self.client.delete(path, json_body=json_body, params=params, **kwargs)

    # -------------------------------------------------------------- safety
    def _confirm(self, summary: str, *, strong: bool) -> None:
        runtime = self.runtime
        if runtime.yes:
            return
        if runtime.no_input or not stdin_is_interactive():
            raise confirmation_required(
                f"Confirmation required for {self.spec.name}: {summary}"
            )
        sys.stderr.write(f"\n{summary}\n")
        if strong:
            sys.stderr.write("This is a destructive action. Type 'yes' to confirm: ")
        else:
            sys.stderr.write("Proceed? [y/N]: ")
        sys.stderr.flush()
        line = sys.stdin.readline()
        answer = line.strip().lower() if line is not None else ""
        expected = answer == "yes" if strong else answer in ("y", "yes")
        if not expected:
            raise cancelled()

    def confirm(self, summary: str, *, strong: bool = False) -> None:
        self._confirm(summary, strong=strong)

    def dry_run_plan(self, plan: dict[str, Any]) -> None:
        plan = dict(plan)
        plan.setdefault("dry_run", True)
        plan.setdefault("command", self.spec.name)
        plan["body"] = self.redactor.redact_obj(plan.get("body"))
        raise DryRunPlan(plan)

    def mutate(
        self,
        method: str,
        path: str,
        *,
        json_body: Any = None,
        params: Optional[dict[str, Any]] = None,
        summary: Optional[str] = None,
        confirm: Optional[bool] = None,
        destructive: Optional[bool] = None,
        external: Optional[bool] = None,
        strong: Optional[bool] = None,
        server_id: Optional[str] = None,
        raw_body: Optional[bytes] = None,
        headers: Optional[dict[str, str]] = None,
        dry_run_redact_urls: bool = False,
        **kwargs: Any,
    ) -> Any:
        """Perform a mutation with dry-run preview and confirmation checks."""
        requires_confirm = self.spec.confirm if confirm is None else confirm
        is_destructive = self.spec.destructive if destructive is None else destructive
        is_external = self.spec.external if external is None else external
        is_strong = self.spec.strong_confirm if strong is None else strong
        summary_text = summary or f"{self.spec.summary} ({path})"

        if self.runtime.dry_run:
            plan_body = self.redactor.redact_obj(json_body)
            if dry_run_redact_urls and isinstance(plan_body, dict):
                for key in list(plan_body.keys()):
                    if str(key).lower() in ("url", "webhook_url", "discord_webhook_url"):
                        plan_body[key] = "[REDACTED]"
            plan = {
                "dry_run": True,
                "command": self.spec.name,
                "method": method.upper(),
                "path": path,
                "params": params or {},
                "body": plan_body,
                "summary": summary_text,
                "mutating": True,
                "destructive": bool(is_destructive),
                "external": bool(is_external),
                "requires_confirmation": bool(requires_confirm),
                "server_id": server_id,
            }
            if raw_body is not None:
                plan["body"] = f"<{len(raw_body)} bytes>"
            raise DryRunPlan(plan)

        if requires_confirm:
            self._confirm(summary_text, strong=bool(is_strong))

        return self.client.api(
            method,
            path,
            json_body=json_body,
            raw_body=raw_body,
            params=params,
            headers=headers,
            **kwargs,
        )

    # ------------------------------------------------------------ servers
    def _list_servers(self) -> list[dict[str, Any]]:
        if self._servers_cache is None:
            data = self.get("/api/v2/servers/")
            if isinstance(data, list):
                self._servers_cache = [s for s in data if isinstance(s, dict)]
            else:
                self._servers_cache = []
        return self._servers_cache

    def resolve_server(self) -> str:
        if self._resolved_server:
            return self._resolved_server
        candidate = self.runtime.explicit_server or self.runtime.server_id
        if candidate:
            candidate = str(candidate).strip()
            servers = self._list_servers()
            # Exact ID match first
            for row in servers:
                if str(row.get("server_id")) == candidate:
                    self._resolved_server = candidate
                    return candidate
            lowered = candidate.lower()
            name_matches = [
                str(row.get("server_id"))
                for row in servers
                if str(row.get("server_name") or "").lower() == lowered
            ]
            if len(name_matches) == 1:
                self._resolved_server = name_matches[0]
                return self._resolved_server
            if len(name_matches) > 1:
                raise UsageError(
                    f"Server name {candidate!r} is ambiguous; use the server ID",
                    code="AMBIGUOUS_SERVER",
                    hint="Matching IDs: " + ", ".join(name_matches),
                )
            # Not in authorized list: provide actionable error without leaking details
            raise NotFoundError(
                f"Server {candidate!r} was not found among servers authorized for this account",
                code="SERVER_NOT_FOUND",
                hint="Run `mallard servers list --json` to see authorized servers.",
            )

        servers = self._list_servers()
        if len(servers) == 1:
            self._resolved_server = str(servers[0].get("server_id"))
            return self._resolved_server
        if not servers:
            raise AuthError(
                "No servers are authorized for this account",
                code="NO_SERVER_ACCESS",
                hint="Ask a superuser to assign a role with server permissions.",
            )
        listing = ", ".join(
            f"{s.get('server_name')} ({s.get('server_id')})" for s in servers[:20]
        )
        raise UsageError(
            "No target server selected",
            code="SERVER_REQUIRED",
            hint=(
                f"Pass --server ID|NAME, set MALLARD_SERVER, or set a profile default server. "
                f"Authorized servers: {listing}"
            ),
        )

    def server_state(self, server_id: Optional[str] = None) -> dict[str, Any]:
        sid = server_id or self.resolve_server()
        data = self.get(f"/api/v3/mallard/servers/{sid}/overview/")
        return data if isinstance(data, dict) else {"server": {}, "stats": {}}

    def server_label(self, server_id: str, state: Optional[dict[str, Any]] = None) -> str:
        state = state or self.server_state(server_id)
        server = state.get("server") or {}
        stats = state.get("stats") or {}
        name = server.get("name") or server_id
        online = stats.get("online", server.get("online"))
        return f"{name} ({server_id}, online: {online if online is not None else 'unknown'})"

    def server_confirm_summary(self, server_id: str, action: str, *, extra: str = "") -> str:
        state = self.server_state(server_id)
        server = state.get("server") or {}
        stats = state.get("stats") or {}
        name = server.get("name") or server_id
        online = stats.get("online")
        players = stats.get("players") or []
        names = ", ".join(str(p.get("name")) for p in players if isinstance(p, dict) and p.get("name"))
        affected = f"; online players: {names or (str(online) if online else 'none')}"
        running = "running" if stats.get("running") else "stopped"
        text = f"{action} server {name} ({server_id}), currently {running}{affected}"
        if extra:
            text += f"; {extra}"
        return text

    # ---------------------------------------------------------------- misc
    def read_secret_stdin(
        self,
        *,
        prompt: str = "Secret: ",
        env_var: Optional[str] = None,
        strip: bool = True,
    ) -> str:
        if env_var:
            import os

            value = os.environ.get(env_var)
            if value is None or value == "":
                raise UsageError(f"Environment variable {env_var} is not set or empty")
            result = value.strip() if strip else value
            self.redactor.add_secret(result)
            return result
        if self.runtime.no_input or not stdin_is_interactive():
            line = sys.stdin.readline()
            if not line:
                raise UsageError(
                    "Expected secret on stdin but stdin was empty",
                    code="SECRET_REQUIRED",
                    hint="Pipe the secret via stdin or use the --*-env option.",
                )
            value = line.rstrip("\r\n")
        else:
            import getpass

            value = getpass.getpass(prompt)
        if not value:
            raise UsageError("Secret cannot be empty", code="SECRET_REQUIRED")
        result = value.strip() if strip else value
        self.redactor.add_secret(result)
        return result

    def read_password(self) -> str:
        value = self.read_secret_stdin(prompt="Password: ", strip=False)
        if not value:
            raise UsageError("Password cannot be empty")
        return value

    @staticmethod
    def parse_kv_json(raw: Optional[str], *, what: str = "JSON") -> Any:
        if raw is None:
            return None
        text = raw.strip()
        if text.startswith("@"):
            path = text[1:]
            try:
                with open(path, "r", encoding="utf-8") as handle:
                    text = handle.read()
            except OSError as exc:
                raise UsageError(f"Could not read {what} from {path}: {exc}") from exc
        if text == "-":
            text = sys.stdin.read()
        try:
            return json.loads(text)
        except ValueError as exc:
            raise UsageError(f"Invalid {what}: {exc}") from exc

    @staticmethod
    def parse_bool(value: str) -> bool:
        lowered = str(value).strip().lower()
        if lowered in ("1", "true", "yes", "on"):
            return True
        if lowered in ("0", "false", "no", "off"):
            return False
        raise UsageError(f"Expected a boolean (true/false), got {value!r}")
