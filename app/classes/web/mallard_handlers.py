"""Mallard API, page and live-log handlers.

Every route authenticates with the existing Crafty session token and reuses
Crafty's per-server permission masks.  No permission decision is delegated to
the browser; the UI only hides actions it already knows the backend refuses.
"""

from __future__ import annotations

import html
import json
import logging
import os
import re
import time
import typing as t
from datetime import datetime
from pathlib import Path

import orjson
import tornado.web

from app.classes.helpers.helpers import Helpers
from app.classes.mallard.bridge import get_bridge_provider
from app.classes.mallard.catalog import build_catalog
from app.classes.models.server_permissions import EnumPermissionsServer
from app.classes.shared.server import SERVER_DETAIL_URL, ServerOutBuf
from app.classes.web.base_api_handler import BaseApiHandler
from app.classes.web.base_handler import BaseHandler
from app.classes.web.websocket_handler import WebSocketHandler
from app.classes.shared.websocket_manager import WebSocketManager

logger = logging.getLogger(__name__)

RANGE_HOURS = {"15m": 0.25, "1h": 1.0, "6h": 6.0, "24h": 24.0}
MAX_LOG_LINES = 500
LIVE_STATS_CACHE: dict[str, tuple[float, dict]] = {}
TAG_RE = re.compile(r"<[^>]+>")
BR_RE = re.compile(r"<br\s*/?>", re.IGNORECASE)


def _html_lines_to_plain(fragment: str) -> list[str]:
    trailing_break = bool(re.search(r"<br\s*/?>\s*$", fragment, re.IGNORECASE))
    fragment = BR_RE.sub("\n", fragment)
    fragment = TAG_RE.sub("", fragment)
    fragment = html.unescape(fragment)
    lines = [line.rstrip("\r") for line in fragment.split("\n")]
    if trailing_break and lines and lines[-1] == "":
        lines.pop()
    return lines


def _clean_line(line: str) -> str:
    return Helpers.strip_console_control(str(line)).rstrip("\r\n")


def _iso(value) -> t.Optional[str]:
    if value is None or value is False:
        return None
    if hasattr(value, "isoformat"):
        return value.isoformat()
    text = str(value)
    if text.lower() in ("false", "none", "", "true"):
        return None
    return text


def _safe_text(value) -> t.Optional[str]:
    if value is None or value is False:
        return None
    text = str(value)
    if text.lower() in ("false", "none", ""):
        return None
    return text


def _parse_mem_bytes(value) -> float:
    if isinstance(value, (int, float)):
        return float(value)
    if not value:
        return 0.0
    match = re.match(r"^\s*([0-9]+(?:\.[0-9]+)?)\s*([KMGT]?B)\s*$", str(value), re.IGNORECASE)
    if not match:
        try:
            return float(value)
        except (TypeError, ValueError):
            return 0.0
    number = float(match.group(1))
    unit = match.group(2).upper()
    factor = {"B": 1, "KB": 1024, "MB": 1024**2, "GB": 1024**3, "TB": 1024**4}[unit]
    return number * factor


def _parse_players(raw) -> list[dict]:
    data = raw
    if isinstance(raw, str):
        try:
            data = json.loads(raw)
        except Exception:
            try:
                import ast

                data = ast.literal_eval(raw)
            except Exception:
                return []
    if isinstance(data, dict):
        data = data.get("players") or []
    if not isinstance(data, list):
        return []
    players = []
    for item in data[:100]:
        if isinstance(item, dict) and item.get("name"):
            players.append(
                {
                    "name": str(item.get("name"))[:32],
                    "id": str(item.get("id") or "")[:64] or None,
                }
            )
        elif isinstance(item, str) and item.strip():
            players.append({"name": item.strip()[:32], "id": None})
    return players


class MallardApiHandler(BaseApiHandler):
    """Shared Mallard helpers."""

    def _authorized_ids(self, auth_data) -> set[str]:
        return {str(x["server_id"]) for x in auth_data[0]}

    def _server_perms(self, auth_data, server_id: str) -> dict:
        mask = self.controller.server_perms.get_lowest_api_perm_mask(
            self.controller.server_perms.get_user_permissions_mask(
                auth_data[4]["user_id"], server_id
            ),
            auth_data[5],
        )
        granted = self.controller.server_perms.get_permissions(mask)
        return {
            "commands": EnumPermissionsServer.COMMANDS in granted,
            "terminal": EnumPermissionsServer.TERMINAL in granted,
            "logs": EnumPermissionsServer.LOGS in granted,
            "schedule": EnumPermissionsServer.SCHEDULE in granted,
            "backup": EnumPermissionsServer.BACKUP in granted,
            "files": EnumPermissionsServer.FILES in granted,
            "config": EnumPermissionsServer.CONFIG in granted,
            "players": EnumPermissionsServer.PLAYERS in granted,
        }

    def _require_server(self, auth_data, server_id: str) -> bool:
        if server_id in self._authorized_ids(auth_data):
            return True
        self.finish_json(
            403,
            {
                "status": "error",
                "error": "NOT_AUTHORIZED",
                "error_data": self.helper.translation.translate(
                    "validators", "insufficientPerms", auth_data[4]["lang"]
                ),
            },
        )
        return False

    def _stats_for(self, server_id: str) -> dict:
        srv = self.controller.servers.get_server_obj_optional(server_id)
        if srv is None:
            return {}
        try:
            db_stats = dict(srv.stats_helper.get_latest_server_stats() or {})
        except Exception:
            db_stats = {}
        try:
            live_running = bool(srv.check_running())
        except Exception:
            live_running = False
        if not live_running:
            if db_stats:
                # Never report a stopped process as online just because the
                # 30-second statistics snapshot has not been written yet.
                if db_stats.get("running"):
                    db_stats["running"] = False
                    db_stats["online"] = 0
                    db_stats["max"] = 0
                    db_stats["players"] = "[]"
                    db_stats["cpu"] = 0
                return db_stats
            return {}
        now = time.monotonic()
        cached = LIVE_STATS_CACHE.get(server_id)
        if cached and now - cached[0] < 3.5:
            return dict(cached[1])
        try:
            live = srv.get_raw_server_stats(server_id)
        except Exception as exc:
            logger.debug("Mallard live stats failed: %s", exc)
            live = None
        if isinstance(live, dict) and live.get("running"):
            live = dict(live)
            live["crashed"] = bool(db_stats.get("crashed"))
            live["created"] = datetime.now()
            if not live.get("mem_raw"):
                live["mem_raw"] = _parse_mem_bytes(live.get("mem"))
            LIVE_STATS_CACHE[server_id] = (now, live)
            return dict(live)
        if db_stats:
            if db_stats.get("running"):
                db_stats["running"] = False
                db_stats["online"] = 0
                db_stats["max"] = 0
                db_stats["players"] = "[]"
                db_stats["cpu"] = 0
            return db_stats
        return {}

    def _stats_payload(self, stats: dict) -> dict:
        if not stats:
            return {
                "running": False,
                "crashed": False,
                "online": 0,
                "max": 0,
                "players": [],
                "version": None,
                "description": None,
                "cpu": None,
                "mem_bytes": None,
                "mem_percent": None,
                "world_name": None,
                "started": None,
                "sampled_at": None,
                "stale": True,
                "available": False,
            }
        sampled = stats.get("created")
        stale = True
        if sampled is not None:
            try:
                age = (datetime.now() - sampled).total_seconds()
                stale = age > 120
            except Exception:
                stale = False
        players = _parse_players(stats.get("players"))
        online = int(stats.get("online") or 0)
        max_players = int(stats.get("max") or 0)
        return {
            "running": bool(stats.get("running")),
            "crashed": bool(stats.get("crashed")),
            "online": online,
            "max": max_players,
            "players": players,
            "version": _safe_text(stats.get("version")),
            "description": _safe_text(stats.get("desc")),
            "cpu": float(stats.get("cpu") or 0),
            "mem_bytes": _parse_mem_bytes(
                stats.get("mem_raw")
                if stats.get("mem_raw") not in (None, 0, "")
                else stats.get("mem")
            ),
            "mem_percent": float(stats.get("mem_percent") or 0),
            "world_name": _safe_text(stats.get("world_name")),
            "started": _safe_text(stats.get("started")),
            "sampled_at": _iso(sampled),
            "stale": stale,
            "available": True,
        }

    def _server_row(self, auth_data, server: dict, with_perms=True) -> dict:
        server_id = str(server["server_id"])
        stats = self._stats_payload(self._stats_for(server_id))
        row = {
            "id": server_id,
            "name": str(server.get("server_name") or "Server"),
            "type": str(server.get("type") or "unknown"),
            "running": stats["running"],
            "online": stats["online"],
            "max": stats["max"],
            "version": stats["version"],
            "description": stats["description"],
            "sampled_at": stats["sampled_at"],
            "stale": stats["stale"] if stats["available"] else True,
        }
        if with_perms:
            row["permissions"] = self._server_perms(auth_data, server_id)
        return row

    def _server_data(self, auth_data, server_id: str) -> dict:
        for row in self.controller.servers.get_all_defined_servers():
            if str(row["server_id"]) == server_id:
                return row
        raise KeyError(server_id)

    def _read_logs(self, auth_data, server_id: str, limit: int = 200) -> dict:
        limit = max(1, min(int(limit), MAX_LOG_LINES))
        perms = self._server_perms(auth_data, server_id)
        source = None
        raw_lines: list[str] = []
        if perms.get("terminal"):
            raw_lines = list(ServerOutBuf.lines.get(server_id, []))
            if raw_lines:
                source = "terminal-buffer"
        if not raw_lines and perms.get("logs"):
            try:
                server_data = self._server_data(auth_data, server_id)
                log_path = Path(server_data["path"], server_data["log_path"])
                active = self.helper.resolve_log_path(log_path)
                lines = self.helper.tail_file(active, limit)
                raw_lines = [line for line in lines if not str(line).startswith("Unable to find file")]
                if raw_lines:
                    source = "log-file"
            except Exception as exc:
                logger.debug("Mallard log tail failed: %s", exc)
        cleaned = [_clean_line(line) for line in raw_lines]
        truncated = len(cleaned) > limit
        return {
            "lines": cleaned[-limit:],
            "source": source,
            "truncated": truncated,
            "permission": bool(perms.get("terminal") or perms.get("logs")),
        }

    def _backup_records(self, server_id: str) -> list[dict]:
        """Return sanitized backup policies and their real archive files."""
        try:
            configs = self.controller.management.get_backups_by_server(
                server_id, model=True
            )
        except Exception:
            configs = []
        records: list[dict] = []
        for cfg in list(configs or [])[:20]:
            backup_id = str(getattr(cfg, "backup_id", "") or "")
            if not backup_id:
                continue
            try:
                cfg_dict = self.controller.management.get_backup_config(backup_id)
            except Exception:
                continue
            raw_status = cfg_dict.get("status") or "{}"
            try:
                status = json.loads(raw_status) if isinstance(raw_status, str) else raw_status
            except Exception:
                status = {"status": str(raw_status)}
            backup_type = str(cfg_dict.get("backup_type") or "zip_vault")
            location = str(cfg_dict.get("backup_location") or "")
            if backup_type == "snapshot":
                base_dir = os.path.join(location, "snapshot_backups", "manifests")
            else:
                base_dir = os.path.join(location, backup_id)
            files: list[dict] = []
            try:
                listed = self.controller.servers.backups_mgr.list_backups(
                    cfg_dict, server_id
                )
            except Exception as exc:
                logger.debug("Mallard backup listing failed: %s", exc)
                listed = []
            for item in listed or []:
                rel = str(item.get("path") or "")
                if not rel:
                    continue
                filename = os.path.basename(rel.replace("\\", "/"))
                full_path = os.path.join(base_dir, rel)
                size_bytes = 0
                modified_at = None
                try:
                    stat = os.stat(full_path)
                    size_bytes = stat.st_size
                    modified_at = datetime.fromtimestamp(stat.st_mtime).isoformat()
                except OSError:
                    pass
                files.append(
                    {
                        "name": filename,
                        "path": rel,
                        "size_bytes": size_bytes,
                        "size": str(item.get("size") or ""),
                        "modified_at": modified_at,
                    }
                )
            files.sort(key=lambda f: (f["modified_at"] or "", f["name"]), reverse=True)
            records.append(
                {
                    "id": backup_id,
                    "name": str(cfg_dict.get("backup_name") or "Backup"),
                    "type": backup_type,
                    "enabled": bool(cfg_dict.get("enabled", True)),
                    "default": bool(cfg_dict.get("default", False)),
                    "compress": bool(cfg_dict.get("compress", False)),
                    "shutdown": bool(cfg_dict.get("shutdown", False)),
                    "max_backups": int(cfg_dict.get("max_backups") or 0),
                    "status": str(status.get("status") or "Unknown"),
                    "message": str(status.get("message") or ""),
                    "files": files,
                }
            )
        return records

    def _backup_summary(self, server_id: str) -> dict:
        records = self._backup_records(server_id)
        latest_success = None
        latest_key = ""
        pending = []
        for record in records:
            files = record.get("files") or []
            if files:
                newest = files[0]
                key = newest.get("modified_at") or ""
                if key >= latest_key:
                    latest_key = key
                    latest_success = {
                        "name": newest["name"],
                        "policy_name": record["name"],
                        "status": "Complete",
                        "message": "",
                        "at": newest.get("modified_at"),
                        "size": newest.get("size") or "",
                    }
                elif not latest_success:
                    latest_success = {
                        "name": newest["name"],
                        "policy_name": record["name"],
                        "status": "Complete",
                        "message": "",
                        "at": newest.get("modified_at"),
                        "size": newest.get("size") or "",
                    }
            pending.append(
                {
                    "name": record["name"],
                    "status": record["status"],
                    "message": record["message"],
                    "file_count": len(files),
                }
            )
        return {"latest_success": latest_success, "configured": pending[:10]}

    def _host_payload(self) -> t.Optional[dict]:
        try:
            host = self.controller.management.get_latest_hosts_stats()
        except Exception:
            return None
        if not host:
            return None
        return {
            "cpu_usage": host.get("cpu_usage"),
            "cpu_cores": host.get("cpu_cores"),
            "mem_percent": host.get("mem_percent"),
            "mem_usage": host.get("mem_usage"),
            "mem_total": host.get("mem_total"),
            "sampled_at": _iso(host.get("time")),
        }

    def _history(self, server_id: str, range_key: str) -> list[dict]:
        hours = RANGE_HOURS.get(range_key, 1.0)
        srv = self.controller.servers.get_server_obj_optional(server_id)
        if srv is None:
            return []
        try:
            rows = srv.stats_helper.get_history_stats_adaptive(
                server_id,
                hours,
                self.helper.get_setting("sampling_tiers"),
                self.helper.get_setting("sampling_fallback_divisor", 12),
            )
        except Exception as exc:
            logger.debug("Mallard history failed: %s", exc)
            return []
        points = []
        for row in rows[-360:]:
            points.append(
                {
                    "t": _iso(row.get("created")),
                    "online": int(row.get("online") or 0),
                    "cpu": round(float(row.get("cpu") or 0), 2),
                    "mem_mb": round(float(row.get("mem") or 0) / (1024 * 1024), 1),
                    "mem_percent": round(float(row.get("mem_percent") or 0), 2),
                    "running": bool(row.get("running")),
                }
            )
        return points


class MallardMeHandler(MallardApiHandler):
    async def get(self):
        auth_data = self.authenticate_user()
        if not auth_data:
            return
        user = auth_data[4]
        servers = [
            self._server_row(auth_data, server) for server in auth_data[0]
        ]
        bridge_status = await get_bridge_provider().status("")
        self.finish_json(
            200,
            {
                "status": "ok",
                "data": {
                    "user": {
                        "id": str(user["user_id"]),
                        "username": str(user["username"]),
                        "superuser": bool(auth_data[3]),
                        "roles": sorted(str(r) for r in auth_data[2]),
                    },
                    "servers": servers,
                    "product": {
                        "name": "Mallard",
                        "version": self.helper.get_version_string(),
                        "upstream": "Crafty Controller 4",
                    },
                    "bridge": bridge_status,
                },
            },
        )


class MallardLogoutHandler(MallardApiHandler):
    def post(self):
        self.clear_cookie("token")
        self.finish_json(200, {"status": "ok"})


class MallardOverviewHandler(MallardApiHandler):
    def get(self, server_id: str):
        auth_data = self.authenticate_user()
        if not auth_data:
            return
        if not self._require_server(auth_data, server_id):
            return
        try:
            server = self._server_data(auth_data, server_id)
        except KeyError:
            return self.finish_json(
                404, {"status": "error", "error": "SERVER_NOT_FOUND", "error_data": "Server not found"}
            )
        range_key = self.get_query_argument("range", "1h")
        if range_key not in RANGE_HOURS:
            range_key = "1h"
        perms = self._server_perms(auth_data, server_id)
        stats = self._stats_payload(self._stats_for(server_id))
        logs = self._read_logs(auth_data, server_id, 60)
        self.finish_json(
            200,
            {
                "status": "ok",
                "data": {
                    "server": self._server_row(auth_data, server, with_perms=False),
                    "permissions": perms,
                    "stats": stats,
                    "host": self._host_payload(),
                    "backup": self._backup_summary(server_id),
                    "history": {
                        "range": range_key,
                        "points": self._history(server_id, range_key),
                    },
                    "recent_logs": logs["lines"][-40:],
                    "logs_allowed": logs["permission"],
                },
            },
        )


class MallardConsoleContextHandler(MallardApiHandler):
    async def get(self, server_id: str):
        auth_data = self.authenticate_user()
        if not auth_data:
            return
        if not self._require_server(auth_data, server_id):
            return
        try:
            server = self._server_data(auth_data, server_id)
        except KeyError:
            return self.finish_json(
                404, {"status": "error", "error": "SERVER_NOT_FOUND", "error_data": "Server not found"}
            )
        perms = self._server_perms(auth_data, server_id)
        stats = self._stats_payload(self._stats_for(server_id))
        logs = self._read_logs(auth_data, server_id, 200)
        catalog = build_catalog(stats["version"])
        provider = get_bridge_provider()
        bridge_status = await provider.status(server_id)
        if bridge_status.get("available"):
            bridge_commands = await provider.catalog(server_id)
            if bridge_commands:
                known = {c["name"] for c in catalog["commands"]}
                for command in bridge_commands:
                    if command["name"] not in known:
                        catalog["commands"].append(command)
                        known.add(command["name"])
                catalog["bridge_commands"] = len(bridge_commands)
        self.finish_json(
            200,
            {
                "status": "ok",
                "data": {
                    "server": self._server_row(auth_data, server, with_perms=False),
                    "permissions": perms,
                    "stats": stats,
                    "logs": logs,
                    "catalog": catalog,
                    "players": stats["players"],
                    "bridge": bridge_status,
                    "limits": {
                        "history_lines": 1000,
                        "command_length": 512,
                    },
                },
            },
        )


class MallardConsoleSuggestHandler(MallardApiHandler):
    """Read-only enhanced suggestions from the optional local bridge.

    Never executes a command.  Requires server access plus Commands or Terminal
    permission; the bridge itself is queried server-side only (token never
    reaches the browser) with short timeouts, and failures return an error so
    the client keeps using the local index.
    """

    async def get(self, server_id: str):
        auth_data = self.authenticate_user()
        if not auth_data:
            return
        if not self._require_server(auth_data, server_id):
            return
        perms = self._server_perms(auth_data, server_id)
        if not (perms.get("commands") or perms.get("terminal")):
            return self.finish_json(
                403,
                {
                    "status": "error",
                    "error": "NOT_AUTHORIZED",
                    "error_data": self.helper.translation.translate(
                        "validators", "insufficientPerms", auth_data[4]["lang"]
                    ),
                },
            )
        line = self.get_query_argument("line", "")[:512]
        try:
            cursor = int(self.get_query_argument("cursor", str(len(line))))
        except ValueError:
            cursor = len(line)
        cursor = max(0, min(cursor, len(line)))
        provider = get_bridge_provider()
        status = await provider.status(server_id)
        if not status.get("available"):
            return self.finish_json(
                503,
                {
                    "status": "error",
                    "error": "BRIDGE_UNAVAILABLE",
                    "error_data": status.get("reason") or "Mallard Bridge is unavailable",
                },
            )
        suggestions = await provider.suggest(
            server_id, auth_data[4]["user_id"], line, cursor
        )
        if suggestions is None:
            return self.finish_json(
                504,
                {
                    "status": "error",
                    "error": "BRIDGE_TIMEOUT",
                    "error_data": "Mallard Bridge did not answer in time; local suggestions remain active",
                },
            )
        self.finish_json(
            200,
            {
                "status": "ok",
                "data": {
                    "source": "bridge",
                    "suggestions": [
                        {"value": s.value, "detail": s.detail, "source": "bridge"}
                        for s in suggestions
                    ],
                },
            },
        )


class MallardConsoleLogsHandler(MallardApiHandler):
    def get(self, server_id: str):
        auth_data = self.authenticate_user()
        if not auth_data:
            return
        if not self._require_server(auth_data, server_id):
            return
        perms = self._server_perms(auth_data, server_id)
        if not (perms.get("terminal") or perms.get("logs")):
            return self.finish_json(
                403,
                {
                    "status": "error",
                    "error": "NOT_AUTHORIZED",
                    "error_data": self.helper.translation.translate(
                        "validators", "insufficientPerms", auth_data[4]["lang"]
                    ),
                },
            )
        limit = self.get_query_argument("limit", "200")
        try:
            limit_int = int(limit)
        except ValueError:
            limit_int = 200
        logs = self._read_logs(auth_data, server_id, limit_int)
        self.finish_json(200, {"status": "ok", "data": logs})


class MallardConsoleExecuteHandler(MallardApiHandler):
    MAX_LENGTH = 512

    def post(self, server_id: str):
        auth_data = self.authenticate_user()
        if not auth_data:
            return
        if not self._require_server(auth_data, server_id):
            return
        perms = self._server_perms(auth_data, server_id)
        if not perms.get("commands"):
            return self.finish_json(
                403,
                {
                    "status": "error",
                    "error": "NOT_AUTHORIZED",
                    "error_data": self.helper.translation.translate(
                        "validators", "insufficientPerms", auth_data[4]["lang"]
                    ),
                },
            )
        try:
            payload = orjson.loads(self.request.body or b"{}")
        except Exception:
            return self.finish_json(
                400, {"status": "error", "error": "INVALID_JSON", "error_data": "Request body must be JSON"}
            )
        command = payload.get("command") if isinstance(payload, dict) else None
        if not isinstance(command, str):
            return self.finish_json(
                400, {"status": "error", "error": "INVALID_COMMAND", "error_data": "Command must be text"}
            )
        command = command.strip()
        if not command:
            return self.finish_json(
                400, {"status": "error", "error": "EMPTY_COMMAND", "error_data": "Enter a command"}
            )
        if len(command) > self.MAX_LENGTH:
            return self.finish_json(
                400,
                {
                    "status": "error",
                    "error": "COMMAND_TOO_LONG",
                    "error_data": f"Commands are limited to {self.MAX_LENGTH} characters",
                },
            )
        if any(ch in command for ch in ("\n", "\r", "\x00")):
            return self.finish_json(
                400,
                {
                    "status": "error",
                    "error": "INVALID_COMMAND",
                    "error_data": "Commands must be a single line",
                },
            )
        if command.startswith("/"):
            command = command[1:].lstrip()
        if not command:
            return self.finish_json(
                400, {"status": "error", "error": "EMPTY_COMMAND", "error_data": "Enter a command"}
            )

        svr = self.controller.servers.get_server_obj_optional(server_id)
        if svr is None:
            return self.finish_json(
                409,
                {"status": "error", "error": "SERVER_NOT_READY", "error_data": "Server is not ready"},
            )
        self.controller.management.add_to_audit_log(
            auth_data[4]["user_id"],
            f"Sent command ({command}) to terminal via Mallard",
            server_id=server_id,
            source_ip=self.get_remote_ip(),
        )
        try:
            sent = svr.send_command(command)
        except Exception as exc:
            logger.warning("Mallard command delivery failed: %s", exc)
            sent = False
        if not sent:
            return self.finish_json(
                409,
                {
                    "status": "error",
                    "error": "SERVER_OFFLINE",
                    "error_data": "Server is offline; the command was not sent",
                },
            )
        self.finish_json(200, {"status": "ok", "data": {"accepted": True}})


class MallardActionHandler(MallardApiHandler):
    ACTIONS = {"start_server", "stop_server", "restart_server"}

    def post(self, server_id: str, action: str):
        auth_data = self.authenticate_user()
        if not auth_data:
            return
        if action not in self.ACTIONS:
            return self.finish_json(
                404, {"status": "error", "error": "UNKNOWN_ACTION", "error_data": "Unknown server action"}
            )
        if not self._require_server(auth_data, server_id):
            return
        perms = self._server_perms(auth_data, server_id)
        if not perms.get("commands"):
            return self.finish_json(
                403,
                {
                    "status": "error",
                    "error": "NOT_AUTHORIZED",
                    "error_data": self.helper.translation.translate(
                        "validators", "insufficientPerms", auth_data[4]["lang"]
                    ),
                },
            )
        svr = self.controller.servers.get_server_obj_optional(server_id)
        if svr is None:
            return self.finish_json(
                409, {"status": "error", "error": "SERVER_NOT_READY", "error_data": "Server is not ready"}
            )
        self.controller.management.send_command(
            auth_data[4]["user_id"], server_id, self.get_remote_ip(), action
        )
        self.finish_json(200, {"status": "ok", "data": {"queued": True, "action": action}})


class MallardBackupsHandler(MallardApiHandler):
    def get(self, server_id: str):
        auth_data = self.authenticate_user()
        if not auth_data:
            return
        if not self._require_server(auth_data, server_id):
            return
        perms = self._server_perms(auth_data, server_id)
        if not perms.get("backup"):
            return self.finish_json(
                403,
                {
                    "status": "error",
                    "error": "NOT_AUTHORIZED",
                    "error_data": self.helper.translation.translate(
                        "validators", "insufficientPerms", auth_data[4]["lang"]
                    ),
                },
            )
        try:
            server = self._server_data(auth_data, server_id)
        except KeyError:
            return self.finish_json(
                404, {"status": "error", "error": "SERVER_NOT_FOUND", "error_data": "Server not found"}
            )
        stats = self._stats_payload(self._stats_for(server_id))
        self.finish_json(
            200,
            {
                "status": "ok",
                "data": {
                    "server": self._server_row(auth_data, server, with_perms=False),
                    "permissions": perms,
                    "running": stats["running"],
                    "policies": self._backup_records(server_id),
                },
            },
        )


class MallardBackupRunHandler(MallardApiHandler):
    def post(self, server_id: str, backup_id: str):
        auth_data = self.authenticate_user()
        if not auth_data:
            return
        if not self._require_server(auth_data, server_id):
            return
        perms = self._server_perms(auth_data, server_id)
        if not perms.get("backup"):
            return self.finish_json(
                403,
                {
                    "status": "error",
                    "error": "NOT_AUTHORIZED",
                    "error_data": self.helper.translation.translate(
                        "validators", "insufficientPerms", auth_data[4]["lang"]
                    ),
                },
            )
        record = next(
            (r for r in self._backup_records(server_id) if r["id"] == backup_id), None
        )
        if record is None:
            return self.finish_json(
                404, {"status": "error", "error": "BACKUP_NOT_FOUND", "error_data": "Backup policy not found for this server"}
            )
        svr = self.controller.servers.get_server_obj_optional(server_id)
        if svr is None:
            return self.finish_json(
                409, {"status": "error", "error": "SERVER_NOT_READY", "error_data": "Server is not ready"}
            )
        try:
            if svr.check_backup_by_id(backup_id):
                return self.finish_json(
                    409, {"status": "error", "error": "BACKUP_IN_PROGRESS", "error_data": f"{record['name']} is already running"}
                )
        except Exception:
            pass
        self.controller.management.send_command(
            auth_data[4]["user_id"],
            server_id,
            self.get_remote_ip(),
            "backup_server",
            backup_id,
        )
        self.finish_json(
            200,
            {"status": "ok", "data": {"queued": True, "policy": record["name"], "backup_id": backup_id}},
        )


class MallardBackupRestoreHandler(MallardApiHandler):
    def post(self, server_id: str, backup_id: str):
        auth_data = self.authenticate_user()
        if not auth_data:
            return
        if not self._require_server(auth_data, server_id):
            return
        perms = self._server_perms(auth_data, server_id)
        if not perms.get("backup"):
            return self.finish_json(
                403,
                {
                    "status": "error",
                    "error": "NOT_AUTHORIZED",
                    "error_data": self.helper.translation.translate(
                        "validators", "insufficientPerms", auth_data[4]["lang"]
                    ),
                },
            )
        record = next(
            (r for r in self._backup_records(server_id) if r["id"] == backup_id), None
        )
        if record is None:
            return self.finish_json(
                404, {"status": "error", "error": "BACKUP_NOT_FOUND", "error_data": "Backup policy not found for this server"}
            )
        try:
            payload = orjson.loads(self.request.body or b"{}")
        except Exception:
            return self.finish_json(
                400, {"status": "error", "error": "INVALID_JSON", "error_data": "Request body must be JSON"}
            )
        filename = payload.get("filename") if isinstance(payload, dict) else None
        if not isinstance(filename, str):
            return self.finish_json(
                400, {"status": "error", "error": "INVALID_FILENAME", "error_data": "Choose a backup archive"}
            )
        filename = filename.strip()
        allowed = {f["name"] for f in record.get("files", [])}
        if filename not in allowed:
            return self.finish_json(
                400, {"status": "error", "error": "INVALID_FILENAME", "error_data": "Backup archive was not found in this policy"}
            )
        svr = self.controller.servers.get_server_obj_optional(server_id)
        if svr is None:
            return self.finish_json(
                409, {"status": "error", "error": "SERVER_NOT_READY", "error_data": "Server is not ready"}
            )
        try:
            if svr.check_running():
                return self.finish_json(
                    409,
                    {
                        "status": "error",
                        "error": "SERVER_RUNNING",
                        "error_data": "Stop the server before restoring a backup",
                    },
                )
        except Exception:
            pass
        self.controller.management.add_to_audit_log(
            auth_data[4]["user_id"],
            f"Queued restore of {filename} from backup policy {record['name']} via Mallard",
            server_id=server_id,
            source_ip=self.get_remote_ip(),
        )
        svr.server_restore_threader(backup_id, filename, False)
        self.finish_json(
            200, {"status": "ok", "data": {"queued": True, "filename": filename}}
        )


class MallardPlayersHandler(MallardApiHandler):
    def get(self, server_id: str):
        auth_data = self.authenticate_user()
        if not auth_data:
            return
        if not self._require_server(auth_data, server_id):
            return
        try:
            server = self._server_data(auth_data, server_id)
        except KeyError:
            return self.finish_json(
                404, {"status": "error", "error": "SERVER_NOT_FOUND", "error_data": "Server not found"}
            )
        perms = self._server_perms(auth_data, server_id)
        stats = self._stats_payload(self._stats_for(server_id))
        if stats["running"]:
            # Players page asks the game port directly via Crafty's normal ping
            # path so moderation changes appear immediately instead of waiting
            # for the next 30-second statistics snapshot.
            try:
                srv_live = self.controller.servers.get_server_obj_optional(server_id)
                live = srv_live.get_server_players() if srv_live is not None else []
                names: list[str] = []
                for item in live or []:
                    if isinstance(item, dict):
                        name = item.get("name") or item.get("Name")
                        if name:
                            names.append(str(name)[:32])
                    elif isinstance(item, str) and item.strip():
                        names.append(item.strip()[:32])
                if names or (isinstance(live, list) and not live):
                    stats["players"] = [{"name": n, "id": None} for n in names]
                    stats["online"] = len(names)
            except Exception as exc:
                logger.debug("Mallard live player ping failed: %s", exc)
        banned: list[dict] = []
        ops: list[str] = []
        if perms.get("players"):
            try:
                raw_banned = self.controller.servers.get_banned_players(server_id)
            except Exception:
                raw_banned = []
            if isinstance(raw_banned, list):
                for entry in raw_banned[:200]:
                    if isinstance(entry, dict) and entry.get("name"):
                        banned.append(
                            {
                                "name": str(entry.get("name"))[:32],
                                "uuid": str(entry.get("uuid") or "")[:64] or None,
                                "reason": str(entry.get("reason") or "")[:160],
                                "source": str(entry.get("source") or "")[:64],
                                "created": str(entry.get("created") or "")[:64] or None,
                                "expires": str(entry.get("expires") or "")[:64] or None,
                            }
                        )
            try:
                ops_path = os.path.join(server["path"], "ops.json")
                if os.path.isfile(ops_path):
                    with open(ops_path, "r", encoding="utf-8") as handle:
                        raw_ops = json.load(handle)
                    if isinstance(raw_ops, list):
                        for entry in raw_ops[:100]:
                            if isinstance(entry, dict) and entry.get("name"):
                                ops.append(str(entry["name"])[:32])
            except Exception as exc:
                logger.debug("Mallard ops.json read failed: %s", exc)
        self.finish_json(
            200,
            {
                "status": "ok",
                "data": {
                    "server": self._server_row(auth_data, server, with_perms=False),
                    "permissions": perms,
                    "stats": stats,
                    "online": stats["players"],
                    "banned": banned,
                    "ops": ops,
                },
            },
        )


class MallardPlayersActionHandler(MallardApiHandler):
    PLAYER_RE = re.compile(r"^[A-Za-z0-9_]{3,16}$")
    ACTIONS = {"kick", "ban", "pardon", "op", "deop"}

    def post(self, server_id: str):
        auth_data = self.authenticate_user()
        if not auth_data:
            return
        if not self._require_server(auth_data, server_id):
            return
        perms = self._server_perms(auth_data, server_id)
        if not (perms.get("players") and perms.get("commands")):
            return self.finish_json(
                403,
                {
                    "status": "error",
                    "error": "NOT_AUTHORIZED",
                    "error_data": self.helper.translation.translate(
                        "validators", "insufficientPerms", auth_data[4]["lang"]
                    ),
                },
            )
        try:
            payload = orjson.loads(self.request.body or b"{}")
        except Exception:
            return self.finish_json(
                400, {"status": "error", "error": "INVALID_JSON", "error_data": "Request body must be JSON"}
            )
        if not isinstance(payload, dict):
            return self.finish_json(
                400, {"status": "error", "error": "INVALID_JSON", "error_data": "Request body must be JSON"}
            )
        action = payload.get("action")
        player = payload.get("player")
        reason = payload.get("reason") or ""
        if action not in self.ACTIONS:
            return self.finish_json(
                400, {"status": "error", "error": "UNKNOWN_ACTION", "error_data": "Action must be kick, ban, pardon, op or deop"}
            )
        if not isinstance(player, str) or not self.PLAYER_RE.match(player):
            return self.finish_json(
                400,
                {
                    "status": "error",
                    "error": "INVALID_PLAYER",
                    "error_data": "Player names must be 3-16 letters, numbers or underscores",
                },
            )
        if not isinstance(reason, str):
            reason = ""
        reason = re.sub(r"[\x00-\x1f\x7f]+", " ", reason).strip()[:120]
        if action in ("kick", "ban"):
            command = f"{action} {player}" + (f" {reason}" if reason else "")
        elif action == "pardon":
            command = f"pardon {player}"
        elif action == "op":
            command = f"op {player}"
        else:
            command = f"deop {player}"

        svr = self.controller.servers.get_server_obj_optional(server_id)
        if svr is None:
            return self.finish_json(
                409, {"status": "error", "error": "SERVER_NOT_READY", "error_data": "Server is not ready"}
            )
        try:
            running = svr.check_running()
        except Exception:
            running = False
        if not running:
            return self.finish_json(
                409,
                {
                    "status": "error",
                    "error": "SERVER_OFFLINE",
                    "error_data": "Server is offline; the moderation command was not sent",
                },
            )
        self.controller.management.add_to_audit_log(
            auth_data[4]["user_id"],
            f"Queued player moderation '{action}' for {player} via Mallard",
            server_id=server_id,
            source_ip=self.get_remote_ip(),
        )
        try:
            sent = svr.send_command(command)
        except Exception:
            sent = False
        if not sent:
            return self.finish_json(
                409, {"status": "error", "error": "SERVER_OFFLINE", "error_data": "Server is offline; the moderation command was not sent"}
            )
        self.finish_json(
            200, {"status": "ok", "data": {"accepted": True, "action": action, "player": player}}
        )


class MallardNotFoundHandler(MallardApiHandler):
    def get(self):
        self.finish_json(
            404, {"status": "error", "error": "NOT_FOUND", "error_data": "Unknown Mallard API route"}
        )

    post = get


class MallardPageHandler(BaseHandler):
    """Serve the compiled Svelte SPA from the same origin as the Python backend."""

    def get(self, *_args):
        index_path = os.path.join(
            self.helper.webroot, "static", "mallard", "index.html"
        )
        if not os.path.isfile(index_path):
            self.set_status(503)
            self.set_header("Content-Type", "text/plain; charset=utf-8")
            self.finish(
                "Mallard frontend is not built. Run npm install && npm run build in mallard/frontend."
            )
            return
        with open(index_path, "r", encoding="utf-8") as handle:
            content = handle.read()
        self.set_header("Content-Type", "text/html; charset=utf-8")
        self.set_header("Cache-Control", "no-store")
        self.set_header("X-Content-Type-Options", "nosniff")
        self.finish(content)


class MallardLogSocketHandler(WebSocketHandler):
    """Authenticated, server-scoped live log and status socket.

    Reuses Crafty's existing terminal line broadcasts by registering as a
    client on the server detail page, but emits plain text JSON only to the
    browser and rejects users without server access or terminal permission.
    """

    server_id = None

    def open(self):
        cookie = self.get_cookie("token")
        try:
            _, _, user = self.controller.authentication.check(cookie)
        except Exception:
            self.close(1008, "Unauthorized")
            return
        self.server_id = self.get_query_argument("server_id", None)
        if not self.server_id:
            self.close(1008, "Missing server")
            return
        try:
            authorized = self.controller.servers.server_id_authorized(
                self.server_id, user["user_id"]
            )
            if user.get("superuser"):
                authorized = True
            if not authorized:
                self.close(1008, "Forbidden")
                return
            mask = self.controller.server_perms.get_lowest_api_perm_mask(
                self.controller.server_perms.get_user_permissions_mask(
                    user["user_id"], self.server_id
                ),
                "",
            )
            granted = self.controller.server_perms.get_permissions(mask)
            if EnumPermissionsServer.TERMINAL not in granted:
                self.close(1008, "Forbidden")
                return
        except Exception as exc:
            logger.warning("Mallard websocket auth failed: %s", exc)
            self.close(1011, "Authorization error")
            return
        self.page = SERVER_DETAIL_URL
        self.page_query_params = {"id": self.server_id}
        WebSocketManager().add_client(self)
        self.send_json({"event": "ready", "data": {"server_id": self.server_id}})

    def send_json(self, payload: dict):
        # Broadcasts can originate from the server reader thread, so use
        # Crafty's thread-safe writer helper.
        self.write_message_async(json.dumps(payload))

    def send_message(self, event_type: str, data):
        try:
            if event_type == "vterm_new_line":
                fragment = data.get("line", "") if isinstance(data, dict) else str(data)
                lines = _html_lines_to_plain(fragment)
                if lines:
                    self.send_json({"event": "log", "data": {"lines": lines}})
            elif event_type == "update_server_details":
                if isinstance(data, dict) and str(data.get("id")) == str(self.server_id):
                    self.send_json({"event": "status_changed", "data": {"server_id": self.server_id}})
        except Exception as exc:
            logger.debug("Mallard websocket send failed: %s", exc)

    def on_message(self, raw_message):
        try:
            message = json.loads(raw_message)
            if message.get("event") == "ping":
                self.send_json({"event": "pong", "data": {}})
        except Exception:
            return

    def on_close(self):
        WebSocketManager().remove_client(self)


def mallard_handlers(handler_args):
    return [
        (r"/mallard/?", MallardPageHandler, handler_args),
        (r"/mallard/.*", MallardPageHandler, handler_args),
        (r"/ws/mallard/?", MallardLogSocketHandler, handler_args),
        (r"/api/v3/mallard/me/?", MallardMeHandler, handler_args),
        (r"/api/v3/mallard/logout/?", MallardLogoutHandler, handler_args),
        (
            r"/api/v3/mallard/servers/([a-z0-9-]+)/overview/?",
            MallardOverviewHandler,
            handler_args,
        ),
        (
            r"/api/v3/mallard/servers/([a-z0-9-]+)/console/context/?",
            MallardConsoleContextHandler,
            handler_args,
        ),
        (
            r"/api/v3/mallard/servers/([a-z0-9-]+)/console/logs/?",
            MallardConsoleLogsHandler,
            handler_args,
        ),
        (
            r"/api/v3/mallard/servers/([a-z0-9-]+)/console/suggest/?",
            MallardConsoleSuggestHandler,
            handler_args,
        ),
        (
            r"/api/v3/mallard/servers/([a-z0-9-]+)/console/execute/?",
            MallardConsoleExecuteHandler,
            handler_args,
        ),
        (
            r"/api/v3/mallard/servers/([a-z0-9-]+)/backups/?",
            MallardBackupsHandler,
            handler_args,
        ),
        (
            r"/api/v3/mallard/servers/([a-z0-9-]+)/backups/([a-z0-9-]+)/run/?",
            MallardBackupRunHandler,
            handler_args,
        ),
        (
            r"/api/v3/mallard/servers/([a-z0-9-]+)/backups/([a-z0-9-]+)/restore/?",
            MallardBackupRestoreHandler,
            handler_args,
        ),
        (
            r"/api/v3/mallard/servers/([a-z0-9-]+)/players/?",
            MallardPlayersHandler,
            handler_args,
        ),
        (
            r"/api/v3/mallard/servers/([a-z0-9-]+)/players/action/?",
            MallardPlayersActionHandler,
            handler_args,
        ),
        (
            r"/api/v3/mallard/servers/([a-z0-9-]+)/actions/([a-z_]+)/?",
            MallardActionHandler,
            handler_args,
        ),
        (r"/api/v3/mallard/.*", MallardNotFoundHandler, handler_args),
    ]
