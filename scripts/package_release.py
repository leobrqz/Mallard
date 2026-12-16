#!/usr/bin/env python3
"""Build Mallard release archives (complete source + native Windows portable).

The script is dependency-free (Python 3.9+ stdlib only) and produces, in
``dist/``:

* ``Mallard-<version>-source.zip`` — complete corresponding source for the
  GPLv3 derivative, including frontend/CLI/tray sources, tests, build scripts,
  license, notice and provenance documents. The compiled SPA is intentionally
  omitted; build it with ``npm ci && npm run build``.
* ``Mallard-<version>-portable-win64.zip`` — ready-to-run Windows portable
  bundle: double-click ``Mallard.exe``. The Python backend and runtime are
  frozen inside ``Mallard.exe``; no Python, pip or virtual environment is
  required. It also ships ``cli/mallard.exe`` (frozen official CLI),
  ``mallard-tray.exe``, compiled SPA, migrations, translations and seed config.
  Runtime profile data (config, DB, servers, backups, logs, secrets) is excluded.

The portable archives require ``scripts/build_windows_exe.py`` to have built
the frozen Windows executables first (plus ``cargo build --release`` in
``tray/`` for the tray companion).

Each archive includes ``RELEASE-MANIFEST.json`` with a SHA-256 digest and size
for every member file plus declared source/portable metadata.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_VERSION = "4.11.1"
UPSTREAM = {
    "project": "Crafty Controller 4",
    "url": "https://gitlab.com/crafty-controller/crafty-4",
    "tag": "v4.11.1",
    "commit": "c5c08effa959d570075f951a364216ebd658ca22",
    "import_date": "2026-12-15",
    "license": "GPL-3.0",
}

# Build/VCS/cache directories excluded at any depth.
NESTED_EXCLUDE_DIRS = {
    ".git",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "__pycache__",
    "node_modules",
    ".vite",
    ".venv",
    "venv",
    "target",
    "build",
}
# Runtime profile folders excluded only at the repository root (never package
# directories such as app/classes/servers, which contains application code).
ROOT_RUNTIME_DIRS = {
    "logs",
    "temp",
    "backups",
    "servers",
    "import",
    "imports",
    "dist",
}
COMMON_EXCLUDE_FILES = {
    "default-creds.txt",
    "session.lock",
    ".header",
    "default.json",
}
COMMON_EXCLUDE_SUFFIXES = {
    ".pyc",
    ".pyo",
    ".log",
    ".sqlite",
    ".sqlite-shm",
    ".sqlite-wal",
}
# Tracked seed configuration files allowed in source and portable archives.
# All runtime config (config.json, db/, web certs, alerts, generated state) is
# excluded.
SAFE_CONFIG_FILES = {
    "default.json.example",
    "logging.json",
    "motd_format.json",
    "version.json",
}

SOURCE_TOP = [
    ".gitattributes",
    ".gitignore",
    ".dockerignore",
    ".editorconfig",
    ".pylintrc",
    "CHANGELOG.md",
    "CONTRIBUTING.md",
    "DBCHANGES.md",
    "LICENSE",
    "MALLARD.md",
    "NOTICE.md",
    "README.md",
    "SECURITY.md",
    "app",
    "cli",
    "config_examples",
    "docker",
    "docs",
    "main.py",
    "mallard",
    "pytest.ini",
    "requirements.txt",
    "scripts",
    "sonar-project.properties",
    "tests",
    "tray",
]

PORTABLE_DOCS = [
    "LICENSE",
    "NOTICE.md",
    "README.md",
    "CHANGELOG.md",
    "MALLARD.md",
    "docs/mallard/PROVENANCE.md",
    "docs/mallard/THIRD-PARTY-NOTICES.md",
    "docs/mallard/UPSTREAM_README.md",
]

BACKEND_EXE = ROOT / "build" / "windows-portable" / "Mallard.exe"
CLI_EXE = ROOT / "build" / "windows-portable" / "cli" / "mallard.exe"
TRAY_EXE = ROOT / "tray" / "target" / "release" / "mallard-tray.exe"

PORTABLE_README = """Mallard portable for Windows x64 - no Python required

1. Extract this ZIP into a writable folder (for example Documents\\Mallard).
2. Double-click Mallard.exe.
   It starts the panel and opens https://127.0.0.1:8443/mallard/ in your
   default browser. The console window shows logs; keep it open while using
   Mallard and close it (or press Ctrl+C) to stop the panel and its servers.
3. On first run, Mallard creates app\\config\\config.json and the generated
   admin password in app\\config\\default-creds.txt. Sign in as admin with
   that password, then change it in Settings.

No Python, pip, virtualenv, Node.js, Docker, Grafana or Prometheus server is
required. A Java runtime is only needed if you run a Minecraft server itself.
All profile data (configuration, SQLite databases, worlds, backups, logs,
certificates) stays next to Mallard.exe in this folder.

Command line:
  Mallard.exe                 start in background mode and open the browser
  Mallard.exe --no-browser    start without opening the browser
  Mallard.exe -d              daemon mode without prompt/browser
  cli\\mallard.exe --help      official CLI (bundled executable, no Python)
  mallard-tray.exe            optional Windows notification-area companion
                              (configure %APPDATA%\\Mallard\\tray.json; see README)

The optional Paper Bridge plugin source is in the complete source archive
(Mallard-<version>-source.zip). The compiled SPA, backend, CLI and tray are
included in this portable bundle. This is a GPLv3 derivative of Crafty
Controller 4 v4.11.1; see LICENSE, NOTICE.md, docs\\mallard\\PROVENANCE.md and
docs\\mallard\\THIRD-PARTY-NOTICES.md. The complete corresponding source is
distributed alongside this bundle as Mallard-<version>-source.zip.
"""


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _is_killed_file(rel: Path) -> bool:
    if rel.name in COMMON_EXCLUDE_FILES:
        return True
    if rel.suffix in COMMON_EXCLUDE_SUFFIXES:
        return True
    if any(part.endswith(".egg-info") for part in rel.parts):
        return True
    if rel.parts and rel.parts[0] == ".cli-e2e-":
        return True
    if rel.parts[:2] == ("app", "config"):
        # Allow only the tracked seed files; prune runtime config/db/certs.
        if len(rel.parts) != 3 or rel.name not in SAFE_CONFIG_FILES:
            return True
    if rel.parts[:3] == ("app", "migrations", "status"):
        return True
    if rel.parts[:2] in (("cli", "build"), ("cli", "dist")):
        return True
    if rel.parts[:3] == ("mallard", "frontend", "node_modules"):
        return True
    if rel.parts[:2] == ("tray", "target"):
        return True
    return False


def _is_ignored(rel: Path, *, skip_frontend_build: bool) -> bool:
    parts = set(rel.parts)
    if parts & NESTED_EXCLUDE_DIRS:
        return True
    if rel.parts and rel.parts[0] in ROOT_RUNTIME_DIRS:
        return True
    if _is_killed_file(rel):
        return True
    if skip_frontend_build and rel.parts[:4] == ("app", "frontend", "static", "mallard"):
        return True
    return False


def collect_files(roots: list[str], *, skip_frontend_build: bool) -> list[Path]:
    files: list[Path] = []
    for entry in roots:
        start = ROOT / entry
        if not start.exists():
            continue
        if start.is_file():
            rel = start.relative_to(ROOT)
            if not _is_ignored(rel, skip_frontend_build=skip_frontend_build):
                files.append(rel)
            continue
        for dirpath, dirnames, filenames in os.walk(start):
            current = Path(dirpath)
            rel_dir = current.relative_to(ROOT)
            dirnames[:] = sorted(
                d
                for d in dirnames
                if not _is_ignored(
                    rel_dir / d, skip_frontend_build=skip_frontend_build
                )
            )
            for name in sorted(filenames):
                rel = rel_dir / name
                if _is_ignored(rel, skip_frontend_build=skip_frontend_build):
                    continue
                files.append(rel)
    return sorted(dict.fromkeys(files), key=lambda p: p.as_posix().lower())


def _zip_member(archive: zipfile.ZipFile, arcname: str, data: bytes, *, executable: bool = False) -> None:
    info = zipfile.ZipInfo(arcname)
    info.compress_type = zipfile.ZIP_DEFLATED
    info.external_attr = ((0o755 if executable else 0o644) & 0xFFFF) << 16
    info.date_time = time.localtime()[:6]
    archive.writestr(info, data)


def build_archive(
    output: Path,
    kind: str,
    version: str,
    entries: dict[str, Path],
    extra_text: dict[str, str] | None = None,
    manifest_extra: dict | None = None,
) -> dict:
    created_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    file_entries: dict[str, dict] = {}
    output.parent.mkdir(parents=True, exist_ok=True)
    temp = output.with_suffix(output.suffix + ".tmp")
    with zipfile.ZipFile(temp, "w", compression=zipfile.ZIP_DEFLATED, allowZip64=True) as archive:
        for arcname in sorted(entries, key=str.lower):
            src = entries[arcname]
            if not src.is_file():
                raise FileNotFoundError(f"required archive input missing: {src}")
            data = src.read_bytes()
            file_entries[arcname] = {
                "size": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
            }
            _zip_member(
                archive,
                arcname,
                data,
                executable=(arcname.lower().endswith(".exe")),
            )
        for arcname in sorted(extra_text or {}):
            data = extra_text[arcname].encode("utf-8")
            file_entries[arcname] = {
                "size": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
            }
            _zip_member(archive, arcname, data)
        manifest = {
            "product": "Mallard",
            "version": version,
            "kind": kind,
            "created_at": created_at,
            "license": "GPL-3.0",
            "upstream": UPSTREAM,
            "file_count": len(file_entries),
            "files": file_entries,
        }
        if manifest_extra:
            manifest.update(manifest_extra)
        manifest_bytes = (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode("utf-8")
        _zip_member(archive, "RELEASE-MANIFEST.json", manifest_bytes)
    os.replace(temp, output)
    return {
        "path": str(output),
        "kind": kind,
        "version": version,
        "bytes": output.stat().st_size,
        "sha256": sha256_file(output),
        "file_count": len(file_entries) + 1,
    }


def build_notes(version: str) -> str:
    return (
        f"Mallard {version} complete corresponding source\n"
        "\n"
        "Build the web interface (Node.js build-time only):\n"
        "  cd mallard/frontend && npm ci && npm run build\n"
        "  The compiled SPA is written to app/frontend/static/mallard/.\n"
        "\n"
        "Install Python runtime dependencies: python -m pip install -r requirements.txt\n"
        "Run from source: python main.py -d\n"
        "\n"
        "Build the native Windows portable executables (Windows build host):\n"
        "  python -m pip install -r requirements.txt pyinstaller\n"
        "  python scripts/build_windows_exe.py\n"
        "  cd tray && cargo test && cargo build --release && cd ..\n"
        "  python scripts/package_release.py\n"
        "The resulting portable ZIP runs Mallard.exe with no Python installation.\n"
        "\n"
        "CLI from source: python -m pip install ./cli\n"
        "Tray build (Windows, Rust MSVC): cd tray && cargo test && cargo build --release\n"
        "Tests/evidence: docs/mallard/TEST-REPORT.md and docs/mallard/evidence/\n"
        "\n"
        "License: GNU GPLv3. Derived from Crafty Controller 4 v4.11.1 "
        "(commit c5c08effa959d570075f951a364216ebd658ca22). See LICENSE, NOTICE.md, "
        "docs/mallard/PROVENANCE.md and docs/mallard/UPSTREAM_README.md.\n"
    )


def collect_portable_entries() -> dict[str, Path]:
    missing = [
        str(path.relative_to(ROOT))
        for path in (BACKEND_EXE, CLI_EXE, TRAY_EXE)
        if not path.is_file()
    ]
    if missing:
        raise FileNotFoundError(
            "missing Windows portable executable artifact(s): "
            + ", ".join(missing)
            + ". Run `python -m pip install -r requirements.txt pyinstaller`, "
            "`python scripts/build_windows_exe.py`, and `cargo build --release` in tray/ first."
        )
    entries: dict[str, Path] = {
        "Mallard.exe": BACKEND_EXE,
        "cli/mallard.exe": CLI_EXE,
        "mallard-tray.exe": TRAY_EXE,
    }
    for rel in collect_files(
        [
            "app/config",
            "app/migrations",
            "app/translations",
            "app/frontend/static/mallard",
            *PORTABLE_DOCS,
        ],
        skip_frontend_build=False,
    ):
        if rel.parts[0] in ("logs", "temp", "backups", "servers", "import", "imports"):
            continue
        if rel.parts[:2] == ("app", "config") and rel.name not in SAFE_CONFIG_FILES:
            continue
        entries[rel.as_posix()] = ROOT / rel
    return entries


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", default=DEFAULT_VERSION, help="Release version label")
    parser.add_argument("--out-dir", default=str(ROOT / "dist"), help="Output directory")
    parser.add_argument(
        "--no-portable",
        action="store_true",
        help="Skip the portable bundle (e.g. before the frontend/exes are built)",
    )
    args = parser.parse_args(argv)
    version = args.version.strip()
    out_dir = Path(args.out_dir).resolve()
    results = []

    source_files = collect_files(SOURCE_TOP, skip_frontend_build=True)
    source_entries = {rel.as_posix(): ROOT / rel for rel in source_files}
    source_zip = out_dir / f"Mallard-{version}-source.zip"
    results.append(
        build_archive(
            source_zip,
            "complete-corresponding-source",
            version,
            source_entries,
            {"SOURCE-BUILD-NOTES.txt": build_notes(version)},
        )
    )

    if not args.no_portable:
        dist_index = ROOT / "app" / "frontend" / "static" / "mallard" / "index.html"
        if not dist_index.is_file():
            print(
                "error: compiled frontend is missing; run `npm ci && npm run build` in mallard/frontend first",
                file=sys.stderr,
            )
            return 1
        try:
            portable_entries = collect_portable_entries()
        except FileNotFoundError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        portable_zip = out_dir / f"Mallard-{version}-portable-win64.zip"
        results.append(
            build_archive(
                portable_zip,
                "portable-win64",
                version,
                portable_entries,
                {"PORTABLE-README.txt": PORTABLE_README},
                manifest_extra={
                    "entrypoint": "Mallard.exe",
                    "runtime": "frozen-windows-exe (no Python installation required)",
                },
            )
        )

    print(json.dumps({"archives": results}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
