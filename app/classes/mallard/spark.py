"""spark profiler integration helpers.

Reads the server's recent log to detect the bundled/plugin spark profiler,
to see whether a profiling session is active and to collect retained report
links.  It never invents reports and never contacts spark.lucko.me.
"""

from __future__ import annotations

import json
import os
import re
from datetime import datetime, timedelta
from pathlib import Path

SPARK_URL_RE = re.compile(r"https://spark\.lucko\.me/[A-Za-z0-9]+")
LOG_TIME_RE = re.compile(r"^\[(\d{2}):(\d{2}):(\d{2})\]")
TIMEOUT_RE = re.compile(r"running for (\d+)s", re.IGNORECASE)
MAX_REPORT_REFERENCES = 25

RUNNING_MARKERS = ("Profiler is now running!",)
DONE_MARKERS = (
    "Profiler stopped & upload complete",
    "The active profiler has completed",
    "Profiler has stopped",
)
DETECT_MARKERS = (
    "This server bundles the spark profiler",
    "[spark]",
)


def read_recent_lines(log_path: str | os.PathLike, max_lines: int = 1500) -> list[str]:
    try:
        with open(log_path, "r", encoding="utf-8", errors="replace") as handle:
            lines = handle.readlines()
    except OSError:
        return []
    return [line.rstrip("\r\n") for line in lines[-max_lines:]]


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


def _epoch(ts: datetime | None) -> float | None:
    if ts is None:
        return None
    return ts.timestamp()


def analyze_spark_log(lines: list[str], now: datetime | None = None) -> dict:
    """Return active session state and report links found in log lines."""
    now = now or datetime.now()
    reports: list[dict] = []
    seen_urls: set[str] = set()
    active_started: datetime | None = None
    active_line_index: int | None = None
    active_done = True
    timeout_seconds: int | None = None
    for idx, line in enumerate(lines):
        ts = _parse_log_time(line, now)
        if any(marker in line for marker in RUNNING_MARKERS):
            active_started = ts or now
            active_line_index = idx
            active_done = False
            timeout_seconds = None
            continue
        if not active_done and timeout_seconds is None and idx <= (active_line_index or 0) + 25:
            match = TIMEOUT_RE.search(line)
            if match:
                timeout_seconds = int(match.group(1))
        if any(marker in line for marker in DONE_MARKERS):
            # The active profiler run has ended; a report URL follows shortly.
            if not active_done:
                active_done = True
        for match in SPARK_URL_RE.finditer(line):
            url = match.group(0)
            if url in seen_urls:
                continue
            seen_urls.add(url)
            created = ts or now
            reports.append(
                {
                    "url": url,
                    "id": url.rsplit("/", 1)[-1],
                    "created_at": created.isoformat(timespec="seconds"),
                    "source": "server log",
                }
            )
    active = None
    if not active_done and active_started is not None:
        timeout = timeout_seconds or 30
        elapsed = max(0, int((now - active_started).total_seconds()))
        active = {
            "started_at": active_started.isoformat(timespec="seconds"),
            "timeout_seconds": timeout,
            "elapsed_seconds": elapsed,
            "remaining_seconds": max(0, timeout - elapsed),
            "wrapping_up": elapsed >= timeout,
        }
    reports.sort(key=lambda item: item["created_at"], reverse=True)
    return {"active": active, "reports": reports}


def detect_spark(server_path: Path, lines: list[str], server_version: str = "") -> dict:
    """Detect spark honestly from plugin files or the server log."""
    plugins_dir = Path(server_path) / "plugins"
    jar_names: list[str] = []
    config_present = False
    try:
        if plugins_dir.is_dir():
            for entry in plugins_dir.iterdir():
                name = entry.name.lower()
                if entry.is_file() and name.endswith(".jar") and "spark" in name:
                    jar_names.append(entry.name)
                if entry.is_dir() and name == "spark":
                    config_present = True
                    config_file = entry / "config.json"
                    if config_file.is_file():
                        config_present = True
    except OSError:
        pass
    if jar_names:
        return {
            "available": True,
            "source": "plugin",
            "reason": f"spark plugin jar detected ({', '.join(jar_names[:3])})",
            "jars": jar_names,
            "config_present": config_present,
        }
    log_marker = next(
        (marker for marker in DETECT_MARKERS if any(marker in line for line in lines)),
        None,
    )
    if log_marker:
        return {
            "available": True,
            "source": "bundled",
            "reason": "spark profiler reported in the server log (bundled with Paper)",
            "jars": [],
            "config_present": config_present,
        }
    if config_present:
        return {
            "available": True,
            "source": "configured",
            "reason": "spark configuration exists at plugins/spark (available when the server provides the spark command)",
            "jars": [],
            "config_present": True,
        }
    if str(server_version or "").strip().lower().startswith("paper"):
        return {
            "available": True,
            "source": "paper_bundled",
            "reason": "Paper includes the bundled spark profiler",
            "jars": [],
            "config_present": config_present,
        }
    return {
        "available": False,
        "source": "none",
        "reason": "spark profiler was not detected in plugins or server logs; install spark or use Paper's bundled profiler",
        "jars": [],
        "config_present": config_present,
    }


def report_store_path(project_root: str | os.PathLike, server_id: str) -> Path:
    return (
        Path(project_root)
        / "app"
        / "config"
        / "db"
        / "servers"
        / str(server_id)
        / "mallard_spark_reports.json"
    )


def load_report_references(path: Path) -> list[dict]:
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        if isinstance(data, list):
            return [item for item in data if isinstance(item, dict) and SPARK_URL_RE.fullmatch(str(item.get("url") or ""))]
    except (OSError, ValueError, TypeError):
        pass
    return []


def merge_reports(stored: list[dict], found: list[dict], limit: int = MAX_REPORT_REFERENCES) -> list[dict]:
    merged: dict[str, dict] = {}
    for item in stored + found:
        url = str(item.get("url") or "")
        if not SPARK_URL_RE.fullmatch(url):
            continue
        existing = merged.get(url)
        if existing is None:
            merged[url] = {
                "url": url,
                "id": str(item.get("id") or url.rsplit("/", 1)[-1]),
                "created_at": item.get("created_at"),
                "source": str(item.get("source") or "spark"),
            }
        elif not existing.get("created_at") and item.get("created_at"):
            existing["created_at"] = item.get("created_at")
    items = list(merged.values())
    items.sort(key=lambda item: str(item.get("created_at") or ""), reverse=True)
    return items[:limit]


def save_report_references(path: Path, reports: list[dict]) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix(".tmp")
        with open(temp, "w", encoding="utf-8") as handle:
            json.dump(reports[:MAX_REPORT_REFERENCES], handle, indent=2)
        os.replace(temp, path)
    except OSError:
        pass
