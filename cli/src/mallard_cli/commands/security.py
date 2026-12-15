"""Self-service security, API keys, MFA/recovery codes, passkeys, users and roles."""

from __future__ import annotations

import json
import os
import re
from typing import Any

from ..context import Context
from ..exit_codes import ApiError, AuthError, NotFoundError, UsageError
from ..output import CliResult
from ..registry import CommandSpec, Registry, list_schema, object_schema

MASK8_RE = re.compile(r"^[01]{8}$")
MASK3_RE = re.compile(r"^[01]{3}$")


def cmd_security_show(ctx, args):
    data = ctx.get("/api/v3/mallard/security/")
    return CliResult(data)


def _user_path(user: str) -> str:
    user = str(user or "@me")
    if user in ("@me", "me", "self"):
        return "@me"
    if not re.match(r"^\d+$", user):
        raise UsageError("--user must be @me or a numeric user ID")
    return user


def _key_user_path(ctx, user: str) -> str:
    """API key routes accept numeric user IDs only; resolve @me via /me."""
    resolved = _user_path(user)
    if resolved != "@me":
        return resolved
    me = ctx.get("/api/v3/mallard/me/")
    uid = ((me or {}).get("user") or {}).get("id") if isinstance(me, dict) else None
    if not uid:
        raise AuthError("Could not resolve the current user ID", code="USER_RESOLUTION_FAILED")
    return str(uid)


# ---------------------------------------------------------------- API keys
def cmd_api_keys_list(ctx, args):
    user = _key_user_path(ctx, args.user)
    data = ctx.get(f"/api/v2/users/{user}/key/")
    keys = data if isinstance(data, list) else []
    return CliResult(keys)


def cmd_api_keys_create(ctx, args):
    user = _key_user_path(ctx, args.user)
    body = {
        "name": args.name,
        "full_access": bool(args.full_access),
        "server_permissions_mask": args.server_mask,
        "crafty_permissions_mask": args.crafty_mask,
    }
    if not re.match(r"^[01]{8}$", body["server_permissions_mask"]):
        raise UsageError("--server-mask must be 8 bits (0/1), e.g. 11111111")
    if not re.match(r"^[01]{3}$", body["crafty_permissions_mask"]):
        raise UsageError("--crafty-mask must be 3 bits (0/1), e.g. 000")
    summary = (
        f"Create API key {args.name!r} for user {user} "
        f"(full_access={body['full_access']}, server mask {body['server_permissions_mask']}, "
        f"crafty mask {body['crafty_permissions_mask']})"
    )
    data = ctx.mutate(
        "PATCH",
        f"/api/v2/users/{user}/key/",
        json_body=body,
        summary=summary,
        confirm=False,
    )
    key_id = (data or {}).get("id") if isinstance(data, dict) else None
    out = dict(data) if isinstance(data, dict) else {"result": data}
    out.update({"user": user, "name": args.name, "token_issued": False})
    if key_id is not None:
        out["hint"] = f"Run `mallard security api-keys issue {key_id} --user {user}` to show the one-time token."
    return CliResult(out)


def cmd_api_keys_issue(ctx, args):
    user = _key_user_path(ctx, args.user)
    data = ctx.get(f"/api/v2/users/{user}/key/{args.id}/")
    if not isinstance(data, str) or not data:
        raise UsageError("Backend did not return an API token for this key", code="TOKEN_ISSUE_FAILED")
    ctx.redactor.add_secret(data)
    return CliResult(
        {
            "id": args.id,
            "user": user,
            "token": data,
            "one_time_view": True,
            "warning": "This token is shown once by this command; store it securely and never paste it into logs.",
        },
        allow_secret_keys=("token",),
        warnings=["One-time secret output: store this API token securely; it will not be shown again by the CLI."],
    )


def cmd_api_keys_delete(ctx, args):
    user = _key_user_path(ctx, args.user)
    summary = f"DELETE API key {args.id} for user {user} (immediate invalidation)"
    data = ctx.mutate(
        "DELETE",
        f"/api/v2/users/{user}/key/{args.id}/",
        summary=summary,
        confirm=True,
        destructive=True,
        strong=True,
    )
    return CliResult(dict(data) if isinstance(data, dict) else {"result": data})


# ------------------------------------------------------------------- MFA
def cmd_totp_list(ctx, args):
    uid = _key_user_path(ctx, "@me")
    data = ctx.get(f"/api/v2/users/{uid}/totp/")
    return CliResult(data if isinstance(data, list) else [])


def cmd_totp_enroll(ctx, args):
    uid = _key_user_path(ctx, "@me")
    data = ctx.mutate(
        "POST",
        f"/api/v2/users/{uid}/totp/",
        json_body={},
        summary="Start authenticator-app TOTP enrollment for the signed-in account",
        confirm=False,
    )
    otp = (data or {}).get("otp") if isinstance(data, dict) else None
    if isinstance(otp, dict):
        for key in ("totp_secret", "secret"):
            if otp.get(key):
                ctx.redactor.add_secret(str(otp[key]))
    return CliResult(
        data if isinstance(data, dict) else {"result": data},
        allow_secret_keys=("otp", "secret"),
        warnings=["One-time MFA enrollment secret: verify with `security totp verify` before closing this output."],
    )


def cmd_totp_verify(ctx, args):
    code = str(args.code or os.environ.get("MALLARD_TOTP") or "").strip()
    if not re.match(r"^\d{6}$", code):
        raise UsageError("--code (or MALLARD_TOTP) must be a 6-digit TOTP code")
    body = {"name": args.name, "totp": int(code)}
    data = ctx.mutate(
        "POST",
        f"/api/v2/users/@me/totp/{args.totp_id}/verify/",
        json_body=body,
        summary=f"Verify TOTP enrollment {args.totp_id} and activate {args.name!r}",
        confirm=False,
    )
    codes = (data or {}).get("backup_codes") if isinstance(data, dict) else data
    if isinstance(codes, list):
        for code in codes:
            ctx.redactor.add_secret(str(code))
    result = {
        "verified": True,
        "totp_id": args.totp_id,
        "name": args.name,
        "backup_codes": codes,
        "warning": "Recovery codes are shown once; store them securely.",
    }
    return CliResult(
        result,
        allow_secret_keys=("backup_codes",),
        warnings=["One-time recovery codes output: store them securely; each works once for sign-in."],
    )


def cmd_totp_remove(ctx, args):
    uid = _key_user_path(ctx, "@me")
    summary = f"DELETE TOTP method {args.totp_id} from the signed-in account"
    data = ctx.mutate(
        "DELETE",
        f"/api/v2/users/{uid}/totp/{args.totp_id}/",
        summary=summary,
        confirm=True,
        destructive=True,
        strong=True,
    )
    return CliResult({"removed": args.totp_id, "result": data})


def cmd_totp_recovery_renew(ctx, args):
    summary = "Renew TOTP recovery codes for the signed-in account (old codes stop working)"
    data = ctx.mutate(
        "GET",
        "/api/v2/users/@me/totp/recovery/renew/",
        summary=summary,
        confirm=True,
        destructive=True,
        strong=False,
    )
    codes = (data or {}).get("backup_codes") if isinstance(data, dict) else None
    if isinstance(codes, list):
        for code in codes:
            ctx.redactor.add_secret(str(code))
    return CliResult(
        {"renewed": True, "backup_codes": codes, "warning": "Recovery codes are shown once; store them securely."},
        allow_secret_keys=("backup_codes",),
        warnings=["One-time recovery codes output: store them securely."],
    )


# -------------------------------------------------------------- passkeys
def cmd_passkeys_list(ctx, args):
    data = ctx.get("/api/v2/users/@me/passkeys/")
    return CliResult(data if isinstance(data, list) else [])


def cmd_passkeys_register(ctx, args):
    if ctx.runtime.dry_run:
        ctx.dry_run_plan(
            {
                "method": "POST",
                "path": "/api/v2/users/@me/passkeys/",
                "body": {},
                "summary": "Generate a WebAuthn passkey registration challenge for the signed-in account",
                "mutating": True,
                "requires_confirmation": False,
            }
        )
    data = ctx.post("/api/v2/users/@me/passkeys/", json_body={})
    return CliResult(data if isinstance(data, dict) else {"result": data})


def cmd_passkeys_verify(ctx, args):
    credential = Context.parse_kv_json(args.credential_json, what="passkey credential JSON")
    if not isinstance(credential, dict):
        raise UsageError("--credential-json must be a JSON object")
    body = {"name": args.name, "credential": credential}
    if ctx.runtime.dry_run:
        ctx.dry_run_plan(
            {
                "method": "POST",
                "path": f"/api/v2/users/@me/passkeys/{args.challenge_id}/verify/",
                "body": {"name": args.name, "credential": "<redacted nested redaction>"},
                "summary": f"Verify and register passkey {args.name!r} for the signed-in account",
                "mutating": True,
                "requires_confirmation": False,
            }
        )
    data = ctx.post(f"/api/v2/users/@me/passkeys/{args.challenge_id}/verify/", json_body=body)
    return CliResult(data if isinstance(data, dict) else {"result": data})


def cmd_passkeys_delete(ctx, args):
    summary = f"DELETE passkey {args.passkey_id} from the signed-in account"
    data = ctx.mutate(
        "DELETE",
        f"/api/v2/users/@me/passkeys/{args.passkey_id}/",
        summary=summary,
        confirm=True,
        destructive=True,
        strong=True,
    )
    return CliResult({"deleted": args.passkey_id, "result": data})


# ----------------------------------------------------------------- users
def cmd_users_list(ctx, args):
    try:
        access = ctx.get("/api/v3/mallard/access/")
        if isinstance(access, dict) and isinstance(access.get("users"), list):
            return CliResult(access["users"])
    except ApiError as exc:
        if exc.http_status != 403:
            raise
    data = ctx.get("/api/v2/users/")
    return CliResult(data if isinstance(data, list) else [])


def cmd_users_get(ctx, args):
    data = ctx.get(f"/api/v2/users/{args.id}/")
    return CliResult(data if isinstance(data, dict) else {"result": data})


def _password_value(ctx, args) -> str:
    env_var = getattr(args, "password_env", None)
    if env_var:
        return ctx.read_secret_stdin(prompt="Password: ", env_var=env_var, strip=False)
    if getattr(args, "password_stdin", False):
        import sys

        line = sys.stdin.readline()
        value = line.rstrip("\r\n")
        if not value:
            raise UsageError("No password received on stdin", code="SECRET_REQUIRED")
        ctx.redactor.add_secret(value)
        return value
    if env_var:
        return ctx.read_secret_stdin(prompt="Password: ", env_var=env_var, strip=False)
    return ctx.read_secret_stdin(prompt="Password: ", strip=False)


def cmd_users_create(ctx, args):
    password = _password_value(ctx, args)
    body: dict[str, Any] = {
        "username": args.username,
        "password": password,
        "enabled": not args.disabled,
        "superuser": bool(args.superuser),
    }
    if args.email:
        body["email"] = args.email
    if args.roles:
        body["roles"] = [int(r) for r in args.roles]
    if args.permissions_json:
        perms = Context.parse_kv_json(args.permissions_json, what="permissions JSON")
        if not isinstance(perms, list):
            raise UsageError("--permissions-json must be a JSON array")
        body["permissions"] = perms
    summary = f"Create user {args.username!r} (roles={body.get('roles', [])}, superuser={body['superuser']}, enabled={body['enabled']})"
    if ctx.runtime.dry_run:
        ctx.dry_run_plan(
            {
                "method": "POST",
                "path": "/api/v2/users/",
                "body": {**{k: v for k, v in body.items() if k != "password"}, "password": "[REDACTED]"},
                "summary": summary,
                "mutating": True,
                "requires_confirmation": False,
            }
        )
    data = ctx.post("/api/v2/users/", json_body=body)
    out = dict(data) if isinstance(data, dict) else {"result": data}
    out["username"] = args.username
    return CliResult(out)


def _parse_roles(value: Optional[str]) -> list[int]:
    if value is None:
        return []
    out = []
    for part in str(value).replace(",", " ").split():
        if not re.match(r"^\d+$", part):
            raise UsageError("Role IDs must be numeric")
        out.append(int(part))
    return out


def cmd_users_update(ctx, args):
    user = args.id
    body: dict[str, Any] = {}
    if args.username is not None:
        body["username"] = args.username
    if args.email is not None:
        body["email"] = args.email
    if args.lang is not None:
        body["lang"] = args.lang
    if args.enabled is not None:
        body["enabled"] = bool(args.enabled)
    if args.superuser is not None:
        body["superuser"] = bool(args.superuser)
    if args.role is not None:
        body["roles"] = [int(r) for r in args.role]
    if args.clear_roles:
        body["roles"] = []
    if args.permissions_json is not None:
        perms = Context.parse_kv_json(args.permissions_json, what="permissions JSON")
        if not isinstance(perms, list):
            raise UsageError("--permissions-json must be a JSON array")
        body["permissions"] = perms
    if args.clear_permissions:
        body["permissions"] = []
    if args.payload_json is not None:
        payload = Context.parse_kv_json(args.payload_json, what="user patch JSON")
        if not isinstance(payload, dict):
            raise UsageError("--payload-json must be a JSON object")
        body.update(payload)
    if args.password_stdin or args.password_env:
        body["password"] = _password_value(ctx, args)
    if not body:
        raise UsageError("No user fields supplied to update")
    summary = f"Update user {user}: {', '.join(sorted(body.keys()))}"
    if ctx.runtime.dry_run:
        plan_body = dict(body)
        if "password" in plan_body:
            plan_body["password"] = "[REDACTED]"
        ctx.dry_run_plan(
            {
                "method": "PATCH",
                "path": f"/api/v2/users/{user}/",
                "body": plan_body,
                "summary": summary,
                "mutating": True,
                "requires_confirmation": False,
            }
        )
    data = ctx.patch(f"/api/v2/users/{user}/", json_body=body)
    return CliResult({"updated": True, "user": user, "fields": sorted(body.keys())})


def _set_user_enabled(ctx, args, enabled: bool):
    args.enabled = enabled
    args.username = None
    args.email = None
    args.lang = None
    args.superuser = None
    args.role = None
    args.clear_roles = False
    args.permissions_json = None
    args.clear_permissions = False
    args.payload_json = None
    args.password_stdin = False
    args.password_env = None
    return cmd_users_update(ctx, args)


def cmd_users_enable(ctx, args):
    return _set_user_enabled(ctx, args, True)


def cmd_users_disable(ctx, args):
    return _set_user_enabled(ctx, args, False)


def cmd_users_delete(ctx, args):
    summary = f"DELETE user {args.id} (removes TOTP/recovery codes and account access)"
    data = ctx.mutate(
        "DELETE",
        f"/api/v2/users/{args.id}/",
        summary=summary,
        confirm=True,
        destructive=True,
        strong=True,
    )
    return CliResult({"deleted": True, "user": args.id, "result": data})


def cmd_users_permissions(ctx, args):
    data = ctx.get(f"/api/v2/users/{args.id}/permissions/")
    return CliResult(data)


# ----------------------------------------------------------------- roles
def _parse_server_masks(values: list[str] | None) -> list[dict[str, str]]:
    out = []
    for raw in values or []:
        sep = ":" if ":" in raw else "=" if "=" in raw else None
        if not sep:
            raise UsageError("Server permissions must be SERVER_ID:MASK (MASK is 8 bits, e.g. 11111111)")
        server_id, mask = raw.split(sep, 1)
        server_id = server_id.strip()
        mask = mask.strip()
        if not server_id:
            raise UsageError("Server ID cannot be empty")
        if not MASK8_RE.match(mask):
            raise UsageError(f"Permission mask for {server_id} must be exactly 8 bits of 0/1")
        out.append({"server_id": server_id, "permissions": mask})
    return out


def _fetch_role_with_servers(ctx, role_id: str) -> dict[str, Any]:
    role = ctx.get(f"/api/v2/roles/{role_id}/")
    if not isinstance(role, dict):
        raise NotFoundError(f"Role {role_id!r} was not found", code="ROLE_NOT_FOUND", http_status=None)
    servers = []
    try:
        servers_data = ctx.get(f"/api/v2/roles/{role_id}/servers/")
        if isinstance(servers_data, list):
            servers = servers_data
    except ApiError as exc:
        if exc.http_status != 403:
            raise
    return {"role": role, "servers": servers}


def cmd_roles_list(ctx, args):
    try:
        access = ctx.get("/api/v3/mallard/access/")
        if isinstance(access, dict) and isinstance(access.get("roles"), list):
            return CliResult(access["roles"])
    except ApiError as exc:
        if exc.http_status != 403:
            raise
    data = ctx.get("/api/v2/roles/")
    return CliResult(data if isinstance(data, list) else [])


def cmd_roles_get(ctx, args):
    data = _fetch_role_with_servers(ctx, args.id)
    return CliResult(data)


def cmd_roles_create(ctx, args):
    servers = _parse_server_masks(args.server)
    body: dict[str, Any] = {
        "name": args.name,
        "servers": servers,
        "mfa_required": bool(args.mfa_required),
    }
    if args.manager is not None:
        body["manager"] = int(args.manager)
    summary = f"Create role {args.name!r} (servers={[(s['server_id'], s['permissions']) for s in servers]}, mfa_required={body['mfa_required']})"
    data = ctx.mutate(
        "POST",
        "/api/v2/roles/",
        json_body=body,
        summary=summary,
    )
    out = dict(data) if isinstance(data, dict) else {"result": data}
    out["name"] = args.name
    return CliResult(out)


def cmd_roles_update(ctx, args):
    current = _fetch_role_with_servers(ctx, args.id)
    role = current["role"]
    body: dict[str, Any] = {
        "name": args.name if args.name is not None else role.get("role_name") or role.get("name"),
        "mfa_required": bool(role.get("mfa_required", False)) if args.mfa_required is None else bool(args.mfa_required),
    }
    if args.manager is not None:
        body["manager"] = int(args.manager)
    if args.server:
        body["servers"] = _parse_server_masks(args.server)
    elif args.clear_servers:
        body["servers"] = []
    summary = f"Update role {args.id} ({body.get('name')!r}): {', '.join(sorted(body.keys()))}"
    data = ctx.mutate(
        "PATCH",
        f"/api/v2/roles/{args.id}/",
        json_body=body,
        summary=summary,
    )
    return CliResult({"updated": True, "id": args.id, "role_name": body.get("name"), "servers": body.get("servers"), "result": data})


def cmd_roles_delete(ctx, args):
    attempt = _fetch_role_with_servers(ctx, args.id)
    role_name = attempt["role"].get("role_name") or attempt["role"].get("name")
    summary = f"DELETE role {args.id} ({role_name!r}); removes its per-server permissions and role assignments"
    data = ctx.mutate(
        "DELETE",
        f"/api/v2/roles/{args.id}/",
        summary=summary,
        confirm=True,
        destructive=True,
        strong=True,
    )
    return CliResult({"deleted": True, "id": args.id, "role_name": role_name, "result": data})


def cmd_roles_servers(ctx, args):
    data = ctx.get(f"/api/v2/roles/{args.id}/servers/")
    return CliResult(data)


def cmd_roles_users(ctx, args):
    data = ctx.get(f"/api/v2/roles/{args.id}/users/")
    return CliResult(data)


def register(registry: Registry) -> None:
    registry.add(CommandSpec(
        name="security.show",
        summary="Show own API key metadata, TOTP methods, recovery-code count and passkeys",
        handler=cmd_security_show,
        output_schema=object_schema({"user": {"type": "object"}, "api_keys": {"type": "array"}, "totp": {"type": "array"}, "passkeys": {"type": "array"}}),
    ))
    # API keys
    registry.add(CommandSpec(
        name="security.api-keys.list",
        summary="List API key metadata for the signed-in user (or another user as superuser)",
        handler=cmd_api_keys_list,
        configure=lambda p: p.add_argument("--user", default="@me", help="@me or numeric user ID."),
        output_schema=list_schema(object_schema({"id": {"type": "integer"}, "name": {"type": "string"}, "full_access": {"type": "boolean"}})),
        columns=["id", "name", "full_access", "server_permissions", "crafty_permissions"],
    ))
    registry.add(CommandSpec(
        name="security.api-keys.create",
        summary="Create a scoped API key (session-auth only; token is issued separately)",
        handler=cmd_api_keys_create,
        configure=lambda p: (
            p.add_argument("--name", required=True, help="Key name (3+ chars)."),
            p.add_argument("--user", default="@me", help="@me or numeric user ID (superuser)."),
            p.add_argument("--full-access", action="store_true", help="Grant full access (superuser-only keys)."),
            p.add_argument("--server-mask", default="00000000", help="8-bit per-server permission mask (default 00000000)."),
            p.add_argument("--crafty-mask", default="000", help="3-bit Crafty permission mask (default 000)."),
        ),
        mutating=True,
        output_schema=object_schema({"id": {"type": "integer"}, "token_issued": {"type": "boolean"}}),
        notes="Requires an interactive session token (API keys cannot manage credentials).",
    ))
    registry.add(CommandSpec(
        name="security.api-keys.issue",
        summary="Show the one-time API token for an existing key (intentional secret output; session-auth only)",
        handler=cmd_api_keys_issue,
        configure=lambda p: (
            p.add_argument("id", metavar="KEY_ID", help="API key id."),
            p.add_argument("--user", default="@me", help="@me or numeric user ID."),
        ),
        secret_output=True,
        output_schema=object_schema({"id": {"type": "string"}, "token": {"type": "string"}}),
        notes="The token is intentionally shown once by this command and is not stored by the CLI.",
    ))
    registry.add(CommandSpec(
        name="security.api-keys.delete",
        summary="Delete/invalidate an API key (strong confirmation; session-auth only)",
        handler=cmd_api_keys_delete,
        configure=lambda p: (
            p.add_argument("id", metavar="KEY_ID", help="API key id."),
            p.add_argument("--user", default="@me", help="@me or numeric user ID."),
        ),
        mutating=True,
        destructive=True,
        confirm=True,
        strong_confirm=True,
        output_schema=object_schema({"id": {"type": "string"}}),
    ))

    # TOTP
    registry.add(CommandSpec(
        name="security.totp.list",
        summary="List authenticator-app TOTP methods for the signed-in account",
        handler=cmd_totp_list,
        output_schema=list_schema(object_schema({"id": {"type": "string"}, "name": {"type": "string"}})),
    ))
    registry.add(CommandSpec(
        name="security.totp.enroll",
        summary="Start TOTP enrollment and print the one-time setup secret/URI",
        handler=cmd_totp_enroll,
        mutating=True,
        secret_output=True,
        output_schema=object_schema({"otp": {"type": "object"}}),
        notes="Enrollment is not active until verified with `security totp verify`.",
    ))
    registry.add(CommandSpec(
        name="security.totp.verify",
        summary="Verify a TOTP enrollment code and print one-time recovery codes",
        handler=cmd_totp_verify,
        configure=lambda p: (
            p.add_argument("totp_id", metavar="TOTP_ID", help="Enrollment id from `security totp enroll`."),
            p.add_argument("--name", required=True, help="Friendly method name."),
            p.add_argument("--code", required=False, default=None, help="6-digit code (or MALLARD_TOTP env)."),
        ),
        mutating=True,
        secret_output=True,
        output_schema=object_schema({"verified": {"type": "boolean"}, "backup_codes": {"type": "array"}}),
    ))
    registry.add(CommandSpec(
        name="security.totp.remove",
        summary="Remove a TOTP method from the signed-in account (strong confirmation)",
        handler=cmd_totp_remove,
        configure=lambda p: p.add_argument("totp_id", metavar="TOTP_ID", help="TOTP method id."),
        mutating=True,
        destructive=True,
        confirm=True,
        strong_confirm=True,
        output_schema=object_schema({"removed": {"type": "string"}}),
    ))
    registry.add(CommandSpec(
        name="security.totp.recovery",
        summary="Renew all TOTP recovery codes and print them once (old codes invalidate; confirmation required)",
        handler=cmd_totp_recovery_renew,
        mutating=True,
        destructive=True,
        confirm=True,
        secret_output=True,
        output_schema=object_schema({"renewed": {"type": "boolean"}, "backup_codes": {"type": "array"}}),
    ))

    # Passkeys
    registry.add(CommandSpec(
        name="security.passkeys.list",
        summary="List passkey metadata for the signed-in account",
        handler=cmd_passkeys_list,
        output_schema=list_schema(object_schema({"id": {"type": "string"}, "name": {"type": "string"}})),
    ))
    registry.add(CommandSpec(
        name="security.passkeys.register",
        summary="Generate WebAuthn passkey registration options (honest disabled error when Crafty disables passkeys)",
        handler=cmd_passkeys_register,
        mutating=True,
        output_schema=object_schema({"options": {"type": "object"}}),
    ))
    registry.add(CommandSpec(
        name="security.passkeys.verify",
        summary="Verify a WebAuthn registration credential and register the passkey",
        handler=cmd_passkeys_verify,
        configure=lambda p: (
            p.add_argument("challenge_id", metavar="CHALLENGE_ID", help="Challenge id from registration options."),
            p.add_argument("--name", required=True, help="Passkey name."),
            p.add_argument("--credential-json", required=True, metavar="JSON|@FILE|-",
                           help="WebAuthn credential JSON object."),
        ),
        mutating=True,
        output_schema=object_schema({"id": {"type": "string"}, "name": {"type": "string"}}),
    ))
    registry.add(CommandSpec(
        name="security.passkeys.delete",
        summary="Delete a passkey from the signed-in account (strong confirmation)",
        handler=cmd_passkeys_delete,
        configure=lambda p: p.add_argument("passkey_id", metavar="PASSKEY_ID", help="Passkey id."),
        mutating=True,
        destructive=True,
        confirm=True,
        strong_confirm=True,
        output_schema=object_schema({"deleted": {"type": "string"}}),
    ))

    # Users
    registry.add(CommandSpec(
        name="users.list",
        summary="List users with roles (superuser sees full access overview)",
        handler=cmd_users_list,
        output_schema=list_schema(object_schema({"id": {"type": "string"}, "username": {"type": "string"}})),
    ))
    registry.add(CommandSpec(
        name="users.get",
        summary="Show one user account (password fields are never returned)",
        handler=cmd_users_get,
        configure=lambda p: p.add_argument("id", help="User ID or @me."),
        output_schema=object_schema({"username": {"type": "string"}, "roles": {"type": "array"}}),
    ))
    registry.add(CommandSpec(
        name="users.create",
        summary="Create a user account with password from stdin/env/prompt and optional roles",
        handler=cmd_users_create,
        configure=lambda p: (
            p.add_argument("--username", required=True, help="Username (lowercase letters, digits, underscore)."),
            p.add_argument("--password-env", metavar="VAR", default=None, help="Read password from env variable."),
            p.add_argument("--password-stdin", action="store_true", help="Read password from stdin."),
            p.add_argument("--email", default=None, help="Email address."),
            p.add_argument("--role", dest="roles", action="append", type=int, default=None, help="Role ID (repeatable)."),
            p.add_argument("--superuser", action="store_true", help="Grant superuser flag."),
            p.add_argument("--disabled", action="store_true", help="Create disabled."),
            p.add_argument("--permissions-json", default=None, metavar="JSON|@FILE|-",
                           help="Crafty permission array JSON."),
        ),
        mutating=True,
        output_schema=object_schema({"user_id": {"type": ["integer", "string"]}}),
    ))
    def update_config(p):
        p.add_argument("id", help="User ID or @me.")
        p.add_argument("--username", default=None)
        p.add_argument("--email", default=None)
        p.add_argument("--lang", default=None)
        p.add_argument("--enabled", dest="enabled", action="store_true", default=None)
        p.add_argument("--disabled", dest="enabled", action="store_false", default=None)
        p.add_argument("--superuser", dest="superuser", action="store_true", default=None)
        p.add_argument("--no-superuser", dest="superuser", action="store_false", default=None)
        p.add_argument("--role", action="append", type=int, default=None, help="Replacement role ID list (repeatable).")
        p.add_argument("--clear-roles", action="store_true", help="Remove all roles.")
        p.add_argument("--permissions-json", default=None, metavar="JSON|@FILE|-")
        p.add_argument("--clear-permissions", action="store_true")
        p.add_argument("--password-env", metavar="VAR", default=None)
        p.add_argument("--password-stdin", action="store_true")
        p.add_argument("--payload-json", default=None, metavar="JSON|@FILE|-")

    registry.add(CommandSpec(
        name="users.update",
        summary="Update a user account, roles, permissions or password (password never in argv)",
        handler=cmd_users_update,
        configure=update_config,
        mutating=True,
        output_schema=object_schema({"updated": {"type": "boolean"}, "user": {"type": "string"}}),
    ))
    registry.add(CommandSpec(
        name="users.enable",
        summary="Enable a user account",
        handler=cmd_users_enable,
        configure=lambda p: p.add_argument("id", help="User ID."),
        mutating=True,
        output_schema=object_schema({"updated": {"type": "boolean"}}),
    ))
    registry.add(CommandSpec(
        name="users.disable",
        summary="Disable a user account",
        handler=cmd_users_disable,
        configure=lambda p: p.add_argument("id", help="User ID."),
        mutating=True,
        output_schema=object_schema({"updated": {"type": "boolean"}}),
    ))
    registry.add(CommandSpec(
        name="users.delete",
        summary="Delete a user account and its MFA codes (strong confirmation)",
        handler=cmd_users_delete,
        configure=lambda p: p.add_argument("id", help="User ID."),
        mutating=True,
        destructive=True,
        confirm=True,
        strong_confirm=True,
        output_schema=object_schema({"deleted": {"type": "boolean"}}),
    ))
    registry.add(CommandSpec(
        name="users.permissions",
        summary="Show Crafty-level permissions, counters and limits for a user",
        handler=cmd_users_permissions,
        configure=lambda p: p.add_argument("id", help="User ID or @me."),
        output_schema=object_schema({"permissions": {"type": "string"}, "counters": {"type": "object"}, "limits": {"type": "object"}}),
    ))

    # Roles
    registry.add(CommandSpec(
        name="roles.list",
        summary="List roles with per-server permission masks",
        handler=cmd_roles_list,
        output_schema=list_schema(object_schema({"id": {"type": "integer"}, "name": {"type": "string"}, "servers": {"type": "array"}})),
    ))
    registry.add(CommandSpec(
        name="roles.get",
        summary="Show a role and its per-server permissions",
        handler=cmd_roles_get,
        configure=lambda p: p.add_argument("id", metavar="ROLE_ID", help="Role ID."),
        output_schema=object_schema({"role": {"type": "object"}, "servers": {"type": "array"}}),
    ))
    registry.add(CommandSpec(
        name="roles.create",
        summary="Create a role with per-server 8-bit permission masks",
        handler=cmd_roles_create,
        configure=lambda p: (
            p.add_argument("--name", required=True, help="Role name."),
            p.add_argument("--server", action="append", default=[], metavar="SERVER_ID:MASK",
                           help="Server and 8-bit mask (repeatable), e.g. SID:11100000."),
            p.add_argument("--manager", type=int, default=None, help="Manager user ID."),
            p.add_argument("--mfa-required", action="store_true", help="Require MFA for this role."),
        ),
        mutating=True,
        output_schema=object_schema({"role_id": {"type": ["integer", "null"]}}),
        notes="Permission bits (index 0..7): Commands, Terminal, Logs, Schedule, Backup, Files, Config, Players.",
    ))
    registry.add(CommandSpec(
        name="roles.update",
        summary="Edit a role name, manager, MFA flag or per-server permission masks",
        handler=cmd_roles_update,
        configure=lambda p: (
            p.add_argument("id", metavar="ROLE_ID", help="Role ID."),
            p.add_argument("--name", default=None),
            p.add_argument("--manager", type=int, default=None),
            p.add_argument("--mfa-required", dest="mfa_required", action="store_true", default=None),
            p.add_argument("--no-mfa-required", dest="mfa_required", action="store_false", default=None),
            p.add_argument("--server", action="append", default=None, metavar="SERVER_ID:MASK",
                           help="Replacement server/mask list (repeatable)."),
            p.add_argument("--clear-servers", action="store_true", help="Remove all server assignments."),
        ),
        mutating=True,
        output_schema=object_schema({"updated": {"type": "boolean"}, "id": {"type": "string"}}),
    ))
    registry.add(CommandSpec(
        name="roles.delete",
        summary="Delete a role (strong confirmation)",
        handler=cmd_roles_delete,
        configure=lambda p: p.add_argument("id", metavar="ROLE_ID", help="Role ID."),
        mutating=True,
        destructive=True,
        confirm=True,
        strong_confirm=True,
        output_schema=object_schema({"deleted": {"type": "boolean"}}),
    ))
    registry.add(CommandSpec(
        name="roles.servers",
        summary="List server permission masks for a role",
        handler=cmd_roles_servers,
        configure=lambda p: p.add_argument("id", metavar="ROLE_ID", help="Role ID."),
        output_schema=list_schema(object_schema({"server_id": {"type": "string"}, "permissions": {"type": "string"}})),
    ))
    registry.add(CommandSpec(
        name="roles.users",
        summary="List user IDs assigned to a role",
        handler=cmd_roles_users,
        configure=lambda p: p.add_argument("id", metavar="ROLE_ID", help="Role ID."),
        output_schema=list_schema(),
    ))
