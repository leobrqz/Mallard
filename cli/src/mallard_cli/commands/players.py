"""Players, profiles, sessions, moderation, whitelist, IP bans and Plan analytics."""

from __future__ import annotations

import json
import re
from typing import Any

from ..exit_codes import ApiError, NotFoundError, UsageError
from ..output import CliResult
from ..registry import CommandSpec, Registry, list_schema, object_schema

PLAYER_RE = re.compile(r"^[A-Za-z0-9_]{3,16}$")
IP_RE = re.compile(r"^[0-9A-Fa-f:.]+$")


def _players_data(ctx, sid: str) -> dict[str, Any]:
    data = ctx.get(f"/api/v3/mallard/servers/{sid}/players/")
    return data if isinstance(data, dict) else {"profiles": [], "online": [], "banned": [], "ops": []}


def _find_profile(data: dict[str, Any], name: str) -> dict[str, Any] | None:
    lowered = name.lower()
    for profile in data.get("profiles") or []:
        if isinstance(profile, dict) and str(profile.get("name", "")).lower() == lowered:
            return profile
    return None


def _require_player_name(name: str) -> str:
    if not PLAYER_RE.match(name or ""):
        raise UsageError("Player names must be 3-16 letters, numbers or underscores", code="INVALID_PLAYER")
    return name


def cmd_players_list(ctx, args):
    sid = ctx.resolve_server()
    data = _players_data(ctx, sid)
    data = dict(data)
    data["server_id"] = sid
    return CliResult(data)


def cmd_players_online(ctx, args):
    sid = ctx.resolve_server()
    data = _players_data(ctx, sid)
    online = data.get("online") or []
    return CliResult(
        {
            "server_id": sid,
            "online": online,
            "count": len(online),
            "running": bool((data.get("stats") or {}).get("running")),
        },
        jsonl_items=online,
    )


def cmd_players_profiles(ctx, args):
    sid = ctx.resolve_server()
    data = _players_data(ctx, sid)
    profiles = data.get("profiles") or []
    return CliResult(
        {"server_id": sid, "profiles": profiles, "count": len(profiles), "tracking": data.get("tracking")},
        jsonl_items=profiles,
    )


def cmd_players_profile(ctx, args):
    sid = ctx.resolve_server()
    data = _players_data(ctx, sid)
    profile = _find_profile(data, args.name)
    if profile is None:
        raise NotFoundError(
            f"Player profile {args.name!r} was not found in observed sessions/online players",
            code="PLAYER_NOT_FOUND",
            http_status=None,
            hint="Brand-new players appear after joining; playtime only covers observed sessions.",
        )
    return CliResult({"server_id": sid, "profile": profile})


def cmd_players_sessions(ctx, args):
    sid = ctx.resolve_server()
    profile = _find_profile(_players_data(ctx, sid), args.name)
    if profile is None:
        raise NotFoundError(f"Player profile {args.name!r} was not found", code="PLAYER_NOT_FOUND", http_status=None)
    return CliResult(
        {
            "server_id": sid,
            "name": profile.get("name"),
            "session_count": profile.get("session_count"),
            "current_session_start": profile.get("current_session_start"),
            "current_session_seconds": profile.get("current_session_seconds"),
            "sessions": profile.get("sessions") or [],
        },
        jsonl_items=profile.get("sessions") or [],
    )


def cmd_players_playtime(ctx, args):
    sid = ctx.resolve_server()
    profile = _find_profile(_players_data(ctx, sid), args.name)
    if profile is None:
        raise NotFoundError(f"Player profile {args.name!r} was not found", code="PLAYER_NOT_FOUND", http_status=None)
    seconds = int(profile.get("playtime_seconds") or 0)
    return CliResult(
        {
            "server_id": sid,
            "name": profile.get("name"),
            "online": bool(profile.get("online")),
            "playtime_seconds": seconds,
            "playtime_hours": round(seconds / 3600.0, 2),
            "session_count": profile.get("session_count"),
            "current_session_seconds": profile.get("current_session_seconds"),
            "first_seen": profile.get("first_seen"),
            "last_seen": profile.get("last_seen"),
        }
    )


def cmd_players_activity(ctx, args):
    sid = ctx.resolve_server()
    profile = _find_profile(_players_data(ctx, sid), args.name)
    if profile is None:
        raise NotFoundError(f"Player profile {args.name!r} was not found", code="PLAYER_NOT_FOUND", http_status=None)
    activity = profile.get("activity") or []
    days = max(1, min(int(args.days), 30))
    return CliResult(
        {
            "server_id": sid,
            "name": profile.get("name"),
            "days": days,
            "activity": activity[-days:],
            "total_seconds_in_window": sum(int(d.get("seconds") or 0) for d in activity[-days:]),
        }
    )


def cmd_players_bans(ctx, args):
    sid = ctx.resolve_server()
    data = _players_data(ctx, sid)
    return CliResult(
        {"server_id": sid, "banned": data.get("banned") or [], "count": len(data.get("banned") or [])},
        jsonl_items=data.get("banned") or [],
    )


def cmd_players_ops(ctx, args):
    sid = ctx.resolve_server()
    data = _players_data(ctx, sid)
    ops = [{"name": name} for name in (data.get("ops") or [])]
    return CliResult(
        {"server_id": sid, "ops": ops, "count": len(ops)},
        jsonl_items=ops,
    )


def cmd_players_ping(ctx, args):
    sid = ctx.resolve_server()
    data = _players_data(ctx, sid)
    profile = _find_profile(data, args.name)
    if profile is None:
        raise NotFoundError(f"Player profile {args.name!r} was not found", code="PLAYER_NOT_FOUND", http_status=None)
    telemetry_available = bool(data.get("telemetry_available"))
    reason = None
    ping_ms = profile.get("ping_ms")
    if not telemetry_available:
        try:
            telemetry_data = ctx.get(f"/api/v3/mallard/servers/{sid}/telemetry/")
            telemetry = (telemetry_data or {}).get("telemetry") or {}
            reason = telemetry.get("reason") or "Paper telemetry bridge is unavailable"
        except Exception:
            reason = "Paper telemetry bridge is unavailable"
    elif ping_ms is None:
        reason = "Player is offline or per-player ping was not reported by the bridge"
    return CliResult(
        {
            "server_id": sid,
            "name": profile.get("name"),
            "online": bool(profile.get("online")),
            "ping_ms": ping_ms if telemetry_available and profile.get("online") else None,
            "available": telemetry_available and profile.get("online") and ping_ms is not None,
            "reason": reason,
            "telemetry_available": telemetry_available,
        }
    )


def cmd_players_skin(ctx, args):
    sid = ctx.resolve_server()
    data = _players_data(ctx, sid)
    profile = _find_profile(data, args.name)
    uuid = None
    for row in data.get("online") or []:
        if isinstance(row, dict) and str(row.get("name", "")).lower() == args.name.lower():
            uuid = row.get("id")
            break
    if profile is None and not any(
        isinstance(row, dict) and str(row.get("name", "")).lower() == args.name.lower()
        for row in (data.get("online") or [])
    ):
        raise NotFoundError(f"Player {args.name!r} was not found", code="PLAYER_NOT_FOUND", http_status=None)
    return CliResult(
        {
            "server_id": sid,
            "name": profile.get("name") if profile else args.name,
            "uuid": uuid,
            "skin_reference_url": f"https://mc-heads.net/avatar/{args.name}/64",
            "source": "reference only; the CLI does not fetch external skins",
        }
    )


def _player_action(ctx, args, action: str, *, destructive: bool, summary_verb: str):
    sid = ctx.resolve_server()
    player = _require_player_name(args.player)
    reason = re.sub(r"[\x00-\x1f\x7f]+", " ", getattr(args, "reason", "") or "").strip()[:120]
    body = {"action": action, "player": player}
    if action in ("kick", "ban"):
        body["reason"] = reason
    extra = f", reason: {reason!r}" if reason and action in ("kick", "ban") else ""
    summary = f"{summary_verb} player {player} on server {ctx.server_label(sid)}{extra}"
    data = ctx.mutate(
        "POST",
        f"/api/v3/mallard/servers/{sid}/players/action/",
        json_body=body,
        summary=summary,
        confirm=True,
        destructive=destructive,
        server_id=sid,
    )
    out = dict(data) if isinstance(data, dict) else {"result": data}
    out.update({"server_id": sid, "action": action, "player": player})
    if reason:
        out["reason"] = reason
    return CliResult(out)


def cmd_players_kick(ctx, args):
    return _player_action(ctx, args, "kick", destructive=True, summary_verb="Kick")


def cmd_players_ban(ctx, args):
    return _player_action(ctx, args, "ban", destructive=True, summary_verb="Ban")


def cmd_players_pardon(ctx, args):
    return _player_action(ctx, args, "pardon", destructive=True, summary_verb="Pardon/unban")


def cmd_players_op(ctx, args):
    return _player_action(ctx, args, "op", destructive=True, summary_verb="Grant operator (op) to")


def cmd_players_deop(ctx, args):
    return _player_action(ctx, args, "deop", destructive=True, summary_verb="Revoke operator (deop) from")


def _read_json_file(ctx, sid: str, path: str) -> Any:
    try:
        data = ctx.get(f"/api/v3/mallard/servers/{sid}/files/content/", params={"path": path})
        contents = data.get("contents") if isinstance(data, dict) else None
        return {"exists": True, "entries": json.loads(contents or "[]"), "path": path}
    except ApiError as exc:
        if exc.http_status == 404:
            return {"exists": False, "entries": [], "path": path}
        raise
    except ValueError as exc:
        raise UsageError(f"File {path} is not valid JSON: {exc}") from exc


def cmd_players_whitelist_list(ctx, args):
    sid = ctx.resolve_server()
    found = _read_json_file(ctx, sid, "whitelist.json")
    entries = found["entries"] if isinstance(found["entries"], list) else []
    return CliResult(
        {
            "server_id": sid,
            "path": "whitelist.json",
            "exists": found["exists"],
            "entries": entries,
            "count": len(entries),
            "source": "whitelist.json via Files-permission file endpoint",
        },
        jsonl_items=entries,
    )


def cmd_players_ipbans_list(ctx, args):
    sid = ctx.resolve_server()
    found = _read_json_file(ctx, sid, "banned-ips.json")
    entries = found["entries"] if isinstance(found["entries"], list) else []
    return CliResult(
        {
            "server_id": sid,
            "path": "banned-ips.json",
            "exists": found["exists"],
            "entries": entries,
            "count": len(entries),
            "source": "banned-ips.json via Files-permission file endpoint",
        },
        jsonl_items=entries,
    )


def cmd_players_whitelist_show(ctx, args):
    return cmd_players_whitelist_list(ctx, args)


def _run_vanilla_admin_command(ctx, args, command: str, summary: str):
    sid = ctx.resolve_server()
    data = ctx.mutate(
        "POST",
        f"/api/v3/mallard/servers/{sid}/console/execute/",
        json_body={"command": command},
        summary=f"{summary} on server {ctx.server_label(sid)} (runs console command: {command})",
        confirm=True,
        destructive=True,
        server_id=sid,
    )
    out = dict(data) if isinstance(data, dict) else {"result": data}
    out.update({"server_id": sid, "command": command, "via": "authorized Crafty console execute path"})
    return CliResult(out)


def cmd_players_whitelist_add(ctx, args):
    name = _require_player_name(args.name)
    return _run_vanilla_admin_command(ctx, args, f"whitelist add {name}", f"Add {name} to whitelist")


def cmd_players_whitelist_remove(ctx, args):
    name = _require_player_name(args.name)
    return _run_vanilla_admin_command(ctx, args, f"whitelist remove {name}", f"Remove {name} from whitelist")


def cmd_players_whitelist_on(ctx, args):
    return _run_vanilla_admin_command(ctx, args, "whitelist on", "Enable server whitelist")


def cmd_players_whitelist_off(ctx, args):
    return _run_vanilla_admin_command(ctx, args, "whitelist off", "Disable server whitelist")


def cmd_players_whitelist_reload(ctx, args):
    return _run_vanilla_admin_command(ctx, args, "whitelist reload", "Reload server whitelist")


def cmd_players_ipbans_ban(ctx, args):
    ip = args.ip.strip()
    if not IP_RE.match(ip):
        raise UsageError("Provide a valid IP address")
    reason = re.sub(r"[\x00-\x1f\x7f]+", " ", args.reason or "").strip()[:120]
    command = f"ban-ip {ip}" + (f" {reason}" if reason else "")
    return _run_vanilla_admin_command(ctx, args, command, f"Ban IP {ip}" + (f" ({reason})" if reason else ""))


def cmd_players_ipbans_pardon(ctx, args):
    ip = args.ip.strip()
    if not IP_RE.match(ip):
        raise UsageError("Provide a valid IP address")
    return _run_vanilla_admin_command(ctx, args, f"pardon-ip {ip}", f"Pardon IP {ip}")


def cmd_players_plan(ctx, args):
    sid = ctx.resolve_server()
    data = ctx.get(f"/api/v3/mallard/servers/{sid}/plan/")
    if isinstance(data, dict) and args.name:
        lowered = args.name.lower()
        data = dict(data)
        data["players"] = [
            p for p in data.get("players") or [] if str(p.get("name", "")).lower() == lowered
        ]
        data["sessions"] = [
            s for s in data.get("sessions") or [] if str(s.get("player", "")).lower() == lowered
        ]
        data["filter_player"] = args.name
    return CliResult(data)


def register(registry: Registry) -> None:
    registry.add(CommandSpec(
        name="players.list",
        summary="Show online players, ops, bans and observed player profiles",
        handler=cmd_players_list,
        server_scoped=True,
        output_schema=object_schema({"online": {"type": "array"}, "banned": {"type": "array"}, "ops": {"type": "array"}, "profiles": {"type": "array"}}),
    ))
    registry.add(CommandSpec(
        name="players.online",
        summary="List currently online players from Crafty's live ping sample",
        handler=cmd_players_online,
        server_scoped=True,
        output_schema=object_schema({"online": {"type": "array"}, "count": {"type": "integer"}}),
        columns=["name", "id"],
    ))
    registry.add(CommandSpec(
        name="players.profiles",
        summary="List observed player profiles (playtime, sessions, 30-day activity)",
        handler=cmd_players_profiles,
        server_scoped=True,
        output_schema=object_schema({"profiles": {"type": "array"}}),
        columns=["name", "online", "op", "banned", "playtime_seconds", "session_count", "last_seen"],
    ))
    registry.add(CommandSpec(
        name="players.profile",
        summary="Show one player profile",
        handler=cmd_players_profile,
        server_scoped=True,
        configure=lambda p: p.add_argument("name", help="Player name."),
        output_schema=object_schema({"profile": {"type": "object"}}),
    ))
    registry.add(CommandSpec(
        name="players.sessions",
        summary="Show recorded session history for a player",
        handler=cmd_players_sessions,
        server_scoped=True,
        configure=lambda p: p.add_argument("name", help="Player name."),
        output_schema=object_schema({"sessions": {"type": "array"}}),
        columns=["joined", "left", "duration_seconds", "active", "source"],
    ))
    registry.add(CommandSpec(
        name="players.playtime",
        summary="Show recorded playtime for a player",
        handler=cmd_players_playtime,
        server_scoped=True,
        configure=lambda p: p.add_argument("name", help="Player name."),
        output_schema=object_schema({"playtime_seconds": {"type": "integer"}}),
    ))
    registry.add(CommandSpec(
        name="players.activity",
        summary="Show 30-day activity timeline for a player",
        handler=cmd_players_activity,
        server_scoped=True,
        configure=lambda p: (
            p.add_argument("name", help="Player name."),
            p.add_argument("--days", type=int, default=30, help="Days in window (1-30)."),
        ),
        output_schema=object_schema({"activity": {"type": "array"}}),
        columns=["date", "seconds"],
    ))
    registry.add(CommandSpec(
        name="players.bans",
        summary="List banned players from banned-players.json (Players permission)",
        handler=cmd_players_bans,
        server_scoped=True,
        output_schema=object_schema({"banned": {"type": "array"}}),
        columns=["name", "reason", "source", "created", "expires"],
    ))
    registry.add(CommandSpec(
        name="players.ops",
        summary="List operators from ops.json",
        handler=cmd_players_ops,
        server_scoped=True,
        output_schema=object_schema({"ops": {"type": "array"}}),
        columns=["name"],
    ))
    registry.add(CommandSpec(
        name="players.ping",
        summary="Show live per-player ping from Paper telemetry, or an honest unavailable reason",
        handler=cmd_players_ping,
        server_scoped=True,
        configure=lambda p: p.add_argument("name", help="Player name."),
        output_schema=object_schema({"ping_ms": {"type": ["number", "null"]}, "available": {"type": "boolean"}}),
    ))
    registry.add(CommandSpec(
        name="players.skin",
        summary="Show skin reference metadata for a player (CLI does not fetch external skins)",
        handler=cmd_players_skin,
        server_scoped=True,
        configure=lambda p: p.add_argument("name", help="Player name."),
        output_schema=object_schema({"name": {"type": "string"}, "uuid": {"type": ["string", "null"]}}),
    ))
    for action, summary, handler in (
        ("kick", "Kick a player with optional reason", cmd_players_kick),
        ("ban", "Ban a player with optional reason", cmd_players_ban),
        ("pardon", "Unban a player", cmd_players_pardon),
        ("op", "Grant operator status to a player", cmd_players_op),
        ("deop", "Revoke operator status from a player", cmd_players_deop),
    ):
        def make_config(action=action):
            def configure(p):
                p.add_argument("player", help="Player name.")
                if action in ("kick", "ban"):
                    p.add_argument("--reason", default="", help="Reason shown to the player/ban list.")
            return configure

        registry.add(CommandSpec(
            name=f"players.{action}",
            summary=summary,
            handler=handler,
            server_scoped=True,
            configure=make_config(),
            mutating=True,
            destructive=True,
            confirm=True,
            output_schema=object_schema({"accepted": {"type": "boolean"}, "action": {"type": "string"}, "player": {"type": "string"}}),
            notes="Requires Players and Commands permissions on a running server; audited by the backend.",
        ))
    registry.add(CommandSpec(
        name="players.whitelist.list",
        summary="Read whitelist.json via the Files-permission file endpoint (no command execution)",
        handler=cmd_players_whitelist_list,
        server_scoped=True,
        output_schema=object_schema({"entries": {"type": "array"}}),
    ))
    registry.add(CommandSpec(
        name="players.whitelist.show",
        summary="Alias for players whitelist list",
        handler=cmd_players_whitelist_show,
        server_scoped=True,
        output_schema=object_schema({"entries": {"type": "array"}}),
    ))
    registry.add(CommandSpec(
        name="players.whitelist.add",
        summary="Add a player to the whitelist through the authorized console command path",
        handler=cmd_players_whitelist_add,
        server_scoped=True,
        configure=lambda p: p.add_argument("name", help="Player name."),
        mutating=True,
        destructive=True,
        confirm=True,
        output_schema=object_schema({"accepted": {"type": "boolean"}, "command": {"type": "string"}}),
    ))
    registry.add(CommandSpec(
        name="players.whitelist.remove",
        summary="Remove a player from the whitelist through the authorized console command path",
        handler=cmd_players_whitelist_remove,
        server_scoped=True,
        configure=lambda p: p.add_argument("name", help="Player name."),
        mutating=True,
        destructive=True,
        confirm=True,
        output_schema=object_schema({"accepted": {"type": "boolean"}, "command": {"type": "string"}}),
    ))
    for leaf, summary, handler in (
        ("on", "Enable the whitelist", cmd_players_whitelist_on),
        ("off", "Disable the whitelist", cmd_players_whitelist_off),
        ("reload", "Reload the whitelist", cmd_players_whitelist_reload),
    ):
        registry.add(CommandSpec(
            name=f"players.whitelist.{leaf}",
            summary=summary + " through the authorized console command path",
            handler=handler,
            server_scoped=True,
            mutating=True,
            destructive=True,
            confirm=True,
            output_schema=object_schema({"accepted": {"type": "boolean"}, "command": {"type": "string"}}),
        ))
    registry.add(CommandSpec(
        name="players.ipbans.list",
        summary="Read banned-ips.json via the Files-permission file endpoint",
        handler=cmd_players_ipbans_list,
        server_scoped=True,
        output_schema=object_schema({"entries": {"type": "array"}}),
    ))
    registry.add(CommandSpec(
        name="players.ipbans.ban",
        summary="Ban an IP address through the authorized console command path",
        handler=cmd_players_ipbans_ban,
        server_scoped=True,
        configure=lambda p: (
            p.add_argument("ip", help="IP address."),
            p.add_argument("--reason", default="", help="Optional reason."),
        ),
        mutating=True,
        destructive=True,
        confirm=True,
        output_schema=object_schema({"accepted": {"type": "boolean"}, "command": {"type": "string"}}),
    ))
    registry.add(CommandSpec(
        name="players.ipbans.pardon",
        summary="Pardon an IP address through the authorized console command path",
        handler=cmd_players_ipbans_pardon,
        server_scoped=True,
        configure=lambda p: p.add_argument("ip", help="IP address."),
        mutating=True,
        destructive=True,
        confirm=True,
        output_schema=object_schema({"accepted": {"type": "boolean"}, "command": {"type": "string"}}),
    ))
    registry.add(CommandSpec(
        name="players.plan",
        summary="Show optional Plan player analytics/sessions (honest unavailable state when absent)",
        handler=cmd_players_plan,
        server_scoped=True,
        configure=lambda p: p.add_argument("name", nargs="?", default=None, help="Optional player name filter."),
        output_schema=object_schema({"available": {"type": "boolean"}, "players": {"type": "array"}, "sessions": {"type": "array"}}),
    ))
