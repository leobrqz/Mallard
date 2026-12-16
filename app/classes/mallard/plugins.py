"""Server plugin/world inspection, Modrinth browsing/installation and
recoverable plugin backups for Mallard."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import time
import uuid
import zipfile
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

import requests

logger = logging.getLogger(__name__)

MODRINTH_DEFAULT = "https://api.modrinth.com/v2"
MODRINTH_LOADERS = ["paper", "bukkit", "spigot", "purpur", "folia"]
MAX_JAR_BYTES = 150 * 1024 * 1024
MAX_BACKUPS = 50
BACKUP_DIR_NAME = ".mallard-plugin-backups"
SAFE_JAR_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._ +()\[\]-]{0,178}\.jar$")
BACKUP_ID_RE = re.compile(r"^[A-Za-z0-9_-]{6,80}$")
PROJECT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{2,40}$")
VERSION_ID_RE = re.compile(r"^[A-Za-z0-9_-]{4,60}$")


class ModrinthError(Exception):
    pass


def modrinth_base() -> str:
    return str(os.environ.get("MALLARD_MODRINTH_API_URL") or MODRINTH_DEFAULT).rstrip("/")


def _headers() -> dict:
    return {
        "User-Agent": "Mallard self-hosted panel (Crafty derivative; plugin browser)",
        "Accept": "application/json",
    }


def extract_game_version(server_version: str | None) -> str:
    match = re.search(r"(\d+\.\d+(?:\.\d+)?)", str(server_version or ""))
    return match.group(1) if match else ""


def _version_tuple(value: str) -> tuple[int, ...]:
    parts = [int(p) for p in re.findall(r"\d+", str(value or ""))[:4]]
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts)


def compatibility_for(api_version: str | None, server_version: str | None) -> dict:
    game = extract_game_version(server_version)
    api = str(api_version or "").strip()
    if not api:
        return {
            "status": "unknown",
            "detail": "Plugin does not declare api-version; compatibility depends on the plugin's own checks.",
        }
    if not game:
        return {
            "status": "unknown",
            "detail": f"Plugin targets API {api}; server game version is not known yet.",
        }
    api_tuple = _version_tuple(api)
    server_tuple = _version_tuple(game)
    if api_tuple <= server_tuple:
        return {
            "status": "compatible",
            "detail": f"Plugin API {api} is supported by server {game}.",
        }
    return {
        "status": "incompatible",
        "detail": f"Plugin API {api} is newer than server {game}; it may fail to load.",
    }


def _parse_simple_yaml(text: str) -> dict:
    result: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.rstrip()
        if not line or line.lstrip().startswith("#"):
            continue
        if line[0].isspace() or line.startswith("-"):
            continue
        match = re.match(r"^([A-Za-z0-9_-]+)\s*:\s*(.*)$", line)
        if not match:
            continue
        key = match.group(1).strip()
        value = match.group(2).strip()
        if (value.startswith('"') and value.endswith('"')) or (value.startswith("'") and value.endswith("'")):
            value = value[1:-1]
        result[key] = value
    return result


def _sha512_file(path: Path) -> str:
    digest = hashlib.sha512()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def parse_plugin_jar(path: Path, server_version: str | None = None) -> dict:
    stat = path.stat()
    record = {
        "filename": path.name,
        "name": path.stem,
        "version": "",
        "api_version": None,
        "main": "",
        "description": "",
        "authors": [],
        "website": "",
        "size_bytes": int(stat.st_size),
        "modified_at": datetime.fromtimestamp(stat.st_mtime).isoformat(timespec="seconds"),
        "sha512": "",
        "valid": False,
        "parse_error": "",
        "compatibility": {"status": "unknown", "detail": "Plugin metadata could not be read."},
    }
    try:
        record["sha512"] = _sha512_file(path)
    except OSError as exc:
        record["parse_error"] = f"Could not read jar: {exc}"
        return record
    meta_text = ""
    try:
        with zipfile.ZipFile(path, "r") as archive:
            names = set(archive.namelist())
            entry = None
            for candidate in ("paper-plugin.yml", "plugin.yml", "bukkit.yml"):
                if candidate in names:
                    entry = candidate
                    break
            if entry is None:
                record["parse_error"] = "Jar does not contain plugin.yml or paper-plugin.yml"
                return record
            meta_text = archive.read(entry).decode("utf-8", errors="replace")
    except zipfile.BadZipFile:
        record["parse_error"] = "Not a valid jar/zip archive"
        return record
    except OSError as exc:
        record["parse_error"] = f"Could not read jar: {exc}"
        return record
    meta = _parse_simple_yaml(meta_text)
    name = meta.get("name") or path.stem
    version = meta.get("version") or ""
    api_version = meta.get("api-version") or meta.get("apiVersion") or None
    authors: list[str] = []
    if meta.get("author"):
        authors = [a.strip() for a in re.split(r"[,]", meta["author"]) if a.strip()]
    if meta.get("authors"):
        raw_authors = meta["authors"].strip()
        if raw_authors.startswith("[") and raw_authors.endswith("]"):
            raw_authors = raw_authors[1:-1]
        authors.extend(a.strip().strip("'\"") for a in raw_authors.split(",") if a.strip())
    record.update(
        {
            "name": str(name)[:120],
            "version": str(version)[:80],
            "api_version": str(api_version)[:40] if api_version else None,
            "main": str(meta.get("main") or "")[:200],
            "description": str(meta.get("description") or "")[:300],
            "authors": authors[:6],
            "website": str(meta.get("website") or "")[:200],
            "valid": True,
            "parse_error": "",
            "compatibility": compatibility_for(api_version, server_version),
        }
    )
    return record


def list_plugins(server_path: Path, server_version: str | None = None) -> list[dict]:
    plugins_dir = Path(server_path) / "plugins"
    if not plugins_dir.is_dir():
        return []
    plugins = []
    try:
        entries = sorted(plugins_dir.iterdir(), key=lambda p: p.name.lower())
    except OSError:
        return []
    for entry in entries:
        if not entry.is_file() or entry.suffix.lower() != ".jar":
            continue
        if entry.name.startswith("."):
            continue
        try:
            plugins.append(parse_plugin_jar(entry, server_version))
        except OSError as exc:
            plugins.append(
                {
                    "filename": entry.name,
                    "name": entry.stem,
                    "version": "",
                    "api_version": None,
                    "main": "",
                    "description": "",
                    "authors": [],
                    "website": "",
                    "size_bytes": 0,
                    "modified_at": None,
                    "sha512": "",
                    "valid": False,
                    "parse_error": f"Could not read jar: {exc}",
                    "compatibility": {"status": "unknown", "detail": "Plugin metadata could not be read."},
                }
            )
    return plugins[:300]


def list_worlds(server_path: Path) -> list[dict]:
    root = Path(server_path)
    level_name = "world"
    props = root / "server.properties"
    try:
        for line in props.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("level-name="):
                level_name = line.split("=", 1)[1].strip() or "world"
                break
    except OSError:
        pass
    worlds: list[dict] = []
    try:
        entries = sorted(root.iterdir(), key=lambda p: p.name.lower())
    except OSError:
        return []
    for entry in entries:
        try:
            if not entry.is_dir() or not (entry / "level.dat").is_file():
                continue
            total = 0
            files = 0
            for dirpath, _dirnames, filenames in os.walk(entry):
                for filename in filenames:
                    try:
                        total += os.path.getsize(os.path.join(dirpath, filename))
                        files += 1
                    except OSError:
                        continue
            if entry.name.endswith("_nether"):
                kind = "Nether"
            elif entry.name.endswith("_the_end"):
                kind = "The End"
            elif entry.name == level_name:
                kind = "Overworld"
            else:
                kind = "World"
            worlds.append(
                {
                    "folder": entry.name,
                    "kind": kind,
                    "default": entry.name == level_name,
                    "size_bytes": int(total),
                    "file_count": files,
                    "level_dat_modified_at": datetime.fromtimestamp(
                        (entry / "level.dat").stat().st_mtime
                    ).isoformat(timespec="seconds"),
                }
            )
        except OSError:
            continue
    return worlds[:50]


WORLD_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


class WorldActionError(Exception):
    def __init__(self, message: str, code: str, http_status: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.http_status = http_status


def _safe_world_name(value: object, field: str = "World folder name") -> str:
    if not isinstance(value, str):
        raise WorldActionError(f"{field} must be text", "INVALID_WORLD")
    name = value.strip()
    if not WORLD_NAME_RE.match(name) or name in (".", "..") or ".." in name:
        raise WorldActionError(
            f"{field} must be 1-64 letters, numbers, dots, underscores or dashes without path separators",
            "INVALID_WORLD",
        )
    return name


def _world_dir(server_path: Path, name: object) -> tuple[Path, str]:
    root = Path(server_path).resolve()
    safe = _safe_world_name(name)
    world_dir = (root / safe).resolve()
    if world_dir.parent != root or not world_dir.is_dir() or not (world_dir / "level.dat").is_file():
        raise WorldActionError("World folder was not found on this server", "WORLD_NOT_FOUND", 404)
    return world_dir, safe


def _world_size(path: Path) -> int:
    total = 0
    for dirpath, _dirnames, filenames in os.walk(path):
        for filename in filenames:
            try:
                total += os.path.getsize(os.path.join(dirpath, filename))
            except OSError:
                continue
    return total


def backup_world(
    server_path: Path,
    name: object,
    backup_base: str | os.PathLike,
    server_id: str,
) -> dict:
    world_dir, safe = _world_dir(server_path, name)
    target_dir = Path(backup_base) / "worlds" / str(server_id)
    target_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    filename = f"{safe}-{stamp}.zip"
    target = target_dir / filename
    suffix = 1
    while target.exists():
        filename = f"{safe}-{stamp}-{suffix}.zip"
        target = target_dir / filename
        suffix += 1
    estimated = _world_size(world_dir)
    try:
        free = shutil.disk_usage(target_dir).free
    except OSError:
        free = estimated
    if free < estimated + 16 * 1024 * 1024:
        raise WorldActionError(
            "Not enough free disk space to create a recoverable world backup",
            "NO_SPACE",
            507,
        )
    created_at = datetime.now().isoformat(timespec="seconds")
    try:
        with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for dirpath, _dirnames, filenames in os.walk(world_dir):
                for file_name in filenames:
                    file_path = Path(dirpath) / file_name
                    if file_path.is_symlink():
                        continue
                    arcname = Path(safe) / file_path.relative_to(world_dir)
                    try:
                        archive.write(file_path, arcname.as_posix())
                    except OSError:
                        continue
    except Exception as exc:
        try:
            target.unlink(missing_ok=True)
        except OSError:
            pass
        raise WorldActionError(
            f"Could not create the world backup archive: {exc}",
            "WORLD_BACKUP_FAILED",
            500,
        ) from exc
    return {
        "filename": filename,
        "size_bytes": int(target.stat().st_size),
        "created_at": created_at,
        "store": f"backups/worlds/{server_id}/{filename}",
    }


def rename_world(server_path: Path, name: object, new_name: object) -> dict:
    world_dir, safe = _world_dir(server_path, name)
    new_safe = _safe_world_name(new_name, "New world folder name")
    if new_safe == safe:
        raise WorldActionError("The new world name is the same as the current name", "INVALID_WORLD")
    target = world_dir.parent / new_safe
    if target.exists():
        raise WorldActionError("A folder with that name already exists on the server", "WORLD_EXISTS", 409)
    updated_properties = False
    try:
        world_dir.rename(target)
    except OSError as exc:
        raise WorldActionError(f"Could not rename the world folder: {exc}", "WORLD_RENAME_FAILED", 500)
    props = Path(server_path) / "server.properties"
    try:
        if props.is_file():
            raw = props.read_text(encoding="utf-8", errors="replace")
            lines = raw.splitlines()
            changed = False
            out = []
            for line in lines:
                if line.startswith("level-name="):
                    if line.split("=", 1)[1].strip() == safe:
                        line = f"level-name={new_safe}"
                        changed = True
                out.append(line)
            if changed:
                temp = props.with_suffix(props.suffix + ".mallard-tmp")
                temp.write_text("\n".join(out) + ("\n" if raw.endswith("\n") else ""), encoding="utf-8")
                os.replace(temp, props)
                updated_properties = True
    except OSError:
        updated_properties = False
    return {"name": safe, "new_name": new_safe, "updated_properties": updated_properties}


def delete_world(
    server_path: Path,
    name: object,
    confirm_name: object,
    backup_base: str | os.PathLike,
    server_id: str,
) -> dict:
    world_dir, safe = _world_dir(server_path, name)
    if not isinstance(confirm_name, str) or confirm_name.strip() != safe:
        raise WorldActionError(
            "Type the world folder name exactly to confirm deletion",
            "CONFIRM_MISMATCH",
        )
    backup = backup_world(server_path, safe, backup_base, server_id)
    try:
        shutil.rmtree(world_dir)
    except OSError as exc:
        raise WorldActionError(
            f"The world backup was created, but deleting the folder failed: {exc}",
            "WORLD_DELETE_FAILED",
            500,
        )
    return {"name": safe, "backup": backup}


# ---------------------------------------------------------------------------
# Recoverable plugin backups
# ---------------------------------------------------------------------------

def backup_root(server_path: Path) -> Path:
    return Path(server_path) / "plugins" / BACKUP_DIR_NAME


def _safe_jar_name(filename: str) -> str:
    if not isinstance(filename, str):
        raise ValueError("Plugin filename must be text")
    filename = filename.strip()
    if not SAFE_JAR_RE.match(filename):
        raise ValueError("Plugin filename must be a simple .jar name without path separators")
    return filename


def _safe_backup_id(backup_id: str) -> str:
    if not isinstance(backup_id, str) or not BACKUP_ID_RE.match(backup_id):
        raise ValueError("Invalid backup id")
    return backup_id


def _write_manifest(backup_dir: Path, manifest: dict) -> None:
    temp = backup_dir / "manifest.tmp"
    with open(temp, "w", encoding="utf-8") as handle:
        json.dump(manifest, handle, indent=2)
    os.replace(temp, backup_dir / "manifest.json")


def create_plugin_backup(
    server_path: Path,
    operation: str,
    affected_filenames: list[str],
    summary: str,
    meta: dict | None = None,
) -> dict:
    plugins_dir = Path(server_path) / "plugins"
    plugins_dir.mkdir(parents=True, exist_ok=True)
    root = backup_root(server_path)
    root.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    backup_id = f"{stamp}-{uuid.uuid4().hex[:6]}"
    backup_dir = root / backup_id
    files_dir = backup_dir / "files"
    files_dir.mkdir(parents=True, exist_ok=True)
    affected = []
    seen: set[str] = set()
    for raw_name in affected_filenames:
        filename = _safe_jar_name(raw_name)
        if filename in seen:
            continue
        seen.add(filename)
        source = plugins_dir / filename
        existed = source.is_file()
        if existed:
            shutil.copy2(source, files_dir / filename)
        affected.append({"filename": filename, "existed": existed})
    manifest = {
        "id": backup_id,
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "operation": str(operation)[:40],
        "summary": str(summary)[:240],
        "affected": affected,
        "meta": meta or {},
        "restored_at": None,
    }
    _write_manifest(backup_dir, manifest)
    _prune_backups(root)
    return manifest


def _prune_backups(root: Path) -> None:
    try:
        dirs = sorted(
            [d for d in root.iterdir() if d.is_dir() and (d / "manifest.json").is_file()],
            key=lambda d: d.name,
        )
    except OSError:
        return
    for stale in dirs[:-MAX_BACKUPS]:
        try:
            shutil.rmtree(stale)
        except OSError:
            continue


def list_plugin_backups(server_path: Path, limit: int = 25) -> list[dict]:
    root = backup_root(server_path)
    if not root.is_dir():
        return []
    items = []
    try:
        for entry in root.iterdir():
            manifest_file = entry / "manifest.json"
            if not entry.is_dir() or not manifest_file.is_file():
                continue
            try:
                with open(manifest_file, "r", encoding="utf-8") as handle:
                    manifest = json.load(handle)
                if isinstance(manifest, dict) and manifest.get("id"):
                    items.append(manifest)
            except (OSError, ValueError):
                continue
    except OSError:
        return []
    items.sort(key=lambda m: str(m.get("created_at") or ""), reverse=True)
    return items[: max(1, min(int(limit), MAX_BACKUPS))]


def get_plugin_backup(server_path: Path, backup_id: str) -> dict | None:
    try:
        safe_id = _safe_backup_id(backup_id)
    except ValueError:
        return None
    root = backup_root(server_path).resolve()
    backup_dir = (root / safe_id).resolve()
    if root not in backup_dir.parents:
        return None
    manifest_file = backup_dir / "manifest.json"
    if not manifest_file.is_file():
        return None
    try:
        with open(manifest_file, "r", encoding="utf-8") as handle:
            manifest = json.load(handle)
        return manifest if isinstance(manifest, dict) else None
    except (OSError, ValueError):
        return None


def restore_plugin_backup(server_path: Path, backup_id: str, server_id: str | None = None) -> dict:
    plugins_dir = Path(server_path) / "plugins"
    manifest = get_plugin_backup(server_path, backup_id)
    if manifest is None:
        raise FileNotFoundError("Plugin backup not found")
    safe_id = _safe_backup_id(backup_id)
    backup_dir = backup_root(server_path) / safe_id
    files_dir = backup_dir / "files"
    plugins_dir.mkdir(parents=True, exist_ok=True)
    for item in manifest.get("affected") or []:
        filename = _safe_jar_name(str(item.get("filename") or ""))
        target = plugins_dir / filename
        if item.get("existed"):
            source = files_dir / filename
            if not source.is_file():
                raise FileNotFoundError(f"Backup file missing for {filename}")
            temp = target.with_suffix(target.suffix + ".mallard-tmp")
            shutil.copy2(source, temp)
            os.replace(temp, target)
        else:
            try:
                if target.exists():
                    target.unlink()
            except OSError:
                pass
    manifest["restored_at"] = datetime.now().isoformat(timespec="seconds")
    _write_manifest(backup_dir, manifest)
    return manifest


# ---------------------------------------------------------------------------
# Modrinth client
# ---------------------------------------------------------------------------

def _game_version_or_error(server_version: str | None) -> str:
    game = extract_game_version(server_version)
    if not game:
        raise ModrinthError("Server game version is not known yet; start the server once so Crafty records it")
    return game


def _get_json(path: str, params: dict | None = None, timeout: float = 12) -> object:
    url = f"{modrinth_base()}{path}"
    try:
        response = requests.get(url, params=params, headers=_headers(), timeout=timeout)
    except requests.exceptions.RequestException as exc:
        raise ModrinthError(f"Could not reach Modrinth ({type(exc).__name__})") from exc
    if response.status_code == 404:
        raise ModrinthError("Modrinth item was not found")
    if response.status_code != 200:
        raise ModrinthError(f"Modrinth returned HTTP {response.status_code}")
    try:
        return response.json()
    except ValueError as exc:
        raise ModrinthError("Modrinth returned an unreadable response") from exc


def modrinth_search(query: str, server_version: str | None, limit: int = 8) -> list[dict]:
    game = _game_version_or_error(server_version)
    limit = max(1, min(int(limit), 12))
    facets = json.dumps([["project_type:plugin"], [f"versions:{game}"]])
    data = _get_json(
        "/search",
        params={"query": query, "limit": limit, "index": "relevance", "facets": facets},
    )
    if not isinstance(data, dict) or not isinstance(data.get("hits"), list):
        raise ModrinthError("Modrinth search response was malformed")
    results = []
    for hit in data["hits"][:limit]:
        if not isinstance(hit, dict):
            continue
        project_id = str(hit.get("project_id") or "")
        if not PROJECT_ID_RE.match(project_id):
            continue
        categories = [
            c
            for c in (hit.get("categories") or [])
            if isinstance(c, str) and c in ("paper", "bukkit", "spigot", "purpur", "folia", "utility", "management", "gameplay", "optimization", "library")
        ][:6]
        results.append(
            {
                "project_id": project_id,
                "slug": str(hit.get("slug") or "")[:80],
                "title": str(hit.get("title") or "Plugin")[:120],
                "description": str(hit.get("description") or "")[:400],
                "author": str(hit.get("author") or "")[:80],
                "downloads": int(hit.get("downloads") or 0),
                "follows": int(hit.get("follows") or 0),
                "categories": categories,
                "server_version": game,
            }
        )
    return results


def _pick_version_file(version: dict) -> tuple[dict | None, str]:
    files = version.get("files")
    if not isinstance(files, list) or not files:
        return None, "Version has no downloadable files"
    candidates = [f for f in files if isinstance(f, dict) and str(f.get("filename") or "").lower().endswith(".jar")]
    if not candidates:
        return None, "Version has no .jar file"
    primary = next((f for f in candidates if f.get("primary")), candidates[0])
    filename = str(primary.get("filename") or "")
    try:
        _safe_jar_name(filename)
    except ValueError as exc:
        return None, str(exc)
    return primary, ""


def _normalize_version(version: dict) -> dict | None:
    if not isinstance(version, dict):
        return None
    version_id = str(version.get("id") or "")
    project_id = str(version.get("project_id") or "")
    if not VERSION_ID_RE.match(version_id) or not PROJECT_ID_RE.match(project_id):
        return None
    primary, err = _pick_version_file(version)
    if primary is None:
        return None
    hashes = primary.get("hashes") if isinstance(primary.get("hashes"), dict) else {}
    return {
        "id": version_id,
        "project_id": project_id,
        "name": str(version.get("name") or "")[:160],
        "version_number": str(version.get("version_number") or "")[:80],
        "version_type": str(version.get("version_type") or "release")[:20],
        "date_published": str(version.get("date_published") or "")[:40],
        "downloads": int(version.get("downloads") or 0),
        "game_versions": [str(v) for v in (version.get("game_versions") or [])][:60],
        "loaders": [str(v) for v in (version.get("loaders") or [])][:20],
        "filename": str(primary.get("filename") or ""),
        "file_size": int(primary.get("size") or 0),
        "sha512": str(hashes.get("sha512") or ""),
    }


def modrinth_versions(project_id: str, server_version: str | None, limit: int = 12) -> list[dict]:
    if not PROJECT_ID_RE.match(str(project_id or "")):
        raise ModrinthError("Invalid Modrinth project id")
    game = _game_version_or_error(server_version)
    data = _get_json(
        f"/project/{project_id}/version",
        params={
            "game_versions": json.dumps([game]),
            "loaders": json.dumps(MODRINTH_LOADERS),
        },
    )
    if not isinstance(data, list):
        raise ModrinthError("Modrinth versions response was malformed")
    versions = []
    for raw in data:
        item = _normalize_version(raw)
        if item is not None:
            versions.append(item)
        if len(versions) >= max(1, min(int(limit), 20)):
            break
    return versions


def modrinth_project(project_id: str) -> dict:
    if not PROJECT_ID_RE.match(str(project_id or "")):
        raise ModrinthError("Invalid Modrinth project id")
    data = _get_json(f"/project/{project_id}")
    if not isinstance(data, dict):
        raise ModrinthError("Modrinth project response was malformed")
    return {
        "id": str(data.get("id") or project_id),
        "slug": str(data.get("slug") or "")[:80],
        "title": str(data.get("title") or project_id)[:120],
        "description": str(data.get("description") or "")[:400],
    }


def modrinth_version(version_id: str) -> dict:
    item, _ = modrinth_version_download(version_id)
    return item


def modrinth_version_download(version_id: str) -> tuple[dict, str]:
    if not VERSION_ID_RE.match(str(version_id or "")):
        raise ModrinthError("Invalid Modrinth version id")
    data = _get_json(f"/version/{version_id}")
    if not isinstance(data, dict):
        raise ModrinthError("Modrinth version response was malformed")
    item = _normalize_version(data)
    if item is None:
        raise ModrinthError("Modrinth version response was malformed")
    primary, err = _pick_version_file(data)
    if primary is None:
        raise ModrinthError(err or "Version file unavailable")
    file_url = str(primary.get("url") or "")
    if not file_url:
        raise ModrinthError("Version file has no download URL")
    return item, file_url


def modrinth_updates(jars: list[tuple[str, str]], server_version: str | None) -> list[dict]:
    """Return latest compatible version per installed jar hash."""
    game = _game_version_or_error(server_version)
    if not jars:
        return []
    payload = {
        "hashes": [sha for sha, _ in jars],
        "algorithm": "sha512",
        "loaders": MODRINTH_LOADERS,
        "game_versions": [game],
    }
    url = f"{modrinth_base()}/version_files/update"
    try:
        response = requests.post(url, json=payload, headers=_headers(), timeout=15)
    except requests.exceptions.RequestException as exc:
        raise ModrinthError(f"Could not reach Modrinth ({type(exc).__name__})") from exc
    if response.status_code != 200:
        raise ModrinthError(f"Modrinth returned HTTP {response.status_code}")
    try:
        raw = response.json()
    except ValueError as exc:
        raise ModrinthError("Modrinth update response was unreadable") from exc
    mapping = raw if isinstance(raw, dict) else {}
    filename_by_hash = {sha: name for sha, name in jars}
    results = []
    for sha, version in mapping.items():
        item = _normalize_version(version if isinstance(version, dict) else {})
        if item is None:
            continue
        results.append(
            {
                "installed_filename": filename_by_hash.get(str(sha), ""),
                "installed_sha512": str(sha),
                "latest": item,
            }
        )
    return results


def validate_download_url(url: str) -> str:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or not (host == "modrinth.com" or host.endswith(".modrinth.com")):
        raise ModrinthError("Download URL is not an official Modrinth CDN HTTPS URL")
    return url


def download_jar(url: str, destination: Path, expected_sha512: str, expected_size: int) -> str:
    validate_download_url(url)
    digest = hashlib.sha512()
    written = 0
    try:
        with requests.get(url, headers=_headers(), stream=True, timeout=(10, 60)) as response:
            if response.status_code != 200:
                raise ModrinthError(f"Download failed with HTTP {response.status_code}")
            with open(destination, "wb") as handle:
                for chunk in response.iter_content(chunk_size=256 * 1024):
                    if not chunk:
                        continue
                    written += len(chunk)
                    if written > MAX_JAR_BYTES:
                        raise ModrinthError("Plugin jar exceeds Mallard's 150 MB install limit")
                    if expected_size and written > expected_size + 1024 * 1024:
                        raise ModrinthError("Downloaded file is larger than Modrinth reported")
                    digest.update(chunk)
                    handle.write(chunk)
    except requests.exceptions.RequestException as exc:
        raise ModrinthError(f"Plugin download failed ({type(exc).__name__})") from exc
    except OSError as exc:
        raise ModrinthError(f"Could not write plugin file: {exc}") from exc
    actual = digest.hexdigest()
    if expected_sha512 and actual.lower() != expected_sha512.lower():
        raise ModrinthError("Downloaded plugin failed SHA-512 integrity verification")
    if expected_size and written != expected_size:
        raise ModrinthError("Downloaded plugin size does not match Modrinth metadata")
    return actual
