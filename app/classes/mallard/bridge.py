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

The bridge must never execute a game command to answer a request.  The backend
enforces authentication, server access and permissions before calling it,
applies short timeouts, discards failed/oversized responses, and falls back to
the local index.  Command execution stays on Crafty's normal authorized path.
"""

from __future__ import annotations

import logging
import os
import time
import typing as t
from dataclasses import dataclass
from urllib.parse import quote

import httpx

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


class HttpBridgeProvider:
    """Authenticated loopback HTTP client for the optional Paper plugin."""

    def __init__(self, base_url: str, token: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token
        self._status_cache: dict[str, tuple[float, dict]] = {}

    def _headers(self) -> dict:
        return {"Authorization": f"Bearer {self.token}", "Accept": "application/json"}

    async def _get(self, path: str, timeout: float | None = None) -> dict | None:
        try:
            async with httpx.AsyncClient(timeout=timeout or _timeout_seconds()) as client:
                response = await client.get(
                    f"{self.base_url}{path}", headers=self._headers()
                )
            if response.status_code != 200:
                return None
            data = response.json()
            return data if isinstance(data, dict) else None
        except Exception as exc:
            logger.debug("Mallard Bridge request failed for %s: %s", path, exc)
            return None

    async def status(self, server_id: str) -> dict:
        now = time.monotonic()
        cached = self._status_cache.get(server_id)
        if cached and now - cached[0] < 8.0:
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
