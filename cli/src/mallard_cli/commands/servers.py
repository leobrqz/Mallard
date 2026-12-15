"""Server lifecycle, creation/import, config, update center and history commands."""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from typing import Any

from ..context import DryRunPlan
from ..exit_codes import (
    ApiError,
    ConflictError,
    MallardError,
    NotFoundError,
    TimeoutErrorCli,
    UsageError,
)
from ..output import CliResult
from ..registry import CommandSpec, Registry, list_schema, object_schema

LIFECYCLE_RE = re.compile(
    r"(issued command (?:start_server|stop_server|restart_server|kill_server|update_executable)|"
    r"created server|deleted the server|is cloning server|server .* (?:started|stopped|crashed)|"
    r"queued restore|updated update center|created|deleted)",
    re.IGNORECASE,
)


def _normalize_status(overview: dict[str, Any], telemetry_override: Any = None) -> dict[str, Any]:
    server = overview.get("server") or {}
    stats = overview.get("stats") or {}
    telemetry = telemetry_override if telemetry_override is not None else (overview.get("telemetry") or {})
    available = bool(stats.get("available"))
    running = bool(stats.get("running"))
    stale = bool(stats.get("stale"))
    crashed = bool(stats.get("crashed"))
    if not available:
        state = "unknown"
    elif running and stale:
        state = "stale"
    elif running:
        state = "online"
    elif crashed:
        state = "crashed"
    else:
        state = "offline"

    telemetry_available = bool(isinstance(telemetry, dict) and telemetry.get("available"))
    tps = telemetry.get("tps") if telemetry_available else None
    tps_1m = tps[0] if isinstance(tps, list) and len(tps) > 0 else None
    tps_5m = tps[1] if isinstance(tps, list) and len(tps) > 1 else None
    tps_15m = tps[2] if isinstance(tps, list) and len(tps) > 2 else None
    mspt = telemetry.get("mspt") if telemetry_available else None
    pings = []
    if telemetry_available and isinstance(telemetry.get("players"), list):
        for player in telemetry["players"]:
            if isinstance(player, dict) and player.get("name") is not None:
                pings.append(
                    {
                        "name": player.get("name"),
                        "ping_ms": player.get("ping_ms"),
                        "world": player.get("world"),
                    }
                )
    return {
        "id": server.get("id"),
        "name": server.get("name"),
        "type": server.get("type"),
        "state": state,
        "running": running,
        "crashed": crashed,
        "stale": stale,
        "available": available,
        "players": stats.get("players") or [],
        "online": stats.get("online", 0),
        "max": stats.get("max", 0),
        "version": stats.get("version"),
        "world": stats.get("world_name"),
        "description": stats.get("description"),
        "cpu_percent": stats.get("cpu"),
        "mem_bytes": stats.get("mem_bytes"),
        "mem_percent": stats.get("mem_percent"),
        "started": stats.get("started"),
        "sampled_at": stats.get("sampled_at"),
        "tps": {"1m": tps_1m, "5m": tps_5m, "15m": tps_15m} if telemetry_available else None,
        "mspt": mspt,
        "tps_1m": tps_1m,
        "tps_5m": tps_5m,
        "tps_15m": tps_15m,
        "telemetry_available": telemetry_available,
        "telemetry_reason": (telemetry or {}).get("reason") if isinstance(telemetry, dict) else "Paper telemetry unavailable",
        "player_pings": pings if telemetry_available else None,
        "permissions": overview.get("permissions") or server.get("permissions"),
    }


def cmd_servers_list(ctx, args):
    me = ctx.get("/api/v3/mallard/me/")
    servers = me.get("servers", []) if isinstance(me, dict) else []
    return CliResult(servers)


def _server_status(ctx, sid: str) -> dict[str, Any]:
    overview = ctx.get(f"/api/v3/mallard/servers/{sid}/overview/")
    return _normalize_status(overview if isinstance(overview, dict) else {})


def cmd_servers_status(ctx, args):
    wants_all = bool(getattr(args, "all", False))
    has_target = bool(ctx.runtime.explicit_server or ctx.runtime.server_id)
    if wants_all or not has_target:
        servers = ctx.get("/api/v2/servers/")
        results = []
        if isinstance(servers, list):
            for row in servers:
                if not isinstance(row, dict):
                    continue
                sid = str(row.get("server_id"))
                try:
                    results.append(_server_status(ctx, sid))
                except MallardError as exc:
                    results.append(
                        {
                            "id": sid,
                            "name": row.get("server_name"),
                            "state": "unknown",
                            "error": {"code": exc.code, "message": exc.message},
                        }
                    )
        if wants_all:
            return CliResult(results)
        # If there is only one authorized server, return its object directly.
        if len(results) == 1:
            return CliResult(results[0])
        return CliResult(results)
    sid = ctx.resolve_server()
    return CliResult(_server_status(ctx, sid))


def cmd_servers_inspect(ctx, args):
    sid = ctx.resolve_server()
    detail = ctx.get(f"/api/v2/servers/{sid}/")
    state = _server_status(ctx, sid)
    return CliResult({"server": detail if isinstance(detail, dict) else {"data": detail}, "status": state})


def cmd_servers_builds(ctx, args):
    """List cached big-bucket categories without triggering a remote refresh."""
    sid = ctx.resolve_server()
    update = ctx.get(f"/api/v3/mallard/servers/{sid}/update/")
    categories = update.get("categories", []) if isinstance(update, dict) else []
    return CliResult(
        {
            "source": "local jar cache (from server update center)",
            "cache_last_refreshed": (update or {}).get("cache_last_refreshed") if isinstance(update, dict) else None,
            "categories": categories,
        }
    )


def _build_minecraft_payload(args) -> tuple[dict[str, Any], dict[str, Any]]:
    from ..context import Context

    if getattr(args, "payload_json", None):
        payload = Context.parse_kv_json(args.payload_json, what="server create payload")
        if not isinstance(payload, dict):
            raise UsageError("--payload-json must be a JSON object")
        return payload, {"mode": "custom-payload", "name": payload.get("name", "<payload>")}
    name = args.name
    if not name:
        raise UsageError("--name is required")
    platform = args.platform
    mode = args.mode
    if platform == "custom" and mode == "download":
        mode = "raw"
    default_monitoring = {
        "minecraft_java": "minecraft_java",
        "minecraft_bedrock": "minecraft_bedrock",
        "hytale": "hytale",
        "steam_cmd": "steam_cmd",
        "custom": "none",
    }
    monitoring_type = args.monitoring_type or default_monitoring[platform]
    default_ports = {"minecraft_java": 25565, "minecraft_bedrock": 19132, "hytale": 5520, "steam_cmd": 25565}
    port = args.port if args.port is not None else default_ports.get(platform, 0)
    host = args.host
    eula = bool(args.accept_eula)
    payload: dict[str, Any] = {
        "name": name,
        "monitoring_type": monitoring_type,
        "create_type": platform,
        "stop_command": args.stop_command or "",
        "log_location": args.log_location or "",
        "autostart": bool(args.autostart),
        "autostart_delay": args.autostart_delay,
        "crashdetection": bool(args.crash_detection),
    }
    if args.roles:
        payload["roles"] = [int(r) for r in args.roles]
    plan = {"platform": platform, "mode": mode, "name": name, "port": port, "eula_accepted": eula, "monitoring_type": monitoring_type}

    if platform == "minecraft_java":
        payload["minecraft_java_monitoring_data"] = {"host": host, "port": port}
        if mode == "download":
            if not args.software or not args.version:
                raise UsageError("--software and --version are required for download creation")
            payload["minecraft_java_create_data"] = {
                "create_type": "download_jar",
                "download_jar_create_data": {
                    "category": args.category,
                    "type": args.software,
                    "version": args.version,
                    "mem_min": args.mem_min,
                    "mem_max": args.mem_max,
                    "server_properties_port": port,
                    "agree_to_eula": eula,
                },
            }
            plan.update({"software": args.software, "version": args.version})
            return payload, plan
        if mode == "import":
            if not args.archive_name:
                raise UsageError("--archive-name (or --archive PATH) is required for import creation")
            payload["minecraft_java_create_data"] = {
                "create_type": "import_server",
                "import_server_create_data": {
                    "archive_name": args.archive_name,
                    "archive_internal_path": args.archive_internal_path or "",
                    "jarfile": args.jarfile or "server.jar",
                    "mem_min": args.mem_min,
                    "mem_max": args.mem_max,
                    "server_properties_port": port,
                    "agree_to_eula": eula,
                },
            }
            plan.update({"archive_name": args.archive_name, "archive_internal_path": args.archive_internal_path or "", "jarfile": args.jarfile or "server.jar"})
            return payload, plan
        raise UsageError("Creation mode must be download or import")

    if platform == "minecraft_bedrock":
        payload["minecraft_bedrock_monitoring_data"] = {"host": host, "port": port}
        if mode == "download":
            if not eula:
                raise UsageError("Bedrock download creation requires explicit --accept-eula")
            payload["minecraft_bedrock_create_data"] = {
                "create_type": "download_exe",
                "download_exe_create_data": {"agree_to_eula": True},
            }
            return payload, plan
        if mode == "import":
            if not args.archive_name or not args.executable:
                raise UsageError("--archive-name and --executable are required for Bedrock import creation")
            import_data: dict[str, Any] = {
                "archive_name": args.archive_name,
                "archive_internal_path": args.archive_internal_path or "",
                "executable": args.executable,
            }
            if args.command:
                import_data["command"] = args.command
            payload["minecraft_bedrock_create_data"] = {
                "create_type": "import_server",
                "import_server_create_data": import_data,
            }
            plan.update({"archive_name": args.archive_name, "executable": args.executable})
            return payload, plan
        raise UsageError("Creation mode must be download or import")

    if platform == "hytale":
        payload["hytale_monitoring_data"] = {"host": host, "port": port}
        if mode == "download":
            if not eula:
                raise UsageError("Hytale download creation requires explicit --accept-eula")
            download_data: dict[str, Any] = {"mem_min": args.mem_min, "mem_max": args.mem_max}
            if eula:
                download_data["agree_to_eula"] = True
            payload["hytale_create_data"] = {
                "create_type": "download_exe",
                "download_exe_create_data": download_data,
            }
            return payload, plan
        if mode == "import":
            if not args.archive_name or not args.executable:
                raise UsageError("--archive-name and --executable are required for Hytale import creation")
            import_data = {
                "archive_name": args.archive_name,
                "archive_internal_path": args.archive_internal_path or "",
                "executable": args.executable,
                "mem_min": args.mem_min,
                "mem_max": args.mem_max,
            }
            if args.command:
                import_data["command"] = args.command
            payload["hytale_create_data"] = {
                "create_type": "import_server",
                "import_server_create_data": import_data,
            }
            plan.update({"archive_name": args.archive_name, "executable": args.executable})
            return payload, plan
        raise UsageError("Creation mode must be download or import")

    if platform == "steam_cmd":
        if mode != "download":
            raise UsageError("SteamCMD creation only supports --mode download")
        if args.app_id is None:
            raise UsageError("--app-id is required for SteamCMD creation")
        if not eula:
            raise UsageError("SteamCMD creation requires explicit --accept-eula")
        payload["steam_cmd_monitoring_data"] = {"host": host, "port": port}
        payload["steam_cmd_create_data"] = {
            "create_type": "download_exe",
            "download_exe_create_data": {"app_id": int(args.app_id), "agree_to_eula": True},
        }
        plan.update({"app_id": int(args.app_id)})
        return payload, plan

    if platform == "custom":
        if monitoring_type != "none":
            raise UsageError("Custom server creation supports --monitoring-type none")
        executable_update = {"enabled": False, "file": "", "url": ""}
        if mode == "raw":
            if not args.command:
                raise UsageError("--command is required for custom raw_exec creation")
            payload["custom_create_data"] = {
                "working_directory": "",
                "executable_update": executable_update,
                "create_type": "raw_exec",
                "raw_exec_create_data": {"command": args.command},
            }
            return payload, plan
        if mode == "import":
            if not args.archive_name or not args.command:
                raise UsageError("--archive-name and --command are required for custom import creation")
            payload["custom_create_data"] = {
                "working_directory": "",
                "executable_update": executable_update,
                "create_type": "import_server",
                "import_server_create_data": {
                    "archive_name": args.archive_name,
                    "archive_internal_path": args.archive_internal_path or "",
                    "command": args.command,
                },
            }
            plan.update({"archive_name": args.archive_name})
            return payload, plan
        raise UsageError("Use --mode raw or --mode import for custom creation")
    raise UsageError(f"Unsupported platform {platform!r}")


def cmd_servers_create(ctx, args):
    payload, plan = _build_minecraft_payload(args)
    label = payload.get("name", "<payload>")
    platform = plan.get("platform", "payload")
    mode = plan.get("mode", "download")
    if mode == "custom-payload":
        summary = f"Create server from custom payload (name: {label})"
    elif mode == "download":
        detail = f"{plan.get('software')} {plan.get('version')}" if platform == "minecraft_java" else (
            f"SteamCMD app {plan.get('app_id')}" if platform == "steam_cmd" else platform
        )
        summary = (
            f"Create {platform} server {label} by downloading {detail} "
            f"from the configured server catalogue (port {plan.get('port')})"
            + ("; operator accepted the EULA" if plan.get("eula_accepted") else "")
        )
    elif mode == "raw":
        summary = f"Create custom server {label} with raw execution command"
    elif mode == "import":
        summary = (
            f"Import {platform} server {label} from archive {plan.get('archive_name')} "
            f"(port {plan.get('port')})"
        )
    else:
        summary = f"Create server {label} ({platform}, {mode})"
    data = ctx.mutate(
        "POST",
        "/api/v2/servers/",
        json_body=payload,
        summary=summary,
        confirm=True,
        external=True,
        dry_run_redact_urls=False,
    )
    out = dict(data) if isinstance(data, dict) else {"result": data}
    out["name"] = label
    return CliResult(out)


def cmd_servers_import(ctx, args):
    """Upload a server archive (optional) and create an imported Java server."""
    if not args.name:
        raise UsageError("--name is required")
    archive_path = args.archive
    archive_name = args.archive_name
    if archive_path:
        p = Path(archive_path).expanduser()
        if not p.is_file():
            raise NotFoundError(f"Archive file not found: {p}", code="ARCHIVE_NOT_FOUND")
        archive_name = archive_name or p.name
        if args.archive_name and args.archive_name != p.name:
            # Upload under the requested archive name if it is safe.
            if "/" in args.archive_name or "\\" in args.archive_name or ".." in args.archive_name:
                raise UsageError("--archive-name cannot contain path separators or '..'")
        size = p.stat().st_size
        if size <= 0:
            raise UsageError("Archive is empty")
    else:
        if not archive_name:
            raise UsageError(
                "Provide --archive PATH (upload a local zip) or --archive-name NAME (already uploaded)",
                code="ARCHIVE_REQUIRED",
            )
        p = None
        size = 0
    port = args.port
    payload = {
        "name": args.name,
        "monitoring_type": "minecraft_java",
        "create_type": "minecraft_java",
        "minecraft_java_monitoring_data": {"host": args.host, "port": port},
        "stop_command": args.stop_command or "",
        "log_location": args.log_location or "",
        "autostart": bool(args.autostart),
        "autostart_delay": args.autostart_delay,
        "crashdetection": bool(args.crash_detection),
        "minecraft_java_create_data": {
            "create_type": "import_server",
            "import_server_create_data": {
                "archive_name": archive_name,
                "archive_internal_path": args.archive_internal_path or "",
                "jarfile": args.jarfile or "server.jar",
                "mem_min": args.mem_min,
                "mem_max": args.mem_max,
                "server_properties_port": port,
                "agree_to_eula": bool(args.accept_eula),
            },
        },
    }
    if args.roles:
        payload["roles"] = [int(r) for r in args.roles]
    steps = []
    if p is not None:
        steps.append({"action": "upload", "path": "/api/v2/servers/import/upload/", "filename": archive_name, "size_bytes": size})
    steps.append({"action": "create", "method": "POST", "path": "/api/v2/servers/", "body": payload})
    summary = (
        f"Import server {args.name} from archive {archive_name}"
        + (f" (upload {size} bytes from {p})" if p is not None else " (already uploaded)")
        + f", jar {payload['minecraft_java_create_data']['import_server_create_data']['jarfile']}, port {port}"
    )
    if ctx.runtime.dry_run:
        ctx.dry_run_plan({"steps": steps, "summary": summary, "mutating": True, "destructive": False, "external": False, "requires_confirmation": True})
    ctx.confirm(summary, strong=False)
    upload_result = None
    if p is not None:
        data = p.read_bytes()
        headers = {
            "fileName": archive_name,
            "location": "",
            "fileSize": str(len(data)),
            "fileId": __import__("uuid").uuid4().hex,
            "Content-Type": "application/zip",
        }
        upload_result = ctx.client.upload_raw("/api/v2/servers/import/upload/", data, headers=headers)
    created = ctx.post("/api/v2/servers/", json_body=payload)
    out = dict(created) if isinstance(created, dict) else {"result": created}
    out["uploaded"] = upload_result
    out["name"] = args.name
    return CliResult(out)


def _update_body_from_args(ctx, args) -> dict[str, Any]:
    body: dict[str, Any] = {}
    selection = [args.category, args.software, args.version]
    if any(v is not None for v in selection):
        if not all(v is not None for v in selection):
            raise UsageError("--category, --software and --version must be supplied together")
        body["category"] = args.category
        body["type"] = args.software
        body["version"] = args.version
    if args.watcher is not None:
        body["update_watcher"] = ctx.parse_bool(args.watcher)
    if getattr(args, "clear_update_url", False):
        body["executable_update_url"] = ""
    if getattr(args, "update_url_stdin", False) or getattr(args, "update_url_env", None):
        url = ctx.read_secret_stdin(prompt="Update URL: ", env_var=args.update_url_env)
        body["executable_update_url"] = url
    return body


def cmd_servers_update_get(ctx, args):
    sid = ctx.resolve_server()
    data = ctx.get(f"/api/v3/mallard/servers/{sid}/update/")
    return CliResult(data)


def cmd_servers_update_set(ctx, args):
    sid = ctx.resolve_server()
    body = _update_body_from_args(ctx, args)
    if not body:
        raise UsageError("No update settings supplied")
    summary = f"Update executable source/watcher settings for server {ctx.server_label(sid)}"
    data = ctx.mutate(
        "PATCH",
        f"/api/v3/mallard/servers/{sid}/update/",
        json_body=body,
        summary=summary,
        confirm=True,
        external=True,
        server_id=sid,
        dry_run_redact_urls=True,
    )
    return CliResult(data)


def cmd_servers_update_apply(ctx, args):
    sid = ctx.resolve_server()
    summary = (
        f"Queue executable update for server {ctx.server_label(sid)}: Crafty will back up, "
        "stop the server, download the selected executable over HTTPS, and restart it"
    )
    data = ctx.mutate(
        "POST",
        f"/api/v3/mallard/servers/{sid}/update/apply/",
        summary=summary,
        confirm=True,
        destructive=True,
        external=True,
        strong=True,
        server_id=sid,
    )
    return CliResult(data)


def cmd_servers_configure(ctx, args):
    sid = ctx.resolve_server()
    body: dict[str, Any] = {}
    mappings = [
        ("name", "server_name"),
        ("executable", "executable"),
        ("execution_command", "execution_command"),
        ("log_path", "log_path"),
        ("stop_command", "stop_command"),
        ("autostart_delay", "auto_start_delay"),
        ("auto_start_delay", "auto_start_delay"),
        ("crash_detection", "crash_detection"),
        ("shutdown_timeout", "shutdown_timeout"),
        ("logs_delete_after", "logs_delete_after"),
        ("ignored_exits", "ignored_exits"),
        ("show_status", "show_status"),
        ("count_players", "count_players"),
        ("ping_mode", "ping_mode"),
        ("update_watcher", "update_watcher"),
        ("java_selection", "java_selection"),
        ("server_ip", "server_ip"),
        ("server_port", "server_port"),
        ("auto_start", "auto_start"),
    ]
    for attr, key in mappings:
        value = getattr(args, attr, None)
        if value is not None and key not in body:
            body[key] = value
    if getattr(args, "payload_json", None):
        payload = ctx.parse_kv_json(args.payload_json, what="server configure payload")
        if not isinstance(payload, dict):
            raise UsageError("--payload-json must be a JSON object")
        body.update(payload)
    if not body:
        raise UsageError("No configuration fields supplied")
    data = ctx.mutate(
        "PATCH",
        f"/api/v2/servers/{sid}/",
        json_body=body,
        summary=f"Configure server {ctx.server_label(sid)}: update {', '.join(sorted(body.keys()))}",
        server_id=sid,
    )
    return CliResult({"updated": True, "server_id": sid, "fields": sorted(body.keys())})


def _lifecycle(ctx, args, action: str, path: str, summary_action: str, *, confirm: bool, destructive: bool, strong: bool = False):
    sid = ctx.resolve_server()
    if action == "start":
        summary = f"Start server {ctx.server_label(sid)}"
    else:
        summary = ctx.server_confirm_summary(sid, summary_action)
    data = ctx.mutate(
        "POST",
        path,
        summary=summary,
        confirm=confirm,
        destructive=destructive,
        strong=strong,
        server_id=sid,
    )
    out = dict(data) if isinstance(data, dict) else {"result": data}
    out["server_id"] = sid
    out["action"] = action
    return CliResult(out)


def cmd_servers_start(ctx, args):
    return _lifecycle(ctx, args, "start", f"/api/v3/mallard/servers/{ctx.resolve_server()}/actions/start_server/", "Start", confirm=False, destructive=False)


def cmd_servers_stop(ctx, args):
    return _lifecycle(ctx, args, "stop", f"/api/v3/mallard/servers/{ctx.resolve_server()}/actions/stop_server/", "Stop", confirm=True, destructive=True)


def cmd_servers_restart(ctx, args):
    return _lifecycle(ctx, args, "restart", f"/api/v3/mallard/servers/{ctx.resolve_server()}/actions/restart_server/", "Restart", confirm=True, destructive=True)


def cmd_servers_kill(ctx, args):
    sid = ctx.resolve_server()
    state = _server_status(ctx, sid)
    if state.get("state") in ("offline", "unknown") or not state.get("running"):
        raise ConflictError(
            f"Server {state.get('name') or sid} is not running; kill was not sent",
            code="SERVER_OFFLINE",
            http_status=None,
            hint="Use `mallard servers status` to confirm server state.",
        )
    summary = ctx.server_confirm_summary(sid, "Force-kill (SIGKILL)") + "; this may corrupt world data"
    data = ctx.mutate(
        "POST",
        f"/api/v2/servers/{sid}/action/kill_server/",
        summary=summary,
        confirm=True,
        destructive=True,
        strong=True,
        server_id=sid,
    )
    out = dict(data) if isinstance(data, dict) else {"result": data}
    out.update({"server_id": sid, "action": "kill"})
    return CliResult(out)


def cmd_servers_clone(ctx, args):
    sid = ctx.resolve_server()
    state = _server_status(ctx, sid)
    if state.get("running"):
        raise ConflictError(
            f"Stop server {state.get('name') or sid} before cloning it",
            code="SERVER_RUNNING",
            http_status=None,
        )
    summary = (
        f"Clone server {state.get('name') or sid} ({sid}, online: {state.get('online', 'unknown')}) "
        "(copies the server directory and creates a new server)"
    )
    data = ctx.mutate(
        "POST",
        f"/api/v2/servers/{sid}/action/clone_server/",
        summary=summary,
        confirm=True,
        server_id=sid,
    )
    return CliResult(data if isinstance(data, dict) else {"result": data})


def cmd_servers_eula(ctx, args):
    sid = ctx.resolve_server()
    summary = (
        f"Accept the Minecraft EULA for server {ctx.server_label(sid)} "
        "(writes eula=true and asks Crafty to start the server)"
    )
    data = ctx.mutate(
        "POST",
        f"/api/v2/servers/{sid}/action/eula/",
        summary=summary,
        confirm=True,
        external=True,
        server_id=sid,
    )
    return CliResult({"accepted": True, "server_id": sid, "result": data})


def cmd_servers_delete(ctx, args):
    sid = ctx.resolve_server()
    state = _server_status(ctx, sid)
    running = bool(state.get("running"))
    if running and not args.force:
        raise ConflictError(
            f"Server {state.get('name') or sid} is running; refusing to delete it silently",
            code="SERVER_RUNNING",
            http_status=None,
            hint="Stop the server first, or pass --force to explicitly allow deleting a running server (with --yes and confirmation).",
        )
    extra = "deletes the server directory and backups" if args.delete_files else "keeps files on disk but removes the server from the panel"
    summary = ctx.server_confirm_summary(
        sid,
        "DELETE",
        extra=(
            (f"{extra}; force-delete running server" if running and args.force else extra)
        ),
    )
    params = {"files": "true" if args.delete_files else "false"}
    data = ctx.mutate(
        "DELETE",
        f"/api/v2/servers/{sid}/",
        params=params,
        summary=summary,
        confirm=True,
        destructive=True,
        strong=True,
        server_id=sid,
    )
    return CliResult(
        {
            "deleted": True,
            "server_id": sid,
            "files_deleted": bool(args.delete_files),
            "forced": bool(running and args.force),
            "result": data,
        }
    )


def cmd_servers_history(ctx, args):
    sid = ctx.resolve_server()
    data = ctx.get(f"/api/v2/servers/{sid}/history/")
    return CliResult(data)


def cmd_servers_lifecycle_history(ctx, args):
    sid = ctx.resolve_server()
    limit = max(1, min(int(args.limit), 500))
    try:
        audit = ctx.get("/api/v2/crafty/logs/audit/")
    except MallardError:
        raise
    entries = []
    if isinstance(audit, list):
        for entry in audit:
            if not isinstance(entry, dict):
                continue
            if str(entry.get("server_id") or "") != sid:
                continue
            msg = str(entry.get("log_msg") or "")
            if not LIFECYCLE_RE.search(msg):
                continue
            entries.append(entry)
            if len(entries) >= limit:
                break
    return CliResult(
        {
            "server_id": sid,
            "count": len(entries),
            "entries": entries,
            "source": "Crafty audit log",
        }
    )


def cmd_servers_wait(ctx, args):
    sid = ctx.resolve_server()
    target = args.state
    timeout = float(args.wait_timeout)
    interval = max(0.2, float(args.interval))
    deadline = time.monotonic() + timeout
    last: dict[str, Any] = {}
    while True:
        try:
            last = _server_status(ctx, sid)
        except MallardError as exc:
            last = {"error": {"code": exc.code, "message": exc.message}}
        if target == "online":
            met = bool(last.get("running"))
        elif target == "offline":
            met = last.get("state") == "offline"
        elif target == "ready":
            server_type = str(last.get("type") or "minecraft-java")
            ready_signal = bool(last.get("version"))
            if server_type != "minecraft-java":
                ready_signal = bool(last.get("version") or last.get("world"))
            met = bool(last.get("running") and not last.get("stale") and ready_signal)
        else:
            raise UsageError("Wait state must be online, offline or ready")
        if met:
            return CliResult({"reached": target, "server_id": sid, "status": last})
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutErrorCli(
                f"Timed out after {timeout:g}s waiting for server {sid} to be {target}",
                code="SERVER_WAIT_TIMEOUT",
                details=last,
            )
        time.sleep(min(interval, remaining))


def register(registry: Registry) -> None:
    registry.add(CommandSpec(
        name="servers.list",
        summary="List servers authorized for the signed-in account with permissions and state",
        handler=cmd_servers_list,
        output_schema=list_schema(object_schema({
            "id": {"type": "string"}, "name": {"type": "string"}, "running": {"type": "boolean"},
            "online": {"type": "integer"}, "permissions": {"type": "object"},
        })),
        columns=["id", "name", "type", "running", "online", "version"],
    ))
    registry.add(CommandSpec(
        name="servers.status",
        summary="Show normalized server status (online/offline/crashed/stale/unknown, players, version, world, TPS/MSPT/ping when available)",
        handler=cmd_servers_status,
        server_scoped=True,
        configure=lambda p: p.add_argument("--all", action="store_true", help="Return status for all authorized servers as a list."),
        output_schema=object_schema({
            "id": {"type": "string"}, "name": {"type": "string"},
            "state": {"type": "string", "enum": ["online", "offline", "crashed", "stale", "unknown"]},
            "players": {"type": "array"}, "tps": {"type": ["object", "null"]}, "mspt": {"type": ["number", "null"]},
        }),
    ))
    registry.add(CommandSpec(
        name="servers.inspect",
        summary="Inspect full server configuration plus normalized runtime status",
        handler=cmd_servers_inspect,
        server_scoped=True,
        output_schema=object_schema({"server": {"type": "object"}, "status": {"type": "object"}}),
    ))
    registry.add(CommandSpec(
        name="servers.builds",
        summary="List cached server software categories/types/versions from a server's update center",
        handler=cmd_servers_builds,
        server_scoped=True,
        output_schema=object_schema({"categories": {"type": "array"}}),
    ))
    registry.add(CommandSpec(
        name="servers.create",
        summary="Create a server (Minecraft Java download/import or validated custom JSON payload)",
        description=(
            "Builds the validated /api/v2/servers/ creation request. For download creation supply "
            "--software/--version (category defaults to mc_java_servers). Pass --accept-eula only "
            "when the operator has explicitly agreed to the Minecraft EULA. Other server types can "
            "be created with --payload-json/--payload-file validated by the same backend."
        ),
        handler=cmd_servers_create,
        configure=lambda p: (
            p.add_argument("--name", required=False, help="Server name"),
            p.add_argument("--platform", default="minecraft_java",
                           choices=["minecraft_java", "minecraft_bedrock", "hytale", "steam_cmd", "custom"],
                           help="Server creation type (structured flags support minecraft_java)."),
            p.add_argument("--monitoring-type", default=None,
                           choices=["minecraft_java", "minecraft_bedrock", "hytale", "steam_cmd", "none"],
                           help="Monitoring type (default: derived from --platform)."),
            p.add_argument("--mode", choices=["download", "import", "raw"], default="download",
                           help="Creation mode (download/import; raw for custom)."),
            p.add_argument("--category", default="mc_java_servers", help="Big-bucket category (Minecraft Java download mode)."),
            p.add_argument("--software", default=None, help="Software type, e.g. paper, purpur, vanilla (Minecraft Java download mode)."),
            p.add_argument("--version", default=None, help="Software version, e.g. 1.21.4 (Minecraft Java download mode)."),
            p.add_argument("--archive-name", default=None, help="Uploaded archive name (import mode)."),
            p.add_argument("--archive-internal-path", default="", help="Path inside the archive (import mode)."),
            p.add_argument("--jarfile", default="server.jar", help="Jar filename inside the server folder (Minecraft Java import)."),
            p.add_argument("--executable", default=None, help="Executable filename for Bedrock/Hytale import."),
            p.add_argument("--command", default=None, help="Execution command for custom/Hytale/Bedrock import."),
            p.add_argument("--app-id", type=int, default=None, help="SteamCMD app id."),
            p.add_argument("--host", default="127.0.0.1", help="Monitoring host."),
            p.add_argument("--port", type=int, default=None, help="Server/monitoring port (platform default if omitted)."),
            p.add_argument("--mem-min", type=float, default=1.0, help="Minimum JVM memory in GiB."),
            p.add_argument("--mem-max", type=float, default=2.0, help="Maximum JVM memory in GiB."),
            p.add_argument("--accept-eula", action="store_true",
                           help="Explicitly accept the Minecraft EULA for this new server only."),
            p.add_argument("--role", dest="roles", action="append", type=int, default=None,
                           help="Role ID to grant full permissions on the new server (repeatable)."),
            p.add_argument("--stop-command", default="", help="Stop command (default server type behavior)."),
            p.add_argument("--log-location", default="", help="Log path (default server type behavior)."),
            p.add_argument("--autostart", action="store_true", help="Autostart with Crafty."),
            p.add_argument("--autostart-delay", type=int, default=10, help="Autostart delay seconds."),
            p.add_argument("--crash-detection", action="store_true", help="Enable crash detection."),
            p.add_argument("--payload-json", default=None, metavar="JSON|@FILE|-",
                           help="Advanced: full validated /api/v2/servers/ JSON payload."),
        ),
        mutating=True,
        destructive=False,
        external=True,
        confirm=True,
        strong_confirm=True,
        output_schema=object_schema({"new_server_id": {"type": "string"}, "name": {"type": "string"}}),
        notes="Creation downloads from the configured jar source or extracts an uploaded archive; requires confirmation/--yes.",
        examples=[
            "mallard servers create --name Test --software paper --version 1.21.4 --port 25580 --accept-eula --yes --json",
            "mallard servers create --name Imported --mode import --archive-name testserver.zip --port 25581 --yes --json",
        ],
    ))
    registry.add(CommandSpec(
        name="servers.import",
        summary="Upload a server zip archive and create an imported Minecraft Java server",
        handler=cmd_servers_import,
        configure=lambda p: (
            p.add_argument("--name", required=True, help="Server name"),
            p.add_argument("--archive", default=None, help="Local zip archive to upload into Crafty's import folder."),
            p.add_argument("--archive-name", default=None, help="Archive file name (default: archive basename)."),
            p.add_argument("--archive-internal-path", default="", help="Folder inside the zip to import."),
            p.add_argument("--jarfile", default="server.jar", help="Jar/executable filename inside the server folder."),
            p.add_argument("--host", default="127.0.0.1", help="Monitoring host."),
            p.add_argument("--port", type=int, default=25565, help="Server/monitoring port."),
            p.add_argument("--mem-min", type=float, default=1.0, help="Minimum JVM memory in GiB."),
            p.add_argument("--mem-max", type=float, default=2.0, help="Maximum JVM memory in GiB."),
            p.add_argument("--accept-eula", action="store_true", help="Explicitly accept the Minecraft EULA for this server."),
            p.add_argument("--role", dest="roles", action="append", type=int, default=None, help="Role ID (repeatable)."),
            p.add_argument("--stop-command", default="", help="Stop command."),
            p.add_argument("--log-location", default="", help="Log path."),
            p.add_argument("--autostart", action="store_true", help="Autostart with Crafty."),
            p.add_argument("--autostart-delay", type=int, default=10, help="Autostart delay seconds."),
            p.add_argument("--crash-detection", action="store_true", help="Enable crash detection."),
        ),
        mutating=True,
        destructive=False,
        external=False,
        confirm=True,
        output_schema=object_schema({"new_server_id": {"type": "string"}, "uploaded": {"type": "object"}}),
        examples=["mallard servers import --name Imported --archive testserver.zip --port 25581 --accept-eula --yes --json"],
    ))
    registry.add(CommandSpec(
        name="servers.configure",
        summary="Update server core configuration through Crafty's validated PATCH endpoint",
        handler=cmd_servers_configure,
        server_scoped=True,
        configure=lambda p: (
            p.add_argument("--name", default=None, help="New server name."),
            p.add_argument("--executable", default=None, help="Server executable filename."),
            p.add_argument("--execution-command", default=None, help="Launch command."),
            p.add_argument("--log-path", default=None, help="Log file path."),
            p.add_argument("--stop-command", default=None, help="Stop command."),
            p.add_argument("--auto-start", dest="auto_start", action="store_true", default=None, help="Enable autostart."),
            p.add_argument("--no-auto-start", dest="auto_start", action="store_false", default=None, help="Disable autostart."),
            p.add_argument("--autostart-delay", "--auto-start-delay", dest="auto_start_delay", type=int, default=None),
            p.add_argument("--crash-detection", dest="crash_detection", action="store_true", default=None),
            p.add_argument("--no-crash-detection", dest="crash_detection", action="store_false", default=None),
            p.add_argument("--shutdown-timeout", type=int, default=None),
            p.add_argument("--logs-delete-after", type=int, default=None),
            p.add_argument("--ignored-exits", default=None),
            p.add_argument("--show-status", dest="show_status", action="store_true", default=None),
            p.add_argument("--no-show-status", dest="show_status", action="store_false", default=None),
            p.add_argument("--count-players", dest="count_players", action="store_true", default=None),
            p.add_argument("--no-count-players", dest="count_players", action="store_false", default=None),
            p.add_argument("--ping-mode", default=None),
            p.add_argument("--update-watcher", dest="update_watcher", action="store_true", default=None),
            p.add_argument("--no-update-watcher", dest="update_watcher", action="store_false", default=None),
            p.add_argument("--java-selection", default=None),
            p.add_argument("--server-ip", default=None),
            p.add_argument("--server-port", type=int, default=None),
            p.add_argument("--payload-json", default=None, metavar="JSON|@FILE|-",
                           help="Additional validated server fields as JSON."),
        ),
        mutating=True,
        output_schema=object_schema({"updated": {"type": "boolean"}, "fields": {"type": "array"}}),
    ))
    registry.add(CommandSpec(
        name="servers.update.get",
        summary="Inspect executable update state, selected source, watcher and cached builds",
        handler=cmd_servers_update_get,
        server_scoped=True,
        output_schema=object_schema({"executable": {"type": "string"}, "update_available": {"type": "boolean"}}),
    ))
    registry.add(CommandSpec(
        name="servers.update.set",
        summary="Select an update source, toggle the update watcher, or set a custom HTTPS update URL",
        handler=cmd_servers_update_set,
        server_scoped=True,
        configure=lambda p: (
            p.add_argument("--category", default=None, help="Cached build category."),
            p.add_argument("--software", default=None, help="Cached build software/type."),
            p.add_argument("--version", default=None, help="Cached build version."),
            p.add_argument("--watcher", default=None, metavar="on|off", help="Enable/disable the update watcher."),
            p.add_argument("--update-url-stdin", action="store_true",
                           help="Read a custom HTTPS update URL from stdin (preferred for secret/signed URLs)."),
            p.add_argument("--update-url-env", metavar="VAR", default=None,
                           help="Read a custom HTTPS update URL from an environment variable."),
            p.add_argument("--clear-update-url", action="store_true", help="Clear the stored update URL."),
        ),
        mutating=True,
        external=True,
        confirm=True,
        output_schema=object_schema({"saved": {"type": "boolean"}, "update_url_masked": {"type": "string"}}),
    ))
    registry.add(CommandSpec(
        name="servers.update.apply",
        summary="Apply the configured executable update through Crafty's backed-up update workflow",
        handler=cmd_servers_update_apply,
        server_scoped=True,
        mutating=True,
        destructive=True,
        external=True,
        confirm=True,
        strong_confirm=True,
        output_schema=object_schema({"queued": {"type": "boolean"}, "action": {"type": "string"}}),
    ))
    registry.add(CommandSpec(
        name="servers.start",
        summary="Start a server",
        handler=cmd_servers_start,
        server_scoped=True,
        mutating=True,
        output_schema=object_schema({"queued": {"type": "boolean"}, "action": {"type": "string"}}),
    ))
    registry.add(CommandSpec(
        name="servers.stop",
        summary="Stop a server gracefully (confirmation names server and online players)",
        handler=cmd_servers_stop,
        server_scoped=True,
        mutating=True,
        destructive=True,
        confirm=True,
        output_schema=object_schema({"queued": {"type": "boolean"}, "action": {"type": "string"}}),
    ))
    registry.add(CommandSpec(
        name="servers.restart",
        summary="Restart a server (confirmation names server and online players)",
        handler=cmd_servers_restart,
        server_scoped=True,
        mutating=True,
        destructive=True,
        confirm=True,
        output_schema=object_schema({"queued": {"type": "boolean"}, "action": {"type": "string"}}),
    ))
    registry.add(CommandSpec(
        name="servers.kill",
        summary="Force-kill a running server process (strong confirmation; data-loss risk)",
        handler=cmd_servers_kill,
        server_scoped=True,
        mutating=True,
        destructive=True,
        confirm=True,
        strong_confirm=True,
        output_schema=object_schema({"server_id": {"type": "string"}, "action": {"type": "string"}}),
    ))
    registry.add(CommandSpec(
        name="servers.clone",
        summary="Clone a stopped server into a new server (requires server creation permission)",
        handler=cmd_servers_clone,
        server_scoped=True,
        mutating=True,
        confirm=True,
        output_schema=object_schema({"new_server_id": {"type": "string"}}),
    ))
    registry.add(CommandSpec(
        name="servers.eula",
        summary="Accept the Minecraft EULA for a server (requires explicit confirmation)",
        handler=cmd_servers_eula,
        server_scoped=True,
        mutating=True,
        external=True,
        confirm=True,
        output_schema=object_schema({"accepted": {"type": "boolean"}, "server_id": {"type": "string"}}),
    ))
    registry.add(CommandSpec(
        name="servers.delete",
        summary="Delete a server, refusing running servers unless --force is explicitly given",
        handler=cmd_servers_delete,
        server_scoped=True,
        configure=lambda p: (
            p.add_argument("--delete-files", action="store_true", help="Also delete the server directory and backups."),
            p.add_argument("--force", action="store_true", help="Allow deleting a running server (still requires confirmation)."),
        ),
        mutating=True,
        destructive=True,
        confirm=True,
        strong_confirm=True,
        output_schema=object_schema({"deleted": {"type": "boolean"}, "server_id": {"type": "string"}}),
    ))
    registry.add(CommandSpec(
        name="servers.history",
        summary="Read Crafty's recorded server statistics history",
        handler=cmd_servers_history,
        server_scoped=True,
        output_schema=list_schema(),
    ))
    registry.add(CommandSpec(
        name="servers.lifecycle-history",
        summary="Show lifecycle audit entries for a server (start/stop/restart/update/restore, superuser audit access)",
        handler=cmd_servers_lifecycle_history,
        server_scoped=True,
        configure=lambda p: p.add_argument("--limit", type=int, default=50, help="Maximum entries (1-500)."),
        output_schema=object_schema({"server_id": {"type": "string"}, "entries": {"type": "array"}}),
    ))
    registry.add(CommandSpec(
        name="servers.wait",
        summary="Wait until a server reaches online, offline, or ready state (bounded timeout)",
        handler=cmd_servers_wait,
        server_scoped=True,
        configure=lambda p: (
            p.add_argument("--state", choices=["online", "offline", "ready"], default="online",
                           help="Desired state: online (process running), ready (running with fresh stats/version/world), or offline."),
            p.add_argument("--wait-timeout", type=float, default=120.0, metavar="SECONDS",
                           help="Maximum wait time (default 120s)."),
            p.add_argument("--interval", type=float, default=2.0, metavar="SECONDS",
                           help="Poll interval (default 2s)."),
        ),
        output_schema=object_schema({"reached": {"type": "string"}, "server_id": {"type": "string"}, "status": {"type": "object"}}),
        examples=["mallard servers wait --state ready --wait-timeout 90 --json"],
    ))
