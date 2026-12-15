"""Panel, authentication, CLI profile and OpenMetrics commands."""

from __future__ import annotations

import os
import sys
from typing import Any

from .. import SCHEMA_VERSION, __version__
from ..config import (
    ConfigStore,
    normalize_url,
    public_config_view,
    public_profile_view,
)
from ..exit_codes import AuthError, ConfigError, MallardError, UsageError
from ..output import CliResult
from ..redact import Redactor
from ..registry import CommandSpec, Registry, list_schema, object_schema


# --------------------------------------------------------------------- auth
def cmd_auth_login(ctx, args):
    from ..client import MallardClient

    from ..context import stdin_is_interactive

    username = args.username or os.environ.get("MALLARD_USERNAME")
    if not username:
        if ctx.runtime.no_input or not stdin_is_interactive():
            raise UsageError("Username is required (use --username or MALLARD_USERNAME)")
        sys.stderr.write("Username: ")
        sys.stderr.flush()
        username = sys.stdin.readline().strip()
    if not username:
        raise UsageError("Username cannot be empty")

    password = None
    if args.password_env:
        password = os.environ.get(args.password_env)
        if not password:
            raise UsageError(f"Environment variable {args.password_env} is not set or empty")
    elif args.password_stdin:
        password = sys.stdin.readline().rstrip("\r\n")
        if not password:
            raise UsageError("No password received on stdin")
    else:
        if ctx.runtime.no_input or not stdin_is_interactive():
            raise UsageError(
                "Password required in non-interactive mode",
                hint="Pass --password-stdin (pipe the password) or --password-env VAR.",
            )
        import getpass

        password = getpass.getpass("Password: ")
    if not password:
        raise UsageError("Password cannot be empty")
    ctx.redactor.add_secret(password)

    totp = args.totp or os.environ.get("MALLARD_TOTP")
    backup_code = args.backup_code or os.environ.get("MALLARD_BACKUP_CODE")
    if totp:
        ctx.redactor.add_secret(totp)
    if backup_code:
        ctx.redactor.add_secret(backup_code)

    body: dict[str, Any] = {"username": username.lower(), "password": password}
    if totp:
        body["totp"] = totp.strip()
    if backup_code:
        body["backup_code"] = backup_code.strip()

    data = ctx.client.api("POST", "/api/v2/auth/login/", json_body=body, auth=False)
    token = None
    if isinstance(data, dict):
        token = data.get("token")
    if not token:
        raise AuthError("Login response did not include a session token", code="LOGIN_FAILED")
    ctx.redactor.add_secret(token)

    profile_name = ctx.runtime.profile_name
    profile = ctx.runtime.store.update_profile(profile_name, token=token)
    ctx.runtime.store.save()
    ctx.runtime.token = token
    ctx.runtime.token_source = "profile"
    ctx.runtime.store.data["profiles"][profile_name]["token"] = token
    ctx.client.token = token
    ctx.client.redactor.add_secret(token)

    me = ctx.get("/api/v3/mallard/me/")
    result = dict(me) if isinstance(me, dict) else {"user": me}
    result["authenticated"] = True
    result["profile"] = profile_name
    result["url"] = ctx.runtime.url
    result["token_saved"] = True
    warnings = list(result.get("warnings") or [])
    if isinstance(data, dict) and data.get("warning"):
        warnings.append(str(data["warning"]))
    return CliResult(result, warnings=warnings)


def cmd_auth_logout(ctx, args):
    profile_name = ctx.runtime.profile_name
    had_token = bool(ctx.runtime.token)
    invalidated = False
    if ctx.runtime.dry_run:
        if args.invalidate_all:
            ctx.dry_run_plan(
                {
                    "method": "POST",
                    "path": "/api/v2/auth/invalidate_tokens/",
                    "body": None,
                    "summary": "Invalidate all session tokens for the signed-in account",
                    "mutating": True,
                    "destructive": True,
                    "requires_confirmation": True,
                }
            )
        ctx.dry_run_plan(
            {
                "method": "LOCAL",
                "path": str(ctx.runtime.config_file),
                "body": {"profile": profile_name, "token": None},
                "summary": f"Clear stored token for profile {profile_name!r}",
                "mutating": True,
                "destructive": False,
                "requires_confirmation": False,
            }
        )
    if args.invalidate_all:
        data = ctx.mutate(
            "POST",
            "/api/v2/auth/invalidate_tokens/",
            summary="Invalidate all session tokens for the signed-in account",
            confirm=True,
            destructive=True,
        )
        invalidated = True
    else:
        if had_token:
            try:
                ctx.post("/api/v3/mallard/logout/")
            except MallardError:
                pass
    profile = ctx.runtime.store.data["profiles"][profile_name]
    profile["token"] = None
    ctx.runtime.store.save()
    return CliResult(
        {
            "logged_out": True,
            "profile": profile_name,
            "token_removed": had_token,
            "all_sessions_invalidated": invalidated,
        }
    )


def cmd_auth_whoami(ctx, args):
    data = ctx.get("/api/v3/mallard/me/")
    return CliResult(data)


def cmd_auth_token_set(ctx, args):
    env_var = args.from_env
    token = ctx.read_secret_stdin(prompt="API token: ", env_var=env_var)
    if len(token) < 8:
        raise UsageError("Token is too short to be valid")
    # Verify before saving so a bad token does not overwrite a working session.
    probe = ctx.client.__class__(
        ctx.runtime.url,
        token=token,
        tls_verify=ctx.runtime.tls_verify,
        timeout=ctx.runtime.timeout,
        redactor=ctx.redactor,
    )
    me = probe.get("/api/v3/mallard/me/")
    profile_name = ctx.runtime.profile_name
    ctx.runtime.store.update_profile(profile_name, token=token)
    ctx.runtime.store.save()
    return CliResult(
        {
            "saved": True,
            "profile": profile_name,
            "url": ctx.runtime.url,
            "token_configured": True,
            "user": (me or {}).get("user") if isinstance(me, dict) else None,
            "product": (me or {}).get("product") if isinstance(me, dict) else None,
        }
    )


# ------------------------------------------------------------------- config
def cmd_config_path(ctx, args):
    return CliResult({"config_path": str(ctx.runtime.store.path)})


def cmd_config_show(ctx, args):
    return CliResult(public_config_view(ctx.runtime.store))


def _profile_output(ctx, name: str) -> dict[str, Any]:
    store = ctx.runtime.store
    profile = store.data["profiles"][name]
    view = public_profile_view(name, profile)
    view["name"] = name
    view["active"] = name == store.data.get("active_profile")
    return view


def cmd_config_profiles(ctx, args):
    store = ctx.runtime.store
    items = [_profile_output(ctx, name) for name in store.profile_names()]
    return CliResult(items)


def cmd_config_profile_show(ctx, args):
    store = ctx.runtime.store
    name = args.name or store.data.get("active_profile")
    if name not in store.data["profiles"]:
        raise ConfigError(f"Profile {name!r} does not exist")
    return CliResult(_profile_output(ctx, name))


def _profile_kwargs(args) -> dict[str, Any]:
    fields: dict[str, Any] = {}
    if getattr(args, "tls_verify", None) is not None:
        fields["tls_verify"] = bool(args.tls_verify)
    if getattr(args, "timeout", None) is not None:
        fields["timeout"] = args.timeout
    if getattr(args, "credential_helper", None) is not None:
        fields["credential_helper"] = args.credential_helper
    if getattr(args, "clear_credential_helper", False):
        fields["clear_credential_helper"] = True
    if getattr(args, "default_server", None) is not None:
        fields["server_id"] = args.default_server
    if getattr(args, "clear_default_server", False):
        fields["clear_server_id"] = True
    if getattr(args, "clear_token", False):
        fields["clear_token"] = True
    return fields


def cmd_config_profile_create(ctx, args):
    store = ctx.runtime.store
    fields = _profile_kwargs(args)
    if getattr(args, "token_stdin", False) or getattr(args, "token_env", None):
        token = ctx.read_secret_stdin(prompt="Token: ", env_var=args.token_env)
        fields["token"] = token
    profile = store.create_profile(args.name, url=args.url, **fields)
    if args.use:
        store.set_active(args.name)
    store.save()
    return CliResult(_profile_output(ctx, args.name))


def cmd_config_profile_set(ctx, args):
    store = ctx.runtime.store
    fields = _profile_kwargs(args)
    if getattr(args, "token_stdin", False) or getattr(args, "token_env", None):
        token = ctx.read_secret_stdin(prompt="Token: ", env_var=args.token_env)
        fields["token"] = token
    if not fields and args.url is None:
        raise UsageError("No profile fields were supplied to update")
    store.update_profile(args.name, url=args.url, **fields)
    store.save()
    return CliResult(_profile_output(ctx, args.name))


def cmd_config_profile_use(ctx, args):
    store = ctx.runtime.store
    store.set_active(args.name)
    store.save()
    return CliResult({"active_profile": args.name})


def cmd_config_profile_delete(ctx, args):
    store = ctx.runtime.store
    store.delete_profile(args.name)
    store.save()
    return CliResult({"deleted": args.name, "active_profile": store.data.get("active_profile")})


def add_config_profile_update_args(parser, *, require_url: bool = False):
    parser.add_argument("name", metavar="NAME", help="Profile name")
    parser.add_argument("--url", required=require_url, help="Panel URL, e.g. https://127.0.0.1:8443")
    parser.add_argument("--tls-verify", dest="tls_verify", action="store_true", default=None,
                        help="Verify the panel TLS certificate.")
    parser.add_argument("--no-tls-verify", dest="tls_verify", action="store_false", default=None,
                        help="Do not verify the panel TLS certificate (self-signed local panels).")
    parser.add_argument("--timeout", type=float, default=None, help="Request timeout in seconds.")
    parser.add_argument("--credential-helper", default=None, metavar="CMD",
                        help="Command that prints the API/session token to stdout.")
    parser.add_argument("--clear-credential-helper", action="store_true",
                        help="Remove the configured credential helper.")
    parser.add_argument("--default-server", default=None, metavar="ID|NAME",
                        help="Default server for server-scoped commands.")
    parser.add_argument("--clear-default-server", action="store_true",
                        help="Clear the default server.")
    parser.add_argument("--token-stdin", action="store_true",
                        help="Read a token from stdin and store it in the profile.")
    parser.add_argument("--token-env", metavar="VAR", default=None,
                        help="Read a token from this environment variable and store it.")
    parser.add_argument("--clear-token", action="store_true", help="Remove the stored token.")


# -------------------------------------------------------------------- panel
def _public_version(ctx) -> dict[str, Any]:
    return ctx.get("/api/v2/", auth=False)


def cmd_panel_health(ctx, args):
    check = ctx.get("/api/v2/crafty/check/", auth=False)
    version_payload: Any = None
    version_error = None
    try:
        version_payload = _public_version(ctx)
    except MallardError as exc:
        version_error = exc.message
    return CliResult(
        {
            "reachable": True,
            "url": ctx.runtime.url,
            "health": check,
            "version": version_payload.get("version") if isinstance(version_payload, dict) else None,
            "version_error": version_error,
            "cli_version": __version__,
            "schema_version": SCHEMA_VERSION,
        }
    )


def cmd_panel_version(ctx, args):
    payload = _public_version(ctx)
    return CliResult(
        {
            "cli_version": __version__,
            "panel": payload,
            "backend_version": payload.get("version") if isinstance(payload, dict) else None,
            "schema_version": SCHEMA_VERSION,
        }
    )


def cmd_panel_status(ctx, args):
    me = ctx.get("/api/v3/mallard/me/")
    out = dict(me) if isinstance(me, dict) else {"data": me}
    out["authenticated"] = True
    out["profile"] = ctx.runtime.profile_name
    out["url"] = ctx.runtime.url
    out["token_source"] = ctx.runtime.token_source
    return CliResult(out)


def cmd_panel_metrics(ctx, args):
    target = args.target
    sid = None
    if target == "panel":
        path = "/metrics/"
    elif target == "host":
        path = "/metrics/host/"
    elif target == "server":
        sid = ctx.resolve_server()
        path = f"/metrics/servers/{sid}/"
    else:
        raise UsageError("Metrics target must be panel, host or server")
    content, content_type = ctx.client.text("GET", path, accept="text/plain, */*")
    return CliResult(
        {
            "target": target,
            "server_id": sid,
            "content_type": content_type,
            "content": content,
        }
    )


def register(registry: Registry) -> None:
    registry.add(CommandSpec(
        name="auth.login",
        summary="Sign in and store a session token in the active profile",
        description=(
            "Authenticates against the normal Crafty login API. Password and MFA inputs are read "
            "from stdin/env/interactive prompt; the session token is stored in the CLI profile and "
            "never printed."
        ),
        aliases=(),
        handler=cmd_auth_login,
        configure=lambda p: (
            p.add_argument("-u", "--username", metavar="USER", help="Panel username (or MALLARD_USERNAME)."),
            p.add_argument("--password-stdin", action="store_true", help="Read the password from stdin."),
            p.add_argument("--password-env", metavar="VAR", help="Read the password from an environment variable."),
            p.add_argument("--totp", metavar="CODE", default=None, help="6-digit TOTP code when MFA is enabled."),
            p.add_argument("--backup-code", metavar="CODE", default=None, help="Single-use recovery code."),
        ),
        notes="MFA accounts require --totp/--backup-code (or MALLARD_TOTP/MALLARD_BACKUP_CODE).",
        output_schema=object_schema({
            "authenticated": {"type": "boolean"},
            "user": {"type": "object"},
            "servers": {"type": "array"},
            "product": {"type": "object"},
            "profile": {"type": "string"},
        }),
        examples=["mallard auth login --username admin --password-stdin",
                  "printf '%s\\n' \"$PASS\" | mallard auth login -u admin --password-stdin"],
    ))
    registry.add(CommandSpec(
        name="auth.logout",
        summary="Clear the stored profile token (optionally invalidate all account sessions)",
        handler=cmd_auth_logout,
        configure=lambda p: (
            p.add_argument("--invalidate-all", action="store_true",
                           help="Invalidate all session tokens for the account (requires --yes)."),
        ),
        mutating=True,
        destructive=True,
        confirm=False,
        output_schema=object_schema({"logged_out": {"type": "boolean"}}),
    ))
    registry.add(CommandSpec(
        name="auth.whoami",
        summary="Show the signed-in user, accessible servers, product version and bridge status",
        handler=cmd_auth_whoami,
        output_schema=object_schema({"user": {"type": "object"}, "servers": {"type": "array"}}),
    ))
    registry.add(CommandSpec(
        name="auth.token.set",
        summary="Validate and store an API/session token in the active profile",
        description="Reads a token from stdin (or --from-env VAR), verifies it against /me, and stores it in the profile.",
        handler=cmd_auth_token_set,
        configure=lambda p: (
            p.add_argument("--from-env", metavar="VAR", default=None,
                           help="Read the token from this environment variable instead of stdin."),
        ),
        output_schema=object_schema({"saved": {"type": "boolean"}, "token_configured": {"type": "boolean"}}),
    ))

    registry.add(CommandSpec(
        name="config.path",
        summary="Print the CLI config file path",
        handler=cmd_config_path,
        output_schema=object_schema({"config_path": {"type": "string"}}),
    ))
    registry.add(CommandSpec(
        name="config.show",
        summary="Show CLI profiles and environment overrides with secrets redacted",
        handler=cmd_config_show,
        output_schema=object_schema({"active_profile": {"type": "string"}, "profiles": {"type": "object"}}),
    ))
    registry.add(CommandSpec(
        name="config.profile.list",
        summary="List CLI profiles",
        handler=cmd_config_profiles,
        output_schema=list_schema(object_schema({"name": {"type": "string"}, "url": {"type": "string"}})),
        columns=["name", "active", "url", "tls_verify", "timeout", "token_configured"],
    ))
    registry.add(CommandSpec(
        name="config.profile.show",
        summary="Show one CLI profile with secrets redacted",
        handler=cmd_config_profile_show,
        configure=lambda p: p.add_argument("name", nargs="?", metavar="NAME", help="Profile name (default: active)."),
        output_schema=object_schema({"name": {"type": "string"}, "url": {"type": "string"}}),
    ))
    registry.add(CommandSpec(
        name="config.profile.create",
        summary="Create a CLI profile for a panel URL",
        handler=cmd_config_profile_create,
        configure=lambda p: (
            add_config_profile_update_args(p, require_url=True),
            p.add_argument("--use", action="store_true", help="Make the new profile active."),
        ),
        output_schema=object_schema({"name": {"type": "string"}, "url": {"type": "string"}}),
        examples=["mallard config profile create local --url https://127.0.0.1:8443 --no-tls-verify --use"],
    ))
    registry.add(CommandSpec(
        name="config.profile.set",
        summary="Update an existing CLI profile",
        handler=cmd_config_profile_set,
        configure=add_config_profile_update_args,
        output_schema=object_schema({"name": {"type": "string"}, "url": {"type": "string"}}),
    ))
    registry.add(CommandSpec(
        name="config.profile.use",
        summary="Switch the active CLI profile",
        handler=cmd_config_profile_use,
        configure=lambda p: p.add_argument("name", metavar="NAME", help="Profile name"),
        output_schema=object_schema({"active_profile": {"type": "string"}}),
    ))
    registry.add(CommandSpec(
        name="config.profile.delete",
        summary="Delete a non-active CLI profile",
        handler=cmd_config_profile_delete,
        configure=lambda p: p.add_argument("name", metavar="NAME", help="Profile name"),
        output_schema=object_schema({"deleted": {"type": "string"}}),
    ))

    registry.add(CommandSpec(
        name="panel.health",
        summary="Check whether the panel backend is reachable (no authentication required)",
        handler=cmd_panel_health,
        output_schema=object_schema({"reachable": {"type": "boolean"}, "version": {"type": ["string", "null"]}}),
    ))
    registry.add(CommandSpec(
        name="panel.version",
        summary="Show CLI and backend version information",
        handler=cmd_panel_version,
        output_schema=object_schema({"cli_version": {"type": "string"}, "backend_version": {"type": ["string", "null"]}}),
    ))
    registry.add(CommandSpec(
        name="panel.status",
        summary="Show authenticated panel status, account, servers and integrations",
        handler=cmd_panel_status,
        output_schema=object_schema({"authenticated": {"type": "boolean"}, "user": {"type": "object"}, "servers": {"type": "array"}}),
    ))
    metrics_spec = dict(
        summary="Fetch preserved OpenMetrics/Prometheus text for the panel, host, or a server",
        description="Reads /metrics/, /metrics/host/ or /metrics/servers/{id}/ using the normal authenticated API authorization.",
        handler=cmd_panel_metrics,
        server_scoped=True,
        configure=lambda p: p.add_argument("target", choices=["panel", "host", "server"], help="Metrics endpoint target."),
        output_style="text",
        output_schema=object_schema({"target": {"type": "string"}, "content": {"type": "string"}}),
    )
    registry.add(CommandSpec(name="panel.metrics", **metrics_spec))
    alias_spec = dict(metrics_spec)
    alias_spec["summary"] = "Alias for panel metrics"
    registry.add(CommandSpec(name="panel.openmetrics", **alias_spec))
