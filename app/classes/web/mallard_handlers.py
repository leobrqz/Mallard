"""Mallard API, page and live-log handlers.

Every route authenticates with the existing Crafty session token and reuses
Crafty's per-server permission masks.  No permission decision is delegated to
the browser; the UI only hides actions it already knows the backend refuses.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import html
import io
import ipaddress
import json
import logging
import os
import platform
import re
import shutil
import time
import zipfile
import typing as t
import uuid
from datetime import datetime, timedelta
from pathlib import Path

import orjson
import tornado.ioloop
import tornado.web
from croniter import croniter
from urllib.parse import urlparse

from app.classes.helpers.helpers import Helpers
from app.classes.mallard.bridge import get_bridge_provider
from app.classes.mallard.catalog import build_catalog
from app.classes.mallard.live_cache import get_live_cache
from app.classes.mallard.monitoring import (
    DEFAULT_RULES,
    get_active_alerts,
    get_alert_events,
    get_collector,
    get_correlation_data,
    get_history,
    get_host_history,
    get_monitoring_stats,
    get_player_profiles,
    load_config as load_monitoring_config,
    mask_webhook_url,
    save_config as save_monitoring_config,
    sync_player_sessions,
    validate_config_update,
)
from app.classes.mallard.plan import get_plan_status
from app.classes.mallard.plugins import (
    MAX_JAR_BYTES,
    ModrinthError,
    SAFE_JAR_RE,
    WorldActionError,
    backup_world,
    create_plugin_backup,
    delete_world,
    download_jar,
    extract_game_version,
    get_plugin_backup,
    list_plugin_backups,
    list_plugins,
    list_worlds,
    modrinth_project,
    modrinth_search,
    modrinth_updates,
    modrinth_version_download,
    modrinth_versions,
    parse_plugin_jar,
    rename_world,
    restore_plugin_backup,
)
from app.classes.mallard.spark import (
    analyze_spark_log,
    detect_spark,
    load_report_references,
    merge_reports,
    read_recent_lines,
    report_store_path,
    save_report_references,
)
from app.classes.mallard.updater import UpdateError, get_update_manager
from app.classes.models.crafty_permissions import EnumPermissionsCrafty
from app.classes.models.server_permissions import EnumPermissionsServer
from app.classes.shared.server import SERVER_DETAIL_URL, ServerOutBuf
from app.classes.web.base_api_handler import BaseApiHandler
from app.classes.web.base_handler import BaseHandler, _origin_matches_host
from app.classes.web.webhooks.webhook_factory import WebhookFactory
from app.classes.web.websocket_handler import WebSocketHandler
from app.classes.shared.websocket_manager import WebSocketManager

logger = logging.getLogger(__name__)

RANGE_HOURS = {"15m": 0.25, "1h": 1.0, "6h": 6.0, "24h": 24.0}
MAX_LOG_LINES = 500
MAX_TEXT_FILE_BYTES = 512 * 1024
MAX_UPLOAD_BYTES = 25 * 1024 * 1024
BINARY_SUFFIXES = {
    ".jar", ".zip", ".gz", ".tar", ".rar", ".7z", ".png", ".jpg", ".jpeg", ".gif",
    ".webp", ".ico", ".class", ".dll", ".so", ".exe", ".bin", ".sqlite", ".db",
}
TELEMETRY_CACHE: dict[str, tuple[float, dict]] = {}
BACKUP_SUMMARY_CACHE: dict[str, tuple[float, dict]] = {}
TAG_RE = re.compile(r"<[^>]+>")
BR_RE = re.compile(r"<br\s*/?>", re.IGNORECASE)
LOG_TS_RE = re.compile(r"^\[(\d{2}):(\d{2}):(\d{2})(?:\s+[A-Z]+)?\]")
WORLD_ACTION_LIMIT_BYTES = 8 * 1024 * 1024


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

    async def _telemetry(self, server_id: str) -> dict:
        now = time.monotonic()
        cached = TELEMETRY_CACHE.get(server_id)
        if cached and now - cached[0] < (2.0 if cached[1].get("available") else 3.0):
            return dict(cached[1])
        provider = get_bridge_provider()
        # A configured-but-unreachable bridge is reported by the health check;
        # skip the telemetry request entirely while it is known unavailable.
        try:
            status = await provider.status(server_id)
        except Exception:
            status = {"available": False, "reason": "Paper telemetry bridge not available"}
        if not status.get("available"):
            result = {
                "available": False,
                "reason": status.get("reason") or "Paper telemetry bridge not available",
            }
        else:
            getter = getattr(provider, "telemetry", None)
            if getter is None:
                result = {"available": False, "reason": "Paper telemetry bridge not configured"}
            else:
                try:
                    raw = await getter(server_id)
                    result = raw if isinstance(raw, dict) else {"available": False, "reason": "Paper telemetry unavailable"}
                except Exception as exc:
                    logger.debug("Mallard telemetry failed: %s", exc)
                    result = {"available": False, "reason": "Paper telemetry unavailable"}
        TELEMETRY_CACHE[server_id] = (now, result)
        return dict(result)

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

    def _can_create_server(self, auth_data) -> bool:
        if not auth_data:
            return False
        try:
            return bool(EnumPermissionsCrafty.SERVER_CREATION in (auth_data[1] or []))
        except Exception:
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
        cache = get_live_cache(self.controller, self.controller.project_root)
        if not live_running:
            if cache.get(server_id) is not None:
                cache.invalidate(server_id)
            if db_stats:
                # Never report a stopped process as online just because the
                # 30-second statistics snapshot has not been written yet.
                if db_stats.get("running"):
                    db_stats["running"] = False
                    db_stats["online"] = 0
                    db_stats["max"] = 0
                    db_stats["players"] = "[]"
                    db_stats["cpu"] = 0
                db_stats["_source"] = "database"
                return db_stats
            return {}
        cache.touch(server_id)
        live = cache.get(server_id)
        if isinstance(live, dict) and live.get("running"):
            live = dict(live)
            live["crashed"] = bool(db_stats.get("crashed")) and not live_running
            live["_source"] = "live"
            if not live.get("mem_raw"):
                live["mem_raw"] = _parse_mem_bytes(live.get("mem"))
            return live
        # The shared background cache has not produced its first sample yet
        # (for example immediately after server start or backend boot). Serve
        # Crafty's last database snapshot or an honest running/empty pending
        # snapshot right away; the client refetches once the background sample
        # lands, so request handlers never block for process CPU sampling.
        if db_stats:
            data = dict(db_stats)
            was_running = bool(db_stats.get("running"))
            data["running"] = True
            data["crashed"] = False
            if not was_running:
                data["online"] = 0
                data["max"] = 0
                data["players"] = "[]"
                data["cpu"] = 0
            data["created"] = db_stats.get("created") or datetime.now()
            data["_source"] = "database"
            data["_live_pending"] = True
            return data
        return {
            "id": server_id,
            "running": True,
            "crashed": False,
            "online": 0,
            "max": 0,
            "players": "[]",
            "cpu": 0,
            "mem": 0,
            "mem_raw": 0,
            "mem_percent": 0,
            "version": None,
            "desc": None,
            "started": None,
            "world_name": None,
            "created": datetime.now(),
            "_source": "database",
            "_live_pending": True,
        }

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
                "source": None,
                "live_pending": False,
            }
        sampled = stats.get("created")
        source = stats.get("_source") or ("database" if sampled is not None else None)
        stale = True
        if sampled is not None:
            try:
                age = (datetime.now() - sampled).total_seconds()
                stale = age > (45 if source == "live" else 120)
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
            "source": source,
            "live_pending": bool(stats.get("_live_pending")),
        }

    def _server_row(self, auth_data, server: dict, with_perms=True, stats: dict | None = None) -> dict:
        server_id = str(server["server_id"])
        stats = stats if stats is not None else self._stats_payload(self._stats_for(server_id))
        row = {
            "id": server_id,
            "name": str(server.get("server_name") or "Server"),
            "type": str(server.get("type") or "unknown"),
            "running": stats["running"],
            "crashed": stats["crashed"],
            "available": stats["available"],
            "online": stats["online"],
            "max": stats["max"],
            "version": stats["version"],
            "description": stats["description"],
            "world_name": stats.get("world_name"),
            "sampled_at": stats["sampled_at"],
            "stale": stats["stale"] if stats["available"] else True,
            "source": stats.get("source"),
        }
        if with_perms:
            row["permissions"] = self._server_perms(auth_data, server_id)
        return row

    def _server_data(self, auth_data, server_id: str) -> dict:
        try:
            row = self.controller.servers.get_server_data_by_id(server_id)
            if isinstance(row, dict) and row:
                return row
        except Exception:
            pass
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
            raw_excluded = cfg_dict.get("excluded_dirs")
            if isinstance(raw_excluded, list):
                excluded_list = [str(x) for x in raw_excluded if str(x).strip()]
            elif isinstance(raw_excluded, str) and raw_excluded.strip():
                excluded_list = [x.strip() for x in raw_excluded.split(",") if x.strip()]
            else:
                excluded_list = []
            in_progress = False
            try:
                srv_obj = self.controller.servers.get_server_obj_optional(server_id)
                if srv_obj is not None:
                    in_progress = bool(srv_obj.check_backup_by_id(backup_id))
            except Exception:
                in_progress = False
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
                    "in_progress": in_progress,
                    "before": str(cfg_dict.get("before") or ""),
                    "after": str(cfg_dict.get("after") or ""),
                    "excluded_dirs": excluded_list,
                    "files": files,
                }
            )
        return records

    def _invalidate_backup_summary(self, server_id: str | None = None) -> None:
        if server_id is None:
            BACKUP_SUMMARY_CACHE.clear()
        else:
            BACKUP_SUMMARY_CACHE.pop(str(server_id), None)

    def _backup_summary(self, server_id: str) -> dict:
        cache_key = str(server_id)
        now = time.monotonic()
        cached = BACKUP_SUMMARY_CACHE.get(cache_key)
        if cached and now - cached[0] < 2.0:
            return cached[1]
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
        result = {"latest_success": latest_success, "configured": pending[:10]}
        BACKUP_SUMMARY_CACHE[cache_key] = (now, result)
        return result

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
        get_collector(self.controller, self.helper, self.controller.project_root)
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
                    "can_create_server": self._can_create_server(auth_data),
                },
            },
        )


class MallardAppUpdateStatusHandler(MallardApiHandler):
    """Signed self-update status for the Windows portable Mallard app."""

    def get(self):
        auth_data = self.authenticate_user()
        if not auth_data:
            return
        if not self.require_superuser(auth_data):
            return
        manager = get_update_manager()
        manager.start_background()
        self.finish_json(200, {"status": "ok", "data": manager.status()})


class MallardAppUpdateCheckHandler(MallardApiHandler):
    """Manually check the repository's latest stable GitHub release."""

    async def post(self):
        auth_data = self.authenticate_user()
        if not auth_data:
            return
        if not self.require_superuser(auth_data):
            return
        if not self.require_session_auth(auth_data):
            return
        manager = get_update_manager()
        manager.start_background()
        data = await tornado.ioloop.IOLoop.current().run_in_executor(
            None, manager.check
        )
        self.finish_json(200, {"status": "ok", "data": data})


class MallardAppUpdateInstallHandler(MallardApiHandler):
    """Download, verify, stage and install the verified stable update."""

    def post(self):
        auth_data = self.authenticate_user()
        if not auth_data:
            return
        if not self.require_superuser(auth_data):
            return
        if not self.require_session_auth(auth_data):
            return
        manager = get_update_manager()
        manager.start_background()
        try:
            port = int(self.helper.get_setting("https_port", 8443) or 8443)
        except (TypeError, ValueError):
            port = 8443
        try:
            data = manager.install_async(health_port=port)
        except UpdateError as error:
            return self.finish_json(
                409,
                {
                    "status": "error",
                    "error": "UPDATE_FAILED",
                    "error_data": str(error),
                },
            )
        self.finish_json(200, {"status": "ok", "data": data})


class MallardServersOverviewHandler(MallardApiHandler):
    """Compact cards for the dedicated Servers overview page."""

    async def get(self):
        auth_data = self.authenticate_user()
        if not auth_data:
            return
        servers = list(auth_data[0] or [])
        get_collector(self.controller, self.helper, self.controller.project_root)
        rows = []
        for server in servers:
            server_id = str(server["server_id"])
            stats = self._stats_payload(self._stats_for(server_id))
            try:
                backup = self._backup_summary(server_id).get("latest_success")
            except Exception:
                backup = None
            try:
                telemetry = await self._telemetry(server_id)
            except Exception:
                telemetry = {"available": False, "reason": "Paper telemetry unavailable"}
            row = self._server_row(auth_data, server, with_perms=True, stats=stats)
            row["players"] = stats.get("players") or []
            row["active_alerts"] = get_active_alerts(
                self.controller.project_root, server_id
            )
            row["latest_backup"] = backup
            row["telemetry"] = telemetry
            rows.append(row)
        rows.sort(key=lambda item: (not bool(item.get("running")), str(item.get("name") or "").lower()))
        self.finish_json(
            200,
            {
                "status": "ok",
                "data": {
                    "servers": rows,
                    "can_create_server": self._can_create_server(auth_data),
                },
            },
        )


class MallardServerOptionsHandler(MallardApiHandler):
    """Creation options for the native Create server flow."""

    def get(self):
        auth_data = self.authenticate_user()
        if not auth_data:
            return
        if not self._can_create_server(auth_data):
            return self.finish_json(
                403,
                {
                    "status": "error",
                    "error": "NOT_AUTHORIZED",
                    "error_data": "Creating servers requires Crafty's Create servers permission",
                },
            )
        data = {}
        try:
            data = self.controller.big_bucket.get_bucket_data() or {}
        except Exception as exc:
            logger.debug("Mallard server option bucket read failed: %s", exc)
            data = {}
        if not isinstance(data, dict):
            data = {}
        categories = []
        for cat_id, cat in data.items():
            if not isinstance(cat, dict):
                continue
            types = []
            for type_id, type_data in (cat.get("types") or {}).items():
                if not isinstance(type_data, dict):
                    continue
                versions = [str(v) for v in (type_data.get("versions") or {}).keys()]
                if not versions:
                    continue
                types.append({"id": str(type_id), "versions": versions, "count": len(versions)})
            categories.append(
                {
                    "id": str(cat_id),
                    "label": str(
                        cat.get("friendly_name")
                        or self.CATEGORY_LABELS.get(str(cat_id))
                        or str(cat_id).replace("_", " ").title()
                    ),
                    "types": types,
                }
            )
        cache_last_refreshed = None
        try:
            cache_path = self.helper.big_bucket_minecraft_cache
            with open(cache_path, "r", encoding="utf-8") as cache_file:
                cache_last_refreshed = str(json.load(cache_file).get("last_refreshed") or "") or None
        except Exception:
            cache_last_refreshed = None
        imports = []
        try:
            upload_dir = Path(self.controller.project_root) / "import" / "upload"
            if upload_dir.is_dir():
                for entry in sorted(upload_dir.iterdir(), key=lambda p: p.name.lower()):
                    if entry.is_file() and entry.suffix.lower() == ".zip":
                        stat = entry.stat()
                        imports.append(
                            {
                                "name": entry.name,
                                "size_bytes": int(stat.st_size),
                                "modified_at": _iso(datetime.fromtimestamp(stat.st_mtime)),
                            }
                        )
        except Exception:
            imports = []
        roles = []
        if self.is_superuser(auth_data):
            try:
                for role in self.controller.roles.get_all_roles():
                    roles.append({"id": int(role.role_id), "name": str(role.role_name)})
            except Exception:
                roles = []
        self.finish_json(
            200,
            {
                "status": "ok",
                "data": {
                    "can_create": True,
                    "platforms": [
                        {"id": "minecraft_java", "label": "Minecraft Java", "monitoring_type": "minecraft_java", "default_port": 25565, "modes": ["download", "import"]},
                        {"id": "minecraft_bedrock", "label": "Minecraft Bedrock", "monitoring_type": "minecraft_bedrock", "default_port": 19132, "modes": ["download", "import"]},
                        {"id": "hytale", "label": "Hytale", "monitoring_type": "hytale", "default_port": 5520, "modes": ["download", "import"]},
                        {"id": "steam_cmd", "label": "SteamCMD", "monitoring_type": "steam_cmd", "default_port": 25565, "modes": ["download"]},
                        {"id": "custom", "label": "Custom process", "monitoring_type": "none", "default_port": 0, "modes": ["raw", "import"]},
                    ],
                    "minecraft_java": {
                        "categories": categories,
                        "cache_available": bool(categories),
                        "cache_last_refreshed": cache_last_refreshed,
                    },
                    "roles": roles,
                    "imports": imports,
                    "defaults": {
                        "host": "127.0.0.1",
                        "mem_min": 1,
                        "mem_max": 2,
                        "ports": {
                            "minecraft_java": 25565,
                            "minecraft_bedrock": 19132,
                            "hytale": 5520,
                            "steam_cmd": 25565,
                            "custom": 0,
                        },
                    },
                },
            },
        )

    CATEGORY_LABELS = {
        "mc_java_servers": "Minecraft servers",
        "mc_java_proxies": "Minecraft proxies",
    }


class MallardLogoutHandler(MallardApiHandler):
    def post(self):
        self.clear_cookie("token")
        self.finish_json(200, {"status": "ok"})


class MallardOverviewHandler(MallardApiHandler):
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
        range_key = self.get_query_argument("range", "1h")
        if range_key not in RANGE_HOURS:
            range_key = "1h"
        perms = self._server_perms(auth_data, server_id)
        stats = self._stats_payload(self._stats_for(server_id))
        logs = self._read_logs(auth_data, server_id, 60)
        telemetry = await self._telemetry(server_id)
        self.finish_json(
            200,
            {
                "status": "ok",
                "data": {
                    "server": self._server_row(auth_data, server, with_perms=False, stats=stats),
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
                    "active_alerts": get_active_alerts(
                        self.controller.project_root, server_id
                    ),
                    "telemetry": telemetry,
                },
            },
        )


class MallardTelemetryHandler(MallardApiHandler):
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
                404,
                {"status": "error", "error": "SERVER_NOT_FOUND", "error_data": "Server not found"},
            )
        telemetry = await self._telemetry(server_id)
        stats = self._stats_payload(self._stats_for(server_id))
        self.finish_json(
            200,
            {
                "status": "ok",
                "data": {
                    "server": self._server_row(auth_data, server, with_perms=False, stats=stats),
                    "permissions": self._server_perms(auth_data, server_id),
                    "telemetry": telemetry,
                    "sampled_at": _iso(datetime.now()),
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
        # Read raw query args (already URL-decoded by Tornado) instead of the
        # HTML-sanitizing BaseHandler helper, which trims trailing spaces and
        # would shift the completion cursor out of the current argument.
        raw_args = self.request.query_arguments

        def _raw_arg(name: str, default: str = "") -> str:
            values = raw_args.get(name)
            if not values:
                return default
            return values[-1].decode("utf-8", errors="replace")

        line = _raw_arg("line")[:512]
        try:
            cursor = int(_raw_arg("cursor", str(len(line))))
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
        try:
            cache = get_live_cache(self.controller, self.controller.project_root)
            if action == "stop_server":
                cache.invalidate(server_id)
            else:
                cache.touch(server_id)
        except Exception:
            pass
        self.finish_json(200, {"status": "ok", "data": {"queued": True, "action": action}})


class MallardBackupsHandler(MallardApiHandler):
    def post(self, server_id: str):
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
            payload = orjson.loads(self.request.body or b"{}")
        except Exception:
            payload = None
        fields, err = MallardBackupCreateMixin._validated_backup_policy_fields(self, payload)
        if fields is None:
            return self.finish_json(
                400, {"status": "error", "error": "INVALID_BACKUP_POLICY", "error_data": err}
            )
        try:
            existing = self._backup_records(server_id)
        except Exception:
            existing = []
        if any(
            str(r.get("name") or "").strip().lower() == fields["backup_name"].lower()
            for r in existing
        ):
            return self.finish_json(
                409,
                {
                    "status": "error",
                    "error": "BACKUP_NAME_EXISTS",
                    "error_data": "A backup policy with that name already exists for this server",
                },
            )
        data = dict(fields)
        data["server_id"] = server_id
        data["backup_location"] = os.path.join(self.helper.backup_path, server_id)
        try:
            backup_id = str(self.controller.management.add_backup_config(data))
        except Exception as exc:
            logger.warning("Mallard backup policy create failed: %s", exc)
            return self.finish_json(
                500,
                {
                    "status": "error",
                    "error": "CREATE_FAILED",
                    "error_data": "Crafty could not create the backup policy",
                },
            )
        self._invalidate_backup_summary(server_id)
        self.controller.management.add_to_audit_log(
            auth_data[4]["user_id"],
            f"Created backup policy '{fields['backup_name']}' ({fields['backup_type']}) via Mallard",
            server_id=server_id,
            source_ip=self.get_remote_ip(),
        )
        self.finish_json(
            200,
            {
                "status": "ok",
                "data": {
                    "created": backup_id,
                    "id": backup_id,
                    "policies": self._backup_records(server_id),
                },
            },
        )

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


class MallardBackupCreateMixin(MallardApiHandler):
    def _validated_backup_policy_fields(self, payload) -> tuple[dict | None, str]:
        if not isinstance(payload, dict):
            return None, "Request body must be a JSON object"
        allowed = {
            "backup_name",
            "max_backups",
            "compress",
            "shutdown",
            "before",
            "after",
            "backup_type",
            "excluded_dirs",
        }
        unknown = sorted(set(payload.keys()) - allowed)
        if unknown:
            return None, f"Unknown field(s): {', '.join(unknown)}"
        name = payload.get("backup_name")
        if not isinstance(name, str):
            return None, "Backup policy name is required"
        name = name.strip()
        if not (3 <= len(name) <= 64):
            return None, "Backup policy name must be 3-64 characters"
        if any(ord(ch) < 32 for ch in name):
            return None, "Backup policy name cannot contain control characters"
        backup_type = payload.get("backup_type", "zip_vault")
        if backup_type not in ("zip_vault", "snapshot"):
            return None, "Backup type must be zip_vault or snapshot"
        max_backups = payload.get("max_backups", 0)
        if isinstance(max_backups, bool) or not isinstance(max_backups, int):
            return None, "Max backups must be a whole number"
        if max_backups < 0 or max_backups > 10000:
            return None, "Max backups must be between 0 and 10000"
        compress = payload.get("compress", False)
        shutdown = payload.get("shutdown", False)
        if not isinstance(compress, bool) or not isinstance(shutdown, bool):
            return None, "Compress and shutdown must be true or false"
        before = payload.get("before", "")
        after = payload.get("after", "")
        if not isinstance(before, str) or not isinstance(after, str):
            return None, "Before/after commands must be text"
        if len(before) > 512 or len(after) > 512:
            return None, "Before/after commands must be at most 512 characters"
        for label, value in (("before", before), ("after", after)):
            value = value.strip()
            if any(ord(ch) < 32 for ch in value):
                return None, f"{label.capitalize()} command must be a single line"
        excluded = payload.get("excluded_dirs", [])
        if not isinstance(excluded, list) or len(excluded) > 30:
            return None, "Excluded directories must be a list of at most 30 paths"
        clean_excluded: list[str] = []
        for item in excluded:
            if not isinstance(item, str) or not item.strip() or len(item) > 128:
                return None, "Each excluded directory must be a path up to 128 characters"
            entry = item.strip().replace("\\", "/")
            if any(ord(ch) < 32 for ch in entry):
                return None, "Excluded directories cannot contain control characters"
            if entry.startswith("/") or re.match(r"^[A-Za-z]:", entry):
                return None, "Excluded directories must be relative to the server directory"
            parts = [p for p in entry.split("/") if p]
            if ".." in parts:
                return None, "Excluded directories cannot contain '..'"
            if entry not in clean_excluded:
                clean_excluded.append(entry)
        return (
            {
                "backup_name": name,
                "backup_type": backup_type,
                "max_backups": max_backups,
                "compress": compress,
                "shutdown": shutdown,
                "before": before.strip(),
                "after": after.strip(),
                "excluded_dirs": clean_excluded,
            },
            "",
        )


class MallardBackupPolicyHandler(MallardBackupCreateMixin):
    def delete(self, server_id: str, backup_id: str):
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
                404,
                {
                    "status": "error",
                    "error": "BACKUP_POLICY_NOT_FOUND",
                    "error_data": "Backup policy not found for this server",
                },
            )
        if record.get("default"):
            return self.finish_json(
                405,
                {
                    "status": "error",
                    "error": "DEFAULT_POLICY",
                    "error_data": "The default backup policy cannot be deleted; edit it instead.",
                },
            )
        svr = self.controller.servers.get_server_obj_optional(server_id)
        if svr is not None:
            try:
                if svr.check_backup_by_id(backup_id):
                    return self.finish_json(
                        409,
                        {
                            "status": "error",
                            "error": "BACKUP_IN_PROGRESS",
                            "error_data": "A backup is running for this policy; wait for it to finish before deleting.",
                        },
                    )
            except Exception:
                pass
        self.controller.management.add_to_audit_log(
            auth_data[4]["user_id"],
            f"Deleted backup policy '{record['name']}' ({backup_id}) via Mallard",
            server_id=server_id,
            source_ip=self.get_remote_ip(),
        )
        self.controller.management.delete_backup_config(backup_id)
        self._invalidate_backup_summary(server_id)
        self.finish_json(200, {"status": "ok", "data": {"deleted": backup_id}})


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
        self._invalidate_backup_summary(server_id)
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
        self._invalidate_backup_summary(server_id)
        self.finish_json(
            200, {"status": "ok", "data": {"queued": True, "filename": filename}}
        )


class MallardPlayersHandler(MallardApiHandler):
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
        whitelist: list[dict] = []
        ip_bans: list[dict] = []
        whitelist_enabled: bool | None = None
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
            try:
                wl_path = os.path.join(server["path"], "whitelist.json")
                if os.path.isfile(wl_path):
                    with open(wl_path, "r", encoding="utf-8") as handle:
                        raw_wl = json.load(handle)
                    if isinstance(raw_wl, list):
                        for entry in raw_wl[:500]:
                            if isinstance(entry, dict) and entry.get("name"):
                                whitelist.append(
                                    {
                                        "name": str(entry.get("name"))[:32],
                                        "uuid": str(entry.get("uuid") or "")[:64] or None,
                                    }
                                )
                            elif isinstance(entry, str) and entry.strip():
                                whitelist.append({"name": entry.strip()[:32], "uuid": None})
            except Exception as exc:
                logger.debug("Mallard whitelist.json read failed: %s", exc)
            try:
                ipb_path = os.path.join(server["path"], "banned-ips.json")
                if os.path.isfile(ipb_path):
                    with open(ipb_path, "r", encoding="utf-8") as handle:
                        raw_ipb = json.load(handle)
                    if isinstance(raw_ipb, list):
                        for entry in raw_ipb[:200]:
                            if isinstance(entry, dict) and entry.get("ip"):
                                ip_bans.append(
                                    {
                                        "ip": str(entry.get("ip"))[:64],
                                        "reason": str(entry.get("reason") or "")[:160],
                                        "source": str(entry.get("source") or "")[:64],
                                        "created": str(entry.get("created") or "")[:64] or None,
                                        "expires": str(entry.get("expires") or "")[:64] or None,
                                    }
                                )
            except Exception as exc:
                logger.debug("Mallard banned-ips.json read failed: %s", exc)
            try:
                props_path = os.path.join(server["path"], "server.properties")
                if os.path.isfile(props_path):
                    with open(props_path, "r", encoding="utf-8", errors="replace") as handle:
                        for line in handle:
                            if line.strip().startswith("white-list="):
                                whitelist_enabled = line.split("=", 1)[1].strip().lower() == "true"
                                break
            except Exception:
                whitelist_enabled = None
        # Record player sessions from the real server log and compute profiles
        # (skin metadata is rendered client-side; playtime/activity come only
        # from observed join/leave log lines and retained sessions).
        project_root = self.controller.project_root
        running_now = bool(stats["running"])
        cache_entries: dict = {}
        cache_path = (
            Path(project_root)
            / "app"
            / "config"
            / "db"
            / "servers"
            / server_id
            / "players_cache.json"
        )
        try:
            with open(cache_path, "r", encoding="utf-8") as handle:
                raw_cache = json.load(handle)
            if isinstance(raw_cache, dict):
                cache_entries = raw_cache
        except Exception:
            cache_entries = {}
        for entry in banned:
            cache_entries.setdefault(entry["name"], {})
        log_path = None
        try:
            log_path = str(
                self.helper.resolve_log_path(
                    Path(server["path"], server.get("log_path") or "logs/latest.log")
                )
            )
        except Exception:
            log_path = None
        try:
            sync_player_sessions(project_root, server_id, log_path, running_now)
        except Exception as exc:
            logger.debug("Mallard player session sync failed: %s", exc)
        online_names = [
            str(p.get("name") or "") for p in stats.get("players", []) if p.get("name")
        ]
        try:
            profiles = get_player_profiles(
                project_root, server_id, online_names, cache_entries
            )
        except Exception as exc:
            logger.debug("Mallard player profiles failed: %s", exc)
            profiles = []
        ops_lower = {o.lower() for o in ops}
        banned_lower = {b["name"].lower() for b in banned}
        telemetry = await self._telemetry(server_id)
        ping_by_name: dict[str, int] = {}
        if telemetry.get("available"):
            for entry in telemetry.get("players") or []:
                if isinstance(entry, dict) and entry.get("name"):
                    ping_by_name[str(entry["name"]).lower()] = entry.get("ping_ms")
        for profile in profiles:
            name_lower = str(profile.get("name") or "").lower()
            profile["op"] = name_lower in ops_lower
            profile["banned"] = name_lower in banned_lower
            profile["ping_ms"] = (
                ping_by_name.get(name_lower) if bool(profile.get("online")) else None
            )
        monitor_config = load_monitoring_config(project_root)
        oldest_session = None
        for profile in profiles:
            for session in profile.get("sessions", []):
                joined = session.get("joined")
                if joined and (oldest_session is None or joined < oldest_session):
                    oldest_session = joined
        self.finish_json(
            200,
            {
                "status": "ok",
                "data": {
                    "server": self._server_row(auth_data, server, with_perms=False, stats=stats),
                    "permissions": perms,
                    "stats": stats,
                    "online": stats["players"],
                    "banned": banned,
                    "ops": ops,
                    "whitelist": whitelist,
                    "ip_bans": ip_bans,
                    "whitelist_enabled": whitelist_enabled,
                    "profiles": profiles,
                    "tracking": {
                        "retention_days": int(monitor_config["retention_days"]),
                        "oldest_session": oldest_session,
                    },
                    "telemetry_available": bool(telemetry.get("available")),
                },
            },
        )


class MallardPlayersActionHandler(MallardApiHandler):
    PLAYER_RE = re.compile(r"^[A-Za-z0-9_]{3,16}$")
    WHITELIST_RE = re.compile(r"^[A-Za-z0-9_]{1,16}$")
    ACTIONS = {
        "kick",
        "ban",
        "pardon",
        "op",
        "deop",
        "whitelist_add",
        "whitelist_remove",
        "whitelist_on",
        "whitelist_off",
        "whitelist_reload",
        "ban_ip",
        "pardon_ip",
    }
    PLAYER_ACTIONS = {"kick", "ban", "pardon", "op", "deop", "whitelist_add", "whitelist_remove"}
    IP_ACTIONS = {"ban_ip", "pardon_ip"}
    SWITCH_ACTIONS = {"whitelist_on", "whitelist_off", "whitelist_reload"}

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
        ip_value = payload.get("ip")
        reason = payload.get("reason") or ""
        if action not in self.ACTIONS:
            return self.finish_json(
                400,
                {
                    "status": "error",
                    "error": "UNKNOWN_ACTION",
                    "error_data": "Unknown player action; use kick, ban, pardon, op, deop, whitelist_add, whitelist_remove, whitelist_on, whitelist_off, whitelist_reload, ban_ip or pardon_ip",
                },
            )
        target_label = ""
        if action in self.PLAYER_ACTIONS:
            regex = self.WHITELIST_RE if action.startswith("whitelist_") else self.PLAYER_RE
            if not isinstance(player, str) or not regex.match(player):
                return self.finish_json(
                    400,
                    {
                        "status": "error",
                        "error": "INVALID_PLAYER",
                        "error_data": "Player names must be 1-16 letters, numbers or underscores (3-16 for moderation actions)",
                    },
                )
            target_label = player
        elif action in self.IP_ACTIONS:
            if not isinstance(ip_value, str):
                return self.finish_json(
                    400,
                    {"status": "error", "error": "INVALID_IP", "error_data": "Enter a valid IPv4 or IPv6 address"},
                )
            try:
                ip_value = str(ipaddress.ip_address(ip_value.strip()))
            except ValueError:
                return self.finish_json(
                    400,
                    {"status": "error", "error": "INVALID_IP", "error_data": "Enter a valid IPv4 or IPv6 address"},
                )
            target_label = ip_value
        if not isinstance(reason, str):
            reason = ""
        reason = re.sub(r"[\x00-\x1f\x7f]+", " ", reason).strip()[:120]
        if action in ("kick", "ban"):
            command = f"{action} {player}" + (f" {reason}" if reason else "")
        elif action == "pardon":
            command = f"pardon {player}"
        elif action == "op":
            command = f"op {player}"
        elif action == "deop":
            command = f"deop {player}"
        elif action == "whitelist_add":
            command = f"whitelist add {player}"
        elif action == "whitelist_remove":
            command = f"whitelist remove {player}"
        elif action == "whitelist_on":
            command = "whitelist on"
        elif action == "whitelist_off":
            command = "whitelist off"
        elif action == "whitelist_reload":
            command = "whitelist reload"
        elif action == "ban_ip":
            command = f"ban-ip {ip_value}" + (f" {reason}" if reason else "")
        else:
            command = f"pardon-ip {ip_value}"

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
                    "error_data": "Server is offline; the action command was not sent",
                },
            )
        self.controller.management.add_to_audit_log(
            auth_data[4]["user_id"],
            f"Queued player action '{action}'"
            + (f" for {target_label}" if target_label else "")
            + " via Mallard",
            server_id=server_id,
            source_ip=self.get_remote_ip(),
        )
        try:
            sent = svr.send_command(command)
        except Exception:
            sent = False
        if not sent:
            return self.finish_json(
                409, {"status": "error", "error": "SERVER_OFFLINE", "error_data": "Server is offline; the action command was not sent"}
            )
        data: dict = {"accepted": True, "action": action}
        if action in self.PLAYER_ACTIONS:
            data["player"] = player
        elif action in self.IP_ACTIONS:
            data["ip"] = ip_value
        self.finish_json(200, {"status": "ok", "data": data})


class MallardFilesMixin(MallardApiHandler):
    """Shared safe path helpers for the server file manager."""

    NAME_RE = re.compile(r"^[^/\\\x00-\x1f<>:\"|?*]{1,160}$")

    def _files_auth(self, server_id: str):
        auth_data = self.authenticate_user()
        if not auth_data:
            return None, None
        if not self._require_server(auth_data, server_id):
            return None, None
        perms = self._server_perms(auth_data, server_id)
        if not perms.get("files"):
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
            return None, None
        try:
            server = self._server_data(auth_data, server_id)
        except KeyError:
            self.finish_json(
                404, {"status": "error", "error": "SERVER_NOT_FOUND", "error_data": "Server not found"}
            )
            return None, None
        return auth_data, Path(server["path"]).resolve()

    def _safe_path(self, root: Path, rel: t.Any, allow_root: bool = False) -> tuple[Path, str]:
        if not isinstance(rel, str):
            raise ValueError("Path must be text")
        text = rel.replace("\\", "/").strip()
        if "\x00" in text or text.startswith("/") or re.match(r"^[A-Za-z]:", text):
            raise ValueError("Invalid path")
        parts = [part for part in text.split("/") if part not in ("", ".")]
        if any(part == ".." for part in parts):
            raise ValueError("Path traversal is not allowed")
        target = (root.joinpath(*parts) if parts else root).resolve()
        if target != root and root not in target.parents:
            raise ValueError("Path escapes the server directory")
        normalized = "/".join(parts)
        if not allow_root and target == root:
            raise ValueError("Choose a file or folder inside the server directory")
        return target, normalized

    def _entry(self, root: Path, path: Path) -> dict:
        stat = path.stat()
        is_dir = path.is_dir()
        suffix = path.suffix.lower()
        size = 0 if is_dir else int(stat.st_size)
        return {
            "name": path.name,
            "path": path.relative_to(root).as_posix(),
            "type": "dir" if is_dir else "file",
            "size_bytes": size,
            "modified_at": datetime.fromtimestamp(stat.st_mtime).isoformat(),
            "editable_hint": (not is_dir) and size <= MAX_TEXT_FILE_BYTES and suffix not in BINARY_SUFFIXES,
        }

    def _audit(self, auth_data, server_id: str, message: str):
        self.controller.management.add_to_audit_log(
            auth_data[4]["user_id"], message, server_id=server_id, source_ip=self.get_remote_ip()
        )


class MallardFilesListHandler(MallardFilesMixin):
    def get(self, server_id: str):
        auth_data, root = self._files_auth(server_id)
        if auth_data is None:
            return
        rel = self.get_query_argument("path", "")
        try:
            target, normalized = self._safe_path(root, rel, allow_root=True)
        except ValueError as exc:
            return self.finish_json(400, {"status": "error", "error": "INVALID_PATH", "error_data": str(exc)})
        if not target.exists() or not target.is_dir():
            return self.finish_json(404, {"status": "error", "error": "NOT_FOUND", "error_data": "Folder not found"})
        entries = []
        try:
            for child in os.scandir(target):
                try:
                    resolved = Path(child.path).resolve()
                    if resolved != root and root not in resolved.parents:
                        continue
                    entries.append(self._entry(root, Path(child.path)))
                except OSError:
                    continue
        except OSError as exc:
            return self.finish_json(403, {"status": "error", "error": "READ_FAILED", "error_data": str(exc)})
        entries.sort(key=lambda e: (0 if e["type"] == "dir" else 1, e["name"].lower()))
        parent = None
        if normalized:
            parent = "/".join(normalized.split("/")[:-1])
        self.finish_json(
            200,
            {
                "status": "ok",
                "data": {
                    "path": normalized,
                    "parent": parent,
                    "entries": entries[:2000],
                    "truncated": len(entries) > 2000,
                    "limits": {"text_bytes": MAX_TEXT_FILE_BYTES, "upload_bytes": MAX_UPLOAD_BYTES},
                },
            },
        )


class MallardFileContentHandler(MallardFilesMixin):
    def get(self, server_id: str):
        auth_data, root = self._files_auth(server_id)
        if auth_data is None:
            return
        try:
            target, normalized = self._safe_path(root, self.get_query_argument("path", ""))
        except ValueError as exc:
            return self.finish_json(400, {"status": "error", "error": "INVALID_PATH", "error_data": str(exc)})
        if not target.is_file():
            return self.finish_json(404, {"status": "error", "error": "NOT_FOUND", "error_data": "File not found"})
        stat = target.stat()
        if target.suffix.lower() in BINARY_SUFFIXES:
            return self.finish_json(
                415, {"status": "error", "error": "BINARY_FILE", "error_data": "Binary files cannot be edited as text"}
            )
        if stat.st_size > MAX_TEXT_FILE_BYTES:
            return self.finish_json(
                413,
                {"status": "error", "error": "FILE_TOO_LARGE", "error_data": f"Text editing is limited to {MAX_TEXT_FILE_BYTES // 1024} KB"},
            )
        try:
            raw = target.read_bytes()
        except OSError as exc:
            return self.finish_json(403, {"status": "error", "error": "READ_FAILED", "error_data": str(exc)})
        if b"\x00" in raw[:4096]:
            return self.finish_json(
                415, {"status": "error", "error": "BINARY_FILE", "error_data": "Binary files cannot be edited as text"}
            )
        try:
            contents = raw.decode("utf-8")
        except UnicodeDecodeError:
            return self.finish_json(
                415, {"status": "error", "error": "BINARY_FILE", "error_data": "File is not valid UTF-8 text"}
            )
        self.finish_json(
            200,
            {
                "status": "ok",
                "data": {
                    "path": normalized,
                    "contents": contents,
                    "size_bytes": stat.st_size,
                    "modified_at": datetime.fromtimestamp(stat.st_mtime).isoformat(),
                },
            },
        )


class MallardFileSaveHandler(MallardFilesMixin):
    def post(self, server_id: str):
        auth_data, root = self._files_auth(server_id)
        if auth_data is None:
            return
        try:
            payload = orjson.loads(self.request.body or b"{}")
        except Exception:
            return self.finish_json(400, {"status": "error", "error": "INVALID_JSON", "error_data": "Request body must be JSON"})
        if not isinstance(payload, dict):
            return self.finish_json(400, {"status": "error", "error": "INVALID_JSON", "error_data": "Request body must be JSON"})
        contents = payload.get("contents")
        if not isinstance(contents, str):
            return self.finish_json(400, {"status": "error", "error": "INVALID_CONTENTS", "error_data": "File contents must be text"})
        try:
            target, normalized = self._safe_path(root, payload.get("path"))
        except ValueError as exc:
            return self.finish_json(400, {"status": "error", "error": "INVALID_PATH", "error_data": str(exc)})
        if target.is_dir():
            return self.finish_json(400, {"status": "error", "error": "IS_DIRECTORY", "error_data": "Cannot save text over a folder"})
        if not target.parent.exists() or not target.parent.is_dir():
            return self.finish_json(404, {"status": "error", "error": "PARENT_NOT_FOUND", "error_data": "Parent folder not found"})
        raw = contents.encode("utf-8")
        if len(raw) > MAX_TEXT_FILE_BYTES:
            return self.finish_json(413, {"status": "error", "error": "FILE_TOO_LARGE", "error_data": f"Text files are limited to {MAX_TEXT_FILE_BYTES // 1024} KB"})
        try:
            free = shutil.disk_usage(str(target.parent)).free
            if free < len(raw) + 1024 * 1024:
                return self.finish_json(507, {"status": "error", "error": "NO_SPACE", "error_data": "Not enough free disk space to save this file"})
            temp_path = target.parent / f".{target.name}.mallard.tmp"
            temp_path.write_bytes(raw)
            os.replace(temp_path, target)
        except OSError as exc:
            return self.finish_json(500, {"status": "error", "error": "WRITE_FAILED", "error_data": str(exc)})
        self._audit(auth_data, server_id, f"Saved file {normalized} via Mallard")
        self.finish_json(200, {"status": "ok", "data": {"path": normalized, "size_bytes": len(raw)}})


class MallardFileCreateHandler(MallardFilesMixin):
    def post(self, server_id: str):
        auth_data, root = self._files_auth(server_id)
        if auth_data is None:
            return
        try:
            payload = orjson.loads(self.request.body or b"{}")
        except Exception:
            payload = None
        if not isinstance(payload, dict):
            return self.finish_json(400, {"status": "error", "error": "INVALID_JSON", "error_data": "Request body must be JSON"})
        try:
            parent, parent_rel = self._safe_path(root, payload.get("parent", ""), allow_root=True)
        except ValueError as exc:
            return self.finish_json(400, {"status": "error", "error": "INVALID_PATH", "error_data": str(exc)})
        name = payload.get("name")
        if not isinstance(name, str) or not self.NAME_RE.match(name) or name in (".", ".."):
            return self.finish_json(400, {"status": "error", "error": "INVALID_NAME", "error_data": "Enter a valid file or folder name"})
        if not parent.exists() or not parent.is_dir():
            return self.finish_json(404, {"status": "error", "error": "PARENT_NOT_FOUND", "error_data": "Parent folder not found"})
        target = (parent / name).resolve()
        if root not in target.parents:
            return self.finish_json(400, {"status": "error", "error": "INVALID_PATH", "error_data": "Path escapes the server directory"})
        if target.exists():
            return self.finish_json(409, {"status": "error", "error": "ALREADY_EXISTS", "error_data": "A file or folder with that name already exists"})
        is_dir = bool(payload.get("directory"))
        try:
            if is_dir:
                target.mkdir()
            else:
                target.write_text("", encoding="utf-8")
        except OSError as exc:
            return self.finish_json(500, {"status": "error", "error": "CREATE_FAILED", "error_data": str(exc)})
        rel = target.relative_to(root).as_posix()
        self._audit(auth_data, server_id, f"Created {'folder' if is_dir else 'file'} {rel} via Mallard")
        self.finish_json(200, {"status": "ok", "data": self._entry(root, target)})


class MallardFileRenameHandler(MallardFilesMixin):
    def post(self, server_id: str):
        auth_data, root = self._files_auth(server_id)
        if auth_data is None:
            return
        try:
            payload = orjson.loads(self.request.body or b"{}")
        except Exception:
            payload = None
        if not isinstance(payload, dict):
            return self.finish_json(400, {"status": "error", "error": "INVALID_JSON", "error_data": "Request body must be JSON"})
        try:
            target, normalized = self._safe_path(root, payload.get("path"))
        except ValueError as exc:
            return self.finish_json(400, {"status": "error", "error": "INVALID_PATH", "error_data": str(exc)})
        new_name = payload.get("new_name")
        if not isinstance(new_name, str) or not self.NAME_RE.match(new_name) or new_name in (".", ".."):
            return self.finish_json(400, {"status": "error", "error": "INVALID_NAME", "error_data": "Enter a valid new name"})
        if not target.exists():
            return self.finish_json(404, {"status": "error", "error": "NOT_FOUND", "error_data": "File or folder not found"})
        destination = (target.parent / new_name).resolve()
        if root not in destination.parents:
            return self.finish_json(400, {"status": "error", "error": "INVALID_PATH", "error_data": "Path escapes the server directory"})
        if destination.exists():
            return self.finish_json(409, {"status": "error", "error": "ALREADY_EXISTS", "error_data": "A file or folder with that name already exists"})
        try:
            os.rename(target, destination)
        except OSError as exc:
            return self.finish_json(500, {"status": "error", "error": "RENAME_FAILED", "error_data": str(exc)})
        new_rel = destination.relative_to(root).as_posix()
        self._audit(auth_data, server_id, f"Renamed {normalized} to {new_rel} via Mallard")
        self.finish_json(200, {"status": "ok", "data": {"path": new_rel, "old_path": normalized}})


class MallardFileDeleteHandler(MallardFilesMixin):
    def post(self, server_id: str):
        auth_data, root = self._files_auth(server_id)
        if auth_data is None:
            return
        try:
            payload = orjson.loads(self.request.body or b"{}")
        except Exception:
            payload = None
        if not isinstance(payload, dict) or not isinstance(payload.get("paths"), list):
            return self.finish_json(400, {"status": "error", "error": "INVALID_JSON", "error_data": "Request body must contain paths"})
        paths = payload["paths"][:100]
        if not paths:
            return self.finish_json(400, {"status": "error", "error": "EMPTY_SELECTION", "error_data": "Choose at least one file or folder"})
        resolved = []
        for rel in paths:
            try:
                target, normalized = self._safe_path(root, rel)
            except ValueError as exc:
                return self.finish_json(400, {"status": "error", "error": "INVALID_PATH", "error_data": str(exc)})
            if not target.exists():
                return self.finish_json(404, {"status": "error", "error": "NOT_FOUND", "error_data": f"{normalized} was not found"})
            resolved.append((target, normalized))
        for target, normalized in resolved:
            try:
                if target.is_dir():
                    shutil.rmtree(target)
                else:
                    target.unlink()
            except OSError as exc:
                return self.finish_json(500, {"status": "error", "error": "DELETE_FAILED", "error_data": f"{normalized}: {exc}"})
            self._audit(auth_data, server_id, f"Deleted {normalized} via Mallard")
        self.finish_json(200, {"status": "ok", "data": {"deleted": [n for _, n in resolved]}})


class MallardFileUploadHandler(MallardFilesMixin):
    def post(self, server_id: str):
        auth_data, root = self._files_auth(server_id)
        if auth_data is None:
            return
        try:
            payload = orjson.loads(self.request.body or b"{}")
        except Exception:
            payload = None
        if not isinstance(payload, dict):
            return self.finish_json(400, {"status": "error", "error": "INVALID_JSON", "error_data": "Request body must be JSON"})
        try:
            parent, _ = self._safe_path(root, payload.get("parent", ""), allow_root=True)
        except ValueError as exc:
            return self.finish_json(400, {"status": "error", "error": "INVALID_PATH", "error_data": str(exc)})
        name = payload.get("name")
        if not isinstance(name, str) or not self.NAME_RE.match(name) or name in (".", ".."):
            return self.finish_json(400, {"status": "error", "error": "INVALID_NAME", "error_data": "Enter a valid file name"})
        if not parent.exists() or not parent.is_dir():
            return self.finish_json(404, {"status": "error", "error": "PARENT_NOT_FOUND", "error_data": "Parent folder not found"})
        target = (parent / name).resolve()
        if root not in target.parents:
            return self.finish_json(400, {"status": "error", "error": "INVALID_PATH", "error_data": "Path escapes the server directory"})
        if target.exists():
            return self.finish_json(409, {"status": "error", "error": "ALREADY_EXISTS", "error_data": "A file with that name already exists"})
        raw_b64 = payload.get("data_base64")
        if not isinstance(raw_b64, str):
            return self.finish_json(400, {"status": "error", "error": "INVALID_UPLOAD", "error_data": "Missing file data"})
        try:
            data = base64.b64decode(raw_b64, validate=True)
        except (binascii.Error, ValueError):
            return self.finish_json(400, {"status": "error", "error": "INVALID_UPLOAD", "error_data": "File data is not valid base64"})
        if len(data) > MAX_UPLOAD_BYTES:
            return self.finish_json(413, {"status": "error", "error": "FILE_TOO_LARGE", "error_data": f"Uploads are limited to {MAX_UPLOAD_BYTES // (1024 * 1024)} MB in this stage"})
        try:
            if shutil.disk_usage(str(parent)).free < len(data) + 1024 * 1024:
                return self.finish_json(507, {"status": "error", "error": "NO_SPACE", "error_data": "Not enough free disk space for this upload"})
            target.write_bytes(data)
        except OSError as exc:
            return self.finish_json(500, {"status": "error", "error": "UPLOAD_FAILED", "error_data": str(exc)})
        rel = target.relative_to(root).as_posix()
        self._audit(auth_data, server_id, f"Uploaded {rel} ({len(data)} bytes) via Mallard")
        self.finish_json(200, {"status": "ok", "data": self._entry(root, target)})


class MallardHostHandler(MallardApiHandler):
    def get(self, server_id: str):
        auth_data = self.authenticate_user()
        if not auth_data:
            return
        if not self._require_server(auth_data, server_id):
            return
        try:
            server = self._server_data(auth_data, server_id)
        except KeyError:
            return self.finish_json(404, {"status": "error", "error": "SERVER_NOT_FOUND", "error_data": "Server not found"})
        import psutil

        def _safe(fn, default=None):
            try:
                return fn()
            except Exception:
                return default

        cache = get_live_cache(self.controller, self.controller.project_root)
        snap = cache.host_snapshot() or {}
        # Fast per-path disk usage can be measured directly; machine-wide
        # counters come from the shared background worker so no request calls
        # blocking psutil probes (notably swap_memory's first WMI call).
        disk = _safe(lambda: shutil.disk_usage(os.path.abspath(server["path"])))
        disk_total = getattr(disk, "total", None) if disk else None
        disk_used = getattr(disk, "used", None) if disk else None
        disk_free = getattr(disk, "free", None) if disk else None
        disk_percent = (
            round(disk_used / disk_total * 100, 1)
            if disk_total and disk_used is not None
            else None
        )
        mem_total = snap.get("mem_total")
        mem_used = snap.get("mem_used")
        mem_percent = snap.get("mem_percent")
        if mem_total is None:
            vm = _safe(psutil.virtual_memory)
            mem_total = getattr(vm, "total", None)
            mem_used = getattr(vm, "used", None)
            mem_percent = getattr(vm, "percent", None)
        boot = snap.get("boot_time") or _safe(psutil.boot_time, 0) or 0
        cpu_percent = snap.get("cpu_percent")
        if cpu_percent is None:
            cpu_percent = _safe(lambda: round(psutil.cpu_percent(interval=None), 2), 0)
        cpu_logical = snap.get("cpu_cores_logical")
        if cpu_logical is None:
            cpu_logical = _safe(psutil.cpu_count, None)
        cpu_physical = snap.get("cpu_cores_physical")
        if cpu_physical is None:
            cpu_physical = _safe(lambda: psutil.cpu_count(logical=False), None)
        cpu_freq_mhz = snap.get("cpu_freq_mhz")
        if cpu_freq_mhz is None:
            freq = _safe(psutil.cpu_freq)
            cpu_freq_mhz = (
                round(freq.current, 0)
                if freq and getattr(freq, "current", None)
                else None
            )
        load_avg = snap.get("load_avg")
        if load_avg is None:
            load_avg = list(_safe(psutil.getloadavg, None) or []) or None
        dio = _safe(psutil.disk_io_counters) if snap.get("disk_read_bytes") is None else None
        net = _safe(psutil.net_io_counters) if snap.get("net_bytes_sent") is None else None
        stats = self._stats_payload(self._stats_for(server_id))
        srv = self.controller.servers.get_server_obj_optional(server_id)
        process_pid = None
        if srv is not None and getattr(srv, "process", None) is not None:
            process_pid = getattr(srv.process, "pid", None)
        self.finish_json(
            200,
            {
                "status": "ok",
                "data": {
                    "sampled_at": datetime.now().isoformat(),
                    "host": {
                        "cpu_percent": cpu_percent,
                        "cpu_cores_logical": cpu_logical,
                        "cpu_cores_physical": cpu_physical,
                        "cpu_freq_mhz": cpu_freq_mhz,
                        "load_avg": load_avg,
                        "mem_total": mem_total,
                        "mem_used": mem_used,
                        "mem_percent": mem_percent,
                        "swap_percent": snap.get("swap_percent"),
                        "disk_path": os.path.splitdrive(os.path.abspath(server["path"]))[0] + os.sep if os.name == "nt" else "/",
                        "disk_total": disk_total,
                        "disk_used": disk_used,
                        "disk_free": disk_free,
                        "disk_percent": disk_percent,
                        "disk_read_bytes": snap.get("disk_read_bytes") if snap.get("disk_read_bytes") is not None else getattr(dio, "read_bytes", None),
                        "disk_write_bytes": snap.get("disk_write_bytes") if snap.get("disk_write_bytes") is not None else getattr(dio, "write_bytes", None),
                        "disk_read_count": snap.get("disk_read_count") if snap.get("disk_read_count") is not None else getattr(dio, "read_count", None),
                        "disk_write_count": snap.get("disk_write_count") if snap.get("disk_write_count") is not None else getattr(dio, "write_count", None),
                        "net_bytes_sent": snap.get("net_bytes_sent") if snap.get("net_bytes_sent") is not None else getattr(net, "bytes_sent", None),
                        "net_bytes_recv": snap.get("net_bytes_recv") if snap.get("net_bytes_recv") is not None else getattr(net, "bytes_recv", None),
                        "net_packets_sent": snap.get("net_packets_sent") if snap.get("net_packets_sent") is not None else getattr(net, "packets_sent", None),
                        "net_packets_recv": snap.get("net_packets_recv") if snap.get("net_packets_recv") is not None else getattr(net, "packets_recv", None),
                        "boot_time": datetime.fromtimestamp(boot).isoformat() if boot else None,
                        "uptime_seconds": max(0, int(time.time() - boot)) if boot else None,
                    },
                    "process": {
                        "server_id": server_id,
                        "running": stats["running"],
                        "pid": process_pid,
                        "cpu_percent": stats["cpu"],
                        "mem_bytes": stats["mem_bytes"],
                        "mem_percent": stats["mem_percent"],
                        "world_name": stats["world_name"],
                    },
                    "crafty": self._host_payload(),
                },
            },
        )


class MallardHostHistoryHandler(MallardApiHandler):
    def get(self, server_id: str):
        auth_data = self.authenticate_user()
        if not auth_data:
            return
        if not self._require_server(auth_data, server_id):
            return
        try:
            self._server_data(auth_data, server_id)
        except KeyError:
            return self.finish_json(404, {"status": "error", "error": "SERVER_NOT_FOUND", "error_data": "Server not found"})
        get_collector(self.controller, self.helper, self.controller.project_root)
        range_key = self.get_query_argument("range", "1h").strip().lower()
        from_ts = None
        to_ts = None
        if range_key not in ("15m", "1h", "6h", "24h", "7d", "30d", "custom"):
            return self.finish_json(
                400,
                {"status": "error", "error": "INVALID_RANGE", "error_data": "Range must be one of 15m, 1h, 6h, 24h, 7d, 30d or custom"},
            )
        if range_key == "custom":
            try:
                from_ts = int(self.get_query_argument("from"))
                to_ts = int(self.get_query_argument("to"))
            except Exception:
                return self.finish_json(
                    400,
                    {"status": "error", "error": "INVALID_RANGE", "error_data": "Custom range requires integer from and to epoch seconds"},
                )
        try:
            history = get_host_history(
                self.controller.project_root, range_key, from_ts, to_ts
            )
        except ValueError as exc:
            return self.finish_json(
                400, {"status": "error", "error": "INVALID_RANGE", "error_data": str(exc)}
            )
        config = load_monitoring_config(self.controller.project_root)
        history["retention_days"] = int(config["retention_days"])
        history["sample_interval_seconds"] = int(config["sample_interval_seconds"])
        self.finish_json(200, {"status": "ok", "data": history})


class MallardIntegrationsHandler(MallardApiHandler):
    async def get(self, server_id: str):
        auth_data = self.authenticate_user()
        if not auth_data:
            return
        if not self._require_server(auth_data, server_id):
            return
        try:
            server = self._server_data(auth_data, server_id)
        except KeyError:
            return self.finish_json(404, {"status": "error", "error": "SERVER_NOT_FOUND", "error_data": "Server not found"})
        bridge_status = await get_bridge_provider().status(server_id)
        plugins_dir = Path(server["path"]) / "plugins"
        jars: list[str] = []
        try:
            if plugins_dir.is_dir():
                jars = sorted(
                    p.name[:120] for p in plugins_dir.iterdir() if p.is_file() and p.suffix.lower() == ".jar"
                )[:200]
        except OSError:
            jars = []
        plan_jars = [j for j in jars if "plan" in j.lower()]
        spark_jars = [j for j in jars if "spark" in j.lower()]
        try:
            plan_status = await asyncio.to_thread(
                get_plan_status, Path(server["path"]), 1.5
            )
        except Exception as exc:
            logger.debug("Mallard Plan probe failed: %s", exc)
            plan_status = {
                "detected": bool(plan_jars),
                "available": False,
                "reason": "Plan plugin probe failed",
            }
        spark_detection = {
            "available": False,
            "source": "none",
            "reason": "spark profiler was not detected",
            "jars": [],
        }
        try:
            spark_lines = read_recent_lines(
                self.helper.resolve_log_path(
                    Path(server["path"], server.get("log_path") or "logs/latest.log")
                )
            )
            spark_version = self._stats_payload(self._stats_for(server_id)).get("version") or ""
            spark_detection = detect_spark(Path(server["path"]), spark_lines, spark_version)
        except Exception as exc:
            logger.debug("Mallard spark detection failed: %s", exc)
        self.finish_json(
            200,
            {
                "status": "ok",
                "data": {
                    "server": {"id": server_id, "name": str(server.get("server_name") or "Server")},
                    "bridge": bridge_status,
                    "openmetrics": [
                        {"name": "Crafty panel", "path": "/metrics/", "scope": "Signed-in session or API token"},
                        {"name": "Host metrics", "path": "/metrics/host/", "scope": "Superuser session or full-access API token"},
                        {"name": "Server metrics", "path": f"/metrics/servers/{server_id}/", "scope": "Session/API token with access to this server"},
                    ],
                    "plan": {
                        "jar_detected": bool(plan_jars) or bool(plan_status.get("detected")),
                        "jars": plan_jars,
                        "integrated": bool(plan_status.get("available")),
                        "reason": str(plan_status.get("reason") or "Plan adapter unavailable"),
                    },
                    "spark": {
                        "jar_detected": bool(spark_jars) or spark_detection.get("source") in ("plugin", "bundled", "paper_bundled", "configured"),
                        "jars": spark_jars,
                        "integrated": bool(spark_detection.get("available")),
                        "reason": (
                            f"{spark_detection.get('reason')}; start sessions and retain report links from Performance (profiles upload to spark.lucko.me)"
                            if spark_detection.get("available")
                            else str(spark_detection.get("reason") or "spark profiler not detected")
                        ),
                    },
                    "plugin_jars": jars,
                },
            },
        )


class MallardAlertsHandler(MallardApiHandler):
    def get(self, server_id: str | None = None):
        auth_data = self.authenticate_user()
        if not auth_data:
            return
        server_filter = server_id or self.get_query_argument("server_id", "")
        if server_filter and not self._require_server(auth_data, server_filter):
            return
        project_root = self.controller.project_root
        get_collector(self.controller, self.helper, project_root)
        config = load_monitoring_config(project_root)
        allowed_ids = self._authorized_ids(auth_data)
        if server_filter:
            active = get_active_alerts(project_root, server_filter)
            events = get_alert_events(project_root, server_filter, 100)
            rules_out = [
                {
                    "id": rule_id,
                    "label": rule.get("label", rule_id),
                    "description": rule.get("description", ""),
                    "enabled": bool(rule.get("enabled")),
                    "threshold": rule.get("threshold"),
                    "unit": rule.get("unit", ""),
                    "duration_seconds": rule.get("duration_seconds"),
                    "cooldown_seconds": rule.get("cooldown_seconds"),
                    "recovery_message": rule.get("recovery_message", ""),
                }
                for rule_id, rule in config["rules"].items()
            ]
        else:
            all_active = get_active_alerts(project_root)
            all_events = get_alert_events(project_root, None, 200)
            active = [
                item
                for item in all_active
                if item.get("server_id") is None or str(item.get("server_id")) in allowed_ids
            ]
            events = [
                item
                for item in all_events
                if item.get("server_id") is None or str(item.get("server_id")) in allowed_ids
            ][:100]
            rules_out = [
                {
                    "id": rule_id,
                    "label": rule.get("label", rule_id),
                    "description": rule.get("description", ""),
                    "enabled": bool(rule.get("enabled")),
                    "threshold": rule.get("threshold"),
                    "unit": rule.get("unit", ""),
                    "duration_seconds": rule.get("duration_seconds"),
                    "cooldown_seconds": rule.get("cooldown_seconds"),
                    "recovery_message": rule.get("recovery_message", ""),
                }
                for rule_id, rule in config["rules"].items()
            ]
        self.finish_json(
            200,
            {
                "status": "ok",
                "data": {
                    "server_id": server_filter or None,
                    "active": active,
                    "events": events,
                    "rules": rules_out,
                },
            },
        )


class MallardAlertsSettingsHandler(MallardApiHandler):
    def _require_super(self):
        auth_data = self.authenticate_user()
        if not auth_data:
            return None
        if not self.is_superuser(auth_data):
            self.finish_json(
                403,
                {
                    "status": "error",
                    "error": "NOT_AUTHORIZED",
                    "error_data": "Retention and alert settings require a superuser session",
                },
            )
            return None
        return auth_data

    def _settings_payload(self, collector) -> dict:
        project_root = self.controller.project_root
        config = load_monitoring_config(project_root)
        return {
            "config": {
                "retention_days": int(config["retention_days"]),
                "sample_interval_seconds": int(config["sample_interval_seconds"]),
                "discord_enabled": bool(config["discord_enabled"]),
                "discord_webhook_url_masked": mask_webhook_url(
                    str(config.get("discord_webhook_url") or "")
                ),
                "has_discord_webhook": bool(config.get("discord_webhook_url")),
                "rules": config["rules"],
            },
            "stats": get_monitoring_stats(project_root, collector),
            "active": get_active_alerts(project_root),
            "recent_events": get_alert_events(project_root, None, 60),
            "ranges": ["15m", "1h", "6h", "24h", "7d", "30d", "custom"],
            "notes": [
                "Metrics samples are stored in a separate SQLite database (app/config/db/mallard_metrics.sqlite), bounded by retention days and row caps.",
                "The collector stores host CPU/memory/disk free space, disk I/O and network rates, plus per-server process data and Paper telemetry (TPS 1m/5m/15m, MSPT, JVM heap, GC, entities and chunks) when the Mallard Bridge plugin is live.",
                "low_tps and slow_ticks wait honestly for Paper telemetry and never fabricate values when the bridge is unavailable.",
                "Discord notifications send compact alert text to the configured webhook; the URL is write-only and never returned by the API.",
            ],
        }

    def get(self):
        auth_data = self._require_super()
        if not auth_data:
            return
        collector = get_collector(
            self.controller, self.helper, self.controller.project_root
        )
        self.finish_json(200, {"status": "ok", "data": self._settings_payload(collector)})

    def patch(self):
        auth_data = self._require_super()
        if not auth_data:
            return
        try:
            payload = orjson.loads(self.request.body or b"{}")
        except Exception:
            payload = None
        project_root = self.controller.project_root
        current = load_monitoring_config(project_root)
        updated, err = validate_config_update(current, payload)
        if updated is None:
            return self.finish_json(
                400, {"status": "error", "error": "INVALID_ALERT_SETTINGS", "error_data": err}
            )
        save_monitoring_config(project_root, updated)
        collector = get_collector(self.controller, self.helper, project_root)
        collector.poke()
        changed = sorted(payload.keys())
        self.controller.management.add_to_audit_log(
            auth_data[4]["user_id"],
            f"updated retention/alert settings ({', '.join(changed)}) via Mallard",
            server_id=None,
            source_ip=self.get_remote_ip(),
        )
        self.finish_json(200, {"status": "ok", "data": self._settings_payload(collector)})


class MallardAlertsTestDiscordHandler(MallardApiHandler):
    def post(self):
        auth_data = self.authenticate_user()
        if not auth_data:
            return
        if not self.is_superuser(auth_data):
            return self.finish_json(
                403,
                {"status": "error", "error": "NOT_AUTHORIZED", "error_data": "Requires a superuser session"},
            )
        project_root = self.controller.project_root
        config = load_monitoring_config(project_root)
        url = str(config.get("discord_webhook_url") or "")
        if not url:
            return self.finish_json(
                400,
                {
                    "status": "error",
                    "error": "NO_DISCORD_WEBHOOK",
                    "error_data": "Save a Discord webhook URL before sending a test",
                },
            )
        try:
            import requests as _requests

            response = _requests.post(
                url,
                json={"content": "Mallard test alert: Discord notifications are configured."},
                timeout=5,
            )
            ok = 200 <= response.status_code < 300
            status_code = response.status_code
        except Exception as exc:
            logger.warning("Mallard Discord test failed: %s", type(exc).__name__)
            ok = False
            status_code = None
        if not ok:
            return self.finish_json(
                502,
                {
                    "status": "error",
                    "error": "DISCORD_TEST_FAILED",
                    "error_data": (
                        f"Discord webhook responded with HTTP {status_code}"
                        if status_code is not None
                        else "Could not reach the Discord webhook"
                    ),
                },
            )
        self.controller.management.add_to_audit_log(
            auth_data[4]["user_id"],
            "sent a Discord alert test notification via Mallard",
            server_id=None,
            source_ip=self.get_remote_ip(),
        )
        self.finish_json(200, {"status": "ok", "data": {"sent": True, "status_code": status_code}})


class MallardAlertsCollectHandler(MallardApiHandler):
    def post(self):
        auth_data = self.authenticate_user()
        if not auth_data:
            return
        if not self.is_superuser(auth_data):
            return self.finish_json(
                403,
                {"status": "error", "error": "NOT_AUTHORIZED", "error_data": "Requires a superuser session"},
            )
        collector = get_collector(
            self.controller, self.helper, self.controller.project_root
        )
        summary = collector.collect_once()
        summary["active"] = get_active_alerts(self.controller.project_root)
        self.finish_json(200, {"status": "ok", "data": summary})


class MallardServerHistoryHandler(MallardApiHandler):
    def get(self, server_id: str):
        auth_data = self.authenticate_user()
        if not auth_data:
            return
        if not self._require_server(auth_data, server_id):
            return
        get_collector(self.controller, self.helper, self.controller.project_root)
        range_key = self.get_query_argument("range", "1h").strip().lower()
        from_ts = None
        to_ts = None
        if range_key not in ("15m", "1h", "6h", "24h", "7d", "30d", "custom"):
            return self.finish_json(
                400,
                {
                    "status": "error",
                    "error": "INVALID_RANGE",
                    "error_data": "Range must be one of 15m, 1h, 6h, 24h, 7d, 30d or custom",
                },
            )
        if range_key == "custom":
            try:
                from_ts = int(self.get_query_argument("from"))
                to_ts = int(self.get_query_argument("to"))
            except Exception:
                return self.finish_json(
                    400,
                    {
                        "status": "error",
                        "error": "INVALID_RANGE",
                        "error_data": "Custom range requires integer from and to epoch seconds",
                    },
                )
        try:
            history = get_history(
                self.controller.project_root, server_id, range_key, from_ts, to_ts
            )
        except ValueError as exc:
            return self.finish_json(
                400, {"status": "error", "error": "INVALID_RANGE", "error_data": str(exc)}
            )
        config = load_monitoring_config(self.controller.project_root)
        history["retention_days"] = int(config["retention_days"])
        history["sample_interval_seconds"] = int(config["sample_interval_seconds"])
        self.finish_json(200, {"status": "ok", "data": history})


def _parse_log_line_time(line: str, now: datetime) -> datetime | None:
    match = LOG_TS_RE.match(line)
    if not match:
        return None
    hour, minute, second = (int(part) for part in match.groups())
    try:
        candidate = now.replace(hour=hour, minute=minute, second=second, microsecond=0)
    except ValueError:
        return None
    if candidate > now + timedelta(minutes=5):
        candidate -= timedelta(days=1)
    return candidate


def _log_line_level(text: str) -> str:
    upper = text.upper()
    if re.search(r"/ERROR\]|/SEVERE\]|/FATAL\]|\bERROR\b|\bFATAL\b|\bSEVERE\b|Exception\b|Caused by:", upper):
        return "error"
    if re.search(r"/WARN\]|\bWARN(ING)?\b", upper):
        return "warn"
    if re.search(r"\bDEBUG\b|\[DEBUG\]", upper):
        return "debug"
    if re.search(r"/INFO\]|\bINFO\b", upper):
        return "info"
    return "unknown"


class MallardCorrelationHandler(MallardApiHandler):
    """Line up retained metrics/telemetry, alert events and nearby console lines."""

    def get(self, server_id: str):
        auth_data = self.authenticate_user()
        if not auth_data:
            return
        if not self._require_server(auth_data, server_id):
            return
        try:
            server = self._server_data(auth_data, server_id)
        except KeyError:
            return self.finish_json(404, {"status": "error", "error": "SERVER_NOT_FOUND", "error_data": "Server not found"})
        try:
            ts = int(self.get_query_argument("ts"))
        except Exception:
            return self.finish_json(
                400,
                {"status": "error", "error": "INVALID_TS", "error_data": "Correlation requires a ts epoch second value"},
            )
        if ts <= 0:
            return self.finish_json(
                400,
                {"status": "error", "error": "INVALID_TS", "error_data": "Correlation timestamp must be positive"},
            )
        try:
            window = int(self.get_query_argument("window", "60"))
        except Exception:
            window = 60
        window = max(5, min(300, window))
        try:
            payload = get_correlation_data(
                self.controller.project_root, server_id, ts, window
            )
        except ValueError as exc:
            return self.finish_json(
                400, {"status": "error", "error": "INVALID_CORRELATION", "error_data": str(exc)}
            )
        perms = self._server_perms(auth_data, server_id)
        logs_allowed = bool(perms.get("terminal") or perms.get("logs"))
        lines_out: list[dict] = []
        if logs_allowed:
            try:
                log_path = Path(server["path"], server.get("log_path") or "logs/latest.log")
                active = self.helper.resolve_log_path(log_path)
                if os.path.isfile(active):
                    with open(active, "r", encoding="utf-8", errors="replace") as handle:
                        raw_lines = handle.readlines()[-20000:]
                    around = datetime.fromtimestamp(ts)
                    from_dt = datetime.fromtimestamp(max(0, ts - window))
                    to_dt = datetime.fromtimestamp(ts + window)
                    parsed: list[tuple[int, dict]] = []
                    for raw in raw_lines:
                        line = _clean_line(raw)
                        if not line.strip():
                            continue
                        dt = _parse_log_line_time(line, around) or _parse_log_line_time(
                            line, around + timedelta(days=1)
                        )
                        if dt is None or not (from_dt <= dt <= to_dt):
                            continue
                        entry = {
                            "time": dt.isoformat(timespec="seconds"),
                            "ts": int(dt.timestamp()),
                            "level": _log_line_level(line),
                            "text": line[:1000],
                        }
                        parsed.append((entry["ts"], entry))
                    parsed.sort(key=lambda item: item[0])
                    lines_out = [item[1] for item in parsed[-200:]]
            except Exception as exc:
                logger.debug("Mallard correlation log read failed: %s", exc)
                lines_out = []
        payload["console_lines"] = lines_out
        payload["logs_allowed"] = logs_allowed
        self.finish_json(200, {"status": "ok", "data": payload})


class MallardPluginsMixin(MallardApiHandler):
    def _plugins_auth(self, server_id: str, require_config: bool = False):
        auth_data = self.authenticate_user()
        if not auth_data:
            return None, None, None
        if not self._require_server(auth_data, server_id):
            return None, None, None
        perms = self._server_perms(auth_data, server_id)
        if require_config and not perms.get("config"):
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
            return None, None, None
        try:
            server = self._server_data(auth_data, server_id)
        except KeyError:
            self.finish_json(
                404,
                {"status": "error", "error": "SERVER_NOT_FOUND", "error_data": "Server not found"},
            )
            return None, None, None
        return auth_data, perms, server

    def _plugin_server_version(self, server_id: str) -> str:
        try:
            version = str(self._stats_payload(self._stats_for(server_id)).get("version") or "")
        except Exception:
            version = ""
        if version:
            return version
        # Offline servers may have a cleared/empty last Crafty stats version;
        # the server's own version_history.json still records the game version.
        try:
            details = self.controller.servers.get_server_data_by_id(server_id)
            history_file = Path(details["path"]) / "version_history.json"
            with open(history_file, "r", encoding="utf-8") as handle:
                current = json.load(handle).get("currentVersion") or ""
            match = re.search(r"(\d+\.\d+(?:\.\d+)?)", str(current))
            if match:
                return f"Paper {match.group(1)}"
        except Exception:
            pass
        return ""

    def _plugin_server_running(self, server_id: str) -> bool:
        try:
            return bool(self._stats_payload(self._stats_for(server_id)).get("running"))
        except Exception:
            return False

    def _require_stopped(self, server_id: str) -> bool:
        if self._plugin_server_running(server_id):
            self.finish_json(
                409,
                {
                    "status": "error",
                    "error": "SERVER_RUNNING",
                    "error_data": "Stop the server before installing, removing or rolling back plugins.",
                },
            )
            return False
        return True

    def _modrinth_error(self, err: ModrinthError, status: int = 502, code: str = "MODRINTH_ERROR"):
        self.finish_json(
            status,
            {"status": "error", "error": code, "error_data": str(err)},
        )


class MallardPluginsHandler(MallardPluginsMixin):
    def get(self, server_id: str):
        auth_data, perms, server = self._plugins_auth(server_id)
        if auth_data is None:
            return
        server_path = Path(server["path"])
        server_version = self._plugin_server_version(server_id)
        running = self._plugin_server_running(server_id)
        self.finish_json(
            200,
            {
                "status": "ok",
                "data": {
                    "server": self._server_row(auth_data, server, with_perms=False),
                    "permissions": perms,
                    "running": running,
                    "server_version": server_version,
                    "game_version": extract_game_version(server_version),
                    "plugins": list_plugins(server_path, server_version),
                    "worlds": list_worlds(server_path),
                    "backups": list_plugin_backups(server_path, 25),
                },
            },
        )


class MallardWorldsActionHandler(MallardPluginsMixin):
    ACTIONS = {"backup", "rename", "delete"}

    def post(self, server_id: str):
        auth_data, perms, server = self._plugins_auth(server_id, require_config=True)
        if auth_data is None:
            return
        if self._plugin_server_running(server_id):
            return self.finish_json(
                409,
                {
                    "status": "error",
                    "error": "SERVER_RUNNING",
                    "error_data": "Stop the server before backing up, renaming or deleting worlds.",
                },
            )
        try:
            payload = orjson.loads(self.request.body or b"{}")
        except Exception:
            payload = None
        if not isinstance(payload, dict):
            return self.finish_json(
                400, {"status": "error", "error": "INVALID_JSON", "error_data": "Request body must be JSON"}
            )
        action = payload.get("action")
        if action not in self.ACTIONS:
            return self.finish_json(
                400,
                {
                    "status": "error",
                    "error": "UNKNOWN_ACTION",
                    "error_data": "World action must be backup, rename or delete",
                },
            )
        name = payload.get("name")
        try:
            server_path = Path(server["path"])
            if action == "backup":
                backup = backup_world(
                    server_path, name, self.helper.backup_path, server_id
                )
                result = {
                    "action": "backup",
                    "name": str(name).strip(),
                    "backup": backup,
                }
                audit = f"Backed up world '{result['name']}' ({backup['filename']}) via Mallard"
            elif action == "rename":
                result = rename_world(server_path, name, payload.get("new_name"))
                result["action"] = "rename"
                audit = (
                    f"Renamed world '{result['name']}' to '{result['new_name']}' via Mallard"
                )
            else:
                result = delete_world(
                    server_path,
                    name,
                    payload.get("confirm_name"),
                    self.helper.backup_path,
                    server_id,
                )
                result["action"] = "delete"
                audit = (
                    f"Deleted world '{result['name']}' (backup {result['backup']['filename']}) via Mallard"
                )
        except WorldActionError as exc:
            return self.finish_json(
                exc.http_status,
                {"status": "error", "error": exc.code, "error_data": exc.message},
            )
        except Exception as exc:
            logger.warning("Mallard world action failed: %s", exc)
            return self.finish_json(
                500,
                {
                    "status": "error",
                    "error": "WORLD_ACTION_FAILED",
                    "error_data": "The world action could not be completed",
                },
            )
        self.controller.management.add_to_audit_log(
            auth_data[4]["user_id"],
            audit,
            server_id=server_id,
            source_ip=self.get_remote_ip(),
        )
        self.finish_json(200, {"status": "ok", "data": result})


class MallardPluginSearchHandler(MallardPluginsMixin):
    def get(self, server_id: str):
        auth_data, perms, server = self._plugins_auth(server_id, require_config=True)
        if auth_data is None:
            return
        query = self.get_query_argument("q", "").strip()
        if len(query) < 2 or len(query) > 64:
            return self.finish_json(
                400,
                {
                    "status": "error",
                    "error": "INVALID_QUERY",
                    "error_data": "Search query must be 2-64 characters",
                },
            )
        server_version = self._plugin_server_version(server_id)
        try:
            results = modrinth_search(query, server_version, 8)
        except ModrinthError as err:
            return self._modrinth_error(err, 502, "MODRINTH_UNAVAILABLE")
        self.finish_json(
            200,
            {
                "status": "ok",
                "data": {
                    "query": query,
                    "game_version": extract_game_version(server_version),
                    "results": results,
                },
            },
        )


class MallardPluginVersionsHandler(MallardPluginsMixin):
    def get(self, server_id: str):
        auth_data, perms, server = self._plugins_auth(server_id, require_config=True)
        if auth_data is None:
            return
        project_id = self.get_query_argument("project_id", "").strip()
        if not re.fullmatch(r"[A-Za-z0-9_-]{2,40}", project_id):
            return self.finish_json(
                400,
                {"status": "error", "error": "INVALID_PROJECT", "error_data": "Invalid Modrinth project id"},
            )
        server_version = self._plugin_server_version(server_id)
        try:
            versions = modrinth_versions(project_id, server_version, 12)
        except ModrinthError as err:
            return self._modrinth_error(err, 502, "MODRINTH_UNAVAILABLE")
        self.finish_json(
            200,
            {
                "status": "ok",
                "data": {
                    "project_id": project_id,
                    "game_version": extract_game_version(server_version),
                    "versions": versions,
                },
            },
        )


class MallardPluginUpdatesHandler(MallardPluginsMixin):
    def get(self, server_id: str):
        auth_data, perms, server = self._plugins_auth(server_id, require_config=True)
        if auth_data is None:
            return
        server_path = Path(server["path"])
        server_version = self._plugin_server_version(server_id)
        plugins = list_plugins(server_path, server_version)
        jars = [(p["sha512"], p["filename"]) for p in plugins if p.get("valid") and p.get("sha512")]
        if not jars:
            return self.finish_json(
                200,
                {"status": "ok", "data": {"checked": 0, "updates": []}},
            )
        try:
            updates = modrinth_updates(jars, server_version)
        except ModrinthError as err:
            return self._modrinth_error(err, 502, "MODRINTH_UNAVAILABLE")
        self.finish_json(
            200,
            {"status": "ok", "data": {"checked": len(jars), "updates": updates}},
        )


class MallardPluginInstallHandler(MallardPluginsMixin):
    def post(self, server_id: str):
        auth_data, perms, server = self._plugins_auth(server_id, require_config=True)
        if auth_data is None:
            return
        if not self._require_stopped(server_id):
            return
        try:
            payload = orjson.loads(self.request.body or b"{}")
        except Exception:
            payload = None
        if not isinstance(payload, dict):
            return self.finish_json(
                400, {"status": "error", "error": "INVALID_JSON", "error_data": "Request body must be JSON"}
            )
        unknown = sorted(set(payload.keys()) - {"project_id", "version_id", "replace_filename"})
        if unknown:
            return self.finish_json(
                400,
                {
                    "status": "error",
                    "error": "INVALID_INSTALL_REQUEST",
                    "error_data": f"Unknown field(s): {', '.join(unknown)}",
                },
            )
        project_id = payload.get("project_id")
        version_id = payload.get("version_id")
        if not isinstance(project_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{2,40}", project_id):
            return self.finish_json(
                400, {"status": "error", "error": "INVALID_PROJECT", "error_data": "Invalid Modrinth project id"}
            )
        if not isinstance(version_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{4,60}", version_id):
            return self.finish_json(
                400, {"status": "error", "error": "INVALID_VERSION", "error_data": "Invalid Modrinth version id"}
            )
        replace_filename = payload.get("replace_filename")
        if replace_filename is not None:
            if not isinstance(replace_filename, str) or not SAFE_JAR_RE.match(replace_filename.strip()):
                return self.finish_json(
                    400,
                    {
                        "status": "error",
                        "error": "INVALID_FILENAME",
                        "error_data": "replace_filename must be a simple plugin jar filename",
                    },
                )
            replace_filename = replace_filename.strip()
        server_version = self._plugin_server_version(server_id)
        game_version = extract_game_version(server_version)
        if not game_version:
            return self.finish_json(
                400,
                {
                    "status": "error",
                    "error": "SERVER_VERSION_UNKNOWN",
                    "error_data": "Start the server once so Crafty records its version before installing plugins.",
                },
            )
        try:
            item, file_url = modrinth_version_download(version_id)
        except ModrinthError as err:
            return self._modrinth_error(err, 502, "MODRINTH_ERROR")
        if item.get("project_id") != project_id:
            return self.finish_json(
                400,
                {
                    "status": "error",
                    "error": "VERSION_PROJECT_MISMATCH",
                    "error_data": "Selected version does not belong to the selected Modrinth project",
                },
            )
        if game_version not in (item.get("game_versions") or []):
            return self.finish_json(
                400,
                {
                    "status": "error",
                    "error": "VERSION_INCOMPATIBLE",
                    "error_data": f"Selected version does not list Minecraft {game_version} support",
                },
            )
        loaders = set(item.get("loaders") or [])
        if not loaders & {"paper", "bukkit", "spigot", "purpur", "folia"}:
            return self.finish_json(
                400,
                {
                    "status": "error",
                    "error": "VERSION_INCOMPATIBLE",
                    "error_data": "Selected version does not support Paper/Bukkit-compatible servers",
                },
            )
        if int(item.get("file_size") or 0) > MAX_JAR_BYTES:
            return self.finish_json(
                400,
                {
                    "status": "error",
                    "error": "FILE_TOO_LARGE",
                    "error_data": "Plugin jar exceeds Mallard's 150 MB install limit",
                },
            )
        server_path = Path(server["path"])
        plugins_dir = server_path / "plugins"
        target_name = item.get("filename") or ""
        if not SAFE_JAR_RE.match(target_name):
            return self.finish_json(
                400,
                {"status": "error", "error": "INVALID_FILENAME", "error_data": "Modrinth file name is not a safe jar name"},
            )
        if replace_filename is not None:
            replace_path = plugins_dir / replace_filename
            if not replace_path.is_file():
                return self.finish_json(
                    404,
                    {"status": "error", "error": "PLUGIN_NOT_FOUND", "error_data": "Replacement target plugin jar was not found"},
                )
        try:
            plugins_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            return self.finish_json(
                500,
                {"status": "error", "error": "PLUGIN_DIR_FAILED", "error_data": f"Could not create plugins directory: {exc}"},
            )
        try:
            free = shutil.disk_usage(str(plugins_dir)).free
        except OSError:
            free = 0
        needed = max(int(item.get("file_size") or 0), 0) * 2 + 10 * 1024 * 1024
        if free and free < needed:
            return self.finish_json(
                507,
                {
                    "status": "error",
                    "error": "NO_SPACE",
                    "error_data": "Not enough free disk space to download and back up this plugin safely",
                },
            )
        temp_path = plugins_dir / f".mallard-install-{uuid.uuid4().hex[:12]}.part"
        backup = None
        try:
            download_jar(
                file_url,
                temp_path,
                str(item.get("sha512") or ""),
                int(item.get("file_size") or 0),
            )
            try:
                project_meta = modrinth_project(project_id)
                title = str(project_meta.get("title") or project_id)
            except ModrinthError:
                title = str(item.get("name") or project_id)
            affected = [target_name]
            if replace_filename and replace_filename != target_name:
                affected.append(replace_filename)
            backup = create_plugin_backup(
                server_path,
                "install",
                affected,
                f"Install {title} {item.get('version_number')} ({target_name})",
                meta={
                    "project_id": project_id,
                    "version_id": version_id,
                    "title": title,
                    "version_number": str(item.get("version_number") or ""),
                    "filename": target_name,
                    "sha512": str(item.get("sha512") or ""),
                },
            )
            os.replace(temp_path, plugins_dir / target_name)
            if replace_filename and replace_filename != target_name:
                try:
                    (plugins_dir / replace_filename).unlink()
                except OSError:
                    pass
        except ModrinthError as err:
            try:
                if temp_path.exists():
                    temp_path.unlink()
            except OSError:
                pass
            return self._modrinth_error(err, 502, "PLUGIN_DOWNLOAD_FAILED")
        except Exception as exc:
            try:
                if temp_path.exists():
                    temp_path.unlink()
            except OSError:
                pass
            logger.warning("Mallard plugin install failed: %s", exc)
            return self.finish_json(
                500,
                {"status": "error", "error": "INSTALL_FAILED", "error_data": "Could not install plugin file"},
            )
        installed = parse_plugin_jar(plugins_dir / target_name, server_version)
        self.controller.management.add_to_audit_log(
            auth_data[4]["user_id"],
            f"Installed plugin {installed['name']} {installed['version']} from Modrinth ({project_id}) via Mallard (backup {backup['id']})",
            server_id=server_id,
            source_ip=self.get_remote_ip(),
        )
        self.finish_json(
            200,
            {
                "status": "ok",
                "data": {
                    "installed": installed,
                    "backup": backup,
                    "plugins": list_plugins(server_path, server_version),
                },
            },
        )


class MallardPluginRemoveHandler(MallardPluginsMixin):
    def post(self, server_id: str):
        auth_data, perms, server = self._plugins_auth(server_id, require_config=True)
        if auth_data is None:
            return
        if not self._require_stopped(server_id):
            return
        try:
            payload = orjson.loads(self.request.body or b"{}")
        except Exception:
            payload = None
        if not isinstance(payload, dict):
            return self.finish_json(
                400, {"status": "error", "error": "INVALID_JSON", "error_data": "Request body must be JSON"}
            )
        filename = payload.get("filename")
        if not isinstance(filename, str) or not SAFE_JAR_RE.match(filename.strip()):
            return self.finish_json(
                400,
                {"status": "error", "error": "INVALID_FILENAME", "error_data": "Enter a simple plugin .jar filename"},
            )
        filename = filename.strip()
        server_path = Path(server["path"])
        target = server_path / "plugins" / filename
        if not target.is_file():
            return self.finish_json(
                404,
                {"status": "error", "error": "PLUGIN_NOT_FOUND", "error_data": "Plugin jar not found in plugins directory"},
            )
        backup = create_plugin_backup(
            server_path,
            "remove",
            [filename],
            f"Remove {filename}",
            meta={"filename": filename},
        )
        try:
            target.unlink()
        except OSError as exc:
            return self.finish_json(
                500,
                {"status": "error", "error": "REMOVE_FAILED", "error_data": f"Could not remove plugin jar: {exc}"},
            )
        self.controller.management.add_to_audit_log(
            auth_data[4]["user_id"],
            f"Removed plugin {filename} via Mallard (backup {backup['id']})",
            server_id=server_id,
            source_ip=self.get_remote_ip(),
        )
        server_version = self._plugin_server_version(server_id)
        self.finish_json(
            200,
            {
                "status": "ok",
                "data": {
                    "removed": filename,
                    "backup": backup,
                    "plugins": list_plugins(server_path, server_version),
                    "backups": list_plugin_backups(server_path, 25),
                },
            },
        )


class MallardPluginRollbackHandler(MallardPluginsMixin):
    def post(self, server_id: str):
        auth_data, perms, server = self._plugins_auth(server_id, require_config=True)
        if auth_data is None:
            return
        if not self._require_stopped(server_id):
            return
        try:
            payload = orjson.loads(self.request.body or b"{}")
        except Exception:
            payload = None
        if not isinstance(payload, dict):
            return self.finish_json(
                400, {"status": "error", "error": "INVALID_JSON", "error_data": "Request body must be JSON"}
            )
        backup_id = payload.get("backup_id")
        if not isinstance(backup_id, str) or not backup_id.strip():
            return self.finish_json(
                400, {"status": "error", "error": "INVALID_BACKUP", "error_data": "Choose a plugin backup"}
            )
        backup_id = backup_id.strip()
        server_path = Path(server["path"])
        manifest = get_plugin_backup(server_path, backup_id)
        if manifest is None:
            return self.finish_json(
                404, {"status": "error", "error": "BACKUP_NOT_FOUND", "error_data": "Plugin backup not found"}
            )
        try:
            restored = restore_plugin_backup(server_path, backup_id, server_id)
        except FileNotFoundError as exc:
            return self.finish_json(
                409, {"status": "error", "error": "BACKUP_INCOMPLETE", "error_data": str(exc)}
            )
        except Exception as exc:
            logger.warning("Mallard plugin rollback failed: %s", exc)
            return self.finish_json(
                500, {"status": "error", "error": "ROLLBACK_FAILED", "error_data": "Could not restore plugin backup"}
            )
        self.controller.management.add_to_audit_log(
            auth_data[4]["user_id"],
            f"Rolled back plugin backup {backup_id} ({manifest.get('summary', '')}) via Mallard",
            server_id=server_id,
            source_ip=self.get_remote_ip(),
        )
        server_version = self._plugin_server_version(server_id)
        self.finish_json(
            200,
            {
                "status": "ok",
                "data": {
                    "restored": restored,
                    "plugins": list_plugins(server_path, server_version),
                    "backups": list_plugin_backups(server_path, 25),
                },
            },
        )


class MallardPlanHandler(MallardApiHandler):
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
                404,
                {"status": "error", "error": "SERVER_NOT_FOUND", "error_data": "Server not found"},
            )
        perms = self._server_perms(auth_data, server_id)
        try:
            status = await asyncio.to_thread(
                get_plan_status, Path(server["path"]), 3.0
            )
        except Exception as exc:
            logger.debug("Mallard Plan request failed: %s", exc)
            status = {
                "detected": False,
                "available": False,
                "reason": "Plan adapter request failed",
                "players": [],
                "sessions": [],
                "server_uuid": None,
                "source_url": None,
            }
        self.finish_json(
            200,
            {
                "status": "ok",
                "data": {
                    "server": self._server_row(auth_data, server, with_perms=False),
                    "permissions": perms,
                    "detected": bool(status.get("detected")),
                    "available": bool(status.get("available")),
                    "reason": str(status.get("reason") or ""),
                    "players": status.get("players") or [],
                    "sessions": status.get("sessions") or [],
                    "server_uuid": status.get("server_uuid"),
                    "source_url": status.get("source_url"),
                },
            },
        )


class MallardSparkMixin(MallardApiHandler):
    def _spark_state(self, auth_data, server_id: str, perms: dict) -> dict:
        server = self._server_data(auth_data, server_id)
        stats = self._stats_payload(self._stats_for(server_id))
        lines: list[str] = []
        try:
            log_path = self.helper.resolve_log_path(
                Path(server["path"], server.get("log_path") or "logs/latest.log")
            )
            lines = read_recent_lines(log_path)
        except Exception as exc:
            logger.debug("Mallard spark log read failed: %s", exc)
        detection = detect_spark(
            Path(server["path"]), lines, stats.get("version") or ""
        )
        analysis = analyze_spark_log(lines)
        store_path = report_store_path(self.controller.project_root, server_id)
        stored = load_report_references(store_path)
        merged = merge_reports(stored, analysis["reports"])
        if merged != stored:
            save_report_references(store_path, merged)
        return {
            "server": self._server_row(auth_data, server, with_perms=False),
            "permissions": perms,
            "available": bool(detection.get("available")),
            "source": str(detection.get("source") or "none"),
            "reason": str(detection.get("reason") or ""),
            "config_present": bool(detection.get("config_present")),
            "server_running": bool(stats.get("running")),
            "running": bool(analysis["active"]),
            "active": analysis["active"],
            "reports": merged,
            "external_notice": "spark uploads profiling results to spark.lucko.me, an external service, when a session completes. Do not start a session if you cannot share stack traces outside this host; review plugins/spark/config.json.",
        }


class MallardSparkHandler(MallardSparkMixin):
    def get(self, server_id: str):
        auth_data = self.authenticate_user()
        if not auth_data:
            return
        if not self._require_server(auth_data, server_id):
            return
        perms = self._server_perms(auth_data, server_id)
        try:
            payload = self._spark_state(auth_data, server_id, perms)
        except KeyError:
            return self.finish_json(
                404,
                {"status": "error", "error": "SERVER_NOT_FOUND", "error_data": "Server not found"},
            )
        self.finish_json(200, {"status": "ok", "data": payload})


class MallardSparkProfileHandler(MallardSparkMixin):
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
            payload = None
        if payload is None:
            payload = {}
        if not isinstance(payload, dict):
            return self.finish_json(
                400,
                {"status": "error", "error": "INVALID_JSON", "error_data": "Request body must be JSON"},
            )
        unknown = sorted(set(payload.keys()) - {"timeout_seconds"})
        if unknown:
            return self.finish_json(
                400,
                {
                    "status": "error",
                    "error": "INVALID_SPARK_REQUEST",
                    "error_data": f"Unknown field(s): {', '.join(unknown)}",
                },
            )
        timeout_seconds = payload.get("timeout_seconds", 30)
        if isinstance(timeout_seconds, bool) or not isinstance(timeout_seconds, int):
            return self.finish_json(
                400,
                {
                    "status": "error",
                    "error": "INVALID_TIMEOUT",
                    "error_data": "Timeout must be a whole number of seconds",
                },
            )
        if timeout_seconds < 10 or timeout_seconds > 120:
            return self.finish_json(
                400,
                {
                    "status": "error",
                    "error": "INVALID_TIMEOUT",
                    "error_data": "Timeout must be between 10 and 120 seconds",
                },
            )
        try:
            state = self._spark_state(auth_data, server_id, perms)
        except KeyError:
            return self.finish_json(
                404,
                {"status": "error", "error": "SERVER_NOT_FOUND", "error_data": "Server not found"},
            )
        if not state["available"]:
            return self.finish_json(
                400,
                {
                    "status": "error",
                    "error": "SPARK_UNAVAILABLE",
                    "error_data": state["reason"] or "spark profiler is not available on this server",
                },
            )
        if not state["server_running"]:
            return self.finish_json(
                409,
                {
                    "status": "error",
                    "error": "SERVER_OFFLINE",
                    "error_data": "Start the server before starting a spark profiler session",
                },
            )
        if state["running"]:
            active = state.get("active") or {}
            remaining = active.get("remaining_seconds")
            suffix = f" (~{remaining}s remaining)" if remaining is not None else ""
            return self.finish_json(
                409,
                {
                    "status": "error",
                    "error": "SPARK_ALREADY_RUNNING",
                    "error_data": f"A spark profiler session is already running{suffix}",
                },
            )
        svr = self.controller.servers.get_server_obj_optional(server_id)
        if svr is None:
            return self.finish_json(
                409, {"status": "error", "error": "SERVER_NOT_READY", "error_data": "Server is not ready"}
            )
        command = f"spark profiler start --timeout {timeout_seconds}"
        self.controller.management.add_to_audit_log(
            auth_data[4]["user_id"],
            f"Started spark profiling session (timeout {timeout_seconds}s) via Mallard",
            server_id=server_id,
            source_ip=self.get_remote_ip(),
        )
        try:
            sent = svr.send_command(command)
        except Exception as exc:
            logger.warning("Mallard spark command delivery failed: %s", exc)
            sent = False
        if not sent:
            return self.finish_json(
                409,
                {
                    "status": "error",
                    "error": "SERVER_OFFLINE",
                    "error_data": "Server is offline; the spark session was not started",
                },
            )
        self.finish_json(
            200,
            {
                "status": "ok",
                "data": {
                    "queued": True,
                    "timeout_seconds": timeout_seconds,
                    "message": "spark profiler starting; the report link appears here after the session completes and uploads",
                },
            },
        )


class MallardWebhooksMixin(MallardApiHandler):
    COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")

    def _webhooks_auth(self, server_id: str):
        auth_data = self.authenticate_user()
        if not auth_data:
            return None
        if not self._require_server(auth_data, server_id):
            return None
        perms = self._server_perms(auth_data, server_id)
        if not perms.get("config"):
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
            return None
        return auth_data

    def _mask_webhook_url(self, url: str) -> str:
        try:
            parsed = urlparse(url)
            host = parsed.hostname or ""
            if parsed.port:
                host = f"{host}:{parsed.port}"
            tail = "/…" if (parsed.path or parsed.query) else ""
            return f"{parsed.scheme}://{host}{tail}"
        except Exception:
            return "configured"

    def _webhook_record(self, model) -> dict:
        triggers = [t.strip() for t in (model.trigger or "").split(",") if t.strip()]
        return {
            "id": int(model.id),
            "name": model.name or "Webhook",
            "webhook_type": model.webhook_type or "Discord",
            "url_masked": self._mask_webhook_url(model.url or ""),
            "has_url": bool(model.url),
            "bot_name": model.bot_name or "Mallard",
            "triggers": triggers,
            "body": model.body or "",
            "color": model.color or "#005cd1",
            "enabled": bool(model.enabled),
        }

    def _find_webhook(self, server_id: str, webhook_id: str):
        try:
            for model in self.controller.management.get_webhooks_by_server(server_id, True):
                if str(model.id) == str(webhook_id):
                    return model
        except Exception:
            return None
        return None

    def _validated_webhook_fields(self, payload: dict, partial: bool = False) -> tuple[dict | None, str]:
        if not isinstance(payload, dict):
            return None, "Request body must be JSON"
        providers = WebhookFactory.get_supported_providers()
        events = list(WebhookFactory.get_monitored_events().keys())
        out: dict = {}
        if "name" in payload or not partial:
            name = payload.get("name")
            if not isinstance(name, str) or not (1 <= len(name.strip()) <= 64):
                return None, "Webhook name must be 1-64 characters"
            out["name"] = name.strip()
        if "webhook_type" in payload or not partial:
            provider = payload.get("webhook_type")
            if provider not in providers:
                return None, f"Provider must be one of: {', '.join(providers)}"
            out["webhook_type"] = provider
        if "url" in payload and payload.get("url") not in (None, ""):
            url = payload.get("url")
            if not isinstance(url, str) or len(url) > 2048:
                return None, "Webhook URL is invalid"
            parsed = urlparse(url.strip())
            if parsed.scheme not in ("http", "https") or not parsed.netloc:
                return None, "Webhook URL must start with http:// or https://"
            out["url"] = url.strip()
        elif not partial:
            return None, "Webhook URL is required"
        if "bot_name" in payload or not partial:
            bot = payload.get("bot_name", "Mallard")
            if not isinstance(bot, str) or not (1 <= len(bot.strip()) <= 64):
                return None, "Bot name must be 1-64 characters"
            out["bot_name"] = bot.strip()
        if "trigger" in payload or "triggers" in payload or not partial:
            triggers = payload.get("triggers", payload.get("trigger"))
            if not isinstance(triggers, list) or not triggers:
                return None, "Select at least one trigger event"
            clean = []
            for item in triggers[:20]:
                if item not in events:
                    return None, "Unknown trigger event"
                if item not in clean:
                    clean.append(item)
            out["trigger"] = ",".join(clean)
        if "body" in payload or not partial:
            body = payload.get("body", "")
            if not isinstance(body, str) or len(body) > 4000:
                return None, "Body template must be text up to 4000 characters"
            out["body"] = body
        if "color" in payload or not partial:
            color = payload.get("color") or "#005cd1"
            if not isinstance(color, str) or not self.COLOR_RE.match(color):
                return None, "Color must be a hex value like #10b981"
            out["color"] = color
        if "enabled" in payload or not partial:
            out["enabled"] = bool(payload.get("enabled", True))
        if not partial and len(out) < 7:
            return None, "Missing webhook fields"
        return out, ""


class MallardWebhooksHandler(MallardWebhooksMixin):
    def get(self, server_id: str):
        auth_data = self._webhooks_auth(server_id)
        if auth_data is None:
            return
        try:
            server = self._server_data(auth_data, server_id)
        except KeyError:
            return self.finish_json(404, {"status": "error", "error": "SERVER_NOT_FOUND", "error_data": "Server not found"})
        webhooks = [
            self._webhook_record(w)
            for w in self.controller.management.get_webhooks_by_server(server_id, True)
        ]
        webhooks.sort(key=lambda w: w["id"])
        self.finish_json(
            200,
            {
                "status": "ok",
                "data": {
                    "server": self._server_row(auth_data, server, with_perms=False),
                    "permissions": self._server_perms(auth_data, server_id),
                    "webhooks": webhooks,
                    "providers": WebhookFactory.get_supported_providers(),
                    "events": [
                        {"id": key, "variables": value.get("variables", [])}
                        for key, value in WebhookFactory.get_monitored_events().items()
                    ],
                },
            },
        )

    def post(self, server_id: str):
        auth_data = self._webhooks_auth(server_id)
        if auth_data is None:
            return
        try:
            payload = orjson.loads(self.request.body or b"{}")
        except Exception:
            payload = None
        fields, err = self._validated_webhook_fields(payload, partial=False)
        if fields is None:
            return self.finish_json(400, {"status": "error", "error": "INVALID_WEBHOOK", "error_data": err})
        data = dict(fields)
        data["server_id"] = server_id
        try:
            webhook_id = self.controller.management.create_webhook(data)
        except Exception as exc:
            return self.finish_json(500, {"status": "error", "error": "CREATE_FAILED", "error_data": str(exc)})
        self.controller.management.add_to_audit_log(
            auth_data[4]["user_id"],
            f"Created {fields['webhook_type']} webhook '{fields['name']}' via Mallard",
            server_id=server_id,
            source_ip=self.get_remote_ip(),
        )
        self.finish_json(200, {"status": "ok", "data": {"id": int(webhook_id)}})


class MallardWebhookTaskHandler(MallardWebhooksMixin):
    def patch(self, server_id: str, webhook_id: str):
        auth_data = self._webhooks_auth(server_id)
        if auth_data is None:
            return
        model = self._find_webhook(server_id, webhook_id)
        if model is None:
            return self.finish_json(404, {"status": "error", "error": "WEBHOOK_NOT_FOUND", "error_data": "Webhook not found for this server"})
        try:
            payload = orjson.loads(self.request.body or b"{}")
        except Exception:
            payload = None
        fields, err = self._validated_webhook_fields(payload, partial=True)
        if fields is None:
            return self.finish_json(400, {"status": "error", "error": "INVALID_WEBHOOK", "error_data": err})
        if not fields:
            return self.finish_json(400, {"status": "error", "error": "INVALID_WEBHOOK", "error_data": "Nothing to update"})
        self.controller.management.modify_webhook(int(webhook_id), fields)
        changed = "enabled state" if set(fields.keys()) == {"enabled"} else "settings"
        self.controller.management.add_to_audit_log(
            auth_data[4]["user_id"],
            f"Updated webhook '{model.name}' ({webhook_id}) {changed} via Mallard",
            server_id=server_id,
            source_ip=self.get_remote_ip(),
        )
        self.finish_json(200, {"status": "ok", "data": {"id": int(webhook_id)}})

    def delete(self, server_id: str, webhook_id: str):
        auth_data = self._webhooks_auth(server_id)
        if auth_data is None:
            return
        model = self._find_webhook(server_id, webhook_id)
        if model is None:
            return self.finish_json(404, {"status": "error", "error": "WEBHOOK_NOT_FOUND", "error_data": "Webhook not found for this server"})
        self.controller.management.delete_webhook(int(webhook_id))
        self.controller.management.add_to_audit_log(
            auth_data[4]["user_id"],
            f"Deleted webhook '{model.name}' ({webhook_id}) via Mallard",
            server_id=server_id,
            source_ip=self.get_remote_ip(),
        )
        self.finish_json(200, {"status": "ok", "data": {"deleted": int(webhook_id)}})


class MallardSchedulesMixin(MallardApiHandler):
    ACTIONS = {"start", "stop", "restart", "backup", "command"}
    TIME_RE = re.compile(r"^\d{1,2}:\d{2}$")

    def _schedules_auth(self, server_id: str):
        auth_data = self.authenticate_user()
        if not auth_data:
            return None
        if not self._require_server(auth_data, server_id):
            return None
        perms = self._server_perms(auth_data, server_id)
        if not perms.get("schedule"):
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
            return None
        return auth_data

    def _find_schedule(self, server_id: str, schedule_id: str):
        for schedule in self.controller.management.get_schedules_by_server(server_id):
            if str(schedule.schedule_id) == str(schedule_id):
                return schedule
        return None

    def _serialize_schedule(self, schedule) -> dict:
        action = "command"
        command = schedule.command or ""
        for candidate in ("start", "stop", "restart", "backup"):
            if command == f"{candidate}_server":
                action = candidate
                break
        return {
            "id": int(schedule.schedule_id),
            "name": schedule.name or "Unnamed task",
            "action": action,
            "command": command,
            "action_id": schedule.action_id,
            "interval": int(schedule.interval or 0),
            "interval_type": schedule.interval_type or "",
            "start_time": schedule.start_time or "00:00",
            "cron_string": schedule.cron_string or "",
            "one_time": bool(schedule.one_time),
            "enabled": bool(schedule.enabled),
            "next_run": schedule.next_run or "",
            "delay": int(schedule.delay or 0),
            "parent": schedule.parent,
            "is_reaction": (schedule.interval_type == "reaction"),
        }

    def _validate_job_payload(self, server_id: str, payload: dict) -> tuple[dict | None, str]:
        if not isinstance(payload, dict):
            return None, "Request body must be JSON"
        name = payload.get("name")
        if not isinstance(name, str) or not (1 <= len(name.strip()) <= 64):
            return None, "Task name must be 1-64 characters"
        action = payload.get("action")
        if action not in self.ACTIONS:
            return None, "Action must be start, stop, restart, backup or command"
        command = ""
        action_id = None
        if action == "command":
            raw_cmd = payload.get("command")
            if not isinstance(raw_cmd, str):
                return None, "Custom command is required"
            command = raw_cmd.strip()
            if command.startswith("/"):
                command = command[1:].lstrip()
            if not (1 <= len(command) <= 512) or any(ch in command for ch in ("\n", "\r", "\x00")):
                return None, "Custom commands must be a single line up to 512 characters"
        elif action == "backup":
            action_id = payload.get("action_id")
            if not isinstance(action_id, str) or not action_id:
                return None, "Choose a backup policy for the backup task"
            policy = next(
                (p for p in self._backup_records(server_id) if p["id"] == action_id), None
            )
            if policy is None:
                return None, "Backup policy was not found for this server"
            command = "backup_server"
        else:
            command = f"{action}_server"
        enabled = payload.get("enabled", True)
        if not isinstance(enabled, bool):
            enabled = bool(enabled)
        one_time = bool(payload.get("one_time", False))
        cron_string = str(payload.get("cron_string") or "").strip()
        interval_type = str(payload.get("interval_type") or "").strip()
        if interval_type == "reaction":
            raw_parent = payload.get("parent")
            if isinstance(raw_parent, bool) or raw_parent is None:
                return None, "Choose a parent task for the reaction task"
            try:
                parent_id = int(raw_parent)
            except (TypeError, ValueError):
                return None, "Choose a valid parent task for the reaction task"
            parent = self._find_schedule(server_id, str(parent_id))
            if parent is None:
                return None, "Parent task was not found for this server"
            if parent.interval_type == "reaction":
                return None, "Choose a parent task that is not itself a reaction task"
            delay = payload.get("delay", 0)
            if isinstance(delay, bool):
                return None, "Delay must be a whole number of seconds"
            try:
                delay = int(delay)
            except (TypeError, ValueError):
                return None, "Delay must be a whole number of seconds"
            if delay < 0 or delay > 86400:
                return None, "Delay must be between 0 and 86400 seconds"
            return {
                "server_id": server_id,
                "name": name.strip(),
                "action": action,
                "command": command,
                "action_id": action_id,
                "interval": 1,
                "interval_type": "reaction",
                "start_time": "00:00",
                "cron_string": "",
                "enabled": enabled,
                "one_time": False,
                "parent": parent_id,
                "delay": delay,
            }, ""
        interval = payload.get("interval", 1)
        try:
            interval = int(interval)
        except (TypeError, ValueError):
            return None, "Interval must be a whole number"
        if interval < 1:
            return None, "Interval must be at least 1"
        if cron_string:
            if len(cron_string) > 128 or not croniter.is_valid(cron_string):
                return None, "Cron expression is not valid (use 5 fields, e.g. 0 4 * * *)"
            interval_type = ""
            interval = 1
        else:
            if interval_type not in ("minutes", "hours", "days"):
                return None, "Choose minutes, hours or days, or enter a cron expression"
        start_time = str(payload.get("start_time") or "00:00").strip()
        if not self.TIME_RE.match(start_time):
            return None, "Start time must use HH:MM"
        hour, minute = (int(part) for part in start_time.split(":"))
        if hour > 23 or minute > 59:
            return None, "Start time must use a valid 24-hour time"
        return {
            "server_id": server_id,
            "name": name.strip(),
            "action": action,
            "command": command,
            "action_id": action_id,
            "interval": interval,
            "interval_type": interval_type,
            "start_time": start_time,
            "cron_string": cron_string,
            "enabled": enabled,
            "one_time": one_time,
            "parent": None,
            "delay": 0,
        }, ""


class MallardSchedulesHandler(MallardSchedulesMixin):
    def get(self, server_id: str):
        auth_data = self._schedules_auth(server_id)
        if auth_data is None:
            return
        try:
            server = self._server_data(auth_data, server_id)
        except KeyError:
            return self.finish_json(404, {"status": "error", "error": "SERVER_NOT_FOUND", "error_data": "Server not found"})
        schedules = self.controller.management.get_schedules_by_server(server_id)
        items = []
        for schedule in schedules:
            item = self._serialize_schedule(schedule)
            item["can_edit"] = True
            items.append(item)
        items.sort(key=lambda s: s["id"])
        stats = self._stats_payload(self._stats_for(server_id))
        self.finish_json(
            200,
            {
                "status": "ok",
                "data": {
                    "server": self._server_row(auth_data, server, with_perms=False),
                    "permissions": self._server_perms(auth_data, server_id),
                    "running": stats["running"],
                    "schedules": items,
                    "backup_policies": [
                        {"id": p["id"], "name": p["name"]} for p in self._backup_records(server_id)
                    ]
                    if self._server_perms(auth_data, server_id).get("backup")
                    else [],
                },
            },
        )

    def post(self, server_id: str):
        auth_data = self._schedules_auth(server_id)
        if auth_data is None:
            return
        try:
            payload = orjson.loads(self.request.body or b"{}")
        except Exception:
            payload = None
        job_data, err = self._validate_job_payload(server_id, payload)
        if job_data is None:
            return self.finish_json(400, {"status": "error", "error": "INVALID_SCHEDULE", "error_data": err})
        before_ids = {int(s.schedule_id) for s in self.controller.management.get_schedules_by_server(server_id)}
        schedule_id = self.tasks_manager.schedule_job(job_data)
        after = {int(s.schedule_id) for s in self.controller.management.get_schedules_by_server(server_id)}
        new_ids = sorted(after - before_ids)
        if not new_ids:
            return self.finish_json(
                400,
                {"status": "error", "error": "SCHEDULE_FAILED", "error_data": "Crafty could not schedule this task. Check the cron expression and server logs."},
            )
        self.controller.management.add_to_audit_log(
            auth_data[4]["user_id"],
            f"Created scheduled task '{job_data['name']}' ({job_data['action']}) via Mallard",
            server_id=server_id,
            source_ip=self.get_remote_ip(),
        )
        self.finish_json(
            200,
            {"status": "ok", "data": {"id": new_ids[-1], "scheduled": schedule_id is not None}},
        )


class MallardScheduleTaskHandler(MallardSchedulesMixin):
    def patch(self, server_id: str, schedule_id: str):
        auth_data = self._schedules_auth(server_id)
        if auth_data is None:
            return
        schedule = self._find_schedule(server_id, schedule_id)
        if schedule is None:
            return self.finish_json(404, {"status": "error", "error": "SCHEDULE_NOT_FOUND", "error_data": "Scheduled task not found for this server"})
        try:
            payload = orjson.loads(self.request.body or b"{}")
        except Exception:
            payload = None
        if not isinstance(payload, dict):
            return self.finish_json(400, {"status": "error", "error": "INVALID_JSON", "error_data": "Request body must be JSON"})
        if set(payload.keys()) == {"enabled"}:
            try:
                if schedule.interval_type == "reaction":
                    action = "command"
                    command = schedule.command or ""
                    for candidate in ("start", "stop", "restart", "backup"):
                        if command == f"{candidate}_server":
                            action = candidate
                            break
                    full_job = {
                        "server_id": server_id,
                        "name": schedule.name or "Unnamed task",
                        "action": action,
                        "command": command,
                        "action_id": schedule.action_id,
                        "interval": int(schedule.interval or 1) or 1,
                        "interval_type": "reaction",
                        "start_time": schedule.start_time or "00:00",
                        "cron_string": "",
                        "enabled": bool(payload["enabled"]),
                        "one_time": False,
                        "parent": schedule.parent,
                        "delay": int(schedule.delay or 0),
                    }
                    self.tasks_manager.update_job(str(schedule_id), full_job)
                else:
                    self.tasks_manager.update_job(str(schedule_id), {"enabled": bool(payload["enabled"])})
            except Exception as exc:
                return self.finish_json(400, {"status": "error", "error": "UPDATE_FAILED", "error_data": str(exc)})
            self.controller.management.add_to_audit_log(
                auth_data[4]["user_id"],
                f"{'Enabled' if payload['enabled'] else 'Disabled'} scheduled task {schedule_id} via Mallard",
                server_id=server_id,
                source_ip=self.get_remote_ip(),
            )
            return self.finish_json(200, {"status": "ok", "data": {"id": int(schedule_id), "enabled": bool(payload["enabled"])}})
        job_data, err = self._validate_job_payload(server_id, payload)
        if job_data is None:
            return self.finish_json(400, {"status": "error", "error": "INVALID_SCHEDULE", "error_data": err})
        try:
            self.tasks_manager.update_job(str(schedule_id), job_data)
        except Exception as exc:
            return self.finish_json(400, {"status": "error", "error": "UPDATE_FAILED", "error_data": str(exc)})
        if not self._find_schedule(server_id, schedule_id):
            return self.finish_json(400, {"status": "error", "error": "UPDATE_FAILED", "error_data": "Crafty could not update this schedule. Check the cron expression."})
        self.controller.management.add_to_audit_log(
            auth_data[4]["user_id"],
            f"Updated scheduled task '{job_data['name']}' ({schedule_id}) via Mallard",
            server_id=server_id,
            source_ip=self.get_remote_ip(),
        )
        self.finish_json(200, {"status": "ok", "data": {"id": int(schedule_id)}})

    def delete(self, server_id: str, schedule_id: str):
        auth_data = self._schedules_auth(server_id)
        if auth_data is None:
            return
        schedule = self._find_schedule(server_id, schedule_id)
        if schedule is None:
            return self.finish_json(404, {"status": "error", "error": "SCHEDULE_NOT_FOUND", "error_data": "Scheduled task not found for this server"})
        deleted_children: list[int] = []
        try:
            # Reaction child tasks cannot run without their parent; delete
            # them together so deleting a task never leaves orphaned reaction
            # entries behind.
            for candidate in list(
                self.controller.management.get_schedules_by_server(server_id)
            ):
                if (
                    candidate.interval_type == "reaction"
                    and str(candidate.parent) == str(schedule_id)
                ):
                    try:
                        self.tasks_manager.remove_job(str(candidate.schedule_id))
                        deleted_children.append(int(candidate.schedule_id))
                    except Exception:
                        pass
            self.tasks_manager.remove_job(str(schedule_id))
        except Exception as exc:
            return self.finish_json(400, {"status": "error", "error": "DELETE_FAILED", "error_data": str(exc)})
        self.controller.management.add_to_audit_log(
            auth_data[4]["user_id"],
            f"Deleted scheduled task '{schedule.name}' ({schedule_id})"
            + (f" and {len(deleted_children)} reaction child task(s)" if deleted_children else "")
            + " via Mallard",
            server_id=server_id,
            source_ip=self.get_remote_ip(),
        )
        self.finish_json(
            200,
            {
                "status": "ok",
                "data": {"deleted": int(schedule_id), "deleted_children": deleted_children},
            },
        )


class MallardScheduleRunHandler(MallardSchedulesMixin):
    def post(self, server_id: str, schedule_id: str):
        auth_data = self._schedules_auth(server_id)
        if auth_data is None:
            return
        schedule = self._find_schedule(server_id, schedule_id)
        if schedule is None:
            return self.finish_json(404, {"status": "error", "error": "SCHEDULE_NOT_FOUND", "error_data": "Scheduled task not found for this server"})
        try:
            self.tasks_manager.run_task_now(
                str(schedule_id), auth_data[4]["user_id"], server_id, False
            )
        except Exception as exc:
            return self.finish_json(400, {"status": "error", "error": "RUN_TASK_FAILED", "error_data": str(exc)})
        self.controller.management.add_to_audit_log(
            auth_data[4]["user_id"],
            f"Ran scheduled task '{schedule.name}' ({schedule_id}) manually via Mallard",
            server_id=server_id,
            source_ip=self.get_remote_ip(),
        )
        self.finish_json(200, {"status": "ok", "data": {"queued": True, "id": int(schedule_id)}})


class MallardAccessHandler(MallardApiHandler):
    """Access overview for superusers and delegated user/role managers.

    Mutations continue to use Crafty's validated users/roles API handlers with
    the same session and backend authorization checks.
    """

    def get(self):
        auth_data = self.authenticate_user()
        if not auth_data:
            return
        superuser = bool(self.is_superuser(auth_data))
        crafty_perms = auth_data[1] or []
        can_manage_users = superuser or (
            EnumPermissionsCrafty.USER_CONFIG in crafty_perms
        )
        can_manage_roles = superuser or (
            EnumPermissionsCrafty.ROLES_CONFIG in crafty_perms
        )
        if not (can_manage_users or can_manage_roles):
            return self.finish_json(
                403,
                {
                    "status": "error",
                    "error": "NOT_AUTHORIZED",
                    "error_data": "User and role management requires a superuser session or delegated Crafty user/role configuration permission",
                },
            )
        all_role_rows = list(self.controller.roles.get_all_roles())
        role_map = {int(r.role_id): str(r.role_name) for r in all_role_rows}
        current_id = str(auth_data[4]["user_id"])
        if superuser:
            role_rows = all_role_rows
            user_rows = list(self.controller.users.get_all_users().execute())
        else:
            role_rows = list(
                self.controller.users.get_managed_roles(int(current_id)).execute()
            )
            user_rows = []
            seen_user_ids: set[str] = set()
            if can_manage_users:
                for user_res in self.controller.users.get_managed_users(
                    int(current_id)
                ).execute():
                    key = str(user_res.user_id)
                    if key not in seen_user_ids:
                        seen_user_ids.add(key)
                        user_rows.append(user_res)
        servers = [
            {"id": str(s["server_id"]), "name": str(s["server_name"]), "type": str(s.get("type") or "")}
            for s in self.controller.servers.get_all_defined_servers()
        ]
        server_names = {s["id"]: s["name"] for s in servers}
        roles = []
        for role in role_rows:
            rid = int(role.role_id)
            try:
                perms = self.controller.roles.get_server_ids_and_perms_from_role(rid)
            except Exception:
                perms = []
            role_servers = []
            for item in perms:
                sid = str(item["server_id"])
                role_servers.append(
                    {
                        "server_id": sid,
                        "server_name": server_names.get(sid, sid),
                        "permissions": str(item["permissions"]),
                    }
                )
            roles.append(
                {
                    "id": rid,
                    "name": str(role.role_name),
                    "mfa_required": bool(getattr(role, "mfa_required", False)),
                    "manager": getattr(role, "manager", None),
                    "servers": role_servers,
                }
            )
        users = []
        for user_res in user_rows:
            try:
                role_ids = [int(x) for x in self.controller.users.get_user_roles_id(user_res.user_id)]
            except Exception:
                role_ids = []
            users.append(
                {
                    "id": str(user_res.user_id),
                    "username": str(user_res.username),
                    "enabled": bool(user_res.enabled),
                    "superuser": bool(user_res.superuser),
                    "created": _iso(user_res.created),
                    "self": str(user_res.user_id) == current_id,
                    "role_ids": role_ids,
                    "role_names": [role_map.get(i, str(i)) for i in role_ids],
                }
            )
        roles.sort(key=lambda r: r["id"])
        users.sort(key=lambda u: int(u["id"]) if u["id"].isdigit() else 0)
        self.finish_json(
            200,
            {
                "status": "ok",
                "data": {
                    "users": users,
                    "roles": roles,
                    "servers": servers,
                    "permission_bits": [
                        {"index": 0, "name": "commands", "label": "Commands"},
                        {"index": 1, "name": "terminal", "label": "Terminal"},
                        {"index": 2, "name": "logs", "label": "Logs"},
                        {"index": 3, "name": "schedule", "label": "Schedule"},
                        {"index": 4, "name": "backup", "label": "Backup"},
                        {"index": 5, "name": "files", "label": "Files"},
                        {"index": 6, "name": "config", "label": "Config"},
                        {"index": 7, "name": "players", "label": "Players"},
                    ],
                    "session_user_id": current_id,
                    "is_superuser": superuser,
                    "can_manage_users": bool(can_manage_users),
                    "can_manage_roles": bool(can_manage_roles),
                },
            },
        )


class MallardUpdateHandler(MallardApiHandler):
    """Update Center: inspect periodic executable update state, select a cached
    big-bucket build, toggle the watcher and (superuser) set a custom HTTPS
    update URL. All mutations require CONFIG and are audit-logged."""

    CATEGORY_LABELS = {
        "mc_java_servers": "Minecraft Java servers",
        "mc_java_proxies": "Minecraft Java proxies",
    }

    def _update_auth(self, server_id: str):
        auth_data = self.authenticate_user()
        if not auth_data:
            return None, None
        if not self._require_server(auth_data, server_id):
            return None, None
        perms = self._server_perms(auth_data, server_id)
        if not perms.get("config"):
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
            return None, None
        return auth_data, perms

    @staticmethod
    def _mask_update_url(url: str) -> str:
        if not url:
            return ""
        try:
            parsed = urlparse(url)
            host = parsed.hostname or ""
            if parsed.port:
                host = f"{host}:{parsed.port}"
            tail = "/…" if (parsed.path or parsed.query) else ""
            return f"{parsed.scheme}://{host}{tail}"
        except Exception:
            return "configured"

    def _bucket_data(self):
        try:
            data = self.controller.big_bucket.get_bucket_data() or {}
            return data if isinstance(data, dict) else {}
        except Exception as exc:
            logger.debug("Mallard update cache read failed: %s", exc)
            return {}

    def _bucket_categories(self, data: dict) -> list[dict]:
        categories = []
        for cat_id, cat in data.items():
            if not isinstance(cat, dict):
                continue
            type_rows = []
            for type_id, type_data in (cat.get("types") or {}).items():
                if not isinstance(type_data, dict):
                    continue
                version_names = [str(v) for v in (type_data.get("versions") or {}).keys()]
                type_rows.append(
                    {
                        "id": str(type_id),
                        "versions": version_names,
                        "count": len(version_names),
                    }
                )
            categories.append(
                {
                    "id": str(cat_id),
                    "label": self.CATEGORY_LABELS.get(
                        str(cat_id), str(cat_id).replace("_", " ").title()
                    ),
                    "types": type_rows,
                }
            )
        return categories

    def _selected_build(self, url: str, data: dict):
        if not url:
            return None
        for cat_id, cat in data.items():
            if not isinstance(cat, dict):
                continue
            for type_id, type_data in (cat.get("types") or {}).items():
                if not isinstance(type_data, dict):
                    continue
                for version, info in (type_data.get("versions") or {}).items():
                    if not isinstance(info, dict):
                        continue
                    candidate = info.get("url")
                    if isinstance(candidate, list):
                        candidate = candidate[0] if candidate else ""
                    if candidate == url:
                        return {
                            "category": str(cat_id),
                            "type": str(type_id),
                            "version": str(version),
                        }
        return None

    def _update_state(self, auth_data, server_id: str, perms: dict) -> dict:
        server = self._server_data(auth_data, server_id)
        server_obj = self.controller.servers.get_server_obj(server_id)
        svr = self.controller.servers.get_server_instance_by_id(server_id)
        url = str(getattr(server_obj, "executable_update_url", "") or "")
        data = self._bucket_data()
        superuser = bool(self.is_superuser(auth_data))
        try:
            updating = bool(svr.check_update())
        except Exception:
            updating = False
        if bool(getattr(svr, "updating", False)):
            updating = True
        try:
            available = bool(svr.update_manager.update_available)
        except Exception:
            available = False
        try:
            has_backup_policy = len(
                self.controller.management.get_backups_by_server(server_id, True)
            ) > 0
        except Exception:
            has_backup_policy = False
        next_check = None
        if bool(getattr(server_obj, "update_watcher", False)):
            try:
                job = svr.server_scheduler.get_job(f"{server_id}_update_watcher")
                if job is not None and getattr(job, "next_run_time", None):
                    next_check = _iso(job.next_run_time)
            except Exception:
                next_check = None
        last_refreshed = None
        try:
            cache_path = self.helper.big_bucket_minecraft_cache
            with open(cache_path, "r", encoding="utf-8") as cache_file:
                last_refreshed = str(json.load(cache_file).get("last_refreshed") or "") or None
        except Exception:
            last_refreshed = None
        row = self._server_row(auth_data, server, with_perms=False)
        return {
            "server": row,
            "permissions": perms,
            "superuser": superuser,
            "server_type": str(server.get("type") or "unknown"),
            "executable": str(getattr(server_obj, "executable", "") or ""),
            "update_watcher": bool(getattr(server_obj, "update_watcher", False)),
            "update_available": available,
            "updating": updating,
            "has_update_url": bool(url),
            "update_url_masked": self._mask_update_url(url),
            "update_url": url if superuser else None,
            "selected": self._selected_build(url, data),
            "categories": self._bucket_categories(data),
            "cache_last_refreshed": last_refreshed,
            "has_backup_policy": has_backup_policy,
            "next_check": next_check,
            "online": int(row.get("online") or 0),
            "running": bool(row.get("running")),
        }

    def get(self, server_id: str):
        auth_data, perms = self._update_auth(server_id)
        if auth_data is None:
            return
        try:
            payload = self._update_state(auth_data, server_id, perms)
        except KeyError:
            return self.finish_json(
                404,
                {"status": "error", "error": "SERVER_NOT_FOUND", "error_data": "Server not found"},
            )
        self.finish_json(200, {"status": "ok", "data": payload})

    def patch(self, server_id: str):
        auth_data, perms = self._update_auth(server_id)
        if auth_data is None:
            return
        try:
            payload = orjson.loads(self.request.body or b"{}")
        except Exception:
            payload = None
        if not isinstance(payload, dict) or not payload:
            return self.finish_json(
                400,
                {
                    "status": "error",
                    "error": "INVALID_UPDATE_REQUEST",
                    "error_data": "Request body must be a non-empty JSON object",
                },
            )
        allowed = {
            "category",
            "type",
            "version",
            "update_watcher",
            "executable_update_url",
        }
        unknown = sorted(set(payload.keys()) - allowed)
        if unknown:
            return self.finish_json(
                400,
                {
                    "status": "error",
                    "error": "INVALID_UPDATE_REQUEST",
                    "error_data": f"Unknown field(s): {', '.join(unknown)}",
                },
            )
        if "update_watcher" in payload and not isinstance(
            payload.get("update_watcher"), bool
        ):
            return self.finish_json(
                400,
                {
                    "status": "error",
                    "error": "INVALID_UPDATE_REQUEST",
                    "error_data": "update_watcher must be true or false",
                },
            )
        selection_keys = {"category", "type", "version"} & set(payload.keys())
        if selection_keys and "executable_update_url" in payload:
            return self.finish_json(
                400,
                {
                    "status": "error",
                    "error": "INVALID_UPDATE_REQUEST",
                    "error_data": "Choose a cached build or set a custom update URL, not both",
                },
            )
        new_url = None
        change_notes: list[str] = []
        if selection_keys:
            if selection_keys != {"category", "type", "version"}:
                return self.finish_json(
                    400,
                    {
                        "status": "error",
                        "error": "INVALID_UPDATE_REQUEST",
                        "error_data": "category, type and version must be sent together",
                    },
                )
            cat = payload.get("category")
            jar_type = payload.get("type")
            version = payload.get("version")
            if not all(
                isinstance(v, str) and v and len(v) <= 128
                for v in (cat, jar_type, version)
            ):
                return self.finish_json(
                    400,
                    {
                        "status": "error",
                        "error": "INVALID_UPDATE_REQUEST",
                        "error_data": "Select a valid server build from the jar cache",
                    },
                )
            data = self._bucket_data()
            try:
                info = data[cat]["types"][jar_type]["versions"][version]
                candidate = info.get("url")
                if isinstance(candidate, list):
                    candidate = candidate[0] if candidate else ""
            except Exception:
                candidate = None
            parsed = urlparse(candidate) if isinstance(candidate, str) else None
            if not isinstance(candidate, str) or not parsed or parsed.scheme != "https" or not parsed.netloc:
                return self.finish_json(
                    400,
                    {
                        "status": "error",
                        "error": "INVALID_UPDATE_BUILD",
                        "error_data": "Selected build is not available in the local jar cache. Refresh the jar cache or choose another build.",
                    },
                )
            new_url = candidate
            change_notes.append(f"selected {jar_type} {version}")
        if "executable_update_url" in payload:
            if not self.is_superuser(auth_data):
                return self.finish_json(
                    403,
                    {
                        "status": "error",
                        "error": "NOT_AUTHORIZED",
                        "error_data": "Only superusers can set a custom update URL",
                    },
                )
            custom = payload.get("executable_update_url")
            if not isinstance(custom, str) or len(custom) > 2048:
                return self.finish_json(
                    400,
                    {
                        "status": "error",
                        "error": "INVALID_UPDATE_REQUEST",
                        "error_data": "Update URL must be a single HTTPS URL up to 2048 characters",
                    },
                )
            custom = custom.strip()
            if custom:
                if re.search(r"\s", custom):
                    return self.finish_json(
                        400,
                        {
                            "status": "error",
                            "error": "INVALID_UPDATE_REQUEST",
                            "error_data": "Update URL cannot contain spaces or control characters",
                        },
                    )
                parsed = urlparse(custom)
                if parsed.scheme != "https" or not parsed.hostname:
                    return self.finish_json(
                        400,
                        {
                            "status": "error",
                            "error": "INVALID_UPDATE_URL",
                            "error_data": "Update URL must start with https:// and include a host",
                        },
                    )
            new_url = custom
            change_notes.append("set custom update URL" if custom else "cleared update URL")
        server_obj = self.controller.servers.get_server_obj(server_id)
        if new_url is not None:
            server_obj.executable_update_url = new_url
        if "update_watcher" in payload:
            server_obj.update_watcher = bool(payload["update_watcher"])
            change_notes.append(
                "enabled update watcher" if server_obj.update_watcher else "disabled update watcher"
            )
        self.controller.servers.update_server(server_obj)
        svr = self.controller.servers.get_server_instance_by_id(server_id)
        try:
            svr.update_manager.check_server_version(svr.settings)
        except Exception as exc:
            logger.debug("Mallard update version check failed: %s", exc)
        self.controller.management.add_to_audit_log(
            auth_data[4]["user_id"],
            f"updated update center settings ({'; '.join(change_notes) or 'no changes'}) via Mallard",
            server_id=server_id,
            source_ip=self.get_remote_ip(),
        )
        try:
            payload_out = self._update_state(auth_data, server_id, perms)
            payload_out["saved"] = True
        except Exception:
            payload_out = {"saved": True}
        self.finish_json(200, {"status": "ok", "data": payload_out})


class MallardUpdateApplyHandler(MallardApiHandler):
    def post(self, server_id: str):
        auth_data = self.authenticate_user()
        if not auth_data:
            return
        if not self._require_server(auth_data, server_id):
            return
        perms = self._server_perms(auth_data, server_id)
        if not perms.get("config"):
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
                404,
                {"status": "error", "error": "SERVER_NOT_FOUND", "error_data": "Server not found"},
            )
        server_obj = self.controller.servers.get_server_obj(server_id)
        url = str(getattr(server_obj, "executable_update_url", "") or "")
        parsed = urlparse(url) if url else None
        if not parsed or parsed.scheme != "https" or not parsed.hostname:
            return self.finish_json(
                400,
                {
                    "status": "error",
                    "error": "NO_UPDATE_URL",
                    "error_data": "Choose a server build or set a valid HTTPS update URL before applying an update.",
                },
            )
        svr = self.controller.servers.get_server_instance_by_id(server_id)
        try:
            updating = bool(svr.check_update())
        except Exception:
            updating = False
        if bool(getattr(svr, "updating", False)):
            updating = True
        if updating:
            return self.finish_json(
                409,
                {
                    "status": "error",
                    "error": "UPDATE_IN_PROGRESS",
                    "error_data": "An executable update is already in progress for this server.",
                },
            )
        try:
            has_policy = len(
                self.controller.management.get_backups_by_server(server_id, True)
            ) > 0
        except Exception:
            has_policy = False
        if not has_policy:
            return self.finish_json(
                409,
                {
                    "status": "error",
                    "error": "NO_BACKUP_POLICY",
                    "error_data": "Crafty backs up the server before replacing its executable. Add an enabled backup policy first.",
                },
            )
        self.controller.management.send_command(
            auth_data[4]["user_id"],
            server_id,
            self.get_remote_ip(),
            "update_executable",
        )
        self.finish_json(
            200,
            {"status": "ok", "data": {"queued": True, "action": "update_executable"}},
        )


class MallardSecurityHandler(MallardApiHandler):
    """Self-service security overview for the signed-in account: API key
    metadata (never token values), TOTP methods, recovery-code count and
    passkey metadata. Secret generation/verification stays on Crafty's
    validated per-user endpoints and is never logged here."""

    def get(self):
        auth_data = self.authenticate_user()
        if not auth_data:
            return
        user = auth_data[4]
        uid = str(user["user_id"])
        keys = []
        try:
            for key in self.controller.users.get_user_api_keys(uid):
                keys.append(
                    {
                        "id": int(key.token_id),
                        "name": str(key.name or ""),
                        "created": _iso(getattr(key, "created", None)),
                        "full_access": bool(key.full_access),
                        "server_permissions": str(key.server_permissions or "00000000"),
                        "crafty_permissions": str(key.crafty_permissions or "000"),
                    }
                )
        except Exception as exc:
            logger.debug("Mallard API key listing failed: %s", exc)
        keys.sort(key=lambda k: k["id"])
        totp_methods = []
        passkeys = []
        recovery_count = 0
        try:
            user_obj = self.controller.users.get_user_object(uid)
            for method in list(user_obj.totp_user):
                totp_methods.append({"id": str(method.id), "name": str(method.name or "Authenticator")})
            try:
                recovery_count = len(list(user_obj.recovery_user))
            except Exception:
                recovery_count = 0
            for pk in list(user_obj.passkey_user):
                passkeys.append(
                    {
                        "id": str(pk.id),
                        "name": str(pk.name or "Passkey"),
                        "device_type": str(pk.device_type or ""),
                        "backed_up": bool(pk.backed_up),
                        "created_at": _iso(getattr(pk, "created_at", None)),
                        "last_used_at": _iso(getattr(pk, "last_used_at", None)),
                    }
                )
        except Exception as exc:
            logger.debug("Mallard security account read failed: %s", exc)
        allowed_crafty = []
        for perm in auth_data[1] or []:
            name = getattr(perm, "name", None)
            if name:
                allowed_crafty.append(str(name))
        try:
            passkeys_enabled = bool(self.controller.passkey.is_enabled())
        except Exception:
            passkeys_enabled = False
        self.finish_json(
            200,
            {
                "status": "ok",
                "data": {
                    "user": {
                        "id": uid,
                        "username": str(user["username"]),
                        "superuser": bool(auth_data[3]),
                    },
                    "api_keys": keys,
                    "totp": totp_methods,
                    "recovery_code_count": recovery_count,
                    "passkeys": passkeys,
                    "passkeys_enabled": passkeys_enabled,
                    "allowed_crafty_permissions": sorted(set(allowed_crafty)),
                },
            },
        )


class MallardPanelSettingsHandler(MallardApiHandler):
    """Read-only view of the panel configuration for the official CLI.

    Writes continue through Crafty's validated `/api/v2/crafty/config/` PATCH
    handler; this endpoint only exposes the same non-secret settings the
    superuser UI can read.
    """

    def get(self):
        auth_data = self.authenticate_user()
        if not auth_data:
            return
        if not self.is_superuser(auth_data):
            return self.finish_json(
                403,
                {
                    "status": "error",
                    "error": "NOT_AUTHORIZED",
                    "error_data": "Panel settings require a superuser session",
                },
            )
        config = self.helper.get_all_settings() or {}
        if not isinstance(config, dict):
            config = {}
        self.finish_json(200, {"status": "ok", "data": {"config": config}})


class MallardSupportLogsHandler(MallardApiHandler):
    """Build a bounded support-log zip on demand without blocking on timers.

    Mirrors Crafty's support bundle intent (Crafty logs, server logs the caller
    may read, runtime summary and thread names) while keeping each included
    file tailed/size-capped and never including configuration secrets.
    """

    MAX_ARCHIVE_BYTES = 35 * 1024 * 1024
    MAX_FILE_BYTES = 4 * 1024 * 1024

    @staticmethod
    def _tail_bytes(path: Path, limit: int) -> bytes:
        try:
            size = path.stat().st_size
            with open(path, "rb") as handle:
                if size > limit:
                    handle.seek(size - limit)
                return handle.read(limit)
        except OSError:
            return b""

    def get(self):
        auth_data = self.authenticate_user()
        if not auth_data:
            return
        allowed = bool(self.is_superuser(auth_data)) or bool(
            self.helper.get_setting("general_user_log_access", False)
        )
        if not allowed:
            return self.finish_json(
                403,
                {
                    "status": "error",
                    "error": "NOT_AUTHORIZED",
                    "error_data": "Support log download requires a superuser session or general log access",
                },
            )
        project_root = Path(self.controller.project_root)
        buffer = io.BytesIO()
        total = 0
        included: list[str] = []
        with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            def add_entry(name: str, data: bytes) -> None:
                nonlocal total
                if total + len(data) > self.MAX_ARCHIVE_BYTES:
                    return
                archive.writestr(name, data)
                included.append(name)
                total += len(data)

            sys_info = (
                f"Mallard support logs\n"
                f"Crafty {self.helper.get_version_string()}\n"
                f"OS: {platform.system()} {platform.platform()}\n"
                f"Created: {datetime.now().isoformat(timespec='seconds')}\n"
                f"Note: log files are tailed to bounded sizes; configuration secrets are excluded.\n"
            )
            add_entry("crafty_sys_info.txt", sys_info.encode("utf-8"))
            thread_dump = ""
            import threading

            for thread in threading.enumerate():
                thread_dump += f"Name: {thread.name}\tIdentifier: {thread.ident}\tNative: {thread.native_id}\n"
            add_entry("crafty_thread_dump.txt", thread_dump.encode("utf-8"))

            logs_dir = project_root / "logs"
            try:
                log_files = sorted(
                    p for p in logs_dir.iterdir() if p.is_file() and p.suffix.lower() in (".log", ".txt")
                )[:24]
            except OSError:
                log_files = []
            for log_file in log_files:
                data = self._tail_bytes(log_file, self.MAX_FILE_BYTES)
                if data:
                    add_entry(f"logs/{log_file.name}", data)

            allowed_ids = self._authorized_ids(auth_data)
            superuser = bool(self.is_superuser(auth_data))
            try:
                defined = list(self.controller.servers.get_all_defined_servers())
            except Exception:
                defined = []
            for server in defined[:50]:
                server_id = str(server.get("server_id") or "")
                if not server_id:
                    continue
                if not superuser:
                    if server_id not in allowed_ids:
                        continue
                    if not self._server_perms(auth_data, server_id).get("logs"):
                        continue
                try:
                    log_path = self.helper.resolve_log_path(
                        Path(server["path"], server.get("log_path") or "logs/latest.log")
                    )
                except Exception:
                    continue
                if not Path(log_path).is_file():
                    continue
                data = self._tail_bytes(Path(log_path), self.MAX_FILE_BYTES)
                if not data:
                    continue
                folder = re.sub(r"[^A-Za-z0-9._-]+", "_", str(server.get("server_name") or server_id))[:60] or server_id
                add_entry(f"server/{folder}/{Path(log_path).name}", data)
        archive_bytes = buffer.getvalue()
        self.controller.management.add_to_audit_log(
            auth_data[4]["user_id"],
            f"downloaded support logs ({len(included)} files, {len(archive_bytes)} bytes) via Mallard",
            server_id=None,
            source_ip=self.get_remote_ip(),
        )
        timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        self.set_header("Content-Type", "application/zip")
        self.set_header(
            "Content-Disposition",
            f'attachment; filename="mallard-support-logs-{timestamp}.zip"',
        )
        self.set_header("Content-Length", str(len(archive_bytes)))
        self.set_header("Cache-Control", "no-store")
        self.finish(archive_bytes)


class MallardNotFoundHandler(MallardApiHandler):
    def get(self):
        self.finish_json(
            404, {"status": "error", "error": "NOT_FOUND", "error_data": "Unknown Mallard API route"}
        )

    post = get


class MallardPageHandler(BaseHandler):
    """Serve the compiled Svelte SPA from the same origin as the Python backend."""

    def get(self, *_args):
        try:
            get_live_cache(self.controller, self.controller.project_root)
        except Exception:
            pass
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
        self.set_header("X-Frame-Options", "DENY")
        self.set_header("Referrer-Policy", "no-referrer")
        self.set_header(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data: https://mc-heads.net; "
            "style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; "
            "connect-src 'self'; font-src 'self' data:; frame-ancestors 'none'; "
            "base-uri 'self'; form-action 'self'",
        )
        self.finish(content)


class MallardLogSocketHandler(WebSocketHandler):
    """Authenticated, server-scoped live log and status socket.

    Reuses Crafty's existing terminal line broadcasts by registering as a
    client on the server detail page, but emits plain text JSON only to the
    browser and rejects users without server access or terminal permission.
    """

    server_id = None

    def _authorize_socket(self, user) -> bool:
        authorized = self.controller.servers.server_id_authorized(
            self.server_id, user["user_id"]
        )
        if user.get("superuser"):
            authorized = True
        if not authorized:
            return False
        mask = self.controller.server_perms.get_lowest_api_perm_mask(
            self.controller.server_perms.get_user_permissions_mask(
                user["user_id"], self.server_id
            ),
            "",
        )
        granted = self.controller.server_perms.get_permissions(mask)
        return EnumPermissionsServer.TERMINAL in granted

    def _check_permissions(self):
        try:
            cookie = self.get_cookie("token")
            _, _, user = self.controller.authentication.check(cookie)
        except Exception:
            self._stop_perm_timer()
            try:
                self.send_json(
                    {
                        "event": "permissions_changed",
                        "data": {"server_id": self.server_id, "revoked": True},
                    }
                )
            except Exception:
                pass
            self.close(1008, "Permissions changed")
            return
        try:
            allowed = self._authorize_socket(user)
        except Exception:
            allowed = False
        if not allowed:
            self._stop_perm_timer()
            try:
                self.send_json(
                    {
                        "event": "permissions_changed",
                        "data": {"server_id": self.server_id, "revoked": True},
                    }
                )
            except Exception:
                pass
            self.close(1008, "Permissions changed")

    def _stop_perm_timer(self):
        timer = getattr(self, "_perm_timer", None)
        if timer is not None:
            try:
                timer.stop()
            except Exception:
                pass
            self._perm_timer = None

    def open(self):
        origin = self.request.headers.get("Origin")
        if origin and not _origin_matches_host(origin, self.request.host):
            self.close(1008, "Forbidden")
            return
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
            if not self._authorize_socket(user):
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
        try:
            timer = tornado.ioloop.PeriodicCallback(self._check_permissions, 4000)
            timer.start()
            self._perm_timer = timer
        except Exception:
            self._perm_timer = None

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
        self._stop_perm_timer()
        WebSocketManager().remove_client(self)


def mallard_handlers(handler_args):
    return [
        (r"/mallard/?", MallardPageHandler, handler_args),
        (r"/mallard/.*", MallardPageHandler, handler_args),
        (r"/ws/mallard/?", MallardLogSocketHandler, handler_args),
        (r"/api/v3/mallard/me/?", MallardMeHandler, handler_args),
        (
            r"/api/v3/mallard/app-update/status/?",
            MallardAppUpdateStatusHandler,
            handler_args,
        ),
        (
            r"/api/v3/mallard/app-update/check/?",
            MallardAppUpdateCheckHandler,
            handler_args,
        ),
        (
            r"/api/v3/mallard/app-update/install/?",
            MallardAppUpdateInstallHandler,
            handler_args,
        ),
        (r"/api/v3/mallard/settings/panel/?", MallardPanelSettingsHandler, handler_args),
        (r"/api/v3/mallard/access/?", MallardAccessHandler, handler_args),
        (r"/api/v3/mallard/security/?", MallardSecurityHandler, handler_args),
        (r"/api/v3/mallard/support-logs/?", MallardSupportLogsHandler, handler_args),
        (r"/api/v3/mallard/logout/?", MallardLogoutHandler, handler_args),
        (r"/api/v3/mallard/servers/overview/?", MallardServersOverviewHandler, handler_args),
        (r"/api/v3/mallard/server-options/?", MallardServerOptionsHandler, handler_args),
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
            r"/api/v3/mallard/servers/([a-z0-9-]+)/backups/([a-z0-9-]+)/?",
            MallardBackupPolicyHandler,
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
            r"/api/v3/mallard/servers/([a-z0-9-]+)/files/?",
            MallardFilesListHandler,
            handler_args,
        ),
        (
            r"/api/v3/mallard/servers/([a-z0-9-]+)/files/content/?",
            MallardFileContentHandler,
            handler_args,
        ),
        (
            r"/api/v3/mallard/servers/([a-z0-9-]+)/files/save/?",
            MallardFileSaveHandler,
            handler_args,
        ),
        (
            r"/api/v3/mallard/servers/([a-z0-9-]+)/files/create/?",
            MallardFileCreateHandler,
            handler_args,
        ),
        (
            r"/api/v3/mallard/servers/([a-z0-9-]+)/files/rename/?",
            MallardFileRenameHandler,
            handler_args,
        ),
        (
            r"/api/v3/mallard/servers/([a-z0-9-]+)/files/delete/?",
            MallardFileDeleteHandler,
            handler_args,
        ),
        (
            r"/api/v3/mallard/servers/([a-z0-9-]+)/files/upload/?",
            MallardFileUploadHandler,
            handler_args,
        ),
        (
            r"/api/v3/mallard/servers/([a-z0-9-]+)/webhooks/?",
            MallardWebhooksHandler,
            handler_args,
        ),
        (
            r"/api/v3/mallard/servers/([a-z0-9-]+)/webhooks/([0-9]+)/?",
            MallardWebhookTaskHandler,
            handler_args,
        ),
        (
            r"/api/v3/mallard/servers/([a-z0-9-]+)/schedules/?",
            MallardSchedulesHandler,
            handler_args,
        ),
        (
            r"/api/v3/mallard/servers/([a-z0-9-]+)/schedules/([0-9]+)/run/?",
            MallardScheduleRunHandler,
            handler_args,
        ),
        (
            r"/api/v3/mallard/servers/([a-z0-9-]+)/schedules/([0-9]+)/?",
            MallardScheduleTaskHandler,
            handler_args,
        ),
        (
            r"/api/v3/mallard/alerts/?",
            MallardAlertsHandler,
            handler_args,
        ),
        (
            r"/api/v3/mallard/alerts/settings/?",
            MallardAlertsSettingsHandler,
            handler_args,
        ),
        (
            r"/api/v3/mallard/alerts/test-discord/?",
            MallardAlertsTestDiscordHandler,
            handler_args,
        ),
        (
            r"/api/v3/mallard/alerts/collect/?",
            MallardAlertsCollectHandler,
            handler_args,
        ),
        (
            r"/api/v3/mallard/servers/([a-z0-9-]+)/history/?",
            MallardServerHistoryHandler,
            handler_args,
        ),
        (
            r"/api/v3/mallard/servers/([a-z0-9-]+)/correlation/?",
            MallardCorrelationHandler,
            handler_args,
        ),
        (
            r"/api/v3/mallard/servers/([a-z0-9-]+)/plugins/?",
            MallardPluginsHandler,
            handler_args,
        ),
        (
            r"/api/v3/mallard/servers/([a-z0-9-]+)/plugins/search/?",
            MallardPluginSearchHandler,
            handler_args,
        ),
        (
            r"/api/v3/mallard/servers/([a-z0-9-]+)/plugins/versions/?",
            MallardPluginVersionsHandler,
            handler_args,
        ),
        (
            r"/api/v3/mallard/servers/([a-z0-9-]+)/plugins/updates/?",
            MallardPluginUpdatesHandler,
            handler_args,
        ),
        (
            r"/api/v3/mallard/servers/([a-z0-9-]+)/plugins/install/?",
            MallardPluginInstallHandler,
            handler_args,
        ),
        (
            r"/api/v3/mallard/servers/([a-z0-9-]+)/plugins/remove/?",
            MallardPluginRemoveHandler,
            handler_args,
        ),
        (
            r"/api/v3/mallard/servers/([a-z0-9-]+)/plugins/rollback/?",
            MallardPluginRollbackHandler,
            handler_args,
        ),
        (
            r"/api/v3/mallard/servers/([a-z0-9-]+)/telemetry/?",
            MallardTelemetryHandler,
            handler_args,
        ),
        (
            r"/api/v3/mallard/servers/([a-z0-9-]+)/plan/?",
            MallardPlanHandler,
            handler_args,
        ),
        (
            r"/api/v3/mallard/servers/([a-z0-9-]+)/spark/?",
            MallardSparkHandler,
            handler_args,
        ),
        (
            r"/api/v3/mallard/servers/([a-z0-9-]+)/spark/profile/?",
            MallardSparkProfileHandler,
            handler_args,
        ),
        (
            r"/api/v3/mallard/servers/([a-z0-9-]+)/host/?",
            MallardHostHandler,
            handler_args,
        ),
        (
            r"/api/v3/mallard/servers/([a-z0-9-]+)/host/history/?",
            MallardHostHistoryHandler,
            handler_args,
        ),
        (
            r"/api/v3/mallard/servers/([a-z0-9-]+)/worlds/action/?",
            MallardWorldsActionHandler,
            handler_args,
        ),
        (
            r"/api/v3/mallard/servers/([a-z0-9-]+)/integrations/?",
            MallardIntegrationsHandler,
            handler_args,
        ),
        (
            r"/api/v3/mallard/servers/([a-z0-9-]+)/actions/([a-z_]+)/?",
            MallardActionHandler,
            handler_args,
        ),
        (
            r"/api/v3/mallard/servers/([a-z0-9-]+)/update/?",
            MallardUpdateHandler,
            handler_args,
        ),
        (
            r"/api/v3/mallard/servers/([a-z0-9-]+)/update/apply/?",
            MallardUpdateApplyHandler,
            handler_args,
        ),
        (r"/api/v3/mallard/.*", MallardNotFoundHandler, handler_args),
    ]
