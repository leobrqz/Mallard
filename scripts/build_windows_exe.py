#!/usr/bin/env python3
"""Build the frozen Windows x64 executables for Mallard's portable bundle.

The portable release bundles a self-contained CPython runtime inside the
executables, built with PyInstaller ``--onefile`` (Windows build host only):

* ``build/windows-portable/Mallard.exe`` - Mallard backend + web server.
  Double-clicking it starts in daemon mode and opens the dashboard; use
  ``--no-browser`` or ``-d`` for non-interactive launches.
* ``build/windows-portable/cli/mallard.exe`` - the official ``mallard`` CLI.

The tray executable (``tray/target/release/mallard-tray.exe``) is built
separately with ``cargo build --release`` from ``tray/``. After this script
and the tray build, run ``scripts/package_release.py`` to create the ZIPs.

Requirements (build host only - end users need no Python):
    python -m pip install -r requirements.txt pyinstaller
"""

from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND_ENTRY = ROOT / "main.py"
CLI_ENTRY = ROOT / "scripts" / "windows_cli_entry.py"
ICON = ROOT / "mallard" / "frontend" / "public" / "favicon.ico"
CLI_SOURCE = ROOT / "cli" / "src" / "mallard_cli" / "main.py"

BUILD_ROOT = ROOT / "build" / "windows-exe"
PORTABLE_ROOT = ROOT / "build" / "windows-portable"
BACKEND_EXE = PORTABLE_ROOT / "Mallard.exe"
CLI_EXE = PORTABLE_ROOT / "cli" / "mallard.exe"

# Test/e2e and packaging-only packages must never ship inside the portable exe.
BACKEND_EXCLUDES = ["pytest", "_pytest", "playwright", "coverage", "setuptools", "pkg_resources"]
CLI_EXCLUDES = ["pytest", "_pytest", "playwright", "coverage"]


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def run_checked(command: list[str], *, description: str, capture: bool = False) -> subprocess.CompletedProcess:
    printable = " ".join(command)
    print(f"> {printable}", flush=True)
    result = subprocess.run(command, text=True, capture_output=capture)
    if result.returncode != 0:
        if capture:
            if result.stdout:
                print(result.stdout[-4000:], flush=True)
            if result.stderr:
                print(result.stderr[-4000:], file=sys.stderr, flush=True)
        raise SystemExit(f"error: {description} failed with exit code {result.returncode}")
    return result


def check_build_environment(python_executable: str) -> str:
    probe = subprocess.run(
        [
            python_executable,
            "-c",
            "import PIL, PyInstaller, cbor2, webauthn; print(PyInstaller.__version__)",
        ],
        capture_output=True,
        text=True,
    )
    if probe.returncode != 0:
        detail = (probe.stderr or probe.stdout).strip().splitlines()
        tail = detail[-1] if detail else "missing build dependency"
        raise SystemExit(
            "error: Windows exe build requires requirements.txt, PyInstaller and Pillow.\n"
            f"  interpreter: {python_executable}\n"
            f"  detail: {tail}\n"
            "  install with: python -m pip install -r requirements.txt pyinstaller"
        )
    return probe.stdout.strip()


def clean_outputs() -> None:
    for path in (BUILD_ROOT, PORTABLE_ROOT):
        if path.exists():
            try:
                shutil.rmtree(path)
            except PermissionError as exc:
                raise SystemExit(
                    f"error: cannot remove {path} ({exc}). Close any running Mallard.exe/mallard.exe process and retry."
                ) from exc


def pyinstaller_command(
    name: str,
    entry: Path,
    *,
    paths: Path,
    collect_submodules: list[str],
    hidden_imports: list[str],
    exclude_modules: list[str],
    distpath: Path,
    workpath: Path,
    specpath: Path,
    icon: Path,
    python_executable: str,
) -> list[str]:
    command = [
        python_executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onefile",
        "--console",
        "--name",
        name,
        "--paths",
        str(paths),
    ]
    if os.name == "nt" and icon.is_file():
        command.extend(["--icon", str(icon)])
    for module in collect_submodules:
        command.extend(["--collect-submodules", module])
    for module in hidden_imports:
        command.extend(["--hidden-import", module])
    for module in exclude_modules:
        command.extend(["--exclude-module", module])
    command.extend(
        [
            "--distpath",
            str(distpath),
            "--workpath",
            str(workpath),
            "--specpath",
            str(specpath),
            str(entry),
        ]
    )
    return command


def build(python_executable: str) -> None:
    if sys.platform != "win32":
        raise SystemExit("error: build_windows_exe.py must run on a Windows build host")

    missing = [str(path.relative_to(ROOT)) for path in (BACKEND_ENTRY, CLI_ENTRY, ICON, CLI_SOURCE) if not path.is_file()]
    if missing:
        raise SystemExit("error: missing required build input(s): " + ", ".join(missing))

    pyinstaller_version = check_build_environment(python_executable)
    print(f"PyInstaller {pyinstaller_version} with {python_executable}", flush=True)

    clean_outputs()
    BUILD_ROOT.mkdir(parents=True, exist_ok=True)

    run_checked(
        pyinstaller_command(
            "Mallard",
            BACKEND_ENTRY,
            paths=ROOT,
            collect_submodules=["app"],
            hidden_imports=["cbor2"],
            exclude_modules=BACKEND_EXCLUDES,
            distpath=PORTABLE_ROOT,
            workpath=BUILD_ROOT / "mallard",
            specpath=BUILD_ROOT / "spec-mallard",
            icon=ICON,
            python_executable=python_executable,
        ),
        description="backend Mallard.exe build",
    )
    run_checked(
        pyinstaller_command(
            "mallard",
            CLI_ENTRY,
            paths=ROOT / "cli" / "src",
            collect_submodules=["mallard_cli"],
            hidden_imports=["mallard_cli.main"],
            exclude_modules=CLI_EXCLUDES,
            distpath=PORTABLE_ROOT / "cli",
            workpath=BUILD_ROOT / "cli",
            specpath=BUILD_ROOT / "spec-cli",
            icon=ICON,
            python_executable=python_executable,
        ),
        description="CLI mallard.exe build",
    )

    for label, path in (("backend", BACKEND_EXE), ("CLI", CLI_EXE)):
        if not path.is_file() or path.stat().st_size < 1_000_000:
            raise SystemExit(f"error: expected frozen {label} executable was not produced at {path}")
        print(
            f"Built {path.relative_to(ROOT)}: {path.stat().st_size / (1024 * 1024):.1f} MiB, sha256 {sha256_file(path)}",
            flush=True,
        )

    print(
        "\nNext steps:\n"
        "  1. Build the tray: cd tray && cargo build --release && cd ..\n"
        "  2. Package archives: python scripts/package_release.py\n"
        "  3. Clean-system verify: python scripts/verify_release.py",
        flush=True,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--python",
        default=sys.executable,
        help="Python interpreter containing requirements.txt + PyInstaller (default: current interpreter)",
    )
    args = parser.parse_args(argv)
    build(args.python)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
