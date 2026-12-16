"""Bounded metrics retention and alert engine for Mallard.

Stores host and per-server samples in a separate SQLite database
(``app/config/db/mallard_metrics.sqlite``), prunes them according to a bounded
retention policy, downsamples history queries and evaluates configurable alert
rules with minimum durations, cooldowns, recovery events and optional Discord
webhook notifications.  Mallard's operational Crafty databases are untouched.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import sqlite3
import threading
import time
from copy import deepcopy
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlparse

import requests

logger = logging.getLogger(__name__)

RANGE_SECONDS = {
    "15m": 15 * 60,
    "1h": 60 * 60,
    "6h": 6 * 60 * 60,
    "24h": 24 * 60 * 60,
    "7d": 7 * 24 * 60 * 60,
    "30d": 30 * 24 * 60 * 60,
}
RANGE_BUCKETS = {
    "15m": 15,
    "1h": 60,
    "6h": 300,
    "24h": 900,
    "7d": 3600,
    "30d": 4 * 3600,
}
MIN_RETENTION_DAYS = 1
MAX_RETENTION_DAYS = 90
MIN_SAMPLE_INTERVAL = 2
MAX_SAMPLE_INTERVAL = 300
MAX_SERVER_ROWS = 120000
MAX_HOST_ROWS = 120000
MAX_EVENTS = 5000
MAX_REPORTS_LIMIT = 200

DEFAULT_RULES = {
    "server_unavailable": {
        "label": "Game unavailable",
        "description": "Server process is stopped or Crafty marked it crashed.",
        "enabled": True,
        "threshold": None,
        "unit": "",
        "duration_seconds": 60,
        "cooldown_seconds": 300,
        "recovery_message": "Server is running again.",
    },
    "high_cpu": {
        "label": "High process CPU",
        "description": "Server Java process CPU percentage is at or above the threshold.",
        "enabled": True,
        "threshold": 85.0,
        "unit": "%",
        "duration_seconds": 60,
        "cooldown_seconds": 300,
        "recovery_message": "Process CPU returned below the threshold.",
    },
    "high_memory": {
        "label": "High process memory",
        "description": "Server process memory percentage is at or above the threshold.",
        "enabled": True,
        "threshold": 90.0,
        "unit": "%",
        "duration_seconds": 60,
        "cooldown_seconds": 300,
        "recovery_message": "Process memory returned below the threshold.",
    },
    "low_disk": {
        "label": "Low host disk space",
        "description": "Free space percentage on the server drive is at or below the threshold.",
        "enabled": True,
        "threshold": 10.0,
        "unit": "% free",
        "duration_seconds": 60,
        "cooldown_seconds": 300,
        "recovery_message": "Host disk free space recovered above the threshold.",
    },
    "low_tps": {
        "label": "Low TPS",
        "description": "Server 1-minute TPS is at or below the threshold. Uses live Mallard Bridge Paper telemetry when available; waits honestly without fabricating values when telemetry is unavailable.",
        "enabled": False,
        "threshold": 15.0,
        "unit": "tps",
        "duration_seconds": 60,
        "cooldown_seconds": 300,
        "recovery_message": "Tick rate recovered above the threshold.",
    },
    "slow_ticks": {
        "label": "Slow ticks (MSPT)",
        "description": "Server average tick duration is at or above the threshold. Uses live Mallard Bridge Paper telemetry when available; waits honestly without fabricating values when telemetry is unavailable.",
        "enabled": False,
        "threshold": 50.0,
        "unit": "mspt",
        "duration_seconds": 60,
        "cooldown_seconds": 300,
        "recovery_message": "Tick duration recovered below the threshold.",
    },
}

DEFAULT_CONFIG = {
    "retention_days": 30,
    "sample_interval_seconds": 30,
    "discord_enabled": False,
    "discord_webhook_url": "",
    "rules": DEFAULT_RULES,
}


def config_path(project_root: str | os.PathLike) -> Path:
    return Path(project_root) / "app" / "config" / "mallard_alerts.json"


def db_path(project_root: str | os.PathLike) -> Path:
    return Path(project_root) / "app" / "config" / "db" / "mallard_metrics.sqlite"


def _merge_defaults(raw: object) -> dict:
    merged = deepcopy(DEFAULT_CONFIG)
    if not isinstance(raw, dict):
        return merged
    for key in ("retention_days", "sample_interval_seconds", "discord_enabled", "discord_webhook_url"):
        if key in raw:
            merged[key] = raw[key]
    if isinstance(raw.get("rules"), dict):
        for rule_id, default_rule in DEFAULT_RULES.items():
            stored = raw["rules"].get(rule_id)
            if isinstance(stored, dict):
                configurable = {
                    key: stored[key]
                    for key in (
                        "enabled",
                        "threshold",
                        "duration_seconds",
                        "cooldown_seconds",
                        "recovery_message",
                    )
                    if key in stored
                }
                merged["rules"][rule_id] = {**default_rule, **configurable}
    return merged


_CONFIG_LOCK = threading.Lock()


def load_config(project_root: str | os.PathLike) -> dict:
    path = config_path(project_root)
    with _CONFIG_LOCK:
        try:
            with open(path, "r", encoding="utf-8") as handle:
                raw = json.load(handle)
            return _merge_defaults(raw)
        except (OSError, ValueError, TypeError):
            return deepcopy(DEFAULT_CONFIG)


def save_config(project_root: str | os.PathLike, config: dict) -> None:
    path = config_path(project_root)
    with _CONFIG_LOCK:
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix(".tmp")
        with open(temp, "w", encoding="utf-8") as handle:
            json.dump(config, handle, indent=2)
        os.replace(temp, path)


def mask_webhook_url(url: str) -> str:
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


def validate_config_update(current: dict, payload: object) -> tuple[dict | None, str]:
    if not isinstance(payload, dict) or not payload:
        return None, "Request body must be a non-empty JSON object"
    allowed_top = {
        "retention_days",
        "sample_interval_seconds",
        "discord_enabled",
        "discord_webhook_url",
        "rules",
    }
    unknown = sorted(set(payload.keys()) - allowed_top)
    if unknown:
        return None, f"Unknown field(s): {', '.join(unknown)}"
    updated = deepcopy(current)
    if "retention_days" in payload:
        value = payload["retention_days"]
        if isinstance(value, bool) or not isinstance(value, int) or not (MIN_RETENTION_DAYS <= value <= MAX_RETENTION_DAYS):
            return None, f"Retention must be between {MIN_RETENTION_DAYS} and {MAX_RETENTION_DAYS} days"
        updated["retention_days"] = value
    if "sample_interval_seconds" in payload:
        value = payload["sample_interval_seconds"]
        if isinstance(value, bool) or not isinstance(value, int) or not (MIN_SAMPLE_INTERVAL <= value <= MAX_SAMPLE_INTERVAL):
            return None, f"Sample interval must be between {MIN_SAMPLE_INTERVAL} and {MAX_SAMPLE_INTERVAL} seconds"
        updated["sample_interval_seconds"] = value
    if "discord_enabled" in payload:
        if not isinstance(payload["discord_enabled"], bool):
            return None, "discord_enabled must be true or false"
        updated["discord_enabled"] = payload["discord_enabled"]
    if "discord_webhook_url" in payload:
        url = payload["discord_webhook_url"]
        if not isinstance(url, str) or len(url) > 2048:
            return None, "Discord webhook URL must be text up to 2048 characters"
        url = url.strip()
        if url:
            if any(ch.isspace() for ch in url):
                return None, "Discord webhook URL cannot contain whitespace"
            parsed = urlparse(url)
            if parsed.scheme not in ("http", "https") or not parsed.hostname:
                return None, "Discord webhook URL must start with http:// or https:// and include a host"
        updated["discord_webhook_url"] = url
    if "rules" in payload:
        rules = payload["rules"]
        if not isinstance(rules, dict) or not rules:
            return None, "rules must be a non-empty object keyed by rule id"
        unknown_rules = sorted(set(rules.keys()) - set(DEFAULT_RULES.keys()))
        if unknown_rules:
            return None, f"Unknown rule(s): {', '.join(unknown_rules)}"
        for rule_id, patch in rules.items():
            if not isinstance(patch, dict):
                return None, f"Rule {rule_id} must be an object"
            allowed_rule = {"enabled", "threshold", "duration_seconds", "cooldown_seconds", "recovery_message"}
            unknown_keys = sorted(set(patch.keys()) - allowed_rule)
            if unknown_keys:
                return None, f"Unknown field(s) for {rule_id}: {', '.join(unknown_keys)}"
            target = updated["rules"][rule_id]
            if "enabled" in patch:
                if not isinstance(patch["enabled"], bool):
                    return None, f"{rule_id}.enabled must be true or false"
                target["enabled"] = patch["enabled"]
            if "threshold" in patch:
                threshold = patch["threshold"]
                if rule_id == "server_unavailable":
                    if threshold is not None:
                        return None, "server_unavailable does not take a numeric threshold"
                    target["threshold"] = None
                else:
                    if isinstance(threshold, bool) or not isinstance(threshold, (int, float)):
                        return None, f"{rule_id}.threshold must be a number"
                    threshold = float(threshold)
                    if rule_id == "low_disk" and not (0 < threshold <= 100):
                        return None, "low_disk.threshold must be between 0 and 100 (% free)"
                    if rule_id in ("high_cpu", "high_memory") and not (0 < threshold <= 100):
                        return None, f"{rule_id}.threshold must be between 0 and 100 (%)"
                    if rule_id == "low_tps" and not (0 < threshold <= 20):
                        return None, "low_tps.threshold must be between 0 and 20 (tps)"
                    if rule_id == "slow_ticks" and not (0.05 <= threshold <= 10000):
                        return None, "slow_ticks.threshold must be between 0.05 and 10000 (mspt)"
                    target["threshold"] = threshold
            for key in ("duration_seconds", "cooldown_seconds"):
                if key in patch:
                    value = patch[key]
                    if isinstance(value, bool) or not isinstance(value, int) or not (0 <= value <= 86400):
                        return None, f"{rule_id}.{key} must be a whole number between 0 and 86400"
                    target[key] = value
            if "recovery_message" in patch:
                msg = patch["recovery_message"]
                if not isinstance(msg, str) or len(msg) > 256:
                    return None, f"{rule_id}.recovery_message must be text up to 256 characters"
                target["recovery_message"] = msg.strip()
    return updated, ""


def _connect(db_file: Path) -> sqlite3.Connection:
    db_file.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_file), timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=5000")
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS host_samples (
            ts INTEGER PRIMARY KEY,
            cpu REAL,
            mem_percent REAL,
            disk_free_percent REAL,
            disk_free_bytes INTEGER,
            disk_read_bps REAL,
            disk_write_bps REAL,
            net_sent_bps REAL,
            net_recv_bps REAL
        );
        CREATE TABLE IF NOT EXISTS server_samples (
            ts INTEGER NOT NULL,
            server_id TEXT NOT NULL,
            running INTEGER NOT NULL,
            crashed INTEGER NOT NULL DEFAULT 0,
            online INTEGER,
            max_players INTEGER,
            cpu REAL,
            mem_bytes INTEGER,
            mem_percent REAL,
            tps REAL,
            mspt REAL,
            tps_5m REAL,
            tps_15m REAL,
            entities INTEGER,
            chunks INTEGER,
            jvm_mem_used_bytes INTEGER,
            jvm_mem_max_bytes INTEGER,
            gc_count INTEGER,
            gc_time_ms INTEGER,
            telemetry_source TEXT,
            PRIMARY KEY (server_id, ts)
        );
        CREATE TABLE IF NOT EXISTS alert_state (
            rule_key TEXT PRIMARY KEY,
            server_id TEXT,
            rule_id TEXT NOT NULL,
            firing INTEGER NOT NULL DEFAULT 0,
            since_ts INTEGER,
            last_notified_ts INTEGER,
            last_value REAL,
            last_message TEXT,
            updated_ts INTEGER
        );
        CREATE TABLE IF NOT EXISTS alert_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts INTEGER NOT NULL,
            server_id TEXT,
            rule_id TEXT NOT NULL,
            kind TEXT NOT NULL,
            severity TEXT NOT NULL,
            message TEXT NOT NULL,
            value REAL,
            discord_status TEXT NOT NULL DEFAULT 'disabled'
        );
        CREATE INDEX IF NOT EXISTS idx_server_samples_ts ON server_samples(server_id, ts);
        CREATE INDEX IF NOT EXISTS idx_alert_events_ts ON alert_events(ts);
        CREATE TABLE IF NOT EXISTS player_sessions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            server_id TEXT NOT NULL,
            player TEXT NOT NULL,
            joined_ts INTEGER NOT NULL,
            left_ts INTEGER,
            source TEXT NOT NULL DEFAULT 'log',
            UNIQUE(server_id, player, joined_ts)
        );
        CREATE INDEX IF NOT EXISTS idx_player_sessions_lookup ON player_sessions(server_id, player, joined_ts);
        """
    )
    host_columns = {
        "disk_read_bps": "REAL",
        "disk_write_bps": "REAL",
        "net_sent_bps": "REAL",
        "net_recv_bps": "REAL",
    }
    existing_host_columns = {row[1] for row in conn.execute("PRAGMA table_info(host_samples)")}
    for name, column_type in host_columns.items():
        if name not in existing_host_columns:
            conn.execute(f"ALTER TABLE host_samples ADD COLUMN {name} {column_type}")
    server_columns = {
        "tps": "REAL",
        "mspt": "REAL",
        "tps_5m": "REAL",
        "tps_15m": "REAL",
        "entities": "INTEGER",
        "chunks": "INTEGER",
        "jvm_mem_used_bytes": "INTEGER",
        "jvm_mem_max_bytes": "INTEGER",
        "gc_count": "INTEGER",
        "gc_time_ms": "INTEGER",
        "telemetry_source": "TEXT",
    }
    existing_server_columns = {row[1] for row in conn.execute("PRAGMA table_info(server_samples)")}
    for name, column_type in server_columns.items():
        if name not in existing_server_columns:
            conn.execute(f"ALTER TABLE server_samples ADD COLUMN {name} {column_type}")
    conn.commit()
    return conn


def _fetch_bridge_telemetry_sync(server_id: str) -> dict | None:
    base_url = str(os.environ.get("MALLARD_BRIDGE_URL") or "").strip().rstrip("/")
    token = str(os.environ.get("MALLARD_BRIDGE_TOKEN") or "").strip()
    if not base_url or not token or not base_url.startswith(("http://127.0.0.1", "http://localhost", "https://127.0.0.1", "https://localhost")):
        return None
    try:
        response = requests.get(
            f"{base_url}/telemetry",
            params={"server_id": server_id},
            headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
            timeout=1.2,
        )
        if response.status_code != 200:
            return None
        data = response.json()
        return data if isinstance(data, dict) and data.get("available") else None
    except Exception:
        return None


LOG_TIME_RE = re.compile(r"^\[(\d{2}):(\d{2}):(\d{2})\]")
PLAYER_JOIN_RE = re.compile(r"\]:\s+([A-Za-z0-9_]{1,16}) joined the game\s*$")
PLAYER_LEAVE_RE = re.compile(r"\]:\s+([A-Za-z0-9_]{1,16}) (?:left the game|lost connection:.*)$")


def _parse_log_time(line: str, now: datetime) -> datetime | None:
    match = LOG_TIME_RE.match(line)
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


def _sync_player_sessions_conn(
    conn: sqlite3.Connection,
    server_id: str,
    log_path: str | None,
    server_running: bool,
    now: int,
) -> int:
    changed = 0
    now_dt = datetime.fromtimestamp(now)
    lines: list[str] = []
    if log_path:
        try:
            with open(log_path, "r", encoding="utf-8", errors="replace") as handle:
                lines = handle.readlines()[-2500:]
        except OSError:
            lines = []
    for raw in lines:
        line = raw.rstrip("\r\n")
        join_match = PLAYER_JOIN_RE.search(line)
        leave_match = PLAYER_LEAVE_RE.search(line) if not join_match else None
        if not join_match and not leave_match:
            continue
        ts_dt = _parse_log_time(line, now_dt)
        if ts_dt is None:
            continue
        event_ts = int(ts_dt.timestamp())
        if join_match:
            player = join_match.group(1)[:16]
            cur = conn.execute(
                "INSERT OR IGNORE INTO player_sessions(server_id, player, joined_ts, left_ts, source) "
                "VALUES(?,?,?,NULL,'log')",
                (server_id, player, event_ts),
            )
            changed += cur.rowcount or 0
        elif leave_match:
            player = leave_match.group(1)[:16]
            row = conn.execute(
                "SELECT id, joined_ts FROM player_sessions WHERE server_id=? AND player=? AND left_ts IS NULL ORDER BY joined_ts DESC LIMIT 1",
                (server_id, player),
            ).fetchone()
            if row is not None:
                joined_ts = int(row["joined_ts"])
                leave_ts = event_ts
                if leave_ts < joined_ts:
                    # Handle a session crossing midnight (log timestamps carry
                    # time-of-day only). Stale leave lines from an earlier
                    # session must never close a later open session.
                    if joined_ts - leave_ts > 12 * 3600:
                        leave_ts += 86400
                    else:
                        continue
                conn.execute(
                    "UPDATE player_sessions SET left_ts=?, source='log' WHERE id=?",
                    (leave_ts, row["id"]),
                )
                changed += 1
    if not server_running:
        cur = conn.execute(
            "UPDATE player_sessions SET left_ts=?, source='inferred' WHERE server_id=? AND left_ts IS NULL AND joined_ts <= ?",
            (now, server_id, now),
        )
        changed += cur.rowcount or 0
    return changed


def sync_player_sessions(
    project_root: str | os.PathLike,
    server_id: str,
    log_path: str | None,
    server_running: bool,
    now: int | None = None,
) -> int:
    now = int(now if now is not None else time.time())
    conn = _connect(db_path(project_root))
    try:
        with conn:
            return _sync_player_sessions_conn(conn, server_id, log_path, server_running, now)
    finally:
        conn.close()


def get_player_profiles(
    project_root: str | os.PathLike,
    server_id: str,
    online_names: list[str],
    cache_entries: dict,
    now: int | None = None,
) -> list[dict]:
    now = int(now if now is not None else time.time())
    now_dt = datetime.fromtimestamp(now)
    online_set = {str(name) for name in online_names if name}
    cache = cache_entries if isinstance(cache_entries, dict) else {}
    sessions_by_player: dict[str, list[sqlite3.Row]] = {}
    db_file = db_path(project_root)
    if db_file.exists():
        conn = _connect(db_file)
        try:
            rows = conn.execute(
                "SELECT * FROM player_sessions WHERE server_id=? ORDER BY joined_ts ASC LIMIT 5000",
                (server_id,),
            ).fetchall()
            for row in rows:
                sessions_by_player.setdefault(str(row["player"]), []).append(row)
        finally:
            conn.close()
    names = set(online_set) | {str(k) for k in cache.keys() if str(k)} | set(sessions_by_player.keys())
    day_keys: list[str] = []
    for offset in range(29, -1, -1):
        day_keys.append(datetime.fromtimestamp(now - offset * 86400).strftime("%Y-%m-%d"))
    day_index = {key: idx for idx, key in enumerate(day_keys)}
    profiles: list[dict] = []
    for name in names:
        rows = sessions_by_player.get(name, [])
        online = name in online_set
        intervals: list[tuple[int, int, str]] = []
        sessions_out: list[dict] = []
        open_session = None
        for row in reversed(rows):
            joined = int(row["joined_ts"])
            left = row["left_ts"]
            source = str(row["source"] or "log")
            if left is None:
                if online:
                    end = max(joined, now)
                    active = True
                    if open_session is None:
                        open_session = (joined, source)
                else:
                    end = joined
                    active = False
                left_value = None
            else:
                end = max(joined, int(left))
                active = False
                left_value = int(left)
            intervals.append((joined, end, source))
            if len(sessions_out) < 20:
                sessions_out.append(
                    {
                        "joined": _iso(joined),
                        "joined_ts": joined,
                        "left": _iso(left_value) if left_value is not None else None,
                        "left_ts": left_value,
                        "duration_seconds": int(end - joined),
                        "active": active,
                        "source": source,
                    }
                )
        playtime = sum(max(0, end - start) for start, end, _ in intervals)
        activity = [0] * len(day_keys)
        for start, end, _source in intervals:
            cursor = start
            if end <= start:
                continue
            guard = 0
            while cursor < end and guard < 40:
                guard += 1
                dt = datetime.fromtimestamp(cursor)
                next_midnight = datetime(dt.year, dt.month, dt.day).timestamp() + 86400
                seg_end = int(min(end, next_midnight))
                if seg_end <= cursor:
                    break
                key = dt.strftime("%Y-%m-%d")
                if key in day_index:
                    activity[day_index[key]] += max(0, seg_end - cursor)
                cursor = seg_end
        last_ts = None
        for row in reversed(rows):
            candidate = row["left_ts"] if row["left_ts"] is not None else row["joined_ts"]
            if candidate is not None:
                last_ts = int(candidate)
                break
        if online:
            last_ts = now
        cache_entry = cache.get(name) if isinstance(cache.get(name), dict) else {}
        last_seen = _iso(last_ts) if last_ts else (cache_entry.get("last_seen") or None)
        first_joined = int(rows[0]["joined_ts"]) if rows else None
        profiles.append(
            {
                "name": name,
                "online": online,
                "op": False,
                "cache_status": str(cache_entry.get("status") or ""),
                "cache_last_seen": str(cache_entry.get("last_seen") or ""),
                "last_seen": last_seen,
                "first_seen": _iso(first_joined),
                "playtime_seconds": int(playtime),
                "session_count": len(rows),
                "current_session_start": _iso(open_session[0]) if open_session else None,
                "current_session_seconds": max(0, now - open_session[0]) if open_session else None,
                "sessions": sessions_out,
                "activity": [
                    {"date": day_keys[i], "seconds": int(activity[i])}
                    for i in range(len(day_keys))
                ],
            }
        )
    profiles.sort(key=lambda item: (not item["online"], str(item["name"]).lower()))
    return profiles


def _iso(ts: int | float | None) -> str | None:
    if ts is None:
        return None
    try:
        return datetime.fromtimestamp(float(ts)).isoformat(timespec="seconds")
    except (OverflowError, OSError, ValueError):
        return None


def _host_counter_snapshot(server_paths: list[str]) -> dict:
    try:
        import psutil
    except Exception:
        psutil = None
    cpu = None
    mem_percent = None
    if psutil is not None:
        try:
            cpu = round(float(psutil.cpu_percent(interval=0.05)), 1)
        except Exception:
            cpu = None
        try:
            mem_percent = round(float(psutil.virtual_memory().percent), 1)
        except Exception:
            mem_percent = None
    disk_free_percent = None
    disk_free_bytes = None
    for path in server_paths:
        try:
            usage = shutil.disk_usage(path if os.path.exists(path) else os.path.dirname(path) or ".")
            if usage.total:
                pct = round((usage.free / usage.total) * 100, 1)
                if disk_free_percent is None or pct < disk_free_percent:
                    disk_free_percent = pct
                    disk_free_bytes = int(usage.free)
        except OSError:
            continue
    return {
        "cpu": cpu,
        "mem_percent": mem_percent,
        "disk_free_percent": disk_free_percent,
        "disk_free_bytes": disk_free_bytes,
    }


def _read_host_io_counters() -> dict:
    counters = {
        "disk_read": None,
        "disk_write": None,
        "net_sent": None,
        "net_recv": None,
    }
    try:
        import psutil
    except Exception:
        return counters
    try:
        disk_io = psutil.disk_io_counters()
        if disk_io is not None:
            try:
                counters["disk_read"] = int(disk_io.read_bytes)
            except Exception:
                pass
            try:
                counters["disk_write"] = int(disk_io.write_bytes)
            except Exception:
                pass
    except Exception:
        pass
    try:
        net_io = psutil.net_io_counters()
        if net_io is not None:
            try:
                counters["net_sent"] = int(net_io.bytes_sent)
            except Exception:
                pass
            try:
                counters["net_recv"] = int(net_io.bytes_recv)
            except Exception:
                pass
    except Exception:
        pass
    return counters


def _post_discord(config: dict, content: str) -> str:
    if not config.get("discord_enabled"):
        return "disabled"
    url = str(config.get("discord_webhook_url") or "")
    if not url:
        return "disabled"
    try:
        response = requests.post(url, json={"content": content[:1900]}, timeout=5)
        if 200 <= response.status_code < 300:
            return "sent"
        logger.warning("Mallard Discord alert delivery failed with HTTP %s", response.status_code)
        return "failed"
    except Exception as exc:
        logger.warning("Mallard Discord alert delivery failed: %s", type(exc).__name__)
        return "failed"


def _emit_event(
    conn: sqlite3.Connection,
    config: dict,
    now: int,
    server_id: str | None,
    rule_id: str,
    kind: str,
    severity: str,
    message: str,
    value: float | None,
) -> None:
    prefix = "ALERT" if kind == "firing" else "RESOLVED"
    discord_status = _post_discord(config, f"[{prefix}] {message}") if kind in ("firing", "resolved") else "disabled"
    conn.execute(
        "INSERT INTO alert_events(ts, server_id, rule_id, kind, severity, message, value, discord_status) "
        "VALUES(?,?,?,?,?,?,?,?)",
        (now, server_id, rule_id, kind, severity, message[:500], value, discord_status),
    )


def _evaluate_rule(
    conn: sqlite3.Connection,
    config: dict,
    rule_id: str,
    server_id: str | None,
    condition: bool,
    value: float | None,
    message: str,
    now: int,
) -> None:
    rule = config["rules"].get(rule_id) or DEFAULT_RULES[rule_id]
    if not rule.get("enabled"):
        # A disabled rule clears pending/firing state without emitting recovery noise.
        conn.execute("DELETE FROM alert_state WHERE rule_key=?", (f"{server_id or 'host'}:{rule_id}",))
        return
    duration = int(rule.get("duration_seconds") or 0)
    cooldown = int(rule.get("cooldown_seconds") or 0)
    key = f"{server_id or 'host'}:{rule_id}"
    row = conn.execute("SELECT * FROM alert_state WHERE rule_key=?", (key,)).fetchone()
    label = str(rule.get("label") or rule_id)
    if condition:
        if row is None:
            if duration <= 0:
                conn.execute(
                    "INSERT INTO alert_state(rule_key, server_id, rule_id, firing, since_ts, last_notified_ts, last_value, last_message, updated_ts) "
                    "VALUES(?,?,?,1,?,?,?,?,?)",
                    (key, server_id, rule_id, now, now, value, message, now),
                )
                _emit_event(conn, config, now, server_id, rule_id, "firing", "warning", message, value)
            else:
                conn.execute(
                    "INSERT INTO alert_state(rule_key, server_id, rule_id, firing, since_ts, last_notified_ts, last_value, last_message, updated_ts) "
                    "VALUES(?,?,?,0,?,NULL,?,?,?)",
                    (key, server_id, rule_id, now, value, message, now),
                )
            return
        if not int(row["firing"]):
            since = int(row["since_ts"] or now)
            if now - since >= duration:
                conn.execute(
                    "UPDATE alert_state SET firing=1, last_notified_ts=?, last_value=?, last_message=?, updated_ts=? WHERE rule_key=?",
                    (now, value, message, now, key),
                )
                _emit_event(conn, config, now, server_id, rule_id, "firing", "warning", message, value)
            else:
                conn.execute(
                    "UPDATE alert_state SET last_value=?, last_message=?, updated_ts=? WHERE rule_key=?",
                    (value, message, now, key),
                )
            return
        last_notified = row["last_notified_ts"]
        if cooldown > 0 and last_notified is not None and now - int(last_notified) >= cooldown:
            conn.execute(
                "UPDATE alert_state SET last_notified_ts=?, last_value=?, last_message=?, updated_ts=? WHERE rule_key=?",
                (now, value, message, now, key),
            )
            repeat_message = f"{message} (reminder; still active after {cooldown}s notice cooldown)"
            _emit_event(conn, config, now, server_id, rule_id, "firing", "warning", repeat_message, value)
        else:
            conn.execute(
                "UPDATE alert_state SET last_value=?, last_message=?, updated_ts=? WHERE rule_key=?",
                (value, message, now, key),
            )
        return
    if row is not None:
        if int(row["firing"]):
            recovery = str(rule.get("recovery_message") or f"{label} recovered.").strip()
            resolved_message = f"{server_id or 'host'}: {label} resolved — {recovery}"
            _emit_event(conn, config, now, server_id, rule_id, "resolved", "info", resolved_message, value)
        conn.execute("DELETE FROM alert_state WHERE rule_key=?", (key,))


def _prune(conn: sqlite3.Connection, config: dict, now: int) -> dict:
    retention_days = int(config.get("retention_days") or 30)
    cutoff = now - retention_days * 86400
    cur = conn.execute("DELETE FROM host_samples WHERE ts < ?", (cutoff,))
    host_deleted = cur.rowcount or 0
    cur = conn.execute("DELETE FROM server_samples WHERE ts < ?", (cutoff,))
    server_deleted = cur.rowcount or 0
    # Hard row caps keep storage bounded even with a very short sample interval.
    cur = conn.execute(
        "DELETE FROM host_samples WHERE ts NOT IN (SELECT ts FROM host_samples ORDER BY ts DESC LIMIT ?)",
        (MAX_HOST_ROWS,),
    )
    host_deleted += cur.rowcount or 0
    rows = conn.execute("SELECT server_id, COUNT(*) AS c FROM server_samples GROUP BY server_id").fetchall()
    for row in rows:
        if int(row["c"]) > MAX_SERVER_ROWS:
            conn.execute(
                "DELETE FROM server_samples WHERE server_id=? AND ts NOT IN "
                "(SELECT ts FROM server_samples WHERE server_id=? ORDER BY ts DESC LIMIT ?)",
                (row["server_id"], row["server_id"], MAX_SERVER_ROWS),
            )
    cur = conn.execute(
        "DELETE FROM alert_events WHERE ts < ? OR id NOT IN (SELECT id FROM alert_events ORDER BY id DESC LIMIT ?)",
        (cutoff, MAX_EVENTS),
    )
    events_deleted = cur.rowcount or 0
    cur = conn.execute(
        "DELETE FROM player_sessions WHERE left_ts IS NOT NULL AND left_ts < ?",
        (cutoff,),
    )
    sessions_deleted = cur.rowcount or 0
    return {
        "host_deleted": host_deleted,
        "server_deleted": server_deleted,
        "events_deleted": events_deleted,
        "player_sessions_deleted": sessions_deleted,
    }


class HistoryCollector:
    def __init__(self, controller, helper, project_root: str):
        self.controller = controller
        self.helper = helper
        self.project_root = project_root
        self.db_file = db_path(project_root)
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._collect_lock = threading.Lock()
        self._last_host_io: dict | None = None
        self._thread: threading.Thread | None = None
        self.last_collection: dict | None = None

    def start(self) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop.clear()
            self._thread = threading.Thread(
                target=self._run, daemon=True, name="mallard-monitoring"
            )
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()

    def poke(self) -> None:
        self._wake.set()

    def alive(self) -> bool:
        return bool(self._thread is not None and self._thread.is_alive())

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self.collect_once()
            except Exception as exc:
                logger.warning("Mallard monitoring collection failed: %s", type(exc).__name__)
            config = load_config(self.project_root)
            interval = max(MIN_SAMPLE_INTERVAL, min(MAX_SAMPLE_INTERVAL, int(config.get("sample_interval_seconds") or 30)))
            self._wake.wait(timeout=interval)
            self._wake.clear()

    def collect_once(self) -> dict:
        with self._collect_lock:
            now = int(time.time())
            config = load_config(self.project_root)
            servers: list[dict] = []
            try:
                servers = list(self.controller.servers.get_all_defined_servers() or [])
            except Exception as exc:
                logger.debug("Mallard collector server list failed: %s", exc)
                servers = []
            server_paths = [str(s.get("path") or "") for s in servers if s.get("path")]
            host = _host_counter_snapshot(server_paths)
            mono = time.monotonic()
            io_counters = _read_host_io_counters()
            host_rates = {
                "disk_read_bps": None,
                "disk_write_bps": None,
                "net_sent_bps": None,
                "net_recv_bps": None,
            }
            previous_io = self._last_host_io
            if previous_io is not None:
                try:
                    elapsed = mono - float(previous_io.get("mono"))
                except (TypeError, ValueError):
                    elapsed = 0.0
                if elapsed > 0:
                    for counter_key, column in (
                        ("disk_read", "disk_read_bps"),
                        ("disk_write", "disk_write_bps"),
                        ("net_sent", "net_sent_bps"),
                        ("net_recv", "net_recv_bps"),
                    ):
                        current_value = io_counters.get(counter_key)
                        previous_value = previous_io.get(counter_key)
                        if (
                            current_value is not None
                            and previous_value is not None
                            and current_value >= previous_value
                        ):
                            host_rates[column] = round((current_value - previous_value) / elapsed, 1)
            self._last_host_io = {
                "mono": mono,
                "disk_read": io_counters.get("disk_read"),
                "disk_write": io_counters.get("disk_write"),
                "net_sent": io_counters.get("net_sent"),
                "net_recv": io_counters.get("net_recv"),
            }
            samples_written = 0
            conn = _connect(self.db_file)
            try:
                with conn:
                    conn.execute(
                        "INSERT OR REPLACE INTO host_samples(ts, cpu, mem_percent, disk_free_percent, disk_free_bytes, "
                        "disk_read_bps, disk_write_bps, net_sent_bps, net_recv_bps) VALUES(?,?,?,?,?,?,?,?,?)",
                        (
                            now,
                            host["cpu"],
                            host["mem_percent"],
                            host["disk_free_percent"],
                            host["disk_free_bytes"],
                            host_rates["disk_read_bps"],
                            host_rates["disk_write_bps"],
                            host_rates["net_sent_bps"],
                            host_rates["net_recv_bps"],
                        ),
                    )
                    if host["disk_free_percent"] is not None:
                        threshold = float(config["rules"]["low_disk"].get("threshold") or 10)
                        cond = host["disk_free_percent"] <= threshold
                        msg = f"Host disk free space {host['disk_free_percent']:.1f}% is at or below {threshold:g}% (free {host['disk_free_bytes']} bytes)"
                        _evaluate_rule(conn, config, "low_disk", None, cond, host["disk_free_percent"], msg, now)
                    else:
                        _evaluate_rule(conn, config, "low_disk", None, False, None, "", now)
                    for server in servers:
                        server_id = str(server.get("server_id") or "")
                        if not server_id:
                            continue
                        name = str(server.get("server_name") or server_id)
                        running = False
                        crashed = False
                        online = None
                        max_players = None
                        cpu = None
                        mem_bytes = None
                        mem_percent = None
                        try:
                            svr = self.controller.servers.get_server_instance_by_id(server_id)
                            live_running = bool(svr.check_running())
                            db_stats = svr.stats_helper.get_latest_server_stats() or {}
                            crashed = bool(db_stats.get("crashed")) and not live_running
                            running = live_running
                            if running:
                                online = int(db_stats.get("online") or 0)
                                max_players = int(db_stats.get("max") or 0)
                                cpu = round(float(db_stats.get("cpu") or 0), 2)
                                mem = float(db_stats.get("mem") or 0)
                                mem_bytes = int(mem) if mem > 0 else None
                                mem_percent = round(float(db_stats.get("mem_percent") or 0), 2)
                            else:
                                online = 0
                                max_players = 0
                        except Exception as exc:
                            logger.debug("Mallard collector stats failed for %s: %s", server_id, exc)
                        telemetry = _fetch_bridge_telemetry_sync(server_id)
                        tps_value = None
                        tps_5m_value = None
                        tps_15m_value = None
                        mspt_value = None
                        entities_value = None
                        chunks_value = None
                        jvm_used_value = None
                        jvm_max_value = None
                        gc_count_value = None
                        gc_time_value = None
                        telemetry_source = None
                        if isinstance(telemetry, dict):
                            telemetry_source = str(telemetry.get("source") or "mallard-bridge")
                            tps_list = telemetry.get("tps") if isinstance(telemetry.get("tps"), list) else []
                            tps_values: list[float | None] = []
                            for index in range(3):
                                item = tps_list[index] if index < len(tps_list) else None
                                if isinstance(item, (int, float)) and not isinstance(item, bool):
                                    tps_values.append(round(max(0.0, min(20.0, float(item))), 3))
                                else:
                                    tps_values.append(None)
                            tps_value, tps_5m_value, tps_15m_value = tps_values
                            raw_mspt = telemetry.get("mspt")
                            if isinstance(raw_mspt, (int, float)) and not isinstance(raw_mspt, bool):
                                mspt_value = round(max(0.0, min(600000.0, float(raw_mspt))), 2)
                            worlds = telemetry.get("worlds")
                            if isinstance(worlds, list):
                                total_entities = 0
                                total_chunks = 0
                                for world in worlds:
                                    if not isinstance(world, dict):
                                        continue
                                    raw_entities = world.get("entities")
                                    if isinstance(raw_entities, (int, float)) and not isinstance(raw_entities, bool):
                                        total_entities += int(raw_entities)
                                    raw_chunks = world.get("loaded_chunks")
                                    if isinstance(raw_chunks, (int, float)) and not isinstance(raw_chunks, bool):
                                        total_chunks += int(raw_chunks)
                                entities_value = total_entities
                                chunks_value = total_chunks
                            jvm = telemetry.get("jvm")
                            if isinstance(jvm, dict):
                                raw_jvm_used = jvm.get("used_bytes")
                                if (
                                    isinstance(raw_jvm_used, (int, float))
                                    and not isinstance(raw_jvm_used, bool)
                                    and raw_jvm_used >= 0
                                ):
                                    jvm_used_value = int(raw_jvm_used)
                                raw_jvm_max = jvm.get("max_bytes")
                                if (
                                    isinstance(raw_jvm_max, (int, float))
                                    and not isinstance(raw_jvm_max, bool)
                                    and raw_jvm_max >= 0
                                ):
                                    jvm_max_value = int(raw_jvm_max)
                                collectors = jvm.get("garbage_collectors")
                                if isinstance(collectors, list):
                                    total_gc_count = 0
                                    total_gc_time = 0
                                    for collector_info in collectors:
                                        if not isinstance(collector_info, dict):
                                            continue
                                        raw_gc_count = collector_info.get("count")
                                        if (
                                            isinstance(raw_gc_count, (int, float))
                                            and not isinstance(raw_gc_count, bool)
                                            and raw_gc_count >= 0
                                        ):
                                            total_gc_count += int(raw_gc_count)
                                        raw_gc_time = collector_info.get("time_ms")
                                        if (
                                            isinstance(raw_gc_time, (int, float))
                                            and not isinstance(raw_gc_time, bool)
                                            and raw_gc_time >= 0
                                        ):
                                            total_gc_time += int(raw_gc_time)
                                    gc_count_value = total_gc_count
                                    gc_time_value = total_gc_time
                        conn.execute(
                            "INSERT OR REPLACE INTO server_samples(ts, server_id, running, crashed, online, max_players, cpu, mem_bytes, mem_percent, "
                            "tps, mspt, tps_5m, tps_15m, entities, chunks, jvm_mem_used_bytes, jvm_mem_max_bytes, gc_count, gc_time_ms, telemetry_source) "
                            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                            (
                                now,
                                server_id,
                                int(running),
                                int(crashed),
                                online,
                                max_players,
                                cpu,
                                mem_bytes,
                                mem_percent,
                                tps_value,
                                mspt_value,
                                tps_5m_value,
                                tps_15m_value,
                                entities_value,
                                chunks_value,
                                jvm_used_value,
                                jvm_max_value,
                                gc_count_value,
                                gc_time_value,
                                telemetry_source,
                            ),
                        )
                        samples_written += 1
                        unavailable = (not running) or crashed
                        unavail_msg = f"{name}: server is {'crashed' if crashed else 'not running'}"
                        _evaluate_rule(conn, config, "server_unavailable", server_id, unavailable, 1.0 if unavailable else 0.0, unavail_msg, now)
                        high_cpu = float(config["rules"]["high_cpu"].get("threshold") or 85)
                        cpu_cond = bool(running and cpu is not None and cpu >= high_cpu)
                        cpu_msg = (
                            f"{name}: process CPU {cpu:.1f}% is at or above {high_cpu:g}%"
                            if cpu is not None
                            else f"{name}: process CPU is unavailable"
                        )
                        _evaluate_rule(conn, config, "high_cpu", server_id, cpu_cond, cpu, cpu_msg, now)
                        high_mem = float(config["rules"]["high_memory"].get("threshold") or 90)
                        mem_cond = bool(running and mem_percent is not None and mem_percent >= high_mem)
                        mem_msg = (
                            f"{name}: process memory {mem_percent:.1f}% is at or above {high_mem:g}%"
                            if mem_percent is not None
                            else f"{name}: process memory is unavailable"
                        )
                        _evaluate_rule(conn, config, "high_memory", server_id, mem_cond, mem_percent, mem_msg, now)
                        if mspt_value is not None:
                            slow_threshold = float(config["rules"]["slow_ticks"].get("threshold") or 50)
                            slow_cond = bool(running and mspt_value >= slow_threshold)
                            slow_msg = f"{name}: average tick {mspt_value:.2f} mspt is at or above {slow_threshold:g} mspt"
                            _evaluate_rule(conn, config, "slow_ticks", server_id, slow_cond, mspt_value, slow_msg, now)
                        elif not config["rules"]["slow_ticks"].get("enabled"):
                            _evaluate_rule(conn, config, "slow_ticks", server_id, False, None, "", now)
                        low_tps_rule = config["rules"].get("low_tps") or DEFAULT_RULES["low_tps"]
                        if isinstance(telemetry, dict) and tps_value is not None:
                            low_threshold = float(low_tps_rule.get("threshold") or 15)
                            low_cond = bool(running and tps_value <= low_threshold)
                            low_msg = f"{name}: average tick rate {tps_value:.2f} tps is at or below {low_threshold:g} tps"
                            _evaluate_rule(conn, config, "low_tps", server_id, low_cond, tps_value, low_msg, now)
                        elif not low_tps_rule.get("enabled"):
                            _evaluate_rule(conn, config, "low_tps", server_id, False, None, "", now)
                        try:
                            log_path = self.helper.resolve_log_path(
                                Path(server["path"], server.get("log_path") or "logs/latest.log")
                            )
                            _sync_player_sessions_conn(conn, server_id, str(log_path), running, now)
                        except Exception as exc:
                            logger.debug("Mallard player log sync failed for %s: %s", server_id, exc)
                    prune = _prune(conn, config, now)
            finally:
                conn.close()
            summary = {
                "ts": now,
                "samples_written": samples_written,
                "host": host,
                "pruned": prune,
            }
            self.last_collection = summary
            return summary


_COLLECTORS: dict[str, HistoryCollector] = {}
_COLLECTORS_LOCK = threading.Lock()


def get_collector(controller, helper, project_root: str) -> HistoryCollector:
    key = str(Path(project_root).resolve())
    with _COLLECTORS_LOCK:
        collector = _COLLECTORS.get(key)
        if collector is None:
            collector = HistoryCollector(controller, helper, project_root)
            _COLLECTORS[key] = collector
        collector.start()
        return collector


def reset_collectors_for_tests() -> None:
    with _COLLECTORS_LOCK:
        for collector in _COLLECTORS.values():
            collector.stop()
        _COLLECTORS.clear()


def _resolve_history_range(
    range_key: str,
    from_ts: int | None,
    to_ts: int | None,
    now: int,
) -> tuple[int, int, int]:
    if range_key == "custom":
        if (
            isinstance(from_ts, bool)
            or isinstance(to_ts, bool)
            or not isinstance(from_ts, int)
            or not isinstance(to_ts, int)
            or from_ts >= to_ts
        ):
            raise ValueError("Custom range requires from and to epoch seconds with from < to")
        span = to_ts - from_ts
        if span > MAX_RETENTION_DAYS * 86400:
            raise ValueError(f"Custom range cannot exceed {MAX_RETENTION_DAYS} days")
        return from_ts, to_ts, max(1, int(span / 240))
    span = RANGE_SECONDS.get(range_key)
    if span is None:
        raise ValueError("Unknown range")
    return now - span, now, RANGE_BUCKETS[range_key]


def _fetch_alert_events_between(
    conn: sqlite3.Connection,
    start_ts: int,
    end_ts: int,
    server_id: str | None,
) -> list[dict]:
    if server_id is None:
        rows = conn.execute(
            "SELECT * FROM alert_events WHERE ts >= ? AND ts <= ? ORDER BY ts ASC, id ASC LIMIT 200",
            (start_ts, end_ts),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM alert_events WHERE ts >= ? AND ts <= ? AND (server_id = ? OR server_id IS NULL) "
            "ORDER BY ts ASC, id ASC LIMIT 200",
            (start_ts, end_ts, server_id),
        ).fetchall()
    return [
        {
            "id": row["id"],
            "time": _iso(row["ts"]),
            "ts": row["ts"],
            "server_id": row["server_id"],
            "rule_id": row["rule_id"],
            "kind": row["kind"],
            "severity": row["severity"],
            "message": row["message"],
            "value": row["value"],
        }
        for row in rows
    ]


def _series_sources_for_points(points: list[dict]) -> dict:
    return {
        "process": "crafty-stats" if points else None,
        "tick": "mallard-bridge"
        if any(
            point.get("tps") is not None
            or point.get("mspt") is not None
            or point.get("tps_5m") is not None
            or point.get("tps_15m") is not None
            for point in points
        )
        else None,
        "world": "mallard-bridge"
        if any(point.get("entities") is not None or point.get("chunks") is not None for point in points)
        else None,
        "jvm": "mallard-bridge"
        if any(
            point.get("jvm_used_mb") is not None
            or point.get("jvm_max_mb") is not None
            or point.get("gc_runs") is not None
            or point.get("gc_time_ms") is not None
            for point in points
        )
        else None,
    }


def _stale_and_last_collected(
    project_root: str | os.PathLike,
    newest: int | None,
    now: int,
) -> tuple[bool, str | None]:
    last_collected = _iso(newest)
    if newest is None:
        return True, last_collected
    config = load_config(project_root)
    try:
        interval = int(config.get("sample_interval_seconds") or 30)
    except (TypeError, ValueError):
        interval = 30
    threshold = max(interval * 3, 90)
    try:
        stale = (now - int(newest)) > threshold
    except (TypeError, ValueError):
        stale = True
    return stale, last_collected


def _raw_server_point(row: sqlite3.Row) -> dict:
    running = bool(row["running"])
    tps = row["tps"]
    tps_5m = row["tps_5m"]
    tps_15m = row["tps_15m"]
    mspt = row["mspt"]
    entities = row["entities"]
    chunks = row["chunks"]
    jvm_used = row["jvm_mem_used_bytes"]
    jvm_max = row["jvm_mem_max_bytes"]
    gc_count = row["gc_count"]
    gc_time = row["gc_time_ms"]
    return {
        "t": _iso(row["ts"]),
        "ts": int(row["ts"]),
        "online": int(row["online"] or 0) if running else 0,
        "max": int(row["max_players"] or 0),
        "cpu": round(float(row["cpu"] or 0), 2),
        "mem_mb": round(float(row["mem_bytes"] or 0) / (1024 * 1024), 1),
        "mem_percent": round(float(row["mem_percent"] or 0), 2),
        "tps": round(float(tps), 3) if tps is not None else None,
        "tps_5m": round(float(tps_5m), 3) if tps_5m is not None else None,
        "tps_15m": round(float(tps_15m), 3) if tps_15m is not None else None,
        "mspt": round(float(mspt), 2) if mspt is not None else None,
        "entities": int(entities) if entities is not None else None,
        "chunks": int(chunks) if chunks is not None else None,
        "jvm_used_mb": round(float(jvm_used) / 1048576, 1) if jvm_used is not None else None,
        "jvm_max_mb": round(float(jvm_max) / 1048576, 1) if jvm_max is not None else None,
        "gc_runs": int(gc_count) if gc_count is not None else None,
        "gc_time_ms": round(float(gc_time), 1) if gc_time is not None else None,
        "running": running,
        "samples": 1,
    }


def get_history(
    project_root: str | os.PathLike,
    server_id: str,
    range_key: str,
    from_ts: int | None = None,
    to_ts: int | None = None,
) -> dict:
    now = int(time.time())
    start_ts, end_ts, bucket = _resolve_history_range(range_key, from_ts, to_ts, now)
    db_file = db_path(project_root)
    if not db_file.exists():
        return {
            "range": range_key,
            "from": _iso(start_ts),
            "to": _iso(end_ts),
            "bucket_seconds": bucket,
            "samples": 0,
            "points": [],
            "events": [],
            "oldest_sample": None,
            "newest_sample": None,
            "last_collected": None,
            "stale": True,
            "series_sources": _series_sources_for_points([]),
            "source": "mallard-retention",
        }
    conn = _connect(db_file)
    try:
        rows = conn.execute(
            """
            SELECT (ts / ?) * ? AS bucket_ts,
                   COUNT(*) AS n,
                   AVG(cpu) AS cpu,
                   AVG(mem_bytes) AS mem_bytes,
                   AVG(mem_percent) AS mem_percent,
                   AVG(tps) AS tps,
                   AVG(tps_5m) AS tps_5m,
                   AVG(tps_15m) AS tps_15m,
                   AVG(mspt) AS mspt,
                   AVG(entities) AS entities,
                   AVG(chunks) AS chunks,
                   AVG(jvm_mem_used_bytes) AS jvm_mem_used_bytes,
                   AVG(jvm_mem_max_bytes) AS jvm_mem_max_bytes,
                   AVG(gc_count) AS gc_count,
                   AVG(gc_time_ms) AS gc_time_ms,
                   AVG(online) AS online,
                   MAX(max_players) AS max_players,
                   AVG(running) AS running_ratio
            FROM server_samples
            WHERE server_id=? AND ts >= ? AND ts <= ?
            GROUP BY bucket_ts
            ORDER BY bucket_ts ASC
            LIMIT ?
            """,
            (bucket, bucket, server_id, start_ts, end_ts, MAX_REPORTS_LIMIT),
        ).fetchall()
        total = conn.execute(
            "SELECT COUNT(*) AS c FROM server_samples WHERE server_id=? AND ts >= ? AND ts <= ?",
            (server_id, start_ts, end_ts),
        ).fetchone()["c"]
        oldest = conn.execute("SELECT MIN(ts) AS m FROM server_samples WHERE server_id=?", (server_id,)).fetchone()["m"]
        newest = conn.execute("SELECT MAX(ts) AS m FROM server_samples WHERE server_id=?", (server_id,)).fetchone()["m"]
        events = _fetch_alert_events_between(conn, start_ts, end_ts, server_id)
    finally:
        conn.close()
    points = []
    for row in rows:
        running = float(row["running_ratio"] or 0) >= 0.5
        cpu = row["cpu"]
        mem_bytes = row["mem_bytes"]
        mem_percent = row["mem_percent"]
        tps_5m = row["tps_5m"]
        tps_15m = row["tps_15m"]
        entities = row["entities"]
        chunks = row["chunks"]
        jvm_used = row["jvm_mem_used_bytes"]
        jvm_max = row["jvm_mem_max_bytes"]
        gc_count = row["gc_count"]
        gc_time = row["gc_time_ms"]
        points.append(
            {
                "t": _iso(row["bucket_ts"]),
                "ts": int(row["bucket_ts"]),
                "online": int(round(row["online"] or 0)) if running else 0,
                "max": int(row["max_players"] or 0),
                "cpu": round(float(cpu or 0), 2),
                "mem_mb": round(float(mem_bytes or 0) / (1024 * 1024), 1),
                "mem_percent": round(float(mem_percent or 0), 2),
                "tps": round(float(row["tps"]), 3) if row["tps"] is not None else None,
                "tps_5m": round(float(tps_5m), 3) if tps_5m is not None else None,
                "tps_15m": round(float(tps_15m), 3) if tps_15m is not None else None,
                "mspt": round(float(row["mspt"]), 2) if row["mspt"] is not None else None,
                "entities": int(round(entities)) if entities is not None else None,
                "chunks": int(round(chunks)) if chunks is not None else None,
                "jvm_used_mb": round(float(jvm_used) / 1048576, 1) if jvm_used is not None else None,
                "jvm_max_mb": round(float(jvm_max) / 1048576, 1) if jvm_max is not None else None,
                "gc_runs": int(round(gc_count)) if gc_count is not None else None,
                "gc_time_ms": round(float(gc_time), 1) if gc_time is not None else None,
                "running": running,
                "samples": int(row["n"]),
            }
        )
    stale, last_collected = _stale_and_last_collected(project_root, newest, now)
    return {
        "range": range_key,
        "from": _iso(start_ts),
        "to": _iso(end_ts),
        "bucket_seconds": bucket,
        "samples": int(total or 0),
        "points": points,
        "events": events,
        "oldest_sample": _iso(oldest),
        "newest_sample": _iso(newest),
        "last_collected": last_collected,
        "stale": stale,
        "series_sources": _series_sources_for_points(points),
        "source": "mallard-retention",
    }


def get_host_history(
    project_root: str | os.PathLike,
    range_key: str,
    from_ts: int | None = None,
    to_ts: int | None = None,
) -> dict:
    now = int(time.time())
    start_ts, end_ts, bucket = _resolve_history_range(range_key, from_ts, to_ts, now)
    db_file = db_path(project_root)
    if not db_file.exists():
        return {
            "range": range_key,
            "from": _iso(start_ts),
            "to": _iso(end_ts),
            "bucket_seconds": bucket,
            "samples": 0,
            "points": [],
            "oldest_sample": None,
            "newest_sample": None,
            "last_collected": None,
            "stale": True,
            "source": "mallard-retention",
        }
    conn = _connect(db_file)
    try:
        rows = conn.execute(
            """
            SELECT (ts / ?) * ? AS bucket_ts,
                   COUNT(*) AS n,
                   AVG(cpu) AS cpu,
                   AVG(mem_percent) AS mem_percent,
                   AVG(disk_free_percent) AS disk_free_percent,
                   AVG(disk_free_bytes) AS disk_free_bytes,
                   AVG(disk_read_bps) AS disk_read_bps,
                   AVG(disk_write_bps) AS disk_write_bps,
                   AVG(net_sent_bps) AS net_sent_bps,
                   AVG(net_recv_bps) AS net_recv_bps
            FROM host_samples
            WHERE ts >= ? AND ts <= ?
            GROUP BY bucket_ts
            ORDER BY bucket_ts ASC
            LIMIT ?
            """,
            (bucket, bucket, start_ts, end_ts, MAX_REPORTS_LIMIT),
        ).fetchall()
        total = conn.execute(
            "SELECT COUNT(*) AS c FROM host_samples WHERE ts >= ? AND ts <= ?",
            (start_ts, end_ts),
        ).fetchone()["c"]
        oldest = conn.execute("SELECT MIN(ts) AS m FROM host_samples").fetchone()["m"]
        newest = conn.execute("SELECT MAX(ts) AS m FROM host_samples").fetchone()["m"]
    finally:
        conn.close()
    points = []
    for row in rows:
        cpu = row["cpu"]
        mem_percent = row["mem_percent"]
        disk_free_percent = row["disk_free_percent"]
        disk_free_bytes = row["disk_free_bytes"]
        disk_read_bps = row["disk_read_bps"]
        disk_write_bps = row["disk_write_bps"]
        net_sent_bps = row["net_sent_bps"]
        net_recv_bps = row["net_recv_bps"]
        points.append(
            {
                "t": _iso(row["bucket_ts"]),
                "ts": int(row["bucket_ts"]),
                "cpu": round(float(cpu), 2) if cpu is not None else None,
                "mem_percent": round(float(mem_percent), 2) if mem_percent is not None else None,
                "disk_free_percent": round(float(disk_free_percent), 2)
                if disk_free_percent is not None
                else None,
                "disk_free_bytes": int(round(float(disk_free_bytes))) if disk_free_bytes is not None else None,
                "disk_read_bps": round(float(disk_read_bps), 1) if disk_read_bps is not None else None,
                "disk_write_bps": round(float(disk_write_bps), 1) if disk_write_bps is not None else None,
                "net_sent_bps": round(float(net_sent_bps), 1) if net_sent_bps is not None else None,
                "net_recv_bps": round(float(net_recv_bps), 1) if net_recv_bps is not None else None,
                "samples": int(row["n"]),
            }
        )
    stale, last_collected = _stale_and_last_collected(project_root, newest, now)
    return {
        "range": range_key,
        "from": _iso(start_ts),
        "to": _iso(end_ts),
        "bucket_seconds": bucket,
        "samples": int(total or 0),
        "points": points,
        "oldest_sample": _iso(oldest),
        "newest_sample": _iso(newest),
        "last_collected": last_collected,
        "stale": stale,
        "source": "mallard-retention",
    }


def get_active_alerts(project_root: str | os.PathLike, server_id: str | None = None) -> list[dict]:
    db_file = db_path(project_root)
    if not db_file.exists():
        return []
    config = load_config(project_root)
    conn = _connect(db_file)
    try:
        if server_id is None:
            rows = conn.execute("SELECT * FROM alert_state WHERE firing=1 ORDER BY updated_ts DESC").fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM alert_state WHERE firing=1 AND (server_id=? OR server_id IS NULL) ORDER BY updated_ts DESC",
                (server_id,),
            ).fetchall()
    finally:
        conn.close()
    active = []
    for row in rows:
        rule = config["rules"].get(row["rule_id"]) or DEFAULT_RULES.get(row["rule_id"], {})
        active.append(
            {
                "key": row["rule_key"],
                "rule_id": row["rule_id"],
                "label": str(rule.get("label") or row["rule_id"]),
                "server_id": row["server_id"],
                "since": _iso(row["since_ts"]),
                "last_notified": _iso(row["last_notified_ts"]),
                "value": row["last_value"],
                "message": row["last_message"] or "",
                "severity": "warning",
            }
        )
    return active


def get_alert_events(
    project_root: str | os.PathLike,
    server_id: str | None = None,
    limit: int = 100,
) -> list[dict]:
    db_file = db_path(project_root)
    if not db_file.exists():
        return []
    limit = max(1, min(int(limit), 500))
    conn = _connect(db_file)
    try:
        if server_id is None:
            rows = conn.execute("SELECT * FROM alert_events ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM alert_events WHERE server_id=? OR server_id IS NULL ORDER BY id DESC LIMIT ?",
                (server_id, limit),
            ).fetchall()
    finally:
        conn.close()
    return [
        {
            "id": row["id"],
            "time": _iso(row["ts"]),
            "server_id": row["server_id"],
            "rule_id": row["rule_id"],
            "kind": row["kind"],
            "severity": row["severity"],
            "message": row["message"],
            "value": row["value"],
            "discord_status": row["discord_status"],
        }
        for row in rows
    ]


def get_correlation_data(
    project_root: str | os.PathLike,
    server_id: str,
    ts: int,
    window_seconds: int = 60,
) -> dict:
    if isinstance(ts, bool) or not isinstance(ts, int) or ts <= 0:
        raise ValueError("ts must be a positive integer epoch timestamp")
    if (
        isinstance(window_seconds, bool)
        or not isinstance(window_seconds, int)
        or not (5 <= window_seconds <= 300)
    ):
        raise ValueError("window_seconds must be an integer between 5 and 300")
    from_ts = max(0, ts - window_seconds)
    to_ts = ts + window_seconds
    result = {
        "ts": ts,
        "window_seconds": window_seconds,
        "from": _iso(from_ts),
        "to": _iso(to_ts),
        "from_ts": from_ts,
        "to_ts": to_ts,
        "sample": None,
        "before": None,
        "after": None,
        "alerts": {"active": [], "events": []},
        "events": [],
        "source": "mallard-retention",
    }
    db_file = db_path(project_root)
    if not db_file.exists():
        return result
    conn = _connect(db_file)
    try:
        sample_row = conn.execute(
            "SELECT * FROM server_samples WHERE server_id=? ORDER BY ABS(ts - ?) ASC, ts ASC LIMIT 1",
            (server_id, ts),
        ).fetchone()
        before_row = conn.execute(
            "SELECT * FROM server_samples WHERE server_id=? AND ts < ? ORDER BY ts DESC LIMIT 1",
            (server_id, ts),
        ).fetchone()
        after_row = conn.execute(
            "SELECT * FROM server_samples WHERE server_id=? AND ts > ? ORDER BY ts ASC LIMIT 1",
            (server_id, ts),
        ).fetchone()
        events = _fetch_alert_events_between(conn, from_ts, to_ts, server_id)
    finally:
        conn.close()
    sample = _raw_server_point(sample_row) if sample_row is not None else None
    if sample is not None and sample_row is not None:
        sample_ts = int(sample_row["ts"])
        sample["age_seconds"] = abs(sample_ts - ts)
        sample["distance_seconds"] = sample_ts - ts
    result["sample"] = sample
    result["before"] = _raw_server_point(before_row) if before_row is not None else None
    result["after"] = _raw_server_point(after_row) if after_row is not None else None
    result["events"] = events
    result["alerts"] = {"active": get_active_alerts(project_root, server_id), "events": events}
    return result


def get_monitoring_stats(project_root: str | os.PathLike, collector: HistoryCollector | None = None) -> dict:
    db_file = db_path(project_root)
    stats = {
        "host_samples": 0,
        "server_samples": 0,
        "event_count": 0,
        "oldest_sample": None,
        "newest_sample": None,
        "db_bytes": 0,
        "collector_alive": bool(collector and collector.alive()),
        "last_collection": collector.last_collection if collector else None,
    }
    if not db_file.exists():
        return stats
    try:
        stats["db_bytes"] = db_file.stat().st_size
    except OSError:
        pass
    conn = _connect(db_file)
    try:
        stats["host_samples"] = int(conn.execute("SELECT COUNT(*) AS c FROM host_samples").fetchone()["c"])
        stats["server_samples"] = int(conn.execute("SELECT COUNT(*) AS c FROM server_samples").fetchone()["c"])
        stats["event_count"] = int(conn.execute("SELECT COUNT(*) AS c FROM alert_events").fetchone()["c"])
        oldest = conn.execute(
            "SELECT MIN(ts) AS m FROM (SELECT ts FROM host_samples UNION ALL SELECT ts FROM server_samples)"
        ).fetchone()["m"]
        newest = conn.execute(
            "SELECT MAX(ts) AS m FROM (SELECT ts FROM host_samples UNION ALL SELECT ts FROM server_samples)"
        ).fetchone()["m"]
        stats["oldest_sample"] = _iso(oldest)
        stats["newest_sample"] = _iso(newest)
    finally:
        conn.close()
    return stats
