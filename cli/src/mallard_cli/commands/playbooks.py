"""Built-in operator/AI-agent playbook guides and read-only playbook runners."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from ..exit_codes import ApiError, MallardError, UsageError
from ..output import CliResult
from ..registry import CommandSpec, Registry, list_schema, object_schema
from .diagnostics import _build_report, _logs_section, _safe_get, _spark_and_plan_summary

PLAYBOOKS: list[dict[str, Any]] = [
    {
        "name": "create-server",
        "title": "Create, start and verify a Minecraft server",
        "summary": "Import or create a server, wait for readiness, watch logs, and verify the running state.",
        "mutating": True,
        "external": True,
        "steps": [
            {
                "id": "preflight",
                "description": "Check panel reachability/version and that the account may create servers.",
                "commands": ["mallard panel health --json", "mallard auth whoami --json"],
            },
            {
                "id": "create",
                "description": "Preview then create/import the server. Only pass --accept-eula when the operator explicitly agrees to the Minecraft EULA.",
                "commands": [
                    "mallard servers create --name <name> --software paper --version <version> --port <port> --accept-eula --dry-run --json",
                    "mallard servers create --name <name> --software paper --version <version> --port <port> --accept-eula --yes --json",
                    "mallard servers import --name <name> --archive <zip> --port <port> --accept-eula --yes --json",
                ],
                "confirm": True,
                "verify": "mallard servers list --json",
            },
            {
                "id": "start",
                "description": "Start the server and wait for fresh stats/version/world readiness.",
                "commands": [
                    "mallard servers start --server <id> --json",
                    "mallard servers wait --server <id> --state ready --wait-timeout 120 --json",
                ],
            },
            {
                "id": "observe",
                "description": "Tail logs and inspect status/plugins/worlds.",
                "commands": [
                    "mallard console tail --server <id> --lines 80 --json",
                    "mallard servers status --server <id> --json",
                    "mallard worlds list --server <id> --json",
                ],
            },
        ],
    },
    {
        "name": "investigate-lag",
        "title": "Investigate lag with correlated evidence",
        "summary": "Read-only lag investigation across performance timeline, TPS/MSPT, alerts, logs, spark, Plan and players.",
        "mutating": False,
        "external": False,
        "steps": [
            {
                "id": "collect",
                "description": "Run the correlated investigation and export a redacted report.",
                "commands": [
                    "mallard playbook run investigate-lag --server <id> --search ERROR --json",
                    "mallard diagnostics report --server <id> --range 15m --search ERROR -o report.json --json",
                ],
            },
            {
                "id": "alerts-logs",
                "description": "Inspect active alerts/events and search logs around the incident.",
                "commands": [
                    "mallard alerts active --server <id> --json",
                    "mallard alerts events --server <id> --json",
                    "mallard console search ERROR --server <id> --lines 500 --json",
                ],
            },
            {
                "id": "optional-deep-dive",
                "description": "If spark is available and an external upload is acceptable to the operator, start a profiler session (confirmation required).",
                "commands": [
                    "mallard diagnostics spark status --server <id> --json",
                    "mallard diagnostics spark start --server <id> --timeout 30 --yes --json",
                    "mallard diagnostics spark reports --server <id> --json",
                ],
                "confirm": True,
                "external": True,
            },
        ],
    },
    {
        "name": "watch-and-run-commands",
        "title": "Watch logs, complete commands and execute safely",
        "summary": "Tail JSONL logs, get read-only suggestions/validation, execute an authorized command, and verify audit/history.",
        "mutating": True,
        "external": False,
        "steps": [
            {
                "id": "suggest-validate",
                "description": "Never discover suggestions by executing commands.",
                "commands": [
                    "mallard console suggest 'gamemode ' --server <id> --json",
                    "mallard console validate 'say hello' --server <id> --json",
                ],
            },
            {
                "id": "execute",
                "description": "Execute through the authorized backend path (requires confirmation/--yes and audit).",
                "commands": [
                    "mallard console execute 'say Mallard CLI online' --server <id> --dry-run --json",
                    "mallard console execute 'say Mallard CLI online' --server <id> --yes --json",
                    "mallard console logs --server <id> --search 'Mallard CLI online' --json",
                    "mallard console history --server <id> --json",
                ],
                "confirm": True,
            },
        ],
    },
    {
        "name": "moderate-player",
        "title": "Investigate and moderate a player with evidence",
        "summary": "Check online/profile/session evidence, then kick/ban/op with confirmation and verify bans/audit.",
        "mutating": True,
        "external": False,
        "steps": [
            {
                "id": "evidence",
                "description": "Collect player state, session history, ping and relevant logs.",
                "commands": [
                    "mallard players online --server <id> --json",
                    "mallard players profile <player> --server <id> --json",
                    "mallard players sessions <player> --server <id> --json",
                    "mallard console search <player> --server <id> --lines 300 --json",
                ],
            },
            {
                "id": "moderate",
                "description": "Run a moderation action with confirmation; backend requires Players+Commands and a running server.",
                "commands": [
                    "mallard players kick <player> --reason '<reason>' --server <id> --yes --json",
                    "mallard players ban <player> --reason '<reason>' --server <id> --yes --json",
                    "mallard players pardon <player> --server <id> --yes --json",
                ],
                "confirm": True,
            },
            {
                "id": "verify",
                "description": "Verify ban list and audit log after the action.",
                "commands": [
                    "mallard players bans --server <id> --json",
                    "mallard diagnostics audit --search <player> --actor <you> --json",
                ],
            },
        ],
    },
    {
        "name": "backup-restore",
        "title": "Run a backup and restore safely",
        "summary": "Run and observe a backup, verify archive metadata, stop the server, restore with strong confirmation and restart.",
        "mutating": True,
        "external": False,
        "steps": [
            {
                "id": "backup",
                "description": "List policies, preview and run a backup, wait for the new archive, verify metadata.",
                "commands": [
                    "mallard backups list --server <id> --json",
                    "mallard backups run --server <id> --policy <policy> --wait --yes --json",
                    "mallard backups verify --server <id> --json",
                ],
                "confirm": True,
            },
            {
                "id": "restore",
                "description": "Stop the server, restore the archive (CLI/backend refuse running servers), verify, then start.",
                "commands": [
                    "mallard servers stop --server <id> --yes --json",
                    "mallard servers wait --server <id> --state offline --wait-timeout 60 --json",
                    "mallard backups restore --server <id> --policy <policy> --archive <archive> --yes --dry-run --json",
                    "mallard backups restore --server <id> --policy <policy> --archive <archive> --yes --json",
                    "mallard servers start --server <id> --json",
                    "mallard servers wait --server <id> --state ready --wait-timeout 120 --json",
                ],
                "confirm": True,
                "destructive": True,
            },
        ],
    },
    {
        "name": "plugin-update-rollback",
        "title": "Install/update a plugin with verification and rollback",
        "summary": "Search Modrinth, inspect versions, stop the server, install with SHA-512/backup, verify, and roll back if needed.",
        "mutating": True,
        "external": True,
        "steps": [
            {
                "id": "inspect",
                "description": "Inspect installed plugins/worlds and available Modrinth versions/updates.",
                "commands": [
                    "mallard plugins list --server <id> --json",
                    "mallard plugins updates --server <id> --json",
                    "mallard plugins search <query> --server <id> --json",
                    "mallard plugins versions <project_id> --server <id> --json",
                ],
            },
            {
                "id": "install",
                "description": "Stop the server, install the verified version (Modrinth CDN external download), verify jar metadata and backup id.",
                "commands": [
                    "mallard servers stop --server <id> --yes --json",
                    "mallard plugins install --server <id> --project <project_id> --version <version_id> --yes --json",
                    "mallard plugins backups --server <id> --json",
                    "mallard plugins list --server <id> --json",
                ],
                "confirm": True,
                "external": True,
            },
            {
                "id": "rollback",
                "description": "Rollback the recorded backup if validation fails, then start and verify.",
                "commands": [
                    "mallard plugins rollback --server <id> --backup <backup_id> --yes --json",
                    "mallard servers start --server <id> --json",
                ],
                "confirm": True,
                "external": True,
            },
        ],
    },
    {
        "name": "inspect-repair-permissions",
        "title": "Inspect and repair users/roles/permissions",
        "summary": "Audit users/roles/server masks and API keys, create scoped roles/keys, verify access boundaries and audit entries.",
        "mutating": True,
        "external": False,
        "steps": [
            {
                "id": "inspect",
                "description": "Read users, roles, server masks, security state and permission helpers.",
                "commands": [
                    "mallard users list --json",
                    "mallard roles list --json",
                    "mallard roles servers <role_id> --json",
                    "mallard settings show --json",
                ],
            },
            {
                "id": "repair",
                "description": "Update or create roles/users; mask bits are Commands, Terminal, Logs, Schedule, Backup, Files, Config, Players.",
                "commands": [
                    "mallard roles create --name <role> --server <server_id>:11100000 --mfa-required --json",
                    "mallard roles update <role_id> --server <server_id>:00100000 --json",
                    "mallard users create --username <user> --password-stdin --role <role_id> --json",
                    "mallard users update <user_id> --role <role_id> --json",
                ],
            },
            {
                "id": "verify-isolation",
                "description": "Verify restricted user cannot perform privileged actions (expect exit 3 / NOT_AUTHORIZED) and review audit.",
                "commands": [
                    "mallard auth login --profile restricted --username <user> --password-stdin",
                    "mallard servers list --profile restricted --json",
                    "mallard diagnostics audit --search 'via Mallard' --json",
                ],
            },
        ],
    },
    {
        "name": "verify-server",
        "title": "Verify server access, state, logs, backups, telemetry and integrations",
        "summary": "Read-only checklist that reports pass/warn/fail for server readiness and integrations.",
        "mutating": False,
        "external": False,
        "steps": [
            {
                "id": "verify",
                "description": "Run the read-only verification checklist.",
                "commands": ["mallard playbook run verify-server --server <id> --json"],
            }
        ],
    },
    {
        "name": "audit-and-export-report",
        "title": "Verify server state and export a structured report",
        "summary": "Run read-only verification checks and export a redacted diagnostics report.",
        "mutating": False,
        "external": False,
        "steps": [
            {
                "id": "verify",
                "description": "Run built-in read-only verification checklist.",
                "commands": ["mallard playbook run verify-server --server <id> --json"],
            },
            {
                "id": "export",
                "description": "Export a redacted structured report for sharing or agent handoff.",
                "commands": [
                    "mallard diagnostics report --server <id> --range 24h --history-range 24h --search ERROR -o mallard-report.json --json",
                    "mallard diagnostics audit --limit 100 --json",
                ],
            },
        ],
    },
]


def _playbook(name: str) -> dict[str, Any]:
    for item in PLAYBOOKS:
        if item["name"] == name:
            return item
    raise UsageError(
        f"Unknown playbook {name!r}",
        code="PLAYBOOK_NOT_FOUND",
        hint="Run `mallard playbook list --json` to see available playbooks.",
    )


def cmd_playbook_list(ctx, args):
    items = [
        {
            "name": p["name"],
            "title": p["title"],
            "summary": p["summary"],
            "mutating": p["mutating"],
            "external": p["external"],
            "step_count": len(p["steps"]),
        }
        for p in PLAYBOOKS
    ]
    return CliResult(items)


def cmd_playbook_show(ctx, args):
    return CliResult(_playbook(args.name))


def cmd_playbook_verify_server(ctx, args):
    sid = ctx.resolve_server()
    checks: list[dict[str, Any]] = []

    def add(cid: str, status: str, detail: Any):
        checks.append({"id": cid, "status": status, "detail": detail})

    # Panel/account auth
    try:
        me = ctx.get("/api/v3/mallard/me/")
        add("auth", "pass", {"user": (me or {}).get("user", {}).get("username"), "product": (me or {}).get("product")})
    except ApiError as exc:
        add("auth", "fail", {"code": exc.code, "message": exc.message})

    overview, overview_err = _safe_get(ctx, f"/api/v3/mallard/servers/{sid}/overview/")
    if isinstance(overview, dict):
        stats = overview.get("stats") or {}
        if stats.get("available"):
            add("server_state", "pass", {"running": stats.get("running"), "state": "online" if stats.get("running") else "offline"})
        else:
            add("server_state", "warn", "Server statistics are not available yet")
        perms = overview.get("permissions") or {}
        add("permissions", "pass", perms)
        add("logs_access", "pass" if overview.get("logs_allowed") or perms.get("logs") or perms.get("terminal") else "warn",
            {"logs_allowed": bool(overview.get("logs_allowed")), "logs": bool(perms.get("logs")), "terminal": bool(perms.get("terminal"))})
    else:
        add("server_state", "fail", overview_err or "overview unavailable")

    logs = _logs_section(ctx, sid, search=None, lines=50)
    if logs.get("available"):
        add("logs_readable", "pass", {"source": logs.get("source"), "line_count": logs.get("line_count")})
    else:
        add("logs_readable", "warn", logs.get("error") or "log read denied")

    telemetry, tel_err = _safe_get(ctx, f"/api/v3/mallard/servers/{sid}/telemetry/")
    if isinstance(telemetry, dict):
        tel = telemetry.get("telemetry") or {}
        if tel.get("available"):
            add("telemetry", "pass", {"tps": tel.get("tps"), "mspt": tel.get("mspt")})
        else:
            add("telemetry", "warn", tel.get("reason") or "Paper telemetry unavailable")
    else:
        add("telemetry", "warn", tel_err or "telemetry unavailable")

    alerts, alerts_err = _safe_get(ctx, "/api/v3/mallard/alerts/", params={"server_id": sid})
    if isinstance(alerts, dict):
        active = alerts.get("active") or []
        add("alerts", "pass" if not active else "warn", {"active_count": len(active), "active": active[:5]})
    else:
        add("alerts", "warn", alerts_err or "alerts unavailable")

    backups, backups_err = _safe_get(ctx, f"/api/v3/mallard/servers/{sid}/backups/")
    if isinstance(backups, dict):
        policies = backups.get("policies") or []
        add("backups", "pass" if policies else "warn", {"policy_count": len(policies), "running": backups.get("running")})
    else:
        add("backups", "warn", backups_err or "backups unavailable (permission?)")

    plugins, plugins_err = _safe_get(ctx, f"/api/v3/mallard/servers/{sid}/plugins/")
    if isinstance(plugins, dict):
        add("worlds_plugins", "pass", {"worlds": len(plugins.get("worlds") or []), "plugins": len(plugins.get("plugins") or [])})
    else:
        add("worlds_plugins", "warn", plugins_err or "worlds/plugins unavailable")

    spark_plan = _spark_and_plan_summary(ctx, sid)
    add("spark", "pass" if spark_plan["spark"].get("available") else "warn", spark_plan["spark"])
    add("plan", "pass" if spark_plan["plan"].get("available") else "warn", spark_plan["plan"])

    failures = [c for c in checks if c["status"] == "fail"]
    warnings = [c for c in checks if c["status"] == "warn"]
    return CliResult(
        {
            "schema_version": "1.0",
            "playbook": "verify-server",
            "server_id": sid,
            "ok": not failures,
            "checks": checks,
            "failures": len(failures),
            "warnings": len(warnings),
            "summary": f"{len(checks) - len(failures) - len(warnings)} passed, {len(warnings)} warnings, {len(failures)} failures",
        }
    )


def cmd_playbook_investigate_lag(ctx, args):
    sid = ctx.resolve_server()
    report_args = SimpleNamespace(
        range=args.range,
        history_range=args.range,
        search=args.search,
        lines=args.lines,
        output=None,
    )
    report = _build_report(ctx, sid, report_args)
    findings: list[dict[str, Any]] = []
    actions: list[str] = []
    state = report.get("state")
    if state != "online":
        findings.append({"severity": "high", "area": "server", "finding": f"Server state is {state}"})
        if state == "offline":
            actions.append(f"mallard servers logs --server {sid} --json (confirm offline is intentional)")
        elif state == "crashed":
            actions.append(f"mallard servers logs --server {sid} --severity error --json")
            actions.append("mallard servers inspect and check crash/restart settings")
    active_alerts = (report.get("alerts") or {}).get("active") or []
    for alert in active_alerts:
        findings.append({"severity": "high", "area": "alerts", "finding": alert})
    tel = report.get("telemetry") or {}
    if isinstance(tel, dict) and isinstance(tel.get("telemetry"), dict) and tel["telemetry"].get("available"):
        t = tel["telemetry"]
        mspt = t.get("mspt")
        tps = t.get("tps") or []
        if isinstance(mspt, (int, float)) and mspt >= 50:
            findings.append({"severity": "high", "area": "ticks", "finding": f"MSPT {mspt} is at/above 50ms", "mspt": mspt})
        if tps and isinstance(tps[0], (int, float)) and tps[0] < 18:
            findings.append({"severity": "high", "area": "ticks", "finding": f"TPS 1m {tps[0]} is below 18", "tps": tps})
        if not findings:
            findings.append({"severity": "info", "area": "ticks", "finding": "Live TPS/MSPT telemetry looks healthy"})
    else:
        findings.append({"severity": "info", "area": "telemetry", "finding": "Paper Bridge telemetry is unavailable; TPS/MSPT cannot be confirmed"})
        actions.append(f"mallard diagnostics telemetry --server {sid} --json (verify optional bridge)")
    logs = report.get("logs") or {}
    matches = logs.get("matches") or []
    error_matches = [m for m in matches if "ERROR" in str(m).upper() or "SEVERE" in str(m).upper() or "FATAL" in str(m).upper()]
    if error_matches:
        findings.append({"severity": "warn", "area": "logs", "finding": f"{len(error_matches)} error-like log line(s) in the inspected window"})
        actions.append(f"mallard console search ERROR --server {sid} --lines 500 --json")
    spark = report.get("spark") or {}
    if spark.get("available"):
        findings.append({"severity": "info", "area": "spark", "finding": "spark profiler is available", "running": spark.get("running")})
        if not spark.get("running"):
            actions.append(f"mallard diagnostics spark start --server {sid} --timeout 30 --yes --json")
    plan = report.get("plan") or {}
    if plan.get("available"):
        findings.append({"severity": "info", "area": "plan", "finding": "Plan analytics is connected", "players": plan.get("player_count"), "sessions": plan.get("session_count")})
    actions.append(f"mallard diagnostics report --server {sid} --range {args.range} --search ERROR -o mallard-report.json --json")
    return CliResult(
        {
            "schema_version": "1.0",
            "playbook": "investigate-lag",
            "server_id": sid,
            "range": args.range,
            "search": args.search,
            "findings": findings,
            "recommended_actions": actions,
            "report": ctx.redactor.redact_obj(report),
        }
    )


def cmd_playbook_run(ctx, args):
    name = args.name
    pb = _playbook(name)
    if name == "verify-server":
        return cmd_playbook_verify_server(ctx, args)
    if name == "investigate-lag":
        args.range = getattr(args, "range", None) or "15m"
        args.search = getattr(args, "search", None)
        args.lines = getattr(args, "lines", 200) or 200
        return cmd_playbook_investigate_lag(ctx, args)
    if name == "audit-and-export-report":
        report_args = SimpleNamespace(
            range=getattr(args, "range", None) or "24h",
            history_range=getattr(args, "history_range", None) or "24h",
            search=getattr(args, "search", None),
            lines=getattr(args, "lines", 200) or 200,
            output=getattr(args, "output", None),
        )
        from .diagnostics import cmd_report

        data = cmd_report(ctx, report_args)
        result = data.data if hasattr(data, "data") else data
        return CliResult(
            {
                "schema_version": "1.0",
                "playbook": name,
                "executed": True,
                "report": result,
            }
        )
    return CliResult(
        {
            "schema_version": "1.0",
            "playbook": pb["name"],
            "title": pb["title"],
            "executed": False,
            "guided": True,
            "mutating": pb["mutating"],
            "external": pb["external"],
            "summary": pb["summary"],
            "steps": pb["steps"],
            "note": (
                "This playbook mutates server state or calls external services. Execute the listed "
                "commands step by step, inspecting verification output and using --yes/--dry-run explicitly; "
                "the CLI never auto-confirms destructive or external actions."
            ),
        }
    )


def register(registry: Registry) -> None:
    registry.add(CommandSpec(
        name="playbook.list",
        summary="List built-in operator/AI-agent playbooks",
        handler=cmd_playbook_list,
        output_schema=list_schema(object_schema({"name": {"type": "string"}, "summary": {"type": "string"}})),
        columns=["name", "title", "mutating", "external", "step_count"],
    ))
    registry.add(CommandSpec(
        name="playbook.show",
        summary="Show one playbook with ordered commands, verification and safety gates",
        handler=cmd_playbook_show,
        configure=lambda p: p.add_argument("name", help="Playbook name."),
        output_schema=object_schema({"name": {"type": "string"}, "steps": {"type": "array"}}),
    ))
    registry.add(CommandSpec(
        name="playbook.run",
        summary="Run a read-only playbook or get the guided workflow for mutating playbooks",
        description=(
            "Read-only playbooks (verify-server, investigate-lag, audit-and-export-report) execute and "
            "return structured results. Mutating/external playbooks return the ordered guided steps with "
            "their confirmation requirements instead of auto-executing destructive actions."
        ),
        handler=cmd_playbook_run,
        server_scoped=True,
        configure=lambda p: (
            p.add_argument("name", help="Playbook name."),
            p.add_argument("--range", choices=["15m", "1h", "6h", "24h"], default=None, help="Timeline/report range where relevant."),
            p.add_argument("--history-range", choices=["15m", "1h", "6h", "24h", "7d", "30d"], default=None),
            p.add_argument("--search", default=None, help="Optional log search filter."),
            p.add_argument("--lines", type=int, default=200, help="Log lines to inspect."),
            p.add_argument("-o", "--output", default=None, metavar="FILE", help="Report output file (audit-and-export-report)."),
        ),
        output_schema=object_schema({
            "schema_version": {"type": "string"}, "playbook": {"type": "string"},
            "executed": {"type": "boolean"}, "checks": {"type": "array"}, "findings": {"type": "array"},
        }),
        examples=[
            "mallard playbook run investigate-lag --server SID --search ERROR --json",
            "mallard playbook run verify-server --server SID --json",
            "mallard playbook show create-server --json",
        ],
    ))
    registry.add(CommandSpec(
        name="playbook.verify",
        summary="Run read-only server verification checklist (alias of playbook run verify-server)",
        handler=cmd_playbook_verify_server,
        server_scoped=True,
        output_schema=object_schema({"ok": {"type": "boolean"}, "checks": {"type": "array"}}),
    ))
    registry.add(CommandSpec(
        name="playbook.investigate-lag",
        summary="Run read-only lag investigation with correlated evidence and recommendations",
        handler=cmd_playbook_investigate_lag,
        server_scoped=True,
        configure=lambda p: (
            p.add_argument("--range", choices=["15m", "1h", "6h", "24h"], default="15m"),
            p.add_argument("--search", default=None),
            p.add_argument("--lines", type=int, default=200),
        ),
        output_schema=object_schema({"playbook": {"type": "string"}, "findings": {"type": "array"}, "recommended_actions": {"type": "array"}}),
    ))
