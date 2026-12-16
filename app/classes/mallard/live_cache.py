"""Shared background live-statistics cache for Mallard.

Crafty's on-demand ``get_raw_server_stats`` call samples process CPU with a
0.5 second blocking wait and pings the game port.  Calling it inside request
handlers made the first Overview/dashboard request after a cache window stall
for ~0.5 s.  This module keeps one background thread per profile that refreshes
running servers away from the request path.  Request handlers read the latest
snapshot immediately and never block on process sampling or the game ping.

Refresh cadence is demand aware: while API clients/dashboards are active the
thread refreshes every ~2.5 s; with no recent demand it slows to ~20 s while
still keeping the shared stream and alert/history collection warm.  The
background thread also primes the non-blocking host CPU counter so the Host
endpoint does not need a 0.1 s sleep.
"""

from __future__ import annotations

import logging
import threading
import time
from copy import deepcopy
from datetime import datetime

logger = logging.getLogger(__name__)

ACTIVE_WINDOW_SECONDS = 25.0
ACTIVE_REFRESH_SECONDS = 2.5
IDLE_REFRESH_SECONDS = 20.0
LOOP_TICK_SECONDS = 0.5


class LiveStatsCache:
    def __init__(self, controller, project_root: str) -> None:
        self.controller = controller
        self.project_root = str(project_root)
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._entries: dict[str, dict] = {}
        self._last_refresh: dict[str, float] = {}
        self._demand_until: dict[str, float] = {}
        self._extra_ids: set[str] = set()
        self._last_demand = 0.0
        self._host_snapshot: dict | None = None
        self._host_updated = 0.0
        self._host_updated_real = 0.0
        self._swap_percent: float | None = None
        self._swap_checked = 0.0

    # ---------------------------------------------------------------- lifecycle
    def start(self) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop.clear()
            self._thread = threading.Thread(
                target=self._run, daemon=True, name="mallard-live-stats"
            )
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()

    def alive(self) -> bool:
        return bool(self._thread is not None and self._thread.is_alive())

    # ---------------------------------------------------------------- request path
    def touch(self, server_id: str) -> None:
        """Record demand for a server from an API request (non-blocking)."""
        now = time.monotonic()
        with self._lock:
            self._last_demand = now
            self._demand_until[server_id] = now + ACTIVE_WINDOW_SECONDS
            self._extra_ids.add(server_id)
            last = self._last_refresh.get(server_id)
            due = last is None or (now - last) >= ACTIVE_REFRESH_SECONDS
        if due:
            self._wake.set()

    def get(self, server_id: str) -> dict | None:
        with self._lock:
            entry = self._entries.get(server_id)
            if not entry:
                return None
            data = entry.get("data")
            return deepcopy(data) if isinstance(data, dict) else None

    def invalidate(self, server_id: str | None = None) -> None:
        with self._lock:
            if server_id is None:
                self._entries.clear()
                self._last_refresh.clear()
            else:
                self._entries.pop(server_id, None)
                self._last_refresh.pop(server_id, None)
        self._wake.set()

    def host_snapshot(self) -> dict | None:
        with self._lock:
            snap = self._host_snapshot
            return dict(snap) if isinstance(snap, dict) else None

    def _refresh_host_snapshot(self) -> None:
        try:
            import psutil
        except Exception:
            return
        now = time.monotonic()
        snap: dict = {}
        try:
            snap["cpu_percent"] = round(float(psutil.cpu_percent(interval=None)), 2)
        except Exception:
            snap["cpu_percent"] = None
        try:
            snap["cpu_cores_logical"] = psutil.cpu_count()
            snap["cpu_cores_physical"] = psutil.cpu_count(logical=False)
        except Exception:
            snap["cpu_cores_logical"] = None
            snap["cpu_cores_physical"] = None
        try:
            freq = psutil.cpu_freq()
            snap["cpu_freq_mhz"] = (
                round(freq.current, 0)
                if freq and getattr(freq, "current", None)
                else None
            )
        except Exception:
            snap["cpu_freq_mhz"] = None
        try:
            load = psutil.getloadavg()
            snap["load_avg"] = list(load) or None
        except Exception:
            snap["load_avg"] = None
        try:
            vm = psutil.virtual_memory()
            snap["mem_total"] = vm.total
            snap["mem_used"] = vm.used
            snap["mem_percent"] = vm.percent
        except Exception:
            snap["mem_total"] = None
            snap["mem_used"] = None
            snap["mem_percent"] = None
        if self._swap_checked == 0.0 or now - self._swap_checked >= 30.0:
            try:
                self._swap_percent = psutil.swap_memory().percent
            except Exception:
                self._swap_percent = None
            self._swap_checked = now
        snap["swap_percent"] = self._swap_percent
        try:
            dio = psutil.disk_io_counters()
            snap["disk_read_bytes"] = getattr(dio, "read_bytes", None)
            snap["disk_write_bytes"] = getattr(dio, "write_bytes", None)
            snap["disk_read_count"] = getattr(dio, "read_count", None)
            snap["disk_write_count"] = getattr(dio, "write_count", None)
        except Exception:
            snap["disk_read_bytes"] = snap["disk_write_bytes"] = None
            snap["disk_read_count"] = snap["disk_write_count"] = None
        try:
            net = psutil.net_io_counters()
            snap["net_bytes_sent"] = getattr(net, "bytes_sent", None)
            snap["net_bytes_recv"] = getattr(net, "bytes_recv", None)
            snap["net_packets_sent"] = getattr(net, "packets_sent", None)
            snap["net_packets_recv"] = getattr(net, "packets_recv", None)
        except Exception:
            snap["net_bytes_sent"] = snap["net_bytes_recv"] = None
            snap["net_packets_sent"] = snap["net_packets_recv"] = None
        try:
            boot = psutil.boot_time()
            snap["boot_time"] = boot or None
        except Exception:
            snap["boot_time"] = None
        with self._lock:
            self._host_snapshot = snap
            self._host_updated = time.monotonic()

    # ---------------------------------------------------------------- worker
    def _server_ids(self) -> list[str]:
        try:
            rows = self.controller.servers.get_all_defined_servers() or []
        except Exception as exc:
            logger.debug("Mallard live stats server list failed: %s", exc)
            return []
        ids: list[str] = []
        for row in rows:
            sid = str(row.get("server_id") or "")
            if sid:
                ids.append(sid)
        return ids

    def _refresh_one(self, server_id: str, now: float) -> None:
        try:
            srv = self.controller.servers.get_server_obj_optional(server_id)
        except Exception:
            srv = None
        if srv is None:
            with self._lock:
                self._entries.pop(server_id, None)
                self._last_refresh.pop(server_id, None)
                self._extra_ids.discard(server_id)
            return
        try:
            running = bool(srv.check_running())
        except Exception:
            running = False
        if not running:
            with self._lock:
                self._entries.pop(server_id, None)
                self._last_refresh[server_id] = now
            return
        try:
            live = srv.get_raw_server_stats(server_id)
        except Exception as exc:
            logger.debug("Mallard background live stats failed for %s: %s", server_id, exc)
            live = None
        with self._lock:
            self._last_refresh[server_id] = time.monotonic()
            if isinstance(live, dict) and live.get("running"):
                # Crafty's raw stats dict has no sample timestamp; record when
                # this background snapshot was taken so the UI can report the
                # real collection time and distinguish fresh vs stale data.
                live = dict(live)
                live["created"] = datetime.now()
                self._entries[server_id] = {
                    "data": live,
                    "refreshed_at": time.monotonic(),
                }
            elif not running:
                self._entries.pop(server_id, None)

    def _run(self) -> None:
        try:
            import psutil

            psutil.cpu_percent(interval=None)
        except Exception:
            psutil = None  # type: ignore[assignment]
        ids: list[str] = []
        ids_at = 0.0
        self._refresh_host_snapshot()
        while not self._stop.is_set():
            now = time.monotonic()
            with self._lock:
                active = (now - self._last_demand) < ACTIVE_WINDOW_SECONDS
            if now - self._host_updated >= (2.0 if active else 10.0):
                self._refresh_host_snapshot()
            now = time.monotonic()
            with self._lock:
                active = (now - self._last_demand) < ACTIVE_WINDOW_SECONDS
            if not ids or (now - ids_at) >= (4.0 if active else 20.0):
                ids = self._server_ids()
                ids_at = time.monotonic()
                with self._lock:
                    known = set(ids)
                    for sid in list(self._extra_ids):
                        if sid not in known and sid not in self._entries:
                            self._extra_ids.discard(sid)
            with self._lock:
                all_ids = list(dict.fromkeys([*ids, *self._extra_ids]))
                active = (now - self._last_demand) < ACTIVE_WINDOW_SECONDS
                due_ids = []
                for sid in all_ids:
                    last = self._last_refresh.get(sid)
                    interval = ACTIVE_REFRESH_SECONDS if active else IDLE_REFRESH_SECONDS
                    demand = self._demand_until.get(sid, 0.0)
                    if demand > now and last is not None:
                        interval = ACTIVE_REFRESH_SECONDS
                    if last is None or (now - last) >= interval:
                        due_ids.append(sid)
            for sid in due_ids:
                if self._stop.is_set():
                    break
                self._refresh_one(sid, time.monotonic())
            wait_for = LOOP_TICK_SECONDS if active else 1.0
            self._wake.wait(timeout=wait_for)
            self._wake.clear()


_CACHES: dict[str, LiveStatsCache] = {}
_CACHES_LOCK = threading.Lock()


def get_live_cache(controller, project_root: str) -> LiveStatsCache:
    key = str(project_root)
    with _CACHES_LOCK:
        cache = _CACHES.get(key)
        if cache is None:
            cache = LiveStatsCache(controller, key)
            _CACHES[key] = cache
        cache.start()
        return cache


def reset_live_caches_for_tests() -> None:
    with _CACHES_LOCK:
        for cache in _CACHES.values():
            cache.stop()
        _CACHES.clear()
