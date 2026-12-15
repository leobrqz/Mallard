"""Diagnostics: host/performance/history/telemetry, spark, Plan, audit, logs correlation, structured reports."""

from __future__ import annotations

import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .. import SCHEMA_VERSION, __version__
from ..commands.console import _fetch_logs, _filter_lines
from ..commands.settings import cmd_settings_support_logs
from ..exit_codes import ApiError, MallardError, UsageError
from ..output import CliResult
from ..registry import CommandSpec, Registry, list_schema, object_schema


def _safe_get(ctx, path: str, params: dict[str, Any] | None = None) -> tuple[Any, dict[str, Any] | None]:
    try:
        return ctx.get(path, params=params), None
    except ApiError as exc:
        if exc.http_status == 401 or exc.http_status is None:
            raise
        return None, {"code": exc.code, "message": exc.message, "http_status": exc.http_status}
    except MallardError as exc:
        return None, {"code": exc.code, "message": exc.message}


def cmd_host(ctx, args):
    sid = ctx.resolve_server()
    data = ctx.get(f"/api/v3/mallard/servers/{sid}/host/")
    return CliResult(data)


def cmd_performance(ctx, args):
    sid = ctx.resolve_server()
    data = ctx.get(
        f"/api/v3/mallard/servers/{sid}/overview/",
        params={"range": args.range},
    )
    out = dict(data) if isinstance(data, dict) else {"data": data}
    out["server_id"] = sid
    return CliResult(out)


def cmd_history(ctx, args):
    sid = ctx.resolve_server()
    params: dict[str, Any] = {"range": args.range}
    if args.range == "custom":
        if args.from_ts is None or args.to_ts is None:
            raise UsageError("--range custom requires --from and --to epoch seconds")
        params["from"] = int(args.from_ts)
        params["to"] = int(args.to_ts)
    data = ctx.get(f"/api/v3/mallard/servers/{sid}/history/", params=params)
    out = dict(data) if isinstance(data, dict) else {"data": data}
    out["server_id"] = sid
    return CliResult(out)


def cmd_telemetry(ctx, args):
    sid = ctx.resolve_server()
    data = ctx.get(f"/api/v3/mallard/servers/{sid}/telemetry/")
    return CliResult(data)


def cmd_plan(ctx, args):
    sid = ctx.resolve_server()
    data = ctx.get(f"/api/v3/mallard/servers/{sid}/plan/")
    return CliResult(data)


def cmd_spark_status(ctx, args):
    sid = ctx.resolve_server()
    data = ctx.get(f"/api/v3/mallard/servers/{sid}/spark/")
    return CliResult(data)


def cmd_spark_reports(ctx, args):
    sid = ctx.resolve_server()
    data = ctx.get(f"/api/v3/mallard/servers/{sid}/spark/")
    reports = (data or {}).get("reports") if isinstance(data, dict) else []
    return CliResult(
        {
            "server_id": sid,
            "available": bool((data or {}).get("available")) if isinstance(data, dict) else False,
            "running": bool((data or {}).get("running")) if isinstance(data, dict) else False,
            "reports": reports or [],
            "external_notice": (data or {}).get("external_notice") if isinstance(data, dict) else None,
        },
        jsonl_items=reports or [],
    )


def cmd_spark_start(ctx, args):
    sid = ctx.resolve_server()
    timeout = int(args.timeout)
    if timeout < 10 or timeout > 120:
        raise UsageError("--timeout must be between 10 and 120 seconds")
    summary = (
        f"Start spark profiler on server {ctx.server_label(sid)} for {timeout}s; "
        "spark uploads profiling results to spark.lucko.me (external service) when complete"
    )
    data = ctx.mutate(
        "POST",
        f"/api/v3/mallard/servers/{sid}/spark/profile/",
        json_body={"timeout_seconds": timeout},
        summary=summary,
        confirm=True,
        external=True,
        destructive=False,
        server_id=sid,
    )
    out = dict(data) if isinstance(data, dict) else {"result": data}
    out["server_id"] = sid
    return CliResult(out)


def cmd_audit(ctx, args):
    entries = ctx.get("/api/v2/crafty/logs/audit/")
    if not isinstance(entries, list):
        entries = []
    filters: dict[str, Any] = {}
    server_filter = None
    if ctx.runtime.explicit_server or ctx.runtime.server_id:
        server_filter = ctx.resolve_server()
        filters["server_id"] = server_filter
    if args.search:
        filters["search"] = args.search
    if args.actor:
        filters["actor"] = args.actor.lower()
    if args.target:
        filters["target"] = args.target
    out_entries = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        if server_filter and str(entry.get("server_id") or "") != server_filter:
            continue
        if args.search and args.search.lower() not in str(entry.get("log_msg") or "").lower():
            continue
        if args.actor and str(entry.get("user_name") or "").lower() != args.actor.lower():
            continue
        if args.target:
            tgt = args.target.lower()
            sid_val = entry.get("server_id")
            msg = str(entry.get("log_msg") or "").lower()
            if tgt in ("panel", "none", "global"):
                if sid_val is not None:
                    continue
            elif str(sid_val or "").lower() != tgt and tgt not in msg:
                continue
        out_entries.append(entry)
        if len(out_entries) >= max(1, min(int(args.limit), 2000)):
            break
    return CliResult(
        {
            "entries": out_entries,
            "count": len(out_entries),
            "source": "Crafty audit log",
            "filters": filters,
        },
        jsonl_items=out_entries,
    )


def _spark_and_plan_summary(ctx, sid: str) -> dict[str, Any]:
    raw, err = _safe_get(ctx, f"/api/v3/mallard/servers/{sid}/plan/")
    if isinstance(raw, dict):
        plan = {
            "available": bool(raw.get("available")),
            "detected": bool(raw.get("detected")),
            "reason": raw.get("reason"),
            "server_uuid": raw.get("server_uuid"),
            "player_count": len(raw.get("players") or []),
            "session_count": len(raw.get("sessions") or []),
            "players": (raw.get("players") or [])[:25],
            "recent_sessions": (raw.get("sessions") or [])[:25],
        }
    else:
        plan = {"available": False, "error": err}
    spark_raw, spark_err = _safe_get(ctx, f"/api/v3/mallard/servers/{sid}/spark/")
    if isinstance(spark_raw, dict):
        spark = {
            "available": bool(spark_raw.get("available")),
            "source": spark_raw.get("source"),
            "reason": spark_raw.get("reason"),
            "running": bool(spark_raw.get("running")),
            "active": spark_raw.get("active"),
            "report_count": len(spark_raw.get("reports") or []),
            "reports": (spark_raw.get("reports") or [])[:10],
        }
    else:
        spark = {"available": False, "error": spark_err}
    return {"plan": plan, "spark": spark}


def _logs_section(ctx, sid: str, *, search: str | None, lines: int = 200) -> dict[str, Any]:
    try:
        data = _fetch_logs(ctx, sid, lines)
    except ApiError as exc:
        if exc.http_status in (401, 403):
            return {"available": False, "error": {"code": exc.code, "message": exc.message, "http_status": exc.http_status}, "lines": [], "matches": []}
        raise
    raw = [str(x) for x in data.get("lines") or []]
    matching = _filter_lines(raw, search=search) if search else raw
    return {
        "available": True,
        "source": data.get("source"),
        "permission": bool(data.get("permission", True)),
        "line_count": len(raw),
        "matches": matching[-100:],
        "lines": raw[-40:] if not search else matching[-100:],
    }


def cmd_correlate(ctx, args):
    sid = ctx.resolve_server()
    overview = ctx.get(
        f"/api/v3/mallard/servers/{sid}/overview/",
        params={"range": args.range},
    )
    alerts_data, alerts_err = _safe_get(ctx, "/api/v3/mallard/alerts/", params={"server_id": sid})
    telemetry, telemetry_err = _safe_get(ctx, f"/api/v3/mallard/servers/{sid}/telemetry/")
    host, host_err = _safe_get(ctx, f"/api/v3/mallard/servers/{sid}/host/")
    players_data, players_err = _safe_get(ctx, f"/api/v3/mallard/servers/{sid}/players/")
    logs = _logs_section(ctx, sid, search=args.search, lines=args.lines)
    spark_plan = _spark_and_plan_summary(ctx, sid)
    server = (overview or {}).get("server") or {}
    stats = (overview or {}).get("stats") or {}
    if not stats.get("available"):
        state = "unknown"
    elif stats.get("running") and stats.get("stale"):
        state = "stale"
    elif stats.get("running"):
        state = "online"
    elif stats.get("crashed"):
        state = "crashed"
    else:
        state = "offline"
    return CliResult(
        {
            "schema_version": SCHEMA_VERSION,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "server_id": sid,
            "range": args.range,
            "search": args.search,
            "server": server,
            "state": state,
            "stats": stats,
            "permissions": (overview or {}).get("permissions"),
            "performance_timeline": ((overview or {}).get("history") or {}).get("points") or [],
            "telemetry": telemetry if telemetry is not None else {"available": False, "error": telemetry_err},
            "host": host if host is not None else {"available": False, "error": host_err},
            "alerts": {
                "active": ((alerts_data or {}).get("active") or []) if isinstance(alerts_data, dict) else [],
                "events": ((alerts_data or {}).get("events") or []) if isinstance(alerts_data, dict) else [],
                **({"error": alerts_err} if alerts_err else {}),
            },
            "logs": {**logs, **({"search": args.search} if args.search else {})},
            "players": {
                "online": ((players_data or {}).get("online") or []) if isinstance(players_data, dict) else [],
                "profile_count": len(((players_data or {}).get("profiles") or [])) if isinstance(players_data, dict) else 0,
                **({"error": players_err} if players_err else {}),
            },
            **spark_plan,
            "correlation_hints": [
                "Compare alert event timestamps with performance_timeline points.",
                "Use logs.matches for matching errors/warnings and telemetry for TPS/MSPT/ping when available.",
                "When telemetry is unavailable, prefer log/warning evidence and avoid inventing TPS/MSPT values.",
            ],
        }
    )


def _build_report(ctx, sid: str, args) -> dict[str, Any]:
    overview = ctx.get(
        f"/api/v3/mallard/servers/{sid}/overview/",
        params={"range": args.range},
    )
    host, host_err = _safe_get(ctx, f"/api/v3/mallard/servers/{sid}/host/")
    telemetry, telemetry_err = _safe_get(ctx, f"/api/v3/mallard/servers/{sid}/telemetry/")
    history, history_err = _safe_get(
        ctx, f"/api/v3/mallard/servers/{sid}/history/", params={"range": args.history_range}
    )
    alerts, alerts_err = _safe_get(ctx, "/api/v3/mallard/alerts/", params={"server_id": sid})
    players, players_err = _safe_get(ctx, f"/api/v3/mallard/servers/{sid}/players/")
    integrations, integrations_err = _safe_get(ctx, f"/api/v3/mallard/servers/{sid}/integrations/")
    plugins, plugins_err = _safe_get(ctx, f"/api/v3/mallard/servers/{sid}/plugins/")
    backups, backups_err = _safe_get(ctx, f"/api/v3/mallard/servers/{sid}/backups/")
    logs = _logs_section(ctx, sid, search=args.search, lines=args.lines)
    spark_plan = _spark_and_plan_summary(ctx, sid)
    server = (overview or {}).get("server") or {}
    stats = (overview or {}).get("stats") or {}
    if not stats.get("available"):
        state = "unknown"
    elif stats.get("running") and stats.get("stale"):
        state = "stale"
    elif stats.get("running"):
        state = "online"
    elif stats.get("crashed"):
        state = "crashed"
    else:
        state = "offline"
    return {
        "schema_version": SCHEMA_VERSION,
        "report_type": "mallard.diagnostics.report",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "cli_version": __version__,
        "server_id": sid,
        "range": args.range,
        "history_range": args.history_range,
        "search": args.search,
        "server": server,
        "state": state,
        "permissions": (overview or {}).get("permissions"),
        "overview": {
            "stats": stats,
            "backup_summary": (overview or {}).get("backup"),
            "active_alerts": (overview or {}).get("active_alerts") or [],
            "recent_logs": (overview or {}).get("recent_logs") or [],
            "performance_timeline": ((overview or {}).get("history") or {}).get("points") or [],
        },
        "host": host if host is not None else {"available": False, "error": host_err},
        "telemetry": telemetry if telemetry is not None else {"available": False, "error": telemetry_err},
        "retained_history": history if history is not None else {"available": False, "error": history_err},
        "alerts": {
            "active": ((alerts or {}).get("active") or []) if isinstance(alerts, dict) else [],
            "events": ((alerts or {}).get("events") or []) if isinstance(alerts, dict) else [],
            "rules": ((alerts or {}).get("rules") or []) if isinstance(alerts, dict) else [],
            **({"error": alerts_err} if alerts_err else {}),
        },
        "players": {
            "online": ((players or {}).get("online") or []) if isinstance(players, dict) else [],
            "ops": ((players or {}).get("ops") or []) if isinstance(players, dict) else [],
            "banned": ((players or {}).get("banned") or []) if isinstance(players, dict) else [],
            "profiles": ((players or {}).get("profiles") or [])[:100] if isinstance(players, dict) else [],
            "tracking": ((players or {}).get("tracking") or None) if isinstance(players, dict) else None,
            **({"error": players_err} if players_err else {}),
        },
        "integrations": integrations if integrations is not None else {"available": False, "error": integrations_err},
        "plugins_worlds": (
            {
                "plugins": (plugins or {}).get("plugins") or [],
                "worlds": (plugins or {}).get("worlds") or [],
                "server_version": (plugins or {}).get("server_version"),
                "running": (plugins or {}).get("running"),
            }
            if isinstance(plugins, dict)
            else {"available": False, "error": plugins_err}
        ),
        "backups": (
            {
                "running": (backups or {}).get("running"),
                "policies": [
                    {
                        "id": p.get("id"),
                        "name": p.get("name"),
                        "type": p.get("type"),
                        "default": p.get("default"),
                        "enabled": p.get("enabled"),
                        "status": p.get("status"),
                        "files": [
                            {"name": f.get("name"), "size_bytes": f.get("size_bytes"), "modified_at": f.get("modified_at")}
                            for f in (p.get("files") or [])
                        ],
                    }
                    for p in ((backups or {}).get("policies") or [])
                ],
            }
            if isinstance(backups, dict)
            else {"available": False, "error": backups_err}
        ),
        "logs": logs,
        **spark_plan,
        "final_summary": {
            "state": state,
            "online_players": stats.get("online"),
            "version": stats.get("version"),
            "world": stats.get("world_name"),
            "active_alerts": len(((alerts or {}).get("active") or []) if isinstance(alerts, dict) else []),
            "telemetry_available": bool(isinstance(telemetry, dict) and telemetry.get("available")),
            "plan_available": bool(spark_plan["plan"].get("available")),
            "spark_available": bool(spark_plan["spark"].get("available")),
        },
    }


def cmd_report(ctx, args):
    sid = ctx.resolve_server()
    report = _build_report(ctx, sid, args)
    report = ctx.redactor.redact_obj(report)
    file_meta = None
    if args.output:
        if args.output == "-":
            if ctx.runtime.output_format in ("json", "jsonl", "table"):
                # Writing the report object to stdout is still valid JSON.
                pass
            text = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
            if ctx.runtime.quiet:
                return CliResult(report)
            return CliResult(report)
        path = Path(args.output).expanduser()
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            payload = json.dumps(report, ensure_ascii=False, indent=2).encode("utf-8") + b"\n"
            path.write_bytes(payload)
        except OSError as exc:
            raise MallardError(f"Could not write report to {path}: {exc}", code="WRITE_FAILED") from exc
        file_meta = {
            "path": str(path),
            "bytes_written": len(payload),
            "sha256": hashlib.sha256(payload).hexdigest(),
            "redacted": True,
        }
    if file_meta:
        report = dict(report)
        report["export"] = file_meta
    return CliResult(report)


def cmd_log_search(ctx, args):
    from .console import cmd_console_search

    return cmd_console_search(ctx, args)


def register(registry: Registry) -> None:
    registry.add(CommandSpec(
        name="diagnostics.host",
        summary="Show host and server process metrics (CPU, memory, disk, I/O, network, uptime)",
        handler=cmd_host,
        server_scoped=True,
        output_schema=object_schema({"host": {"type": "object"}, "process": {"type": "object"}, "crafty": {"type": ["object", "null"]}}),
    ))
    registry.add(CommandSpec(
        name="diagnostics.performance",
        summary="Show server performance timeline, current stats, host snapshot and telemetry",
        handler=cmd_performance,
        server_scoped=True,
        configure=lambda p: p.add_argument("--range", choices=["15m", "1h", "6h", "24h"], default="1h", help="Timeline range."),
        output_schema=object_schema({"stats": {"type": "object"}, "history": {"type": "object"}, "telemetry": {"type": "object"}}),
    ))
    registry.add(CommandSpec(
        name="diagnostics.history",
        summary="Read retained monitoring history (15m–30d or custom epoch range; no fabricated gaps)",
        handler=cmd_history,
        server_scoped=True,
        configure=lambda p: (
            p.add_argument("--range", choices=["15m", "1h", "6h", "24h", "7d", "30d", "custom"], default="1h"),
            p.add_argument("--from", dest="from_ts", type=int, default=None, metavar="EPOCH", help="Custom range start (epoch seconds)."),
            p.add_argument("--to", dest="to_ts", type=int, default=None, metavar="EPOCH", help="Custom range end (epoch seconds)."),
        ),
        output_schema=object_schema({"range": {"type": "string"}, "points": {"type": "array"}}),
    ))
    registry.add(CommandSpec(
        name="diagnostics.telemetry",
        summary="Show live Paper Bridge telemetry (TPS/MSPT, JVM/GC, players, worlds) or honest unavailable state",
        handler=cmd_telemetry,
        server_scoped=True,
        output_schema=object_schema({"telemetry": {"type": "object"}}),
    ))
    registry.add(CommandSpec(
        name="diagnostics.plan",
        summary="Show optional Plan analytics/sessions for a server",
        handler=cmd_plan,
        server_scoped=True,
        output_schema=object_schema({"available": {"type": "boolean"}, "players": {"type": "array"}, "sessions": {"type": "array"}}),
    ))
    registry.add(CommandSpec(
        name="diagnostics.spark.status",
        summary="Show spark profiler detection, running state and retained report links",
        handler=cmd_spark_status,
        server_scoped=True,
        output_schema=object_schema({"available": {"type": "boolean"}, "running": {"type": "boolean"}, "reports": {"type": "array"}}),
    ))
    registry.add(CommandSpec(
        name="diagnostics.spark.reports",
        summary="List retained spark profiler report references",
        handler=cmd_spark_reports,
        server_scoped=True,
        output_schema=object_schema({"reports": {"type": "array"}}),
    ))
    registry.add(CommandSpec(
        name="diagnostics.spark.start",
        summary="Start a spark profiler session (external upload to spark.lucko.me; confirmation required)",
        handler=cmd_spark_start,
        server_scoped=True,
        configure=lambda p: p.add_argument("--timeout", type=int, default=30, metavar="SECONDS", help="Profiler timeout 10-120s."),
        mutating=True,
        external=True,
        confirm=True,
        output_schema=object_schema({"queued": {"type": "boolean"}, "timeout_seconds": {"type": "integer"}}),
    ))
    registry.add(CommandSpec(
        name="diagnostics.audit",
        summary="Read/filter the Crafty audit log (superuser; newest first)",
        handler=cmd_audit,
        server_scoped=False,
        configure=lambda p: (
            p.add_argument("--limit", type=int, default=100, help="Maximum entries (1-2000)."),
            p.add_argument("--search", default=None, help="Search message text."),
            p.add_argument("--actor", default=None, help="Filter by username."),
            p.add_argument("--target", default=None, help="Filter by server id/panel or message text."),
        ),
        output_schema=object_schema({"entries": {"type": "array"}, "count": {"type": "integer"}}),
    ))
    registry.add(CommandSpec(
        name="diagnostics.support-logs",
        summary="Download bounded support diagnostics zip (logs, runtime summary; secrets excluded)",
        handler=cmd_settings_support_logs,
        configure=lambda p: p.add_argument("-o", "--output", default=None, metavar="FILE|-",
                                           help="Output file (default: timestamped zip) or '-' for stdout."),
        output_schema=object_schema({"bytes_written": {"type": "integer"}, "sha256": {"type": "string"}}),
    ))
    registry.add(CommandSpec(
        name="diagnostics.log-search",
        summary="Search recent console logs (alias of console search with severity filter)",
        handler=cmd_log_search,
        server_scoped=True,
        configure=lambda p: (
            p.add_argument("query", nargs="?", default="", help="Text or regex to search for."),
            p.add_argument("-n", "--lines", type=int, default=200),
            p.add_argument("--regex", action="store_true"),
            p.add_argument("--severity", choices=["all", "info", "warn", "error"], default="all"),
        ),
        output_schema=object_schema({"matches": {"type": "array"}, "count": {"type": "integer"}}),
    ))
    registry.add(CommandSpec(
        name="diagnostics.correlate",
        summary="Correlate performance timeline, telemetry, alerts, logs, players, spark and Plan on one timeline",
        handler=cmd_correlate,
        server_scoped=True,
        configure=lambda p: (
            p.add_argument("--range", choices=["15m", "1h", "6h", "24h"], default="15m", help="Performance timeline range."),
            p.add_argument("--search", default=None, help="Log search filter (substring)."),
            p.add_argument("--lines", type=int, default=200, help="Log lines to inspect (1-500)."),
        ),
        output_schema=object_schema({
            "server_id": {"type": "string"}, "state": {"type": "string"},
            "performance_timeline": {"type": "array"}, "telemetry": {"type": "object"},
            "alerts": {"type": "object"}, "logs": {"type": "object"}, "spark": {"type": "object"}, "plan": {"type": "object"},
        }),
        notes="Read-only; optional sections report honest unavailable errors when a permission or integration is missing.",
    ))
    registry.add(CommandSpec(
        name="diagnostics.report",
        summary="Export a structured, redacted diagnostics report (JSON) for a server",
        handler=cmd_report,
        server_scoped=True,
        configure=lambda p: (
            p.add_argument("--range", choices=["15m", "1h", "6h", "24h"], default="1h", help="Performance timeline range."),
            p.add_argument("--history-range", choices=["15m", "1h", "6h", "24h", "7d", "30d"], default="1h", help="Retained history range."),
            p.add_argument("--search", default=None, help="Optional log search filter."),
            p.add_argument("--lines", type=int, default=200, help="Log lines to inspect (1-500)."),
            p.add_argument("-o", "--output", default=None, metavar="FILE", help="Also write the redacted report JSON to a file."),
        ),
        output_schema=object_schema({
            "schema_version": {"type": "string"}, "report_type": {"type": "string"},
            "server_id": {"type": "string"}, "state": {"type": "string"},
            "final_summary": {"type": "object"},
        }),
        examples=["mallard diagnostics report --server SID --search ERROR -o report.json --json"],
    ))
