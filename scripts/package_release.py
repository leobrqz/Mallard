#!/usr/bin/env python3
"""Build Mallard release archives (complete source + portable Windows bundle).

The script is dependency-free (Python 3.9+ stdlib only) and produces, in
``dist/``:

* ``Mallard-<version>-source.zip`` — complete corresponding source for the
  GPLv3 derivative, including frontend/CLI/tray sources, tests, build scripts,
  license, notice and provenance documents.
* ``Mallard-<version>-portable-win64.zip`` — runnable Python bundle containing
  the backend, compiled Mallard SPA, CLI source, license/readme files and the
  release tray executable when it has been built. It intentionally excludes
  runtime profile data (``app/config``, servers, backups, logs, secrets).

Each archive includes ``RELEASE-MANIFEST.json`` with a SHA-256 digest and size
for every member file plus declared source/portable metadata.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import stat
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

PORTABLE_TOP = [
    "LICENSE",
    "NOTICE.md",
    "README.md",
    "CHANGELOG.md",
    "MALLARD.md",
    "app",
    "cli",
    "docs/mallard/PROVENANCE.md",
    "docs/mallard/UPSTREAM_README.md",
    "main.py",
    "requirements.txt",
]

PORTABLE_README = """Mallard portable bundle (Windows x64 / cross-platform Python)

This bundle contains the Mallard backend, the compiled Mallard web interface,
the official mallard CLI source and the release tray executable (when built).
It requires Python 3.9+ and the packages in requirements.txt. No Docker,
Node.js, Grafana or Prometheus server is required at runtime.

1. Open a terminal in this folder and create a virtual environment:
       py -3 -m venv venv
       .\\venv\\Scripts\\python.exe -m pip install -r requirements.txt
2. Start the panel:
       .\\venv\\Scripts\\python.exe main.py -d
3. Open https://127.0.0.1:8443/mallard/ and sign in with the generated admin
   password from app\\config\\default-creds.txt (created on first run).
4. Optional CLI: .\\venv\\Scripts\\python.exe -m pip install .\\cli
5. Optional tray: run mallard-tray.exe from this folder; configure
   %APPDATA%\\Mallard\\tray.json (see README.md / tray/README.md).

The first run creates app\\config, logs, servers, backups and certs next to
this file. Do not expose the management port publicly. Runtime data and
secrets are never included in this archive. This is a GPLv3 derivative of
Crafty Controller 4; see LICENSE, NOTICE.md and docs/mallard/PROVENANCE.md.
The complete corresponding source is distributed alongside this bundle as
Mallard-<version>-source.zip.
"""


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _is_ignored(rel: Path, *, for_portable: bool, skip_frontend_build: bool) -> bool:
    parts = set(rel.parts)
    if parts & NESTED_EXCLUDE_DIRS:
        return True
    if rel.parts and rel.parts[0] in ROOT_RUNTIME_DIRS:
        return True
    if rel.name in COMMON_EXCLUDE_FILES:
        return True
    if rel.suffix in COMMON_EXCLUDE_SUFFIXES:
        return True
    if any(part.endswith(".egg-info") for part in rel.parts):
        return True
    # Runtime profile/config data is never packaged.
    if rel.parts[:2] == ("app", "config"):
        return True
    if rel.parts[:3] == ("mallard", "frontend", "node_modules"):
        return True
    if rel.parts[:3] == ("tray", "target"):
        return True
    if rel.parts[:2] == ("cli", "build") or rel.parts[:2] == ("cli", "dist"):
        return True
    if skip_frontend_build and rel.parts[:4] == ("app", "frontend", "static", "mallard"):
        return True
    # Runtime-generated tests/artifacts are ignored by git patterns.
    if rel.parts and rel.parts[0] == ".cli-e2e-":
        return True
    return False


def collect_files(
    roots: list[str], *, for_portable: bool, skip_frontend_build: bool
) -> list[Path]:
    files: list[Path] = []
    for entry in roots:
        start = ROOT / entry
        if not start.exists():
            continue
        if start.is_file():
            rel = start.relative_to(ROOT)
            if not _is_ignored(rel, for_portable=for_portable, skip_frontend_build=skip_frontend_build):
                files.append(rel)
            continue
        for dirpath, dirnames, filenames in os.walk(start):
            current = Path(dirpath)
            rel_dir = current.relative_to(ROOT)
            dirnames[:] = sorted(
                d
                for d in dirnames
                if not _is_ignored(
                    rel_dir / d,
                    for_portable=for_portable,
                    skip_frontend_build=skip_frontend_build,
                )
            )
            for name in sorted(filenames):
                rel = (rel_dir / name)
                if _is_ignored(rel, for_portable=for_portable, skip_frontend_build=skip_frontend_build):
                    continue
                files.append(rel)
    # De-duplicate while preserving deterministic order.
    return sorted(dict.fromkeys(files), key=lambda p: p.as_posix().lower())


def build_archive(
    output: Path,
    kind: str,
    version: str,
    files: list[Path],
    extra_text: dict[str, str] | None = None,
) -> dict:
    created_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    file_entries: dict[str, dict] = {}
    output.parent.mkdir(parents=True, exist_ok=True)
    temp = output.with_suffix(output.suffix + ".tmp")
    with zipfile.ZipFile(temp, "w", compression=zipfile.ZIP_DEFLATED, allowZip64=True) as archive:
        for rel in files:
            src = ROOT / rel
            if not src.is_file():
                continue
            arcname = rel.as_posix()
            digest = sha256_file(src)
            file_entries[arcname] = {"size": src.stat().st_size, "sha256": digest}
            info = zipfile.ZipInfo(arcname)
            info.compress_type = zipfile.ZIP_DEFLATED
            mode = 0o755 if os.name != "nt" and os.access(src, os.X_OK) else 0o644
            info.external_attr = (mode & 0xFFFF) << 16
            mtime = time.localtime(max(src.stat().st_mtime, 315532800))
            info.date_time = (max(mtime.tm_year, 1980), mtime.tm_mon, mtime.tm_mday, mtime.tm_hour, mtime.tm_min, mtime.tm_sec)
            archive.writestr(info, src.read_bytes())
        for arcname, text in (extra_text or {}).items():
            data = text.encode("utf-8")
            digest = hashlib.sha256(data).hexdigest()
            file_entries[arcname] = {"size": len(data), "sha256": digest}
            info = zipfile.ZipInfo(arcname)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = (0o644 & 0xFFFF) << 16
            info.date_time = time.localtime()[:6]
            archive.writestr(info, data)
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
        manifest_bytes = (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode("utf-8")
        manifest_info = zipfile.ZipInfo("RELEASE-MANIFEST.json")
        manifest_info.compress_type = zipfile.ZIP_DEFLATED
        manifest_info.external_attr = (0o644 & 0xFFFF) << 16
        manifest_info.date_time = time.localtime()[:6]
        archive.writestr(manifest_info, manifest_bytes)
    os.replace(temp, output)
    return {
        "path": str(output),
        "kind": kind,
        "version": version,
        "bytes": output.stat().st_size,
        "sha256": sha256_file(output),
        "file_count": len(file_entries) + 1,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", default=DEFAULT_VERSION, help="Release version label")
    parser.add_argument("--out-dir", default=str(ROOT / "dist"), help="Output directory")
    parser.add_argument(
        "--no-portable",
        action="store_true",
        help="Skip the portable bundle (e.g. before the frontend is built)",
    )
    args = parser.parse_args(argv)
    version = args.version.strip()
    out_dir = Path(args.out_dir).resolve()
    results = []

    source_files = collect_files(SOURCE_TOP, for_portable=False, skip_frontend_build=True)
    source_zip = out_dir / f"Mallard-{version}-source.zip"
    results.append(
        build_archive(
            source_zip,
            "complete-corresponding-source",
            version,
            source_files,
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
        portable_files = collect_files(
            PORTABLE_TOP, for_portable=True, skip_frontend_build=False
        )
        extras = {"PORTABLE-README.txt": PORTABLE_README}
        tray_exe = ROOT / "tray" / "target" / "release" / "mallard-tray.exe"
        if tray_exe.is_file():
            # Include the release tray binary at the archive root as well.
            portable_files = list(portable_files) + [
                Path("__tray__/mallard-tray.exe")
            ]
        portable_zip = out_dir / f"Mallard-{version}-portable-win64.zip"
        # Build manually for the optional tray executable path mapping.
        if tray_exe.is_file():
            results.append(
                build_portable_with_tray(
                    portable_zip, version, portable_files, tray_exe, extras
                )
            )
        else:
            results.append(
                build_archive(
                    portable_zip,
                    "portable-win64",
                    version,
                    portable_files,
                    extras,
                )
            )

    print(json.dumps({"archives": results}, indent=2))
    return 0


def build_notes(version: str) -> str:
    return (
        f"Mallard {version} complete corresponding source\n"
        "\n"
        "Build the web interface (Node.js build-time only):\n"
        "  cd mallard/frontend && npm ci && npm run build\n"
        "The compiled SPA is written to app/frontend/static/mallard/.\n"
        "\n"
        "Python runtime dependencies: python -m pip install -r requirements.txt\n"
        "Run the backend from a writable runtime copy: python main.py -d\n"
        "CLI install: python -m pip install ./cli  (dependency-free stdlib package)\n"
        "Tray build (Windows, Rust MSVC): cd tray && cargo test && cargo build --release\n"
        "Tests/evidence: docs/mallard/TEST-REPORT.md and docs/mallard/evidence/\n"
        "\n"
        "License: GNU GPLv3. Derived from Crafty Controller 4 v4.11.1 "
        "(commit c5c08effa959d570075f951a364216ebd658ca22). See LICENSE, NOTICE.md, "
        "docs/mallard/PROVENANCE.md and docs/mallard/UPSTREAM_README.md.\n"
    )


def build_portable_with_tray(
    output: Path,
    version: str,
    files: list[Path],
    tray_exe: Path,
    extras: dict[str, str],
) -> dict:
    created_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    file_entries: dict[str, dict] = {}
    output.parent.mkdir(parents=True, exist_ok=True)
    temp = output.with_suffix(output.suffix + ".tmp")
    with zipfile.ZipFile(temp, "w", compression=zipfile.ZIP_DEFLATED, allowZip64=True) as archive:
        for rel in files:
            arcname = rel.as_posix()
            if arcname == "__tray__/mallard-tray.exe":
                src = tray_exe
                arcname = "mallard-tray.exe"
            else:
                src = ROOT / rel
            if not src.is_file():
                continue
            digest = sha256_file(src)
            file_entries[arcname] = {"size": src.stat().st_size, "sha256": digest}
            info = zipfile.ZipInfo(arcname)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = (0o644 & 0xFFFF) << 16
            mtime = time.localtime(max(src.stat().st_mtime, 315532800))
            info.date_time = (max(mtime.tm_year, 1980), mtime.tm_mon, mtime.tm_mday, mtime.tm_hour, mtime.tm_min, mtime.tm_sec)
            archive.writestr(info, src.read_bytes())
        for arcname, text in extras.items():
            data = text.encode("utf-8")
            file_entries[arcname] = {"size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
            info = zipfile.ZipInfo(arcname)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = (0o644 & 0xFFFF) << 16
            info.date_time = time.localtime()[:6]
            archive.writestr(info, data)
        manifest = {
            "product": "Mallard",
            "version": version,
            "kind": "portable-win64",
            "created_at": created_at,
            "license": "GPL-3.0",
            "upstream": UPSTREAM,
            "file_count": len(file_entries),
            "files": file_entries,
        }
        manifest_bytes = (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode("utf-8")
        manifest_info = zipfile.ZipInfo("RELEASE-MANIFEST.json")
        manifest_info.compress_type = zipfile.ZIP_DEFLATED
        manifest_info.external_attr = (0o644 & 0xFFFF) << 16
        manifest_info.date_time = time.localtime()[:6]
        archive.writestr(manifest_info, manifest_bytes)
    os.replace(temp, output)
    return {
        "path": str(output),
        "kind": "portable-win64",
        "version": version,
        "bytes": output.stat().st_size,
        "sha256": sha256_file(output),
        "file_count": len(file_entries) + 1,
    }


if __name__ == "__main__":
    raise SystemExit(main())
