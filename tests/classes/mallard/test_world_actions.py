"""Unit tests for Mallard world backup/rename/delete helpers."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from app.classes.mallard.plugins import (
    WorldActionError,
    backup_world,
    delete_world,
    rename_world,
)


def make_world(server_path: Path, name: str = "world") -> Path:
    world = server_path / name
    (world / "region").mkdir(parents=True)
    (world / "level.dat").write_bytes(b"level")
    (world / "region" / "r.0.0.mca").write_bytes(b"chunk-data")
    return world


def test_backup_world_creates_zip_and_metadata(tmp_path):
    server = tmp_path / "server"
    server.mkdir()
    make_world(server)
    backups = tmp_path / "backups"
    result = backup_world(server, "world", backups, "srv-1")
    assert result["filename"].startswith("world-") and result["filename"].endswith(".zip")
    assert result["size_bytes"] > 0
    archive = backups / "worlds" / "srv-1" / result["filename"]
    assert archive.is_file()
    with zipfile.ZipFile(archive) as zf:
        names = set(zf.namelist())
    assert "world/level.dat" in names
    assert "world/region/r.0.0.mca" in names


def test_rename_world_updates_default_level_name(tmp_path):
    server = tmp_path / "server"
    server.mkdir()
    make_world(server)
    (server / "server.properties").write_text(
        "motd=Hello\nlevel-name=world\nserver-port=25565\n", encoding="utf-8"
    )
    result = rename_world(server, "world", "survival_world")
    assert result == {
        "name": "world",
        "new_name": "survival_world",
        "updated_properties": True,
    }
    assert (server / "survival_world" / "level.dat").is_file()
    props = (server / "server.properties").read_text(encoding="utf-8")
    assert "level-name=survival_world" in props
    assert "server-port=25565" in props


def test_rename_world_rejects_existing_target_and_traversal(tmp_path):
    server = tmp_path / "server"
    server.mkdir()
    make_world(server, "one")
    make_world(server, "two")
    with pytest.raises(WorldActionError) as exc:
        rename_world(server, "one", "two")
    assert exc.value.code == "WORLD_EXISTS" and exc.value.http_status == 409
    with pytest.raises(WorldActionError) as exc:
        backup_world(server, "../one", tmp_path / "backups", "srv")
    assert exc.value.code == "INVALID_WORLD"
    with pytest.raises(WorldActionError) as exc:
        delete_world(server, "missing", "missing", tmp_path / "backups", "srv")
    assert exc.value.code == "WORLD_NOT_FOUND" and exc.value.http_status == 404


def test_delete_world_requires_exact_confirmation_and_backs_up(tmp_path):
    server = tmp_path / "server"
    server.mkdir()
    make_world(server)
    backups = tmp_path / "backups"
    with pytest.raises(WorldActionError) as exc:
        delete_world(server, "world", "wrong", backups, "srv")
    assert exc.value.code == "CONFIRM_MISMATCH"
    assert (server / "world").is_dir()
    result = delete_world(server, "world", "world", backups, "srv")
    assert result["name"] == "world"
    assert not (server / "world").exists()
    archive = backups / "worlds" / "srv" / result["backup"]["filename"]
    assert archive.is_file()
