"""Backup policies, archives, run/wait, download, restore and verification."""

from __future__ import annotations

import sys
import time
import urllib.parse
from typing import Any

from ..exit_codes import ConflictError, NotFoundError, TimeoutErrorCli, UsageError
from ..output import CliResult
from ..registry import CommandSpec, Registry, object_schema


def _backups_data(ctx, sid: str) -> dict[str, Any]:
    data = ctx.get(f"/api/v3/mallard/servers/{sid}/backups/")
    return data if isinstance(data, dict) else {"policies": [], "running": False}


def _policies(ctx, sid: str) -> list[dict[str, Any]]:
    return _backups_data(ctx, sid).get("policies") or []


def _find_policy(policies: list[dict[str, Any]], identifier: str) -> dict[str, Any]:
    ident = str(identifier)
    for p in policies:
        if str(p.get("id")) == ident:
            return p
    lowered = ident.lower()
    matches = [p for p in policies if str(p.get("name", "")).lower() == lowered]
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        raise UsageError(f"Backup policy name {identifier!r} is ambiguous; use the policy ID")
    raise NotFoundError(f"Backup policy {identifier!r} was not found for this server", code="BACKUP_NOT_FOUND", http_status=None)


def _select_policy(ctx, sid: str, identifier: str | None) -> dict[str, Any]:
    policies = _policies(ctx, sid)
    if not policies:
        raise NotFoundError("No backup policies exist for this server", code="BACKUP_NOT_FOUND", http_status=None)
    if identifier:
        return _find_policy(policies, identifier)
    defaults = [p for p in policies if p.get("default")]
    if len(defaults) == 1:
        return defaults[0]
    if len(policies) == 1:
        return policies[0]
    raise UsageError(
        "Multiple backup policies exist; select one with --policy ID|NAME",
        code="POLICY_REQUIRED",
        hint="Policies: " + ", ".join(f"{p.get('name')} ({p.get('id')})" for p in policies),
    )


def cmd_backups_list(ctx, args):
    sid = ctx.resolve_server()
    data = _backups_data(ctx, sid)
    data = dict(data)
    data["server_id"] = sid
    return CliResult(data)


def cmd_backups_archives(ctx, args):
    sid = ctx.resolve_server()
    policies = _policies(ctx, sid)
    archives = []
    for p in policies:
        for f in p.get("files") or []:
            archives.append(
                {
                    "policy_id": p.get("id"),
                    "policy_name": p.get("name"),
                    "filename": f.get("name"),
                    "path": f.get("path"),
                    "size_bytes": f.get("size_bytes"),
                    "size": f.get("size"),
                    "modified_at": f.get("modified_at"),
                }
            )
    return CliResult(archives)


def cmd_backups_policy_create(ctx, args):
    sid = ctx.resolve_server()
    body: dict[str, Any] = {
        "backup_name": args.name,
        "backup_type": args.type,
        "max_backups": args.max_backups,
        "compress": bool(args.compress),
        "shutdown": bool(args.shutdown),
        "before": args.before or "",
        "after": args.after or "",
        "excluded_dirs": list(args.exclude or []),
    }
    summary = f"Create backup policy {args.name!r} ({args.type}) on server {ctx.server_label(sid)}"
    data = ctx.mutate(
        "POST",
        f"/api/v3/mallard/servers/{sid}/backups/",
        json_body=body,
        summary=summary,
        server_id=sid,
    )
    return CliResult(data)


def cmd_backups_policy_update(ctx, args):
    sid = ctx.resolve_server()
    policy = _find_policy(_policies(ctx, sid), args.policy)
    pid = policy["id"]
    body: dict[str, Any] = {}
    if args.name is not None:
        body["backup_name"] = args.name
    if args.type is not None:
        body["backup_type"] = args.type
    if args.max_backups is not None:
        body["max_backups"] = args.max_backups
    if args.compress is not None:
        body["compress"] = bool(args.compress)
    if args.shutdown is not None:
        body["shutdown"] = bool(args.shutdown)
    if args.before is not None:
        body["before"] = args.before
    if args.after is not None:
        body["after"] = args.after
    if args.exclude is not None:
        body["excluded_dirs"] = list(args.exclude)
    if not body:
        raise UsageError("No policy fields supplied to update")
    summary = f"Update backup policy {policy.get('name')!r} ({pid}) on server {ctx.server_label(sid)}: {', '.join(sorted(body.keys()))}"
    data = ctx.mutate(
        "PATCH",
        f"/api/v2/servers/{sid}/backups/backup/{pid}/",
        json_body=body,
        summary=summary,
        server_id=sid,
    )
    return CliResult({"updated": True, "server_id": sid, "policy_id": pid, "fields": sorted(body.keys()), "result": data})


def cmd_backups_policy_delete(ctx, args):
    sid = ctx.resolve_server()
    policy = _find_policy(_policies(ctx, sid), args.policy)
    pid = policy["id"]
    summary = (
        f"DELETE backup policy {policy.get('name')!r} ({pid}) on server {ctx.server_label(sid)}; "
        "linked schedules are removed and archives stay on disk"
    )
    data = ctx.mutate(
        "DELETE",
        f"/api/v3/mallard/servers/{sid}/backups/{pid}/",
        summary=summary,
        confirm=True,
        destructive=True,
        strong=True,
        server_id=sid,
    )
    return CliResult(data if isinstance(data, dict) else {"result": data})


def cmd_backups_run(ctx, args):
    sid = ctx.resolve_server()
    policy = _select_policy(ctx, sid, args.policy)
    pid = policy["id"]
    payload = {"backup_id": pid, "policy": policy.get("name")}
    summary = (
        f"Run backup policy {policy.get('name')!r} on server {ctx.server_label(sid)}"
        + (" (policy stops server during backup)" if policy.get("shutdown") else "")
    )
    if ctx.runtime.dry_run:
        ctx.dry_run_plan(
            {
                "method": "POST",
                "path": f"/api/v3/mallard/servers/{sid}/backups/{pid}/run/",
                "body": {},
                "summary": summary,
                "mutating": True,
                "destructive": True,
                "requires_confirmation": True,
                "server_id": sid,
            }
        )
    before_files = {f.get("name") for f in policy.get("files") or []}
    data = ctx.mutate(
        "POST",
        f"/api/v3/mallard/servers/{sid}/backups/{pid}/run/",
        summary=summary,
        confirm=True,
        destructive=True,
        server_id=sid,
    )
    out = dict(data) if isinstance(data, dict) else {"result": data}
    out["server_id"] = sid
    out["policy_id"] = pid
    if args.wait:
        timeout = float(args.wait_timeout)
        interval = max(0.3, float(args.interval))
        deadline = time.monotonic() + timeout
        latest = None
        while True:
            policies = _policies(ctx, sid)
            current = next((p for p in policies if p.get("id") == pid), None)
            if current:
                new_files = [
                    f for f in (current.get("files") or []) if f.get("name") not in before_files
                ]
                if new_files and not bool(current.get("in_progress")):
                    latest = new_files[0]
                    break
                status_text = f"{current.get('status', '')} {current.get('message', '')}".lower()
                if "error" in status_text or "fail" in status_text or current.get("status") == "Failed":
                    raise ConflictError(
                        f"Backup policy {policy.get('name')!r} reported failure: {current.get('message') or current.get('status')}",
                        code="BACKUP_FAILED",
                        http_status=None,
                    )
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutErrorCli(
                    f"Timed out after {timeout:g}s waiting for a new archive from policy {pid}",
                    code="BACKUP_WAIT_TIMEOUT",
                )
            time.sleep(min(interval, remaining))
        out["archive"] = latest
    return CliResult(out)


def cmd_backups_wait(ctx, args):
    sid = ctx.resolve_server()
    policy = _select_policy(ctx, sid, args.policy)
    pid = policy["id"]
    baseline = {f.get("name") for f in policy.get("files") or []}
    timeout = float(args.wait_timeout)
    interval = max(0.3, float(args.interval))
    deadline = time.monotonic() + timeout
    while True:
        policies = _policies(ctx, sid)
        current = next((p for p in policies if p.get("id") == pid), None)
        if current:
            new_files = [f for f in (current.get("files") or []) if f.get("name") not in baseline]
            status_text = f"{current.get('status', '')} {current.get('message', '')}".lower()
            if "error" in status_text or "fail" in status_text:
                raise ConflictError(
                    f"Backup policy {policy.get('name')!r} reported failure: {current.get('message') or current.get('status')}",
                    code="BACKUP_FAILED",
                    http_status=None,
                )
            in_progress = bool(current.get("in_progress")) or "progress" in status_text
            if args.new_archive:
                if new_files and not in_progress:
                    return CliResult({"server_id": sid, "policy_id": pid, "archive": new_files[0], "status": current.get("status")})
            elif new_files and not in_progress:
                return CliResult({"server_id": sid, "policy_id": pid, "archive": new_files[0], "status": current.get("status")})
            elif not args.new_archive and not in_progress and current.get("status") not in ("Running", "In Progress"):
                # When no new archive is expected, return once the policy is idle.
                if not args.require_new:
                    return CliResult({"server_id": sid, "policy_id": pid, "archive": new_files[0] if new_files else None, "status": current.get("status")})
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutErrorCli(
                f"Timed out after {timeout:g}s waiting for backup policy {policy.get('name')!r}",
                code="BACKUP_WAIT_TIMEOUT",
            )
        time.sleep(min(interval, remaining))


def cmd_backups_restore(ctx, args):
    sid = ctx.resolve_server()
    policy = _find_policy(_policies(ctx, sid), args.policy)
    pid = policy["id"]
    files = policy.get("files") or []
    allowed = {str(f.get("name")) for f in files}
    if args.archive not in allowed:
        raise NotFoundError(
            f"Archive {args.archive!r} was not found in backup policy {policy.get('name')!r}",
            code="BACKUP_ARCHIVE_NOT_FOUND",
            http_status=None,
            hint="Available archives: " + (", ".join(sorted(allowed)) if allowed else "(none)"),
        )
    state = ctx.server_state(sid)
    if bool((state.get("stats") or {}).get("running")):
        raise ConflictError(
            f"Stop server {ctx.server_label(sid)} before restoring a backup",
            code="SERVER_RUNNING",
            http_status=None,
        )
    summary = (
        f"RESTORE {args.archive} from policy {policy.get('name')!r} on server {ctx.server_label(sid)}: "
        "the current server directory will be replaced"
    )
    data = ctx.mutate(
        "POST",
        f"/api/v3/mallard/servers/{sid}/backups/{pid}/restore/",
        json_body={"filename": args.archive},
        summary=summary,
        confirm=True,
        destructive=True,
        strong=True,
        server_id=sid,
    )
    return CliResult({"server_id": sid, "policy_id": pid, "filename": args.archive, **(data if isinstance(data, dict) else {})})


def cmd_backups_download(ctx, args):
    sid = ctx.resolve_server()
    policy = _find_policy(_policies(ctx, sid), args.policy)
    pid = policy["id"]
    allowed = {str(f.get("name")) for f in policy.get("files") or []}
    if args.archive not in allowed:
        raise NotFoundError(f"Archive {args.archive!r} was not found in backup policy {policy.get('name')!r}", code="BACKUP_ARCHIVE_NOT_FOUND", http_status=None)
    is_raw = args.output == "-"
    if is_raw and (ctx.runtime.output_format in ("json", "jsonl") or ctx.runtime.quiet):
        raise UsageError("--output - cannot be combined with --json/--jsonl/--quiet", code="OUTPUT_STREAM_CONFLICT")
    output = args.output or args.archive
    encoded = urllib.parse.quote(args.archive, safe="")
    url = f"/api/v2/servers/{sid}/backups/backup/{pid}/download/{encoded}/"
    if is_raw:
        meta = ctx.client.download("GET", url, stdout_stream=sys.stdout.buffer)
        return CliResult({"server_id": sid, "policy_id": pid, "archive": args.archive, **meta, "output": "-"}, streamed_plain=True)
    meta = ctx.client.download("GET", url, dest=output)
    return CliResult({"server_id": sid, "policy_id": pid, "archive": args.archive, **meta})


def cmd_backups_delete_archive(ctx, args):
    sid = ctx.resolve_server()
    policy = _find_policy(_policies(ctx, sid), args.policy)
    pid = policy["id"]
    allowed = {str(f.get("name")) for f in policy.get("files") or []}
    if args.archive not in allowed:
        raise NotFoundError(f"Archive {args.archive!r} was not found in backup policy {policy.get('name')!r}", code="BACKUP_ARCHIVE_NOT_FOUND", http_status=None)
    summary = f"DELETE backup archive {args.archive} from policy {policy.get('name')!r} on server {ctx.server_label(sid)}"
    data = ctx.mutate(
        "DELETE",
        f"/api/v2/servers/{sid}/backups/backup/{pid}/files/",
        json_body={"filename": args.archive},
        summary=summary,
        confirm=True,
        destructive=True,
        strong=True,
        server_id=sid,
    )
    return CliResult({"deleted": True, "server_id": sid, "policy_id": pid, "archive": args.archive, "result": data})


def cmd_backups_verify(ctx, args):
    sid = ctx.resolve_server()
    policies = _policies(ctx, sid)
    selected = [_find_policy(policies, args.policy)] if args.policy else policies
    archives = []
    problems = []
    for p in selected:
        files = p.get("files") or []
        for f in files:
            size = int(f.get("size_bytes") or 0)
            entry = {
                "policy_id": p.get("id"),
                "policy_name": p.get("name"),
                "filename": f.get("name"),
                "size_bytes": size,
                "size": f.get("size"),
                "modified_at": f.get("modified_at"),
                "ok": size > 0,
            }
            if size <= 0:
                problems.append(f"{p.get('name')}/{f.get('name')} reports zero unknown size")
            archives.append(entry)
        if not files:
            problems.append(f"Policy {p.get('name')!r} has no archives yet")
    return CliResult(
        {
            "server_id": sid,
            "checked_policies": len(selected),
            "archives": archives,
            "archive_count": len(archives),
            "verified_metadata": not problems,
            "problems": problems,
            "note": "Metadata verification only; full restore validation replaces the server directory and is not performed here.",
            "rollback_guidance": "Keep the previous archive and server backup; restore only while the server is stopped with `mallard backups restore --yes`.",
        }
    )


def register(registry: Registry) -> None:
    registry.add(CommandSpec(
        name="backups.list",
        summary="List backup policies and archives for a server (Backup permission)",
        handler=cmd_backups_list,
        server_scoped=True,
        output_schema=object_schema({"policies": {"type": "array"}, "running": {"type": "boolean"}}),
    ))
    registry.add(CommandSpec(
        name="backups.archives",
        summary="List all backup archives across policies",
        handler=cmd_backups_archives,
        server_scoped=True,
        output_schema={"type": "array", "items": object_schema({"policy_id": {"type": "string"}, "filename": {"type": "string"}, "size_bytes": {"type": "integer"}})},
        columns=["policy_name", "filename", "size_bytes", "modified_at"],
    ))
    registry.add(CommandSpec(
        name="backups.policy.create",
        summary="Create a backup policy (zip_vault or snapshot)",
        handler=cmd_backups_policy_create,
        server_scoped=True,
        configure=lambda p: (
            p.add_argument("--name", required=True, help="Policy name (3-64 characters)."),
            p.add_argument("--type", choices=["zip_vault", "snapshot"], default="zip_vault", help="Backup storage type."),
            p.add_argument("--max-backups", type=int, default=0, help="Retention count (0 = keep all)."),
            p.add_argument("--compress", action="store_true", help="Compress archives."),
            p.add_argument("--shutdown", action="store_true", help="Stop the server during backup."),
            p.add_argument("--before", default="", help="Single-line command before backup."),
            p.add_argument("--after", default="", help="Single-line command after backup."),
            p.add_argument("--exclude", action="append", default=[], help="Server-relative directory to exclude (repeatable)."),
        ),
        mutating=True,
        output_schema=object_schema({"id": {"type": "string"}, "policies": {"type": "array"}}),
    ))
    registry.add(CommandSpec(
        name="backups.policy.update",
        summary="Edit an existing backup policy",
        handler=cmd_backups_policy_update,
        server_scoped=True,
        configure=lambda p: (
            p.add_argument("--policy", required=True, metavar="ID|NAME", help="Backup policy."),
            p.add_argument("--name", default=None, help="New policy name."),
            p.add_argument("--type", choices=["zip_vault", "snapshot"], default=None),
            p.add_argument("--max-backups", type=int, default=None),
            p.add_argument("--compress", dest="compress", action="store_true", default=None),
            p.add_argument("--no-compress", dest="compress", action="store_false", default=None),
            p.add_argument("--shutdown", dest="shutdown", action="store_true", default=None),
            p.add_argument("--no-shutdown", dest="shutdown", action="store_false", default=None),
            p.add_argument("--before", default=None),
            p.add_argument("--after", default=None),
            p.add_argument("--exclude", action="append", default=None, help="Replacement excluded directory list (repeatable)."),
        ),
        mutating=True,
        output_schema=object_schema({"updated": {"type": "boolean"}, "policy_id": {"type": "string"}}),
    ))
    registry.add(CommandSpec(
        name="backups.policy.delete",
        summary="Delete a non-default backup policy (strong confirmation; archives stay on disk)",
        handler=cmd_backups_policy_delete,
        server_scoped=True,
        configure=lambda p: p.add_argument("--policy", required=True, metavar="ID|NAME", help="Backup policy."),
        mutating=True,
        destructive=True,
        confirm=True,
        strong_confirm=True,
        output_schema=object_schema({"deleted": {"type": "string"}}),
    ))
    registry.add(CommandSpec(
        name="backups.run",
        summary="Run a backup policy now (confirmation; optional --wait for the new archive)",
        handler=cmd_backups_run,
        server_scoped=True,
        configure=lambda p: (
            p.add_argument("--policy", default=None, metavar="ID|NAME", help="Backup policy (default: default policy)."),
            p.add_argument("--wait", action="store_true", help="Poll until a new archive appears or the policy fails."),
            p.add_argument("--wait-timeout", type=float, default=300.0, metavar="SECONDS", help="Maximum wait (default 300s)."),
            p.add_argument("--interval", type=float, default=2.0, metavar="SECONDS", help="Poll interval (default 2s)."),
        ),
        mutating=True,
        destructive=True,
        confirm=True,
        output_schema=object_schema({"queued": {"type": "boolean"}, "policy": {"type": "string"}, "backup_id": {"type": "string"}}),
    ))
    registry.add(CommandSpec(
        name="backups.wait",
        summary="Observe backup policy progress until a new archive appears or timeout",
        handler=cmd_backups_wait,
        server_scoped=True,
        configure=lambda p: (
            p.add_argument("--policy", required=True, metavar="ID|NAME", help="Backup policy."),
            p.add_argument("--new-archive", action="store_true", help="Require a new archive relative to the initial snapshot."),
            p.add_argument("--require-new", action="store_true", help="Do not return merely because the policy is idle."),
            p.add_argument("--wait-timeout", type=float, default=300.0, metavar="SECONDS"),
            p.add_argument("--interval", type=float, default=2.0, metavar="SECONDS"),
        ),
        output_schema=object_schema({"policy_id": {"type": "string"}, "archive": {"type": ["object", "null"]}}),
    ))
    registry.add(CommandSpec(
        name="backups.restore",
        summary="Restore an archive from a backup policy (server must be stopped; strong confirmation)",
        handler=cmd_backups_restore,
        server_scoped=True,
        configure=lambda p: (
            p.add_argument("--policy", required=True, metavar="ID|NAME", help="Backup policy."),
            p.add_argument("--archive", required=True, metavar="FILENAME", help="Archive filename from that policy."),
        ),
        mutating=True,
        destructive=True,
        confirm=True,
        strong_confirm=True,
        output_schema=object_schema({"queued": {"type": "boolean"}, "filename": {"type": "string"}}),
        notes="The CLI refuses running servers and the backend enforces the same rule. Restore replaces the server directory.",
    ))
    registry.add(CommandSpec(
        name="backups.download",
        summary="Download a backup archive to a local file (or '-' raw stdout)",
        handler=cmd_backups_download,
        server_scoped=True,
        configure=lambda p: (
            p.add_argument("--policy", required=True, metavar="ID|NAME", help="Backup policy."),
            p.add_argument("--archive", required=True, metavar="FILENAME", help="Archive filename."),
            p.add_argument("-o", "--output", default=None, metavar="FILE|-", help="Destination file (default: archive filename) or '-' for stdout."),
        ),
        output_schema=object_schema({"output": {"type": "string"}, "bytes_written": {"type": "integer"}, "sha256": {"type": "string"}}),
    ))
    registry.add(CommandSpec(
        name="backups.delete-archive",
        summary="Delete one stored backup archive (strong confirmation; policy stays)",
        handler=cmd_backups_delete_archive,
        server_scoped=True,
        configure=lambda p: (
            p.add_argument("--policy", required=True, metavar="ID|NAME", help="Backup policy."),
            p.add_argument("--archive", required=True, metavar="FILENAME", help="Archive filename."),
        ),
        mutating=True,
        destructive=True,
        confirm=True,
        strong_confirm=True,
        output_schema=object_schema({"deleted": {"type": "boolean"}}),
    ))
    registry.add(CommandSpec(
        name="backups.verify",
        summary="Check backup policy/archive metadata and show rollback guidance (does not perform a restore)",
        handler=cmd_backups_verify,
        server_scoped=True,
        configure=lambda p: p.add_argument("--policy", default=None, metavar="ID|NAME", help="Check only one policy."),
        output_schema=object_schema({"verified_metadata": {"type": "boolean"}, "archives": {"type": "array"}, "problems": {"type": "array"}}),
    ))
