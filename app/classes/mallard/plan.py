"""Optional Plan (Player Analytics) integration helper.

Reads Plan's local webserver API (default http://127.0.0.1:8804, overridable
with MALLARD_PLAN_URL / MALLARD_PLAN_TOKEN) when the Plan plugin is present on
the managed server.  Keeps any credential backend-side and returns bounded,
sanitized player/session data for native Mallard pages.
"""

from __future__ import annotations

import html
import logging
import os
import re
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

import requests

logger = logging.getLogger(__name__)

PLAN_DEFAULT_URL = "http://127.0.0.1:8804"
TAG_RE = re.compile(r"<[^>]+>")
UUID_RE = re.compile(r"([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})")


class PlanError(Exception):
    pass


def _plugin_installed(server_path: Path) -> bool:
    plugins_dir = Path(server_path) / "plugins"
    try:
        if not plugins_dir.is_dir():
            return False
        for entry in plugins_dir.iterdir():
            name = entry.name.lower()
            if entry.is_file() and name.endswith(".jar") and "plan" in name:
                return True
            if entry.is_dir() and name == "plan":
                return True
    except OSError:
        return False
    return False


def _plan_server_uuid(server_path: Path) -> str | None:
    info = Path(server_path) / "plugins" / "Plan" / "ServerInfoFile.yml"
    try:
        text = info.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    match = re.search(r"(?im)^\s*UUID:\s*[\"']?([0-9a-fA-F-]{36})[\"']?", text)
    if match and UUID_RE.fullmatch(match.group(1)):
        return match.group(1)
    return None


def _plan_config_url(server_path: Path) -> str | None:
    info = Path(server_path) / "plugins" / "Plan" / "ServerInfoFile.yml"
    config = Path(server_path) / "plugins" / "Plan" / "config.yml"
    web_address = None
    port = 8804
    try:
        text = info.read_text(encoding="utf-8", errors="replace")
        match = re.search(r"(?im)^\s*Web_address:\s*[\"']?([^\"'\r\n]+)", text)
        if match:
            web_address = match.group(1).strip()
    except OSError:
        pass
    try:
        text = config.read_text(encoding="utf-8", errors="replace")
        match = re.search(r"(?im)^\s{4}Port:\s*(\d{2,5})\s*$", text)
        if match:
            port = int(match.group(1))
    except OSError:
        pass
    if web_address:
        parsed = urlparse(web_address)
        host = (parsed.hostname or "").lower()
        if parsed.scheme in ("http", "https") and host in ("127.0.0.1", "localhost", "::1"):
            return f"{parsed.scheme}://{parsed.netloc}"
    return f"http://127.0.0.1:{port}"


def resolve_plan_url(server_path: Path) -> tuple[str, str]:
    """Return (base_url, source) validating loopback-only no-credential URLs."""
    env_url = str(os.environ.get("MALLARD_PLAN_URL") or "").strip().rstrip("/")
    if env_url:
        parsed = urlparse(env_url)
        host = (parsed.hostname or "").lower()
        if (
            parsed.scheme not in ("http", "https")
            or host not in ("127.0.0.1", "localhost", "::1")
            or parsed.username
            or parsed.password
        ):
            raise PlanError("MALLARD_PLAN_URL must be a credential-free loopback http(s) URL")
        return env_url, "MALLARD_PLAN_URL"
    configured = _plan_config_url(server_path)
    if configured:
        return configured, "Plan config"
    return PLAN_DEFAULT_URL, "default"


def mask_url(url: str) -> str:
    try:
        parsed = urlparse(url)
        host = parsed.hostname or ""
        if parsed.port:
            host = f"{host}:{parsed.port}"
        return f"{parsed.scheme}://{host}"
    except Exception:
        return "configured"


def _headers() -> dict:
    headers = {"Accept": "application/json"}
    token = str(os.environ.get("MALLARD_PLAN_TOKEN") or "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _request_json(url: str, path: str, params: dict | None = None, timeout: float = 3.0):
    if not url.startswith(("http://127.0.0.1", "http://localhost", "https://127.0.0.1", "https://localhost", "http://[::1]", "https://[::1]")):
        raise PlanError("Plan URL must be loopback-only")
    try:
        response = requests.get(
            f"{url}{path}",
            params=params or {},
            headers=_headers(),
            timeout=timeout,
        )
    except requests.exceptions.RequestException as exc:
        raise PlanError(f"Plan webserver is unreachable ({type(exc).__name__})") from exc
    if response.status_code == 401 or response.status_code == 403:
        raise PlanError(f"Plan API rejected the request (HTTP {response.status_code}); check Plan authentication/token")
    if response.status_code != 200:
        raise PlanError(f"Plan API returned HTTP {response.status_code}")
    if len(response.content) > 6 * 1024 * 1024:
        raise PlanError("Plan API response is too large")
    try:
        return response.json()
    except ValueError as exc:
        raise PlanError("Plan API returned unreadable JSON") from exc


def _clean_text(value: object, limit: int = 120) -> str:
    text = TAG_RE.sub("", str(value or ""))
    text = html.unescape(text).strip()
    return text[:limit]


def _to_ms(value: object) -> int | None:
    if isinstance(value, dict):
        value = value.get("v")
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return int(value)
    if isinstance(value, str) and value.strip().replace(".", "", 1).isdigit():
        try:
            return int(float(value))
        except ValueError:
            return None
    return None


def _iso_ms(value: int | None) -> str | None:
    if value is None:
        return None
    try:
        return datetime.fromtimestamp(value / 1000.0).isoformat(timespec="seconds")
    except (OverflowError, OSError, ValueError):
        return None


def _parse_players(raw: object) -> list[dict]:
    if not isinstance(raw, dict) or not isinstance(raw.get("data"), list):
        return []
    players = []
    for row in raw["data"][:500]:
        if not isinstance(row, dict):
            continue
        name = _clean_text(row.get("name"), 32)
        if not name:
            continue
        playtime_ms = _to_ms(row.get("activePlaytime"))
        sessions_raw = row.get("sessions")
        try:
            sessions = int(str(sessions_raw).replace(",", "").strip())
        except (TypeError, ValueError):
            sessions = None
        players.append(
            {
                "name": name,
                "playtime_seconds": int((playtime_ms or 0) / 1000),
                "sessions": sessions,
                "last_seen": _iso_ms(_to_ms(row.get("seen"))),
                "registered_at": _iso_ms(_to_ms(row.get("registered"))),
                "activity_index": _clean_text((row.get("index") or {}).get("d") if isinstance(row.get("index"), dict) else "", 60),
                "geolocation": _clean_text(row.get("geolocation"), 60),
            }
        )
    players.sort(key=lambda p: (-int(p.get("playtime_seconds") or 0), p["name"].lower()))
    return players


def _parse_sessions(raw: object, now_ms: int | None = None) -> list[dict]:
    if not isinstance(raw, list):
        return []
    sessions = []
    for item in raw[:2000]:
        if not isinstance(item, dict):
            continue
        name = _clean_text(item.get("playerName") or item.get("name"), 32)
        if not name:
            continue
        start_ms = _to_ms(item.get("start"))
        end_ms = _to_ms(item.get("end"))
        length_ms = _to_ms(item.get("length"))
        if length_ms is None and start_ms is not None and end_ms is not None:
            length_ms = max(0, end_ms - start_ms)
        most_world = _clean_text(item.get("mostUsedWorld"), 80)
        if not most_world and isinstance(item.get("worldSeries"), list):
            parts = []
            for w in item["worldSeries"][:3]:
                if isinstance(w, dict) and w.get("name"):
                    parts.append(str(w["name"])[:40])
            most_world = ", ".join(parts)
        sessions.append(
            {
                "player": name,
                "start": _iso_ms(start_ms),
                "end": _iso_ms(end_ms),
                "duration_seconds": int((length_ms or 0) / 1000),
                "world": most_world,
                "server_name": _clean_text(item.get("serverName"), 80),
                "deaths": max(0, int(item.get("deaths") or 0)) if isinstance(item.get("deaths"), (int, float)) else 0,
                "mob_kills": max(0, int(item.get("mobKills") or 0)) if isinstance(item.get("mobKills"), (int, float)) else 0,
                "online": bool(item.get("online")) if "online" in item else False,
                "_start_ms": start_ms or 0,
            }
        )
    sessions.sort(key=lambda s: s["_start_ms"], reverse=True)
    for s in sessions:
        s.pop("_start_ms", None)
    return sessions[:60]


def get_plan_status(server_path: Path, timeout: float = 2.0) -> dict:
    detected = _plugin_installed(server_path)
    if not detected and not os.environ.get("MALLARD_PLAN_URL"):
        return {
            "detected": False,
            "available": False,
            "reason": "No Plan plugin detected in the server plugins directory and MALLARD_PLAN_URL is not configured",
            "players": [],
            "sessions": [],
            "server_uuid": None,
            "source_url": None,
        }
    try:
        base_url, source = resolve_plan_url(server_path)
    except PlanError as exc:
        return {
            "detected": detected,
            "available": False,
            "reason": str(exc),
            "players": [],
            "sessions": [],
            "server_uuid": _plan_server_uuid(server_path),
            "source_url": None,
        }
    server_uuid = _plan_server_uuid(server_path)
    params = {"server": server_uuid} if server_uuid else None
    try:
        players_raw = _request_json(base_url, "/v1/players", params=params, timeout=timeout)
        sessions_raw = _request_json(base_url, "/v1/sessions", params=params, timeout=timeout)
    except PlanError as exc:
        reason = f"Plan plugin detected but its API is unavailable: {exc}"
        if detected and not os.environ.get("MALLARD_PLAN_URL"):
            reason += " (configure Plan's webserver port or set MALLARD_PLAN_URL)"
        return {
            "detected": detected,
            "available": False,
            "reason": reason,
            "players": [],
            "sessions": [],
            "server_uuid": server_uuid,
            "source_url": mask_url(base_url),
        }
    players = _parse_players(players_raw)
    sessions = _parse_sessions(sessions_raw)
    return {
        "detected": True,
        "available": True,
        "reason": f"Connected to Plan's local API ({mask_url(base_url)}); Plan API v1 responded with real player and session data",
        "players": players,
        "sessions": sessions,
        "server_uuid": server_uuid,
        "source_url": mask_url(base_url),
        "source": source,
    }
