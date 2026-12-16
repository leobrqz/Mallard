"""Optional Paper companion boundary (Mallard Bridge).

Mallard Bridge is a future read-only, authenticated local channel exposed by an
optional Java plugin.  This module contains the server-side HTTP client for the
documented local protocol.  It is disabled unless BOTH ``MALLARD_BRIDGE_URL``
and ``MALLARD_BRIDGE_TOKEN`` are configured in the backend environment; with
no configuration the default provider is always unavailable, every suggestion
comes from Mallard's local version-aware index and the UI labels Basic mode.

Protocol (loopback HTTP, Bearer token, read-only; see docs/mallard/BRIDGE.md):

* ``GET /health`` -> ``{"status": "ok", "version": "1"}``
* ``GET /catalog?server_id=...`` -> ``{"commands": [CommandDef, ...]}``
* ``GET /suggest?server_id=...&user_id=...&line=...&cursor=...`` ->
  ``{"suggestions": [{"value": "...", "detail": "..."}]}``
* ``GET /telemetry?server_id=...`` -> read-only Paper telemetry (TPS, MSPT,
  JVM/GC, player ping and per-world entity/chunk counts) or
  ``{"available": false, "reason": "..."}``

The bridge must never execute a game command to answer a request.  The backend
enforces authentication, server access and permissions before calling it,
applies short timeouts, discards failed/oversized responses, and falls back to
the local index.  Command execution stays on Crafty's normal authorized path.
"""

from __future__ import annotations

import asyncio
import logging
import os
import threading
import time
import typing as t
from dataclasses import dataclass
from urllib.parse import quote

import requests

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class BridgeSuggestion:
    value: str
    detail: str = ""
    source: str = "bridge"


def _timeout_seconds() -> float:
    raw = os.environ.get("MALLARD_BRIDGE_TIMEOUT_MS", "300")
    try:
        ms = float(raw)
    except ValueError:
        ms = 300.0
    ms = max(50.0, min(ms, 2000.0))
    return ms / 1000.0


def _telemetry_timeout_seconds() -> float:
    raw = os.environ.get("MALLARD_BRIDGE_TELEMETRY_TIMEOUT_MS", "700")
    try:
        ms = float(raw)
    except ValueError:
        ms = 700.0
    ms = max(100.0, min(ms, 3000.0))
    return ms / 1000.0


def _num(value: t.Any, minimum: float | None = None, maximum: float | None = None) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    result = float(value)
    if result != result or result in (float("inf"), float("-inf")):
        return None
    if minimum is not None:
        result = max(minimum, result)
    if maximum is not None:
        result = min(maximum, result)
    return result


def clean_telemetry(raw: t.Any) -> dict:
    """Validate and bound the optional Paper telemetry snapshot."""
    if not isinstance(raw, dict):
        return {"available": False, "reason": "Mallard Bridge returned no telemetry"}
    if not raw.get("available"):
        return {
            "available": False,
            "reason": str(raw.get("reason") or "telemetry unavailable")[:160],
        }
    tps_raw = raw.get("tps") if isinstance(raw.get("tps"), list) else []
    tps = []
    for item in tps_raw[:3]:
        value = _num(item, 0.0, 20.0)
        if value is not None:
            tps.append(round(value, 3))
    mspt = _num(raw.get("mspt"), 0.0, 600000.0)
    jvm_raw = raw.get("jvm") if isinstance(raw.get("jvm"), dict) else {}
    gc = []
    for item in (jvm_raw.get("garbage_collectors") or [])[:16]:
        if not isinstance(item, dict):
            continue
        gc.append(
            {
                "name": str(item.get("name") or "GC")[:80],
                "count": int(_num(item.get("count"), -1, 1e12) or -1),
                "time_ms": int(_num(item.get("time_ms"), -1, 1e12) or -1),
            }
        )
    jvm = {
        "used_bytes": int(_num(jvm_raw.get("used_bytes"), 0, 1e15) or 0),
        "total_bytes": int(_num(jvm_raw.get("total_bytes"), 0, 1e15) or 0),
        "max_bytes": int(_num(jvm_raw.get("max_bytes"), 0, 1e15) or 0),
        "uptime_ms": int(_num(jvm_raw.get("uptime_ms"), 0, 1e15) or 0),
        "garbage_collectors": gc,
    }
    players = []
    for item in (raw.get("players") or [])[:200]:
        if not isinstance(item, dict):
            continue
        name = item.get("name")
        if not isinstance(name, str) or not name.strip():
            continue
        players.append(
            {
                "name": name.strip()[:32],
                "ping_ms": int(_num(item.get("ping_ms"), 0, 60000) or 0),
                "world": str(item.get("world") or "")[:80],
            }
        )
    worlds = []
    for item in (raw.get("worlds") or [])[:50]:
        if not isinstance(item, dict):
            continue
        name = item.get("name")
        if not isinstance(name, str) or not name.strip():
            continue
        worlds.append(
            {
                "name": name.strip()[:80],
                "players": int(_num(item.get("players"), 0, 1e6) or 0),
                "entities": int(_num(item.get("entities"), 0, 1e7) or 0),
                "loaded_chunks": int(_num(item.get("loaded_chunks"), 0, 1e7) or 0),
            }
        )
    captured = _num(raw.get("captured_at_ms"), 0, 1e15)
    return {
        "available": True,
        "source": "mallard-bridge",
        "captured_at_ms": int(captured) if captured is not None else None,
        "tps": tps,
        "mspt": round(mspt, 2) if mspt is not None else None,
        "jvm": jvm,
        "players": players,
        "worlds": worlds,
    }


def _clean_suggestions(raw: t.Any) -> list[BridgeSuggestion]:
    if not isinstance(raw, list):
        return []
    cleaned: list[BridgeSuggestion] = []
    seen: set[str] = set()
    for item in raw[:80]:
        if isinstance(item, dict):
            value = item.get("value")
            detail = item.get("detail") or item.get("summary") or ""
        elif isinstance(item, str):
            value, detail = item, ""
        else:
            continue
        if not isinstance(value, str):
            continue
        value = value.strip()[:128]
        detail = str(detail)[:200]
        if not value or any(ch in value for ch in ("\n", "\r", "\x00")) or value in seen:
            continue
        seen.add(value)
        cleaned.append(BridgeSuggestion(value=value, detail=detail))
    return cleaned


class CompletionProvider(t.Protocol):
    """Contract for Mallard Bridge providers."""

    async def status(self, server_id: str) -> dict:
        """Return ``{available, mode, reason, provider}``."""

    async def catalog(self, server_id: str) -> t.Optional[list[dict]]:
        """Return version-specific command metadata or ``None``."""

    async def suggest(
        self, server_id: str, user_id: int, line: str, cursor: int
    ) -> t.Optional[list[BridgeSuggestion]]:
        """Return read-only suggestions or ``None`` when unavailable."""

    async def telemetry(self, server_id: str) -> dict:
        """Return a bounded read-only telemetry snapshot or unavailable state."""


class NullBridgeProvider:
    """Default provider used until an operator configures a local bridge."""

    REASON = "Paper bridge not installed"

    async def status(self, server_id: str) -> dict:
        return {
            "available": False,
            "mode": "basic",
            "reason": self.REASON,
            "provider": "local-index",
        }

    async def catalog(self, server_id: str) -> t.Optional[list[dict]]:
        return None

    async def suggest(
        self, server_id: str, user_id: int, line: str, cursor: int
    ) -> t.Optional[list[BridgeSuggestion]]:
        return None

    async def telemetry(self, server_id: str) -> dict:
        return {"available": False, "reason": self.REASON}


class HttpBridgeProvider:
    """Authenticated loopback HTTP client for the optional Paper plugin."""

    MAX_RESPONSE_BYTES = 2 * 1024 * 1024

    def __init__(self, base_url: str, token: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token
        self._status_cache: dict[str, tuple[float, dict]] = {}
        self._session = requests.Session()
        self._session.trust_env = False
        self._session_lock = threading.Lock()

    def _headers(self) -> dict:
        return {"Authorization": f"Bearer {self.token}", "Accept": "application/json"}

    def _get_sync(self, path: str, timeout: float | None = None) -> dict | None:
        # Creating a fresh AsyncClient costs ~350 ms on Windows (TLS/context
        # setup), which used to stall the first status/telemetry request after
        # an idle gap. A persistent requests.Session on a worker thread keeps
        # the Tornado event loop responsive and localhost round-trips ~ms.
        try:
            effective = timeout or _timeout_seconds()
            # Keep connect attempts short for a loopback peer so an unavailable
            # plugin fails fast instead of stalling the awaited request for the
            # full read timeout; healthy loopback connects complete in <1 ms.
            connect_timeout = min(0.025, effective)
            with self._session_lock:
                response = self._session.get(
                    f"{self.base_url}{path}",
                    headers=self._headers(),
                    timeout=(connect_timeout, effective),
                    allow_redirects=False,
                )
            if response.status_code != 200:
                return None
            if len(response.content) > self.MAX_RESPONSE_BYTES:
                return None
            data = response.json()
            return data if isinstance(data, dict) else None
        except Exception as exc:
            logger.debug("Mallard Bridge request failed for %s: %s", path, exc)
            return None

    async def _get(self, path: str, timeout: float | None = None) -> dict | None:
        return await asyncio.to_thread(self._get_sync, path, timeout)

    async def status(self, server_id: str) -> dict:
        now = time.monotonic()
        cached = self._status_cache.get(server_id)
        if cached:
            ttl = 8.0 if cached[1].get("available") else 4.0
            if now - cached[0] < ttl:
                return cached[1]
        health = await self._get("/health", timeout=min(_timeout_seconds(), 0.5))
        if health and str(health.get("status", "")).lower() == "ok":
            result = {
                "available": True,
                "mode": "enhanced",
                "reason": f"Connected to local Mallard Bridge v{health.get('version', '1')}",
                "provider": "mallard-bridge-http",
            }
        else:
            result = {
                "available": False,
                "mode": "basic",
                "reason": "Mallard Bridge is configured but unreachable; using the local index",
                "provider": "local-index",
            }
        self._status_cache[server_id] = (now, result)
        return result

    async def catalog(self, server_id: str) -> t.Optional[list[dict]]:
        data = await self._get(
            f"/catalog?server_id={quote(str(server_id))}", timeout=min(_timeout_seconds(), 0.5)
        )
        if not data or not isinstance(data.get("commands"), list):
            return None
        commands = []
        for item in data["commands"][:300]:
            if not isinstance(item, dict):
                continue
            name = item.get("name")
            if not isinstance(name, str) or not name.strip():
                continue
            entry = {
                "name": name.strip()[:64],
                "syntax": str(item.get("syntax") or f"/{name}")[:160],
                "summary": str(item.get("summary") or "Reported by Mallard Bridge")[:240],
                "source": "bridge",
                "args": item.get("args") if isinstance(item.get("args"), list) else [],
            }
            commands.append(entry)
        return commands

    async def suggest(
        self, server_id: str, user_id: int, line: str, cursor: int
    ) -> t.Optional[list[BridgeSuggestion]]:
        line = line[:512]
        cursor = max(0, min(int(cursor), len(line)))
        path = (
            f"/suggest?server_id={quote(str(server_id))}"
            f"&user_id={quote(str(user_id))}&line={quote(line)}&cursor={cursor}"
        )
        data = await self._get(path)
        if data is None:
            return None
        return _clean_suggestions(data.get("suggestions"))

    async def telemetry(self, server_id: str) -> dict:
        data = await self._get(
            f"/telemetry?server_id={quote(str(server_id))}",
            timeout=_telemetry_timeout_seconds(),
        )
        if data is None:
            return {
                "available": False,
                "reason": "Mallard Bridge is unreachable or its telemetry endpoint is unavailable",
            }
        return clean_telemetry(data)


_provider_cache: t.Optional[tuple[tuple[str, str], CompletionProvider]] = None


def get_bridge_provider() -> CompletionProvider:
    """Return the active bridge provider.

    A bridge is enabled only when both the loopback URL and shared token are
    present in the backend environment.  Credentials never reach the browser.
    The provider instance is cached so health probes are not repeated on every
    keystroke and status caching behaves as intended.
    """

    global _provider_cache
    base_url = os.environ.get("MALLARD_BRIDGE_URL", "").strip()
    token = os.environ.get("MALLARD_BRIDGE_TOKEN", "").strip()
    key = (base_url, token)
    if _provider_cache and _provider_cache[0] == key:
        return _provider_cache[1]
    provider: CompletionProvider
    if base_url and token and base_url.startswith(("http://127.0.0.1", "http://localhost", "https://127.0.0.1", "https://localhost")):
        provider = HttpBridgeProvider(base_url, token)
    else:
        provider = NullBridgeProvider()
    _provider_cache = (key, provider)
    return provider
