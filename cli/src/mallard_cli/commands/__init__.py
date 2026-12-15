"""Command module registration."""

from __future__ import annotations

from . import (
    backups,
    console,
    diagnostics,
    files,
    panel,
    players,
    playbooks,
    plugins,
    schedules,
    security,
    servers,
    settings,
    webhooks,
)
from ..registry import Registry


def build_registry() -> Registry:
    registry = Registry()
    for module in (
        panel,
        servers,
        diagnostics,
        console,
        players,
        files,
        backups,
        schedules,
        plugins,
        security,
        webhooks,
        settings,
        playbooks,
    ):
        module.register(registry)
    return registry
