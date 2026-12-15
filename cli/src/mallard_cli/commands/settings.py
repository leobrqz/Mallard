"""Panel settings/integrations/support logs and alert/retention rules."""

from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from typing import Any

from ..context import Context
from ..exit_codes import ApiError, UsageError
from ..output import CliResult
from ..registry import CommandSpec, Registry, object_schema

RULE_FIELDS = {
    "enabled",
    "threshold",
    "duration_seconds",
    "cooldown_seconds",
    "recovery_message",
}


def cmd_settings_show(ctx, args):
    me = ctx.get("/api/v3/mallard/me/")
    security = None
    security_error = None
    try:
        security = ctx.get("/api/v3/mallard/security/")
    except ApiError as exc:
        security_error = {"code": exc.code, "message": exc.message, "http_status": exc.http_status}
    alerts_data = None
    alerts_error = None
    try:
        alerts_data = ctx.get("/api/v3/mallard/alerts/settings/")
    except ApiError as exc:
        if exc.http_status in (401, 403):
            alerts_error = {"code": exc.code, "message": exc.message, "http_status": exc.http_status}
        else:
            raise
    return CliResult(
        {
            "account": (me or {}).get("user") if isinstance(me, dict) else None,
            "product": (me or {}).get("product") if isinstance(me, dict) else None,
            "bridge": (me or {}).get("bridge") if isinstance(me, dict) else None,
            "servers": (me or {}).get("servers") if isinstance(me, dict) else [],
            "security": security,
            "security_error": security_error,
            "alerts": alerts_data,
            "alerts_error": alerts_error,
            "openmetrics_paths": {
                "panel": "/metrics/",
                "host": "/metrics/host/",
                "server": "/metrics/servers/{server_id}/",
            },
        }
    )


def cmd_settings_panel_get(ctx, args):
    data = ctx.get("/api/v3/mallard/settings/panel/")
    config = (data or {}).get("config") if isinstance(data, dict) else None
    return CliResult({"config": config or {}})


def _parse_value(raw: str) -> Any:
    text = raw.strip()
    try:
        return json.loads(text)
    except ValueError:
        return raw


def cmd_settings_panel_set(ctx, args):
    body: dict[str, Any] = {}
    if args.patch_json:
        parsed = Context.parse_kv_json(args.patch_json, what="panel settings JSON")
        if not isinstance(parsed, dict):
            raise UsageError("--patch-json must be a JSON object")
        body.update(parsed)
    for item in args.set or []:
        if "=" not in item:
            raise UsageError("--set must use KEY=VALUE")
        key, value = item.split("=", 1)
        key = key.strip()
        if not key:
            raise UsageError("--set key cannot be empty")
        body[key] = _parse_value(value)
    if not body:
        raise UsageError("No settings supplied (use --set KEY=VALUE or --patch-json)")
    summary = f"Update panel settings: {', '.join(sorted(body.keys()))}"
    ctx.mutate(
        "PATCH",
        "/api/v2/crafty/config/",
        json_body=body,
        summary=summary,
        confirm=False,
    )
    return CliResult({"updated": True, "fields": sorted(body.keys())})


def cmd_settings_integrations(ctx, args):
    sid = ctx.resolve_server()
    data = ctx.get(f"/api/v3/mallard/servers/{sid}/integrations/")
    out = dict(data) if isinstance(data, dict) else {"data": data}
    out["server_id"] = sid
    return CliResult(out)


def cmd_settings_support_logs(ctx, args):
    default_name = f"mallard-support-logs-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}.zip"
    output = args.output or default_name
    is_raw = output == "-"
    if is_raw and (ctx.runtime.output_format in ("json", "jsonl") or ctx.runtime.quiet):
        raise UsageError("--output - cannot be combined with --json/--jsonl/--quiet", code="OUTPUT_STREAM_CONFLICT")
    if is_raw:
        meta = ctx.client.download("GET", "/api/v3/mallard/support-logs/", stdout_stream=sys.stdout.buffer)
        return CliResult(meta, streamed_plain=True)
    meta = ctx.client.download("GET", "/api/v3/mallard/support-logs/", dest=output)
    return CliResult(meta)


# ------------------------------------------------------------------ alerts
def _alerts_server_param(ctx) -> str | None:
    has_target = bool(ctx.runtime.explicit_server or ctx.runtime.server_id)
    if has_target:
        return ctx.resolve_server()
    return None


def _alerts_data(ctx, sid: str | None) -> dict[str, Any]:
    params = {"server_id": sid} if sid else None
    data = ctx.get("/api/v3/mallard/alerts/", params=params)
    return data if isinstance(data, dict) else {"active": [], "events": [], "rules": []}


def cmd_alerts_list(ctx, args):
    sid = _alerts_server_param(ctx)
    data = _alerts_data(ctx, sid)
    return CliResult({**data, "server_id": sid})


def cmd_alerts_active(ctx, args):
    sid = _alerts_server_param(ctx)
    data = _alerts_data(ctx, sid)
    active = data.get("active") or []
    return CliResult({"server_id": sid, "active": active, "count": len(active)}, jsonl_items=active)


def cmd_alerts_events(ctx, args):
    sid = _alerts_server_param(ctx)
    data = _alerts_data(ctx, sid)
    events = data.get("events") or []
    return CliResult({"server_id": sid, "events": events, "count": len(events)}, jsonl_items=events)


def cmd_alerts_rules(ctx, args):
    sid = _alerts_server_param(ctx)
    data = _alerts_data(ctx, sid)
    rules = data.get("rules") or []
    return CliResult({"server_id": sid, "rules": rules, "count": len(rules)}, jsonl_items=rules)


def cmd_alerts_settings_get(ctx, args):
    data = ctx.get("/api/v3/mallard/alerts/settings/")
    return CliResult(data)


def _rule_updates(args) -> dict[str, dict[str, Any]]:
    rules: dict[str, dict[str, Any]] = {}

    def entry(rule_id: str) -> dict[str, Any]:
        return rules.setdefault(rule_id, {})

    for raw in getattr(args, "rule_enabled", None) or []:
        if "=" not in raw:
            raise UsageError("--rule-enabled must use RULE=on|off")
        rule_id, val = raw.split("=", 1)
        entry(rule_id.strip())["enabled"] = Context.parse_bool(val)
    for raw in getattr(args, "rule_threshold", None) or []:
        if "=" not in raw:
            raise UsageError("--rule-threshold must use RULE=NUMBER")
        rule_id, val = raw.split("=", 1)
        try:
            entry(rule_id.strip())["threshold"] = float(val)
        except ValueError as exc:
            raise UsageError(f"Threshold for {rule_id} must be numeric") from exc
    for raw in getattr(args, "rule_duration", None) or []:
        if "=" not in raw:
            raise UsageError("--rule-duration must use RULE=SECONDS")
        rule_id, val = raw.split("=", 1)
        if not val.strip().isdigit():
            raise UsageError("Rule duration must be a whole number of seconds")
        entry(rule_id.strip())["duration_seconds"] = int(val)
    for raw in getattr(args, "rule_cooldown", None) or []:
        if "=" not in raw:
            raise UsageError("--rule-cooldown must use RULE=SECONDS")
        rule_id, val = raw.split("=", 1)
        if not val.strip().isdigit():
            raise UsageError("Rule cooldown must be a whole number of seconds")
        entry(rule_id.strip())["cooldown_seconds"] = int(val)
    for raw in getattr(args, "rule_recovery", None) or []:
        if "=" not in raw:
            raise UsageError("--rule-recovery must use RULE=TEXT")
        rule_id, val = raw.split("=", 1)
        entry(rule_id.strip())["recovery_message"] = val
    return rules


def cmd_alerts_settings_set(ctx, args):
    body: dict[str, Any] = {}
    if args.patch_json:
        parsed = Context.parse_kv_json(args.patch_json, what="alert settings JSON")
        if not isinstance(parsed, dict):
            raise UsageError("--patch-json must be a JSON object")
        body.update(parsed)
    if args.retention_days is not None:
        body["retention_days"] = args.retention_days
    if args.sample_interval is not None:
        body["sample_interval_seconds"] = args.sample_interval
    if args.discord_enabled is not None:
        body["discord_enabled"] = bool(args.discord_enabled)
    if args.clear_discord_webhook:
        body["discord_webhook_url"] = ""
    if args.discord_url_stdin or args.discord_url_env:
        url = ctx.read_secret_stdin(prompt="Discord webhook URL: ", env_var=args.discord_url_env)
        body["discord_webhook_url"] = url
    rule_updates = _rule_updates(args)
    if rule_updates:
        merged_rules = dict(body.get("rules") or {})
        for rule_id, patch in rule_updates.items():
            existing = dict(merged_rules.get(rule_id) or {})
            existing.update(patch)
            merged_rules[rule_id] = existing
        body["rules"] = merged_rules
    if not body:
        raise UsageError("No alert settings supplied")
    summary = f"Update retention/alert settings: {', '.join(sorted(body.keys()))}"
    ctx.mutate(
        "PATCH",
        "/api/v3/mallard/alerts/settings/",
        json_body=body,
        summary=summary,
        confirm=False,
        dry_run_redact_urls=True,
    )
    return CliResult(ctx.get("/api/v3/mallard/alerts/settings/"))


def cmd_alerts_collect(ctx, args):
    data = ctx.mutate(
        "POST",
        "/api/v3/mallard/alerts/collect/",
        summary="Collect a host/server monitoring sample now",
        confirm=False,
    )
    return CliResult(data)


def cmd_alerts_test_discord(ctx, args):
    data = ctx.mutate(
        "POST",
        "/api/v3/mallard/alerts/test-discord/",
        summary="Send a test notification to the configured Discord alert webhook (external service)",
        confirm=True,
        external=True,
        destructive=False,
    )
    return CliResult(data)


def register(registry: Registry) -> None:
    registry.add(CommandSpec(
        name="settings.show",
        summary="Show account/product/bridge status, security summary and alert settings (when permitted)",
        handler=cmd_settings_show,
        output_schema=object_schema({"account": {"type": "object"}, "alerts": {"type": ["object", "null"]}}),
    ))
    registry.add(CommandSpec(
        name="settings.panel.get",
        summary="Read panel configuration settings (superuser)",
        description="Reads the superuser panel configuration (same non-secret values available to the panel admin UI).",
        handler=cmd_settings_panel_get,
        output_schema=object_schema({"config": {"type": "object"}}),
    ))
    registry.add(CommandSpec(
        name="settings.panel.set",
        summary="Update panel configuration through Crafty's validated config PATCH endpoint (superuser)",
        handler=cmd_settings_panel_set,
        configure=lambda p: (
            p.add_argument("--set", action="append", default=[], metavar="KEY=VALUE",
                           help="Set a config key (value parsed as JSON when possible; otherwise string). Repeatable."),
            p.add_argument("--patch-json", default=None, metavar="JSON|@FILE|-",
                           help="Full/partial panel config JSON object."),
        ),
        mutating=True,
        output_schema=object_schema({"updated": {"type": "boolean"}, "fields": {"type": "array"}}),
    ))
    registry.add(CommandSpec(
        name="settings.integrations",
        summary="Show per-server integrations: Mallard Bridge, OpenMetrics paths, Plan, spark and plugin jars",
        handler=cmd_settings_integrations,
        server_scoped=True,
        output_schema=object_schema({"bridge": {"type": "object"}, "plan": {"type": "object"}, "spark": {"type": "object"}}),
    ))
    registry.add(CommandSpec(
        name="settings.support-logs",
        summary="Download a bounded support diagnostics zip (logs, runtime summary; no secrets)",
        description=(
            "Builds/downloads the Mallard support archive (Crafty logs, readable server logs, "
            "runtime summary and thread names; bounded file/archive sizes; configuration secrets excluded)."
        ),
        handler=cmd_settings_support_logs,
        configure=lambda p: p.add_argument("-o", "--output", default=None, metavar="FILE|-",
                                           help="Output file (default: mallard-support-logs-<timestamp>.zip in cwd) or '-' for stdout."),
        output_schema=object_schema({"bytes_written": {"type": "integer"}, "sha256": {"type": "string"}, "output": {"type": "string"}}),
    ))

    registry.add(CommandSpec(
        name="alerts.list",
        summary="Show active alerts, alert events and rules (all authorized servers or selected server)",
        handler=cmd_alerts_list,
        server_scoped=False,
        output_schema=object_schema({"active": {"type": "array"}, "events": {"type": "array"}, "rules": {"type": "array"}}),
    ))
    registry.add(CommandSpec(
        name="alerts.active",
        summary="List currently active/firing alerts",
        handler=cmd_alerts_active,
        output_schema=object_schema({"active": {"type": "array"}}),
    ))
    registry.add(CommandSpec(
        name="alerts.events",
        summary="List alert firing/resolved events",
        handler=cmd_alerts_events,
        output_schema=object_schema({"events": {"type": "array"}}),
    ))
    registry.add(CommandSpec(
        name="alerts.rules",
        summary="List alert rule definitions",
        handler=cmd_alerts_rules,
        output_schema=object_schema({"rules": {"type": "array"}}),
    ))
    registry.add(CommandSpec(
        name="alerts.settings.get",
        summary="Show retention, alert rule settings and masked Discord webhook state (superuser)",
        handler=cmd_alerts_settings_get,
        output_schema=object_schema({"config": {"type": "object"}, "stats": {"type": "object"}}),
    ))
    registry.add(CommandSpec(
        name="alerts.settings.set",
        summary="Update retention/sample interval, alert rules or write-only Discord webhook (superuser)",
        handler=cmd_alerts_settings_set,
        configure=lambda p: (
            p.add_argument("--retention-days", type=int, default=None),
            p.add_argument("--sample-interval", type=int, default=None, metavar="SECONDS"),
            p.add_argument("--discord-enabled", dest="discord_enabled", action="store_true", default=None),
            p.add_argument("--discord-disabled", dest="discord_enabled", action="store_false", default=None),
            p.add_argument("--discord-url-stdin", action="store_true", help="Read Discord webhook URL from stdin."),
            p.add_argument("--discord-url-env", metavar="VAR", default=None, help="Read Discord webhook URL from env."),
            p.add_argument("--clear-discord-webhook", action="store_true"),
            p.add_argument("--rule-enabled", action="append", default=[], metavar="RULE=on|off"),
            p.add_argument("--rule-threshold", action="append", default=[], metavar="RULE=NUMBER"),
            p.add_argument("--rule-duration", action="append", default=[], metavar="RULE=SECONDS"),
            p.add_argument("--rule-cooldown", action="append", default=[], metavar="RULE=SECONDS"),
            p.add_argument("--rule-recovery", action="append", default=[], metavar="RULE=TEXT"),
            p.add_argument("--patch-json", default=None, metavar="JSON|@FILE|-",
                           help="Raw validated alert settings patch (rules object, etc.)."),
        ),
        mutating=True,
        output_schema=object_schema({"config": {"type": "object"}}),
        notes="Discord webhook URLs are write-only; they are redacted in plans/output and never returned by the API.",
    ))
    registry.add(CommandSpec(
        name="alerts.collect",
        summary="Collect one monitoring sample now (superuser)",
        handler=cmd_alerts_collect,
        mutating=True,
        output_schema=object_schema({"active": {"type": "array"}}),
    ))
    registry.add(CommandSpec(
        name="alerts.test-discord",
        summary="Send a test notification to the configured Discord webhook (external; confirmation required)",
        handler=cmd_alerts_test_discord,
        mutating=True,
        external=True,
        confirm=True,
        output_schema=object_schema({"sent": {"type": "boolean"}}),
    ))
