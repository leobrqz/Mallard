"""Scheduled tasks: CRUD, cron/interval, enable/toggle, run-now, reaction tasks."""

from __future__ import annotations

import re
from typing import Any

from ..exit_codes import ApiError, NotFoundError, UsageError
from ..output import CliResult
from ..registry import CommandSpec, Registry, list_schema, object_schema

ACTIONS = ("start", "stop", "restart", "backup", "command")


def _schedules_data(ctx, sid: str) -> dict[str, Any]:
    data = ctx.get(f"/api/v3/mallard/servers/{sid}/schedules/")
    return data if isinstance(data, dict) else {"schedules": []}


def _find_schedule(ctx, sid: str, schedule_id: str) -> dict[str, Any]:
    for item in _schedules_data(ctx, sid).get("schedules") or []:
        if str(item.get("id")) == str(schedule_id):
            return item
    raise NotFoundError(
        f"Scheduled task {schedule_id!r} was not found for this server",
        code="SCHEDULE_NOT_FOUND",
        http_status=None,
    )


def _resolve_backup_policy(ctx, sid: str, identifier: str) -> str:
    data = ctx.get(f"/api/v3/mallard/servers/{sid}/backups/")
    policies = (data or {}).get("policies") if isinstance(data, dict) else []
    for p in policies or []:
        if str(p.get("id")) == str(identifier):
            return str(p["id"])
    matches = [p for p in policies or [] if str(p.get("name", "")).lower() == str(identifier).lower()]
    if len(matches) == 1:
        return str(matches[0]["id"])
    raise NotFoundError(
        f"Backup policy {identifier!r} was not found for this server",
        code="BACKUP_POLICY_NOT_FOUND",
        http_status=None,
    )


def _build_command_fields(ctx, sid: str, action: str, command: str | None, backup_policy: str | None) -> tuple[str, str | None]:
    if action == "command":
        if not command or not command.strip():
            raise UsageError("--command is required for action=command")
        normalized = command.strip()
        if normalized.startswith("/"):
            normalized = normalized[1:].lstrip()
        if len(normalized) > 512 or any(ch in normalized for ch in ("\n", "\r", "\x00")):
            raise UsageError("Custom commands must be a single line up to 512 characters")
        return normalized, None
    if action == "backup":
        if not backup_policy:
            raise UsageError("--backup-policy is required for action=backup")
        return "backup_server", _resolve_backup_policy(ctx, sid, backup_policy)
    return f"{action}_server", None


def _full_v3_payload(ctx, sid: str, args, existing: dict[str, Any] | None = None) -> dict[str, Any]:
    existing = existing or {}
    name = args.name if getattr(args, "name", None) is not None else existing.get("name")
    if not name:
        raise UsageError("--name is required")
    action = getattr(args, "action", None) or existing.get("action") or "command"
    if action not in ACTIONS:
        raise UsageError("Action must be start, stop, restart, backup or command")
    if action == "command":
        command = args.command if getattr(args, "command", None) is not None else existing.get("command")
        action_id = None
    elif action == "backup":
        policy = getattr(args, "backup_policy", None)
        if policy is not None:
            action_id = _resolve_backup_policy(ctx, sid, policy)
        elif existing.get("action") == "backup":
            action_id = existing.get("action_id")
        else:
            raise UsageError("--backup-policy is required for action=backup")
        command = "backup_server"
    else:
        command, action_id = _build_command_fields(ctx, sid, action, None, None)

    # Resolve command when action=command (strip slash / validate)
    if action == "command":
        if not isinstance(command, str) or not command.strip():
            raise UsageError("--command is required for action=command")
        command = command.strip()
        if command.startswith("/"):
            command = command[1:].lstrip()
        if len(command) > 512 or any(ch in command for ch in ("\n", "\r", "\x00")):
            raise UsageError("Custom commands must be a single line up to 512 characters")

    # Timing: merged with existing unless timing args supplied
    timing_touched = any(
        getattr(args, attr, None) is not None
        for attr in ("cron", "clear_cron", "interval", "interval_type", "start_time")
    )
    if existing and not timing_touched:
        cron_string = existing.get("cron_string") or ""
        interval = int(existing.get("interval") or 1)
        interval_type = existing.get("interval_type") or ""
        start_time = existing.get("start_time") or "00:00"
    else:
        cron = (getattr(args, "cron", None) or "").strip()
        if getattr(args, "clear_cron", False):
            cron = ""
        if cron:
            if len(cron) > 128 or len(cron.split()) != 5:
                raise UsageError("--cron must be a 5-field cron expression")
            cron_string = cron
            interval_type = ""
            interval = 1
        else:
            interval_type = getattr(args, "interval_type", None) or (existing.get("interval_type") if existing else None) or "minutes"
            if interval_type not in ("minutes", "hours", "days"):
                raise UsageError("--interval-type must be minutes, hours or days (or use --cron)")
            interval = getattr(args, "interval", None)
            if interval is None:
                interval = existing.get("interval") if existing and existing.get("interval_type") != "reaction" else 1
            interval = int(interval)
            if interval < 1:
                raise UsageError("--interval must be at least 1")
            cron_string = ""
        start_time = getattr(args, "start_time", None) or (existing.get("start_time") if existing else None) or "00:00"
        if not re.match(r"^\d{1,2}:\d{2}$", start_time):
            raise UsageError("--start-time must use HH:MM")

    enabled = existing.get("enabled", True)
    if getattr(args, "enabled", None) is not None:
        enabled = bool(args.enabled)
    one_time = existing.get("one_time", False)
    if getattr(args, "one_time", None) is not None:
        one_time = bool(args.one_time)

    return {
        "name": str(name).strip(),
        "action": action,
        "command": command,
        "action_id": action_id,
        "interval": interval,
        "interval_type": interval_type,
        "start_time": start_time,
        "cron_string": cron_string,
        "enabled": bool(enabled),
        "one_time": bool(one_time),
    }


def cmd_schedules_list(ctx, args):
    sid = ctx.resolve_server()
    data = _schedules_data(ctx, sid)
    items = data.get("schedules") or []
    return CliResult(
        {**data, "server_id": sid},
        jsonl_items=items,
    )


def cmd_schedules_get(ctx, args):
    sid = ctx.resolve_server()
    schedule = _find_schedule(ctx, sid, args.id)
    data = _schedules_data(ctx, sid)
    children = [s for s in data.get("schedules") or [] if str(s.get("parent")) == str(schedule["id"])]
    return CliResult({"server_id": sid, "schedule": schedule, "children": children})


def cmd_schedules_create(ctx, args):
    sid = ctx.resolve_server()
    enabled = True if args.enabled is None else bool(args.enabled)
    one_time = bool(args.one_time)
    if args.reaction_to is not None:
        action = args.action
        command, action_id = _build_command_fields(ctx, sid, action, args.command, args.backup_policy)
        body = {
            "name": args.name.strip(),
            "enabled": enabled,
            "action": action,
            "interval": 1,
            "interval_type": "reaction",
            "start_time": "00:00",
            "command": command,
            "one_time": False,
            "cron_string": "",
            "parent": int(args.reaction_to),
            "delay": int(args.delay or 0),
        }
        if action_id is not None:
            body["action_id"] = action_id
        summary = (
            f"Create reaction task {args.name!r} (action {action}) triggered by task {args.reaction_to} "
            f"after {args.delay or 0}s on server {ctx.server_label(sid)}"
        )
        data = ctx.mutate(
            "POST",
            f"/api/v2/servers/{sid}/tasks/",
            json_body=body,
            summary=summary,
            server_id=sid,
        )
        # Locate the created task id when the legacy handler returns null for reaction tasks.
        created_id = None
        if isinstance(data, dict):
            created_id = data.get("schedule_id") or data.get("id")
        if created_id is None:
            for item in _schedules_data(ctx, sid).get("schedules") or []:
                if (
                    item.get("name") == body["name"]
                    and str(item.get("parent")) == str(args.reaction_to)
                    and item.get("interval_type") == "reaction"
                ):
                    created_id = item.get("id")
        return CliResult({"id": created_id, "scheduled": False, "reaction": True})

    payload = _full_v3_payload(ctx, sid, args)
    if payload["cron_string"]:
        timing_text = "cron " + payload["cron_string"]
    else:
        timing_text = "every {0} {1}".format(payload["interval"], payload["interval_type"])
    summary = (
        f"Create scheduled task {payload['name']!r} (action {payload['action']}, "
        f"{timing_text}) on server {ctx.server_label(sid)}"
    )
    data = ctx.mutate(
        "POST",
        f"/api/v3/mallard/servers/{sid}/schedules/",
        json_body=payload,
        summary=summary,
        server_id=sid,
    )
    out = dict(data) if isinstance(data, dict) else {"result": data}
    out["server_id"] = sid
    return CliResult(out)


def cmd_schedules_update(ctx, args):
    sid = ctx.resolve_server()
    current = _find_schedule(ctx, sid, args.id)
    if current.get("interval_type") == "reaction":
        body: dict[str, Any] = {}
        if args.name is not None:
            body["name"] = args.name.strip()
        if args.enabled is not None:
            body["enabled"] = bool(args.enabled)
        if args.action is not None:
            body["action"] = args.action
            command, action_id = _build_command_fields(ctx, sid, args.action, args.command, args.backup_policy)
            body["command"] = command
            body["action_id"] = action_id
        elif args.command is not None and current.get("action") == "command":
            command, _ = _build_command_fields(ctx, sid, "command", args.command, None)
            body["command"] = command
        if args.reaction_to is not None:
            body["parent"] = int(args.reaction_to)
        if args.delay is not None:
            body["delay"] = int(args.delay)
        if not body:
            raise UsageError("No fields supplied to update the reaction task")
        summary = f"Update reaction task {current.get('name')!r} ({args.id}) on server {ctx.server_label(sid)}"
        data = ctx.mutate(
            "PATCH",
            f"/api/v2/servers/{sid}/tasks/{args.id}/",
            json_body=body,
            summary=summary,
            server_id=sid,
        )
        return CliResult({"updated": True, "id": int(args.id), "reaction": True, "fields": sorted(body.keys()), "result": data})

    if args.reaction_to is not None or args.delay is not None:
        raise UsageError("Reaction parent/delay only apply to existing reaction tasks; they cannot be added to a regular task")
    payload = _full_v3_payload(ctx, sid, args, existing=current)
    summary = f"Update scheduled task {args.id} ({payload['name']!r}) on server {ctx.server_label(sid)}"
    data = ctx.mutate(
        "PATCH",
        f"/api/v3/mallard/servers/{sid}/schedules/{args.id}/",
        json_body=payload,
        summary=summary,
        server_id=sid,
    )
    return CliResult(data if isinstance(data, dict) else {"result": data})


def cmd_schedules_delete(ctx, args):
    sid = ctx.resolve_server()
    schedule = _find_schedule(ctx, sid, args.id)
    summary = f"DELETE scheduled task {args.id} ({schedule.get('name')!r}) on server {ctx.server_label(sid)}"
    data = ctx.mutate(
        "DELETE",
        f"/api/v3/mallard/servers/{sid}/schedules/{args.id}/",
        summary=summary,
        confirm=True,
        destructive=True,
        strong=True,
        server_id=sid,
    )
    return CliResult(data if isinstance(data, dict) else {"result": data})


def _set_enabled(ctx, args, enabled: bool | None):
    sid = ctx.resolve_server()
    schedule = _find_schedule(ctx, sid, args.id)
    if enabled is None:
        enabled = not bool(schedule.get("enabled"))
    summary = f"{'Enable' if enabled else 'Disable'} scheduled task {args.id} ({schedule.get('name')!r}) on server {ctx.server_label(sid)}"
    data = ctx.mutate(
        "PATCH",
        f"/api/v3/mallard/servers/{sid}/schedules/{args.id}/",
        json_body={"enabled": enabled},
        summary=summary,
        server_id=sid,
    )
    return CliResult(data if isinstance(data, dict) else {"enabled": enabled})


def cmd_schedules_enable(ctx, args):
    return _set_enabled(ctx, args, True)


def cmd_schedules_disable(ctx, args):
    return _set_enabled(ctx, args, False)


def cmd_schedules_toggle(ctx, args):
    return _set_enabled(ctx, args, None)


def cmd_schedules_run(ctx, args):
    sid = ctx.resolve_server()
    schedule = _find_schedule(ctx, sid, args.id)
    summary = (
        f"Run scheduled task {args.id} ({schedule.get('name')!r}, action {schedule.get('action')}) NOW on server {ctx.server_label(sid)}"
        + (" including chained reaction tasks" if args.cascade else "")
    )
    body = {"cascade": True} if args.cascade else {}
    data = ctx.mutate(
        "POST",
        f"/api/v2/servers/{sid}/tasks/{args.id}/run/",
        json_body=body,
        summary=summary,
        confirm=True,
        destructive=True,
        server_id=sid,
    )
    out = dict(data) if isinstance(data, dict) else {"result": data}
    out.update({"queued": True, "id": int(args.id), "cascade": bool(args.cascade)})
    return CliResult(out)


def cmd_schedules_children(ctx, args):
    sid = ctx.resolve_server()
    _find_schedule(ctx, sid, args.id)
    data = _schedules_data(ctx, sid)
    children = [s for s in data.get("schedules") or [] if str(s.get("parent")) == str(args.id)]
    return CliResult(children)


def _add_timing_args(p, *, for_update: bool = False):
    p.add_argument("--name", default=None, help="Task name (1-64 chars).")
    p.add_argument("--action", choices=list(ACTIONS), default=None,
                   help="Action: start, stop, restart, backup or command.")
    p.add_argument("--command", default=None, help="Single-line custom command (for action=command).")
    p.add_argument("--backup-policy", default=None, metavar="ID|NAME", help="Backup policy (for action=backup).")
    p.add_argument("--interval-type", choices=["minutes", "hours", "days"], default=None, help="Interval unit.")
    p.add_argument("--interval", type=int, default=None, help="Interval value (>=1).")
    p.add_argument("--cron", default=None, metavar="EXPR", help="5-field cron expression (overrides interval).")
    p.add_argument("--clear-cron", action="store_true", help="Clear a cron expression when updating.")
    p.add_argument("--start-time", default=None, metavar="HH:MM", help="Start time (default 00:00).")
    p.add_argument("--one-time", dest="one_time", action="store_true", default=None, help="Delete task after first run.")
    p.add_argument("--no-one-time", dest="one_time", action="store_false", default=None)
    p.add_argument("--enabled", dest="enabled", action="store_true", default=None, help="Enable the task.")
    p.add_argument("--disabled", dest="enabled", action="store_false", default=None, help="Create/keep the task disabled.")
    p.add_argument("--reaction-to", default=None, metavar="PARENT_ID",
                   help="Create/update this as a reaction task triggered by PARENT_ID.")
    p.add_argument("--delay", type=int, default=None, metavar="SECONDS", help="Reaction delay after parent task.")


def register(registry: Registry) -> None:
    registry.add(CommandSpec(
        name="schedules.list",
        summary="List scheduled tasks (start/stop/restart/backup/command/cron/interval and reaction tasks)",
        handler=cmd_schedules_list,
        server_scoped=True,
        output_schema=object_schema({"schedules": {"type": "array"}, "backup_policies": {"type": "array"}}),
        columns=["id", "name", "action", "interval_type", "interval", "cron_string", "enabled", "next_run"],
    ))
    registry.add(CommandSpec(
        name="schedules.get",
        summary="Show one scheduled task with its reaction children",
        handler=cmd_schedules_get,
        server_scoped=True,
        configure=lambda p: p.add_argument("id", metavar="TASK_ID", help="Scheduled task ID."),
        output_schema=object_schema({"schedule": {"type": "object"}, "children": {"type": "array"}}),
    ))

    def configure_create(p):
        p.add_argument("--name", required=True, help="Task name (1-64 chars).")
        p.add_argument("--action", required=True, choices=list(ACTIONS), help="Action to execute.")
        p.add_argument("--command", default=None, help="Single-line command for action=command.")
        p.add_argument("--backup-policy", default=None, metavar="ID|NAME", help="Backup policy for action=backup.")
        p.add_argument("--interval-type", choices=["minutes", "hours", "days"], default="minutes", help="Interval unit.")
        p.add_argument("--interval", type=int, default=1, help="Interval value (>=1).")
        p.add_argument("--cron", default=None, metavar="EXPR", help="5-field cron expression (overrides interval).")
        p.add_argument("--start-time", default="00:00", metavar="HH:MM", help="Start time.")
        p.add_argument("--one-time", dest="one_time", action="store_true", default=False, help="Delete after first run.")
        p.add_argument("--enabled", dest="enabled", action="store_true", default=True)
        p.add_argument("--disabled", dest="enabled", action="store_false")
        p.add_argument("--reaction-to", default=None, metavar="PARENT_ID", help="Create a reaction task triggered by PARENT_ID.")
        p.add_argument("--delay", type=int, default=0, metavar="SECONDS", help="Reaction delay.")

    registry.add(CommandSpec(
        name="schedules.create",
        summary="Create a scheduled task (simple interval, cron, or reaction child)",
        handler=cmd_schedules_create,
        server_scoped=True,
        configure=configure_create,
        mutating=True,
        output_schema=object_schema({"id": {"type": ["integer", "null"]}}),
    ))
    registry.add(CommandSpec(
        name="schedules.update",
        summary="Edit a scheduled task or reaction child",
        handler=cmd_schedules_update,
        server_scoped=True,
        configure=lambda p: (
            p.add_argument("id", metavar="TASK_ID", help="Scheduled task ID."),
            _add_timing_args(p, for_update=True),
        ),
        mutating=True,
        output_schema=object_schema({"id": {"type": "integer"}}),
    ))
    registry.add(CommandSpec(
        name="schedules.delete",
        summary="Delete a scheduled task (strong confirmation)",
        handler=cmd_schedules_delete,
        server_scoped=True,
        configure=lambda p: p.add_argument("id", metavar="TASK_ID", help="Scheduled task ID."),
        mutating=True,
        destructive=True,
        confirm=True,
        strong_confirm=True,
        output_schema=object_schema({"deleted": {"type": "integer"}}),
    ))
    registry.add(CommandSpec(
        name="schedules.enable",
        summary="Enable a scheduled task",
        handler=cmd_schedules_enable,
        server_scoped=True,
        configure=lambda p: p.add_argument("id", metavar="TASK_ID", help="Scheduled task ID."),
        mutating=True,
        output_schema=object_schema({"id": {"type": "integer"}, "enabled": {"type": "boolean"}}),
    ))
    registry.add(CommandSpec(
        name="schedules.disable",
        summary="Disable a scheduled task",
        handler=cmd_schedules_disable,
        server_scoped=True,
        configure=lambda p: p.add_argument("id", metavar="TASK_ID", help="Scheduled task ID."),
        mutating=True,
        output_schema=object_schema({"id": {"type": "integer"}, "enabled": {"type": "boolean"}}),
    ))
    registry.add(CommandSpec(
        name="schedules.toggle",
        summary="Toggle a scheduled task enabled state",
        handler=cmd_schedules_toggle,
        server_scoped=True,
        configure=lambda p: p.add_argument("id", metavar="TASK_ID", help="Scheduled task ID."),
        mutating=True,
        output_schema=object_schema({"id": {"type": "integer"}, "enabled": {"type": "boolean"}}),
    ))
    registry.add(CommandSpec(
        name="schedules.run",
        summary="Run a scheduled task now (confirmation; optional reaction cascade)",
        handler=cmd_schedules_run,
        server_scoped=True,
        configure=lambda p: (
            p.add_argument("id", metavar="TASK_ID", help="Scheduled task ID."),
            p.add_argument("--cascade", action="store_true", help="Also trigger enabled chained reaction tasks."),
        ),
        mutating=True,
        destructive=True,
        confirm=True,
        output_schema=object_schema({"queued": {"type": "boolean"}, "id": {"type": "integer"}}),
    ))
    registry.add(CommandSpec(
        name="schedules.children",
        summary="List reaction child tasks attached to a scheduled task",
        handler=cmd_schedules_children,
        server_scoped=True,
        configure=lambda p: p.add_argument("id", metavar="TASK_ID", help="Parent scheduled task ID."),
        output_schema=list_schema(),
    ))



