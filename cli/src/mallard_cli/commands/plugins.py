"""Worlds and plugins: inspection, Modrinth search/versions, verified installs, updates, rollback."""

from __future__ import annotations

from typing import Any

from ..exit_codes import NotFoundError, UsageError
from ..output import CliResult
from ..redact import REDACTED
from ..registry import CommandSpec, Registry, list_schema, object_schema


def _plugins_data(ctx, sid: str) -> dict[str, Any]:
    data = ctx.get(f"/api/v3/mallard/servers/{sid}/plugins/")
    return data if isinstance(data, dict) else {"plugins": [], "worlds": [], "backups": []}


def cmd_plugins_list(ctx, args):
    sid = ctx.resolve_server()
    data = _plugins_data(ctx, sid)
    data = dict(data)
    data["server_id"] = sid
    return CliResult(data)


def cmd_worlds_list(ctx, args):
    sid = ctx.resolve_server()
    data = _plugins_data(ctx, sid)
    worlds = data.get("worlds") or []
    return CliResult(
        {
            "server_id": sid,
            "server_version": data.get("server_version"),
            "game_version": data.get("game_version"),
            "worlds": worlds,
            "count": len(worlds),
        },
        jsonl_items=worlds,
    )


def cmd_worlds_backup(ctx, args):
    sid = ctx.resolve_server()
    name = args.name.strip()
    summary = (
        f"Create a recoverable zip backup of world {name!r} on stopped server "
        f"{ctx.server_label(sid)}"
    )
    data = ctx.mutate(
        "POST",
        f"/api/v3/mallard/servers/{sid}/worlds/action/",
        json_body={"action": "backup", "name": name},
        summary=summary,
        confirm=True,
        server_id=sid,
    )
    out = dict(data) if isinstance(data, dict) else {"result": data}
    out["server_id"] = sid
    return CliResult(out)


def cmd_worlds_rename(ctx, args):
    sid = ctx.resolve_server()
    name = args.name.strip()
    new_name = args.new_name.strip()
    summary = (
        f"Rename world {name!r} to {new_name!r} on stopped server {ctx.server_label(sid)} "
        "(the folder is renamed and matching server.properties level-name is updated)"
    )
    data = ctx.mutate(
        "POST",
        f"/api/v3/mallard/servers/{sid}/worlds/action/",
        json_body={"action": "rename", "name": name, "new_name": new_name},
        summary=summary,
        confirm=True,
        destructive=True,
        server_id=sid,
    )
    out = dict(data) if isinstance(data, dict) else {"result": data}
    out["server_id"] = sid
    return CliResult(out)


def cmd_worlds_delete(ctx, args):
    sid = ctx.resolve_server()
    name = args.name.strip()
    summary = (
        f"Delete world {name!r} on stopped server {ctx.server_label(sid)} "
        "(a recoverable zip backup is created first, then the world folder is removed)"
    )
    data = ctx.mutate(
        "POST",
        f"/api/v3/mallard/servers/{sid}/worlds/action/",
        json_body={"action": "delete", "name": name, "confirm_name": name},
        summary=summary,
        confirm=True,
        destructive=True,
        strong=True,
        server_id=sid,
    )
    out = dict(data) if isinstance(data, dict) else {"result": data}
    out["server_id"] = sid
    return CliResult(out)


def cmd_plugins_backups(ctx, args):
    sid = ctx.resolve_server()
    data = _plugins_data(ctx, sid)
    backups = data.get("backups") or []
    return CliResult({"server_id": sid, "backups": backups, "count": len(backups)}, jsonl_items=backups)


def cmd_plugins_search(ctx, args):
    sid = ctx.resolve_server()
    if len(args.query.strip()) < 2:
        raise UsageError("Search query must be 2-64 characters")
    data = ctx.get(
        f"/api/v3/mallard/servers/{sid}/plugins/search/",
        params={"q": args.query.strip()},
    )
    results = (data or {}).get("results") if isinstance(data, dict) else []
    out = dict(data) if isinstance(data, dict) else {"results": results}
    out["server_id"] = sid
    out["_jsonl_items"] = results
    return CliResult(out, jsonl_items=results)


def cmd_plugins_versions(ctx, args):
    sid = ctx.resolve_server()
    data = ctx.get(
        f"/api/v3/mallard/servers/{sid}/plugins/versions/",
        params={"project_id": args.project_id.strip()},
    )
    versions = (data or {}).get("versions") if isinstance(data, dict) else []
    out = dict(data) if isinstance(data, dict) else {"versions": versions}
    out["server_id"] = sid
    return CliResult(out, jsonl_items=versions)


def cmd_plugins_updates(ctx, args):
    sid = ctx.resolve_server()
    data = ctx.get(f"/api/v3/mallard/servers/{sid}/plugins/updates/")
    updates = (data or {}).get("updates") if isinstance(data, dict) else []
    out = dict(data) if isinstance(data, dict) else {"updates": updates}
    out["server_id"] = sid
    return CliResult(out, jsonl_items=updates)


def cmd_plugins_update(ctx, args):
    sid = ctx.resolve_server()
    updates_data = ctx.get(f"/api/v3/mallard/servers/{sid}/plugins/updates/")
    updates = (updates_data or {}).get("updates") if isinstance(updates_data, dict) else []
    if args.filename:
        candidates = [
            u for u in updates
            if str(u.get("installed_filename", "")).lower() == args.filename.lower()
        ]
    elif args.project:
        candidates = [
            u for u in updates
            if str((u.get("latest") or {}).get("project_id", "")).lower() == args.project.lower()
            or str((u.get("latest") or {}).get("slug", "")).lower() == args.project.lower()
        ]
    else:
        candidates = list(updates)
    if not candidates:
        raise NotFoundError(
            "No compatible Modrinth update was found for the selected plugin(s)",
            code="PLUGIN_UPDATE_NOT_FOUND",
            http_status=None,
            hint="Run `mallard plugins updates --json` or provide --project/--filename.",
        )
    if len(candidates) > 1 and not args.all:
        names = ", ".join(
            f"{u.get('installed_filename')} ({u.get('latest', {}).get('project_id')})" for u in candidates[:10]
        )
        raise UsageError(
            "Multiple plugin updates are available; select one with --filename/--project or pass --all",
            code="PLUGIN_UPDATE_AMBIGUOUS",
            hint="Available: " + names,
        )
    installed = []
    for entry in candidates:
        latest = entry.get("latest") or {}
        project_id = str(latest.get("project_id") or "")
        version_id = str(latest.get("id") or "")
        source = str(entry.get("installed_filename") or "")
        if not project_id or not version_id:
            continue
        body: dict[str, Any] = {"project_id": project_id, "version_id": version_id}
        if source:
            body["replace_filename"] = source
        summary = (
            f"Update plugin {source or project_id} to Modrinth version {version_id} on stopped server "
            f"{ctx.server_label(sid)} (SHA-512 verified; jar backed up before change)"
        )
        result = ctx.mutate(
            "POST",
            f"/api/v3/mallard/servers/{sid}/plugins/install/",
            json_body=body,
            summary=summary,
            confirm=True,
            external=True,
            destructive=True,
            server_id=sid,
        )
        installed.append(
            {
                "installed_filename": source,
                "project_id": project_id,
                "version_id": version_id,
                "result": result,
            }
        )
    if not installed:
        raise UsageError("No actionable update entries were returned by Modrinth", code="PLUGIN_UPDATE_EMPTY")
    return CliResult({"server_id": sid, "updated": installed})


def cmd_plugins_install(ctx, args):
    sid = ctx.resolve_server()
    body: dict[str, Any] = {
        "project_id": args.project_id.strip(),
        "version_id": args.version.strip(),
    }
    if args.replace:
        body["replace_filename"] = args.replace.strip()
    summary = (
        f"Download and install Modrinth plugin project {args.project_id} version {args.version} "
        f"on stopped server {ctx.server_label(sid)} (SHA-512 verified; jar backed up before change"
        + (f"; replace {args.replace}" if args.replace else "")
        + ")"
    )
    data = ctx.mutate(
        "POST",
        f"/api/v3/mallard/servers/{sid}/plugins/install/",
        json_body=body,
        summary=summary,
        confirm=True,
        external=True,
        destructive=True,
        server_id=sid,
    )
    out = dict(data) if isinstance(data, dict) else {"result": data}
    out["server_id"] = sid
    return CliResult(out)


def cmd_plugins_remove(ctx, args):
    sid = ctx.resolve_server()
    filename = args.filename.strip()
    if "/" in filename or "\\" in filename or ".." in filename or not filename.lower().endswith(".jar"):
        raise UsageError("Provide a simple plugin .jar filename", code="INVALID_FILENAME")
    summary = (
        f"Remove plugin {filename} from stopped server {ctx.server_label(sid)} "
        "(a recoverable plugin backup is created first)"
    )
    data = ctx.mutate(
        "POST",
        f"/api/v3/mallard/servers/{sid}/plugins/remove/",
        json_body={"filename": filename},
        summary=summary,
        confirm=True,
        destructive=True,
        strong=True,
        server_id=sid,
    )
    out = dict(data) if isinstance(data, dict) else {"result": data}
    out["server_id"] = sid
    return CliResult(out)


def cmd_plugins_rollback(ctx, args):
    sid = ctx.resolve_server()
    summary = (
        f"Rollback plugin backup {args.backup} on stopped server {ctx.server_label(sid)} "
        "(restores jar files recorded in the backup manifest)"
    )
    data = ctx.mutate(
        "POST",
        f"/api/v3/mallard/servers/{sid}/plugins/rollback/",
        json_body={"backup_id": args.backup},
        summary=summary,
        confirm=True,
        destructive=True,
        strong=True,
        server_id=sid,
    )
    out = dict(data) if isinstance(data, dict) else {"result": data}
    out["server_id"] = sid
    return CliResult(out)


def register(registry: Registry) -> None:
    registry.add(CommandSpec(
        name="plugins.list",
        summary="List installed plugins with metadata/compatibility, worlds and plugin backups",
        handler=cmd_plugins_list,
        server_scoped=True,
        output_schema=object_schema({
            "plugins": {"type": "array"}, "worlds": {"type": "array"}, "backups": {"type": "array"},
            "server_version": {"type": ["string", "null"]}, "running": {"type": "boolean"},
        }),
    ))
    registry.add(CommandSpec(
        name="worlds.list",
        summary="List server worlds (size, type/default, last modified)",
        handler=cmd_worlds_list,
        server_scoped=True,
        output_schema=object_schema({"worlds": {"type": "array"}}),
        columns=["name", "size_bytes", "is_default", "modified_at"],
    ))
    registry.add(CommandSpec(
        name="worlds.backup",
        summary="Create a recoverable zip backup of a world folder (server must be stopped; Config permission)",
        handler=cmd_worlds_backup,
        server_scoped=True,
        configure=lambda p: p.add_argument("name", metavar="WORLD", help="World folder name from worlds list."),
        mutating=True,
        destructive=False,
        confirm=True,
        output_schema=object_schema({"action": {"type": "string"}, "name": {"type": "string"}, "backup": {"type": "object"}}),
    ))
    registry.add(CommandSpec(
        name="worlds.rename",
        summary="Rename a world folder and matching server.properties level-name (server must be stopped)",
        handler=cmd_worlds_rename,
        server_scoped=True,
        configure=lambda p: (
            p.add_argument("name", metavar="WORLD", help="Existing world folder name."),
            p.add_argument("new_name", metavar="NEW_NAME", help="New world folder name."),
        ),
        mutating=True,
        destructive=True,
        confirm=True,
        output_schema=object_schema({"action": {"type": "string"}, "name": {"type": "string"}, "new_name": {"type": "string"}}),
    ))
    registry.add(CommandSpec(
        name="worlds.delete",
        summary="Back up and delete a world folder (server must be stopped; strong confirmation)",
        handler=cmd_worlds_delete,
        server_scoped=True,
        configure=lambda p: p.add_argument("name", metavar="WORLD", help="World folder name to back up and delete."),
        mutating=True,
        destructive=True,
        confirm=True,
        strong_confirm=True,
        output_schema=object_schema({"action": {"type": "string"}, "name": {"type": "string"}, "backup": {"type": "object"}}),
    ))
    registry.add(CommandSpec(
        name="plugins.backups",
        summary="List recoverable plugin jar backups/snapshots",
        handler=cmd_plugins_backups,
        server_scoped=True,
        output_schema=object_schema({"backups": {"type": "array"}}),
    ))
    registry.add(CommandSpec(
        name="plugins.search",
        summary="Search Modrinth plugins compatible with this server version (Config permission)",
        handler=cmd_plugins_search,
        server_scoped=True,
        configure=lambda p: p.add_argument("query", help="Search query (2-64 chars)."),
        output_schema=object_schema({"results": {"type": "array"}}),
    ))
    registry.add(CommandSpec(
        name="plugins.versions",
        summary="List compatible Modrinth versions for a project",
        handler=cmd_plugins_versions,
        server_scoped=True,
        configure=lambda p: p.add_argument("project_id", metavar="PROJECT_ID", help="Modrinth project id/slug."),
        output_schema=object_schema({"versions": {"type": "array"}}),
    ))
    registry.add(CommandSpec(
        name="plugins.updates",
        summary="Check installed plugin hashes against Modrinth for available updates",
        handler=cmd_plugins_updates,
        server_scoped=True,
        output_schema=object_schema({"checked": {"type": "integer"}, "updates": {"type": "array"}}),
        notes="Read-only check; installing updates is always explicit (see plugins update).",
    ))
    registry.add(CommandSpec(
        name="plugins.update",
        summary="Install an available Modrinth update for an installed plugin with backup and SHA-512 verification",
        handler=cmd_plugins_update,
        server_scoped=True,
        configure=lambda p: (
            p.add_argument("--filename", default=None, metavar="JAR_FILENAME", help="Installed plugin jar to update."),
            p.add_argument("--project", default=None, metavar="PROJECT_ID|SLUG", help="Modrinth project id/slug to update."),
            p.add_argument("--all", action="store_true", help="Update every plugin with an available compatible update."),
        ),
        mutating=True,
        destructive=True,
        external=True,
        confirm=True,
        strong_confirm=False,
        output_schema=object_schema({"updated": {"type": "array"}}),
        notes="Requires the server to be stopped; the backend creates a rollback backup and verifies SHA-512.",
    ))
    registry.add(CommandSpec(
        name="plugins.install",
        summary="Install a plugin version from Modrinth CDN with SHA-512 verification and jar backup (server must be stopped)",
        handler=cmd_plugins_install,
        server_scoped=True,
        configure=lambda p: (
            p.add_argument("--project", "--project-id", dest="project_id", required=True, metavar="PROJECT_ID"),
            p.add_argument("--version", "--version-id", dest="version", required=True, metavar="VERSION_ID"),
            p.add_argument("--replace", default=None, metavar="FILENAME",
                           help="Replace an existing different-named jar (backed up first)."),
        ),
        mutating=True,
        destructive=True,
        external=True,
        confirm=True,
        output_schema=object_schema({"installed": {"type": "object"}, "backup": {"type": "object"}}),
    ))
    registry.add(CommandSpec(
        name="plugins.remove",
        summary="Remove an installed plugin jar with a recoverable backup (server must be stopped; strong confirmation)",
        handler=cmd_plugins_remove,
        server_scoped=True,
        configure=lambda p: p.add_argument("filename", metavar="JAR_FILENAME", help="Plugin jar filename in plugins/."),
        mutating=True,
        destructive=True,
        confirm=True,
        strong_confirm=True,
        output_schema=object_schema({"removed": {"type": "string"}, "backup": {"type": "object"}}),
    ))
    registry.add(CommandSpec(
        name="plugins.rollback",
        summary="Roll back a plugin install/remove backup (server must be stopped; strong confirmation)",
        handler=cmd_plugins_rollback,
        server_scoped=True,
        configure=lambda p: p.add_argument("--backup", required=True, metavar="BACKUP_ID", help="Plugin backup id from plugins backups."),
        mutating=True,
        destructive=True,
        confirm=True,
        strong_confirm=True,
        output_schema=object_schema({"restored": {"type": "array"}, "plugins": {"type": "array"}}),
    ))
