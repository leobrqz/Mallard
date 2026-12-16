#!/usr/bin/env python3
"""Verify Mallard release archives on a clean Windows profile without Python on PATH.

Checks performed:
1. Archive manifests, SHA-256 digests, portable layout and absence of legacy
   UI, Python runtime/source or runtime secrets in the portable bundle.
2. Signed update metadata validation and unit tests from the source archive.
3. Frozen CLI (``cli/mallard.exe``) version/discovery and source CLI install.
4. First-run frozen backend (``Mallard.exe --no-browser``) extracted to a clean
   folder with PATH restricted to Windows system directories and no Python/
   MALLARD_* environment (auto update check disabled for determinism): SPA
   served, legacy routes 404, security headers, cookie flags, CSRF rejection,
   login, native Mallard API, passkey options, custom server create/delete,
   app-update status endpoint and frozen CLI profile/login/panel settings.
   The backend process tree is terminated and port 8443 released afterwards.

The portable ZIP is extracted into a reusable runtime directory
(``build/verify-portable`` by default, or ``--runtime-dir``) that is wiped and
refilled on every run. Keeping ``Mallard.exe`` at the same full path means
Windows Firewall permission for its listening socket is requested only once,
not on every verification run.

Requires port 8443 to be free (stop any disposable test profile first).
"""

from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import os
import re
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SAFE_CONFIG_FILES = {
    "default.json.example",
    "logging.json",
    "motd_format.json",
    "version.json",
}
FORBIDDEN_SUBSTRINGS = (
    "app/frontend/templates/",
    "app/frontend/static/assets/",
    "panel_handler.py",
    "server_handler.py",
    "public_handler.py",
    "status_handler.py",
    "node_modules/",
    ".git/",
    "__pycache__/",
    "default-creds.txt",
    ".cli-e2e-",
)
FORBIDDEN_BASENAMES = {
    "default-creds.txt",
    "session.lock",
    ".header",
    "config.json",
    "default.json",
}
RUNTIME_ROOT_DIRS = {"logs", "temp", "backups", "servers", "import", "imports", "dist"}
PORTABLE_REQUIRED = (
    "Mallard.exe",
    "cli/mallard.exe",
    "mallard-tray.exe",
    "app/frontend/static/mallard/index.html",
    "app/config/default.json.example",
    "app/config/logging.json",
    "app/config/motd_format.json",
    "app/config/version.json",
    "app/migrations/20210813111015_init.py",
    "LICENSE",
    "NOTICE.md",
    "README.md",
    "CHANGELOG.md",
    "MALLARD.md",
    "docs/mallard/PROVENANCE.md",
    "docs/mallard/THIRD-PARTY-NOTICES.md",
    "docs/mallard/UPSTREAM_README.md",
    "PORTABLE-README.txt",
)

RESULTS: list[tuple[str, bool, str]] = []


def check(name: str, cond: bool, extra: object = "") -> bool:
    ok = bool(cond)
    RESULTS.append((name, ok, str(extra) if extra != "" else ""))
    print(("PASS " if ok else "FAIL ") + name + (f" :: {extra}" if extra != "" else ""), flush=True)
    return ok


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def archive_member_problem(kind: str, raw_name: str) -> str | None:
    name = raw_name.replace("\\", "/")
    parts = name.split("/")
    for marker in FORBIDDEN_SUBSTRINGS:
        if marker in name:
            return f"legacy/dependency marker {marker}"
    if name.endswith((".pyc", ".pyo", ".sqlite", ".sqlite-shm", ".sqlite-wal")):
        return "compiled/runtime artifact"
    if parts and parts[0] in RUNTIME_ROOT_DIRS:
        return "runtime profile directory"
    if parts and parts[-1] in FORBIDDEN_BASENAMES:
        return f"runtime file {parts[-1]}"
    if len(parts) >= 2 and parts[0] == "app" and parts[1] == "config":
        if len(parts) != 3 or parts[2] not in SAFE_CONFIG_FILES:
            return "runtime app/config content"
    if kind == "portable-win64":
        if name in {"main.py", "requirements.txt"}:
            return "source entrypoint in portable"
        if name.startswith(("app/classes/", "tests/", "cli/src/", "mallard/", "scripts/", "docs/mallard/evidence/")):
            return "source tree in portable"
        if name.startswith("tray/"):
            return "tray source in portable"
        if name.endswith(".py") and not name.startswith("app/migrations/"):
            return "Python source outside migrations in portable"
    return None


def verify_archive(zip_path: Path, kind: str, extract_dir: Path) -> dict:
    check(f"{kind} archive exists", zip_path.is_file(), str(zip_path))
    with zipfile.ZipFile(zip_path) as archive:
        names = archive.namelist()
        check(f"{kind} archive has no duplicate members", len(names) == len(set(names)), len(names))
        bad = [(name, problem) for name in names if (problem := archive_member_problem(kind, name))]
        check(
            f"{kind} archive excludes legacy UI, runtime secrets and wrong-kind sources",
            not bad,
            bad[:3],
        )
        manifest = json.loads(archive.read("RELEASE-MANIFEST.json").decode("utf-8"))
        check(
            f"{kind} manifest declares Mallard product/license",
            manifest.get("product") == "Mallard"
            and manifest.get("license") == "GPL-3.0"
            and manifest.get("kind") == kind,
            manifest.get("kind"),
        )
        listed = set(manifest.get("files", {}).keys())
        members = set(names) - {"RELEASE-MANIFEST.json"}
        check(
            f"{kind} manifest covers every member file",
            listed == members,
            f"missing={sorted(members - listed)[:3]} extra={sorted(listed - members)[:3]}",
        )
        archive.extractall(extract_dir)
    digest_bad = []
    for rel, meta in manifest.get("files", {}).items():
        target = extract_dir / rel
        if not target.is_file() or sha256_file(target) != meta.get("sha256"):
            digest_bad.append(rel)
    check(f"{kind} manifest SHA-256 digests match extracted files", not digest_bad, digest_bad[:5])
    return manifest


def free_port(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.3)
        return sock.connect_ex(("127.0.0.1", port)) != 0


def is_pe_executable(path: Path) -> bool:
    try:
        with open(path, "rb") as handle:
            return handle.read(2) == b"MZ"
    except OSError:
        return False


def stripped_env(portable: bool = True) -> dict[str, str]:
    """Environment with no Python, virtualenv or Mallard overrides."""
    env = os.environ.copy()
    for key in list(env):
        if key.startswith(("MALLARD_", "PYTHON", "VIRTUAL_ENV", "CONDA")):
            env.pop(key, None)
    if os.name == "nt":
        system_root = env.get("SystemRoot", r"C:\Windows")
        env["PATH"] = os.pathsep.join(
            [os.path.join(system_root, "System32"), system_root, os.path.join(system_root, "System32", "Wbem")]
        )
    elif portable:
        env["PATH"] = "/usr/bin:/bin"
    return env


def https_request(
    method: str,
    path: str,
    *,
    body: dict | None = None,
    cookie: str | None = None,
    headers: dict | None = None,
    port: int = 8443,
    timeout: float = 15,
):
    context = ssl._create_unverified_context()
    conn = http.client.HTTPSConnection("127.0.0.1", port, context=context, timeout=timeout)
    hdrs = {"Accept": "application/json, text/html"}
    if body is not None:
        hdrs["Content-Type"] = "application/json"
        data = json.dumps(body).encode("utf-8")
    else:
        data = None
    if cookie:
        hdrs["Cookie"] = cookie
    if headers:
        hdrs.update(headers)
    conn.request(method, path, body=data, headers=hdrs)
    resp = conn.getresponse()
    raw = resp.read()
    resp_headers = {k.lower(): v for k, v in resp.getheaders()}
    conn.close()
    return resp.status, resp_headers, raw


def wait_backend(proc: subprocess.Popen, timeout: float = 120.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if proc.poll() is not None:
            return False
        try:
            status, _headers, _body = https_request("GET", "/mallard/", timeout=2)
            if status in (200, 503):
                return True
        except Exception:
            pass
        time.sleep(0.5)
    return False


def stop_process_tree(proc: subprocess.Popen | None) -> None:
    if proc is None or proc.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
            capture_output=True,
            text=True,
            timeout=30,
        )
    elif proc.poll() is None:
        proc.terminate()
    try:
        proc.wait(timeout=15)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


def prepare_runtime_dir(path: Path) -> None:
    """Clear a reusable extraction directory while keeping its full path stable.

    Windows Firewall rules are keyed by executable path. Reusing the same
    directory for every verification run keeps the approved Mallard.exe path
    unchanged instead of prompting for a new randomly-named temp folder.
    """
    resolved = path.resolve()
    if resolved == ROOT or resolved == ROOT.parent or str(resolved) == str(Path(resolved.anchor)):
        raise SystemExit(f"error: refusing to use unsafe runtime directory: {resolved}")
    resolved.mkdir(parents=True, exist_ok=True)
    for child in list(resolved.iterdir()):
        try:
            if child.is_dir() and not child.is_symlink():
                shutil.rmtree(child)
            else:
                child.unlink()
        except PermissionError as exc:
            raise SystemExit(
                f"error: cannot clear reusable runtime directory {resolved} ({exc}). "
                "Close any running Mallard.exe/mallard.exe process and retry."
            ) from exc


def wait_port_free(port: int, timeout: float = 15.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if free_port(port):
            return True
        time.sleep(0.3)
    return free_port(port)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--portable", default=None)
    parser.add_argument("--source", default=None)
    parser.add_argument("--manifest", default=None)
    parser.add_argument("--signature", default=None)
    parser.add_argument("--python", default=sys.executable)
    parser.add_argument("--skip-tests", action="store_true")
    parser.add_argument("--keep-temp", action="store_true")
    parser.add_argument(
        "--runtime-dir",
        default=str(ROOT / "build" / "verify-portable"),
        help="Reusable extraction/run directory for Mallard.exe (stable full path keeps Windows Firewall approval between runs)",
    )
    args = parser.parse_args(argv)
    version = "4.12.0"
    portable = Path(args.portable) if args.portable else ROOT / "dist" / f"Mallard-{version}-portable-win64.zip"
    source = Path(args.source) if args.source else ROOT / "dist" / f"Mallard-{version}-source.zip"
    manifest_path = Path(args.manifest) if args.manifest else ROOT / "dist" / "update-manifest.json"
    signature_path = Path(args.signature) if args.signature else ROOT / "dist" / "update-manifest.sig"
    portable = portable.resolve()
    source = source.resolve()
    manifest_path = manifest_path.resolve()
    signature_path = signature_path.resolve()
    runtime_dir = Path(args.runtime_dir).resolve()

    if not free_port(8443):
        print(
            "error: port 8443 is in use; stop the disposable test profile before running clean-system verification",
            file=sys.stderr,
        )
        return 2

    temp_root = Path(tempfile.mkdtemp(prefix="mallard-release-verify-"))
    backend_proc: subprocess.Popen | None = None
    try:
        # 1. Archive extraction and manifest integrity
        # The portable bundle always runs from a stable reusable path so the
        # Windows Firewall rule for Mallard.exe stays valid across runs.
        portable_dir = runtime_dir
        source_dir = temp_root / "source"
        if portable.is_file():
            prepare_runtime_dir(portable_dir)
        else:
            portable_dir.mkdir(parents=True, exist_ok=True)
        print(f"Using reusable portable runtime directory: {portable_dir}", flush=True)
        source_dir.mkdir()
        portable_manifest = verify_archive(portable, "portable-win64", portable_dir)
        verify_archive(source, "complete-corresponding-source", source_dir)

        missing_portable = [rel for rel in PORTABLE_REQUIRED if not (portable_dir / rel).is_file()]
        check("portable contains frozen executables, SPA, seed config, migrations and docs", not missing_portable, missing_portable[:5])
        exe_checks = {
            "Mallard.exe": (portable_dir / "Mallard.exe", 15_000_000),
            "cli/mallard.exe": (portable_dir / "cli" / "mallard.exe", 4_000_000),
            "mallard-tray.exe": (portable_dir / "mallard-tray.exe", 1_000_000),
        }
        for label, (path, min_size) in exe_checks.items():
            size = path.stat().st_size if path.is_file() else 0
            check(f"portable {label} is a frozen Windows PE executable", is_pe_executable(path) and size >= min_size, f"{size} bytes")
        check(
            "portable manifest declares frozen Mallard.exe entrypoint",
            portable_manifest.get("entrypoint") == "Mallard.exe"
            and "frozen" in str(portable_manifest.get("runtime", "")).lower(),
            portable_manifest.get("runtime"),
        )
        portable_python = list(portable_dir.rglob("*.py"))
        check(
            "portable omits Python backend/CLI sources and requirements.txt",
            not (portable_dir / "main.py").exists()
            and not (portable_dir / "requirements.txt").exists()
            and not (portable_dir / "app" / "classes").exists()
            and not (portable_dir / "cli" / "src").exists()
            and len(portable_python) >= 50
            and all(path.parts[len(portable_dir.parts)] == "app" and path.parts[len(portable_dir.parts) + 1] == "migrations" for path in portable_python),
        )
        check(
            "portable includes compiled SPA assets and translations",
            (portable_dir / "app" / "frontend" / "static" / "mallard" / "assets").is_dir()
            and any((portable_dir / "app" / "frontend" / "static" / "mallard" / "assets").iterdir())
            and len(list((portable_dir / "app" / "translations").glob("*.json"))) > 0,
        )
        check(
            "source archive contains frontend, CLI, tray, build scripts and provenance notices",
            all(
                (source_dir / rel).is_file()
                for rel in (
                    "mallard/frontend/package.json",
                    "mallard/frontend/src/App.svelte",
                    "cli/pyproject.toml",
                    "cli/src/mallard_cli/main.py",
                    "tray/Cargo.toml",
                    "main.py",
                    "requirements.txt",
                    "app/classes/mallard/updater.py",
                    "tests/classes/mallard/test_updater.py",
                    "scripts/build_windows_exe.py",
                    "scripts/package_release.py",
                    "LICENSE",
                    "NOTICE.md",
                    "docs/mallard/PROVENANCE.md",
                    "docs/mallard/THIRD-PARTY-NOTICES.md",
                    "docs/mallard/UPDATES.md",
                )
            ),
        )
        check(
            "source archive omits compiled SPA output (built from source)",
            not (source_dir / "app/frontend/static/mallard/index.html").exists(),
        )

        # 2. Clean virtual environment for source-archive tests and source CLI install
        clean_venv = temp_root / "clean-venv"
        venv_run = subprocess.run(
            [args.python, "-m", "venv", str(clean_venv)],
            capture_output=True,
            text=True,
            timeout=180,
        )
        check("created clean virtual environment", venv_run.returncode == 0 and clean_venv.exists(), venv_run.stderr[-300:])
        venv_python = clean_venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        pip = subprocess.run(
            [
                str(venv_python),
                "-m",
                "pip",
                "install",
                "--disable-pip-version-check",
                "-q",
                "-r",
                str(source_dir / "requirements.txt"),
            ],
            capture_output=True,
            text=True,
            timeout=900,
        )
        check("installed runtime requirements from source archive in clean environment", pip.returncode == 0, (pip.stderr or pip.stdout)[-400:])
        if pip.returncode != 0:
            raise RuntimeError("pip install failed")

        manifest_checker = (
            "import hashlib, json, sys\n"
            "from pathlib import Path\n"
            "from app.classes.mallard.updater import validate_manifest\n"
            "manifest_path, sig_path, zip_path, expected = sys.argv[1:5]\n"
            "manifest = validate_manifest(Path(manifest_path).read_bytes(), Path(sig_path).read_bytes())\n"
            "digest = hashlib.sha256()\n"
            "size = 0\n"
            "with open(zip_path, 'rb') as handle:\n"
            "    for chunk in iter(lambda: handle.read(1024 * 1024), b''):\n"
            "        digest.update(chunk)\n"
            "        size += len(chunk)\n"
            "assert manifest['version'] == expected, manifest\n"
            "assert manifest['tag'] == f'v{expected}-mallard', manifest\n"
            "assert manifest['asset'] == Path(zip_path).name, manifest\n"
            "assert manifest['size'] == size, (manifest['size'], size)\n"
            "assert manifest['sha256'] == digest.hexdigest(), manifest\n"
            "print(manifest['tag'], manifest['sha256'])\n"
        )
        manifest_run = subprocess.run(
            [
                str(venv_python),
                "-c",
                manifest_checker,
                str(manifest_path),
                str(signature_path),
                str(portable),
                version,
            ],
            cwd=str(source_dir),
            capture_output=True,
            text=True,
            timeout=120,
        )
        check(
            "signed update manifest verifies and matches the portable archive",
            manifest_run.returncode == 0 and version in manifest_run.stdout,
            (manifest_run.stdout or manifest_run.stderr)[-300:],
        )

        # 3. Unit tests from the complete source archive
        if not args.skip_tests:
            pip_pytest = subprocess.run(
                [str(venv_python), "-m", "pip", "install", "--disable-pip-version-check", "-q", "pytest"],
                capture_output=True,
                text=True,
                timeout=300,
            )
            check("installed pytest in clean environment", pip_pytest.returncode == 0, pip_pytest.stderr[-200:])
            tests = subprocess.run(
                [str(venv_python), "-m", "pytest", "tests/classes", "-q"],
                cwd=str(source_dir),
                capture_output=True,
                text=True,
                timeout=600,
            )
            tail = (tests.stdout or "").strip().splitlines()[-1] if (tests.stdout or "").strip() else ""
            check("unit test suite passes from clean source extraction", tests.returncode == 0 and "passed" in tail, tail or tests.stderr[-300:])

        # 4. Source CLI install and command discovery
        cli_install = subprocess.run(
            [str(venv_python), "-m", "pip", "install", "--disable-pip-version-check", "-q", str(source_dir / "cli")],
            capture_output=True,
            text=True,
            timeout=300,
        )
        check("installed mallard CLI from source archive", cli_install.returncode == 0, (cli_install.stderr or cli_install.stdout)[-300:])
        source_cli = clean_venv / ("Scripts/mallard.exe" if os.name == "nt" else "bin/mallard")
        source_ver = subprocess.run([str(source_cli), "--version"], capture_output=True, text=True, timeout=30)
        check("source-installed mallard CLI reports version 1.0.0", source_ver.returncode == 0 and "1.0.0" in source_ver.stdout, source_ver.stdout.strip())

        # 5. Frozen CLI executable with no Python on PATH
        frozen_cli = portable_dir / "cli" / "mallard.exe"
        frozen_cli_env = stripped_env()
        cli_config = temp_root / "cli-frozen.json"
        frozen_cli_env["MALLARD_CONFIG"] = str(cli_config)
        frozen_ver = subprocess.run(
            [str(frozen_cli), "--version"],
            capture_output=True,
            text=True,
            timeout=60,
            env=frozen_cli_env,
            cwd=str(portable_dir),
        )
        check(
            "frozen portable CLI runs --version without Python on PATH",
            frozen_ver.returncode == 0 and "mallard-cli 1.0.0" in frozen_ver.stdout,
            (frozen_ver.stdout or frozen_ver.stderr).strip()[-200:],
        )
        frozen_cmds = subprocess.run(
            [str(frozen_cli), "commands", "--json"],
            capture_output=True,
            text=True,
            timeout=60,
            env=frozen_cli_env,
            cwd=str(portable_dir),
        )
        try:
            payload = json.loads(frozen_cmds.stdout) if frozen_cmds.returncode == 0 else {}
        except json.JSONDecodeError:
            payload = {}
        command_names = [
            item.get("name") if isinstance(item, dict) else str(item)
            for item in (payload.get("data") if isinstance(payload.get("data"), list) else [])
        ]
        check(
            "frozen CLI discovery exposes 182 commands including new worlds actions",
            frozen_cmds.returncode == 0
            and len(command_names) >= 180
            and "worlds.delete" in command_names
            and "servers.create" in command_names,
            f"count={len(command_names)}",
        )

        # 6. Frozen first-run backend on a fresh extracted profile (no Python on PATH)
        runtime_log = temp_root / "frozen-backend.log"
        backend_env = stripped_env()
        backend_env["MALLARD_DISABLE_UPDATE_CHECK"] = "1"
        with open(runtime_log, "wb") as log_handle:
            backend_proc = subprocess.Popen(
                [str(portable_dir / "Mallard.exe"), "--no-browser"],
                cwd=str(portable_dir),
                env=backend_env,
                stdout=log_handle,
                stderr=subprocess.STDOUT,
            )
            ready = wait_backend(backend_proc, 120)
            log_tail = runtime_log.read_text(encoding="utf-8", errors="replace")[-500:]
            check("frozen portable Mallard.exe starts on a fresh profile", ready, "" if ready else log_tail)
            if ready:
                check(
                    "frozen backend writes first-run profile data beside Mallard.exe",
                    (portable_dir / "app" / "config" / "config.json").is_file()
                    and (portable_dir / "app" / "config" / "default-creds.txt").is_file()
                    and (portable_dir / "app" / "config" / "db").is_dir(),
                )
                status, headers, body = https_request("GET", "/")
                check("root redirects to /mallard/", status in (301, 302) and headers.get("location") == "/mallard/", f"{status} {headers.get('location')}")
                status, headers, body = https_request("GET", "/mallard/")
                html = body.decode("utf-8", errors="replace")
                check(
                    "compiled SPA is served at /mallard/",
                    status == 200 and "text/html" in headers.get("content-type", "") and 'id="app"' in html and "/static/mallard/" in html,
                    status,
                )
                check(
                    "response includes security headers without wildcard CORS",
                    "access-control-allow-origin" not in headers
                    and headers.get("x-frame-options") == "DENY"
                    and headers.get("x-content-type-options") == "nosniff",
                    headers.get("x-frame-options"),
                )
                assets = re.findall(r"/static/mallard/assets/[A-Za-z0-9._-]+", html)
                check("SPA HTML references built static assets", bool(assets), assets[:3])
                if assets:
                    status, headers, body = https_request("GET", assets[0])
                    check("built SPA asset is served from the frozen portable bundle", status == 200 and len(body) > 100, status)
                for legacy in ("/panel/dashboard", "/login", "/server/step1", "/status"):
                    status, _headers, _body = https_request("GET", legacy)
                    check(f"legacy route removed: {legacy}", status == 404, status)
                status, headers, body = https_request("GET", "/api/v2/")
                root_payload = json.loads(body.decode("utf-8")) if body else {}
                check("api/v2 status endpoint responds", status == 200 and root_payload.get("status") == "ok", status)
                creds_path = portable_dir / "app" / "config" / "default-creds.txt"
                creds = json.loads(creds_path.read_text(encoding="utf-8")) if creds_path.is_file() else {}
                status, headers, body = https_request(
                    "POST",
                    "/api/v2/auth/login/",
                    body={"username": "admin", "password": creds.get("password", "")},
                    headers={"Origin": "https://127.0.0.1:8443"},
                )
                set_cookie = headers.get("set-cookie", "")
                check("first-run admin can sign in through the frozen backend", status == 200, status)
                check(
                    "session cookie is HttpOnly, Secure and SameSite=Lax",
                    "httponly" in set_cookie.lower()
                    and "secure" in set_cookie.lower()
                    and "samesite=lax" in set_cookie.lower(),
                    set_cookie[:140],
                )
                token_cookie = set_cookie.split(";", 1)[0] if set_cookie else ""
                status, headers, body = https_request(
                    "POST",
                    "/api/v2/auth/login/",
                    body={"username": "admin", "password": creds.get("password", "")},
                    headers={"Origin": "https://evil.example"},
                )
                check("cross-site Origin mutation is rejected", status == 403, status)
                status, headers, body = https_request("GET", "/api/v3/mallard/me", cookie=token_cookie)
                me_payload = json.loads(body.decode("utf-8")) if body else {}
                check(
                    "authenticated Mallard API works on frozen backend",
                    status == 200 and me_payload.get("status") == "ok" and me_payload.get("data", {}).get("servers") == [],
                    status,
                )
                status, headers, body = https_request("GET", "/api/v3/mallard/server-options", cookie=token_cookie)
                opts = json.loads(body.decode("utf-8")) if body else {}
                check(
                    "native server creation options load on frozen backend",
                    status == 200
                    and opts.get("data", {}).get("can_create") is True
                    and len(opts.get("data", {}).get("platforms", [])) == 5,
                    status,
                )
                status, headers, body = https_request("GET", "/api/v3/mallard/servers/overview", cookie=token_cookie)
                overview = json.loads(body.decode("utf-8")) if body else {}
                check(
                    "native servers overview endpoint loads on frozen backend",
                    status == 200
                    and overview.get("data", {}).get("servers") == []
                    and overview.get("data", {}).get("can_create_server") is True,
                    status,
                )
                status, headers, body = https_request(
                    "GET", "/api/v3/mallard/app-update/status/", cookie=token_cookie
                )
                update_payload = json.loads(body.decode("utf-8")) if body else {}
                update_data = update_payload.get("data", {}) if isinstance(update_payload.get("data"), dict) else {}
                check(
                    "frozen backend serves signed app-update status",
                    status == 200
                    and update_payload.get("status") == "ok"
                    and update_data.get("current_version") == version
                    and update_data.get("portable") is True
                    and update_data.get("status") == "idle",
                    f"{status} {update_data.get('current_version')} portable={update_data.get('portable')}",
                )

                # Passkey options exercise bundled webauthn/cbor2 inside the frozen exe
                status, _headers, _body = https_request(
                    "PATCH",
                    "/api/v2/crafty/config/",
                    body={"enable_passkey_auth": True},
                    cookie=token_cookie,
                )
                passkey_status, _headers, passkey_body = https_request(
                    "POST",
                    "/api/v2/users/1/passkeys/",
                    body={"name": "Frozen Verify"},
                    cookie=token_cookie,
                )
                try:
                    passkey_payload = json.loads(passkey_body.decode("utf-8")) if passkey_body else {}
                except json.JSONDecodeError:
                    passkey_payload = {}
                options = passkey_payload.get("data", {}).get("options", {}) if isinstance(passkey_payload.get("data"), dict) else {}
                check(
                    "frozen backend WebAuthn passkey options work (bundled webauthn/cbor2)",
                    status == 200 and passkey_status == 200 and bool(options.get("challenge")) and bool(options.get("rp")),
                    passkey_status,
                )
                https_request("PATCH", "/api/v2/crafty/config/", body={"enable_passkey_auth": False}, cookie=token_cookie)

                # Native custom server lifecycle through the frozen backend
                create_payload = {
                    "name": "Frozen Release Probe",
                    "monitoring_type": "none",
                    "create_type": "custom",
                    "custom_create_data": {
                        "working_directory": "",
                        "executable_update": {"enabled": False, "file": "", "url": ""},
                        "create_type": "raw_exec",
                        "raw_exec_create_data": {"command": "cmd /c echo frozen"},
                    },
                    "auto_start": False,
                    "auto_start_delay": 10,
                    "crash_detection": False,
                }
                status, _headers, body = https_request(
                    "POST", "/api/v2/servers/", body=create_payload, cookie=token_cookie, timeout=30
                )
                try:
                    server_payload = json.loads(body.decode("utf-8")) if body else {}
                except json.JSONDecodeError:
                    server_payload = {}
                new_server_id = (server_payload.get("data") or {}).get("new_server_id") if isinstance(server_payload.get("data"), dict) else None
                check("frozen backend creates a native custom server", status in (200, 201) and bool(new_server_id), status)
                delete_status = None
                if new_server_id:
                    delete_status, _headers, _body = https_request(
                        "DELETE", f"/api/v2/servers/{new_server_id}/?files=true", cookie=token_cookie, timeout=30
                    )
                    check("frozen backend deletes the temporary custom server", delete_status == 200, delete_status)

                # Frozen CLI against the frozen backend
                profile = subprocess.run(
                    [
                        str(frozen_cli),
                        "config",
                        "profile",
                        "create",
                        "frozen",
                        "--url",
                        "https://127.0.0.1:8443",
                        "--no-tls-verify",
                        "--use",
                        "--json",
                    ],
                    capture_output=True,
                    text=True,
                    timeout=60,
                    env=frozen_cli_env,
                    cwd=str(portable_dir),
                )
                check("frozen CLI creates a profile against the frozen backend", profile.returncode == 0, profile.stderr[-200:])
                login = subprocess.run(
                    [str(frozen_cli), "auth", "login", "--username", "admin", "--password-stdin", "--json"],
                    input=creds.get("password", "") + "\n",
                    capture_output=True,
                    text=True,
                    timeout=60,
                    env=frozen_cli_env,
                    cwd=str(portable_dir),
                )
                try:
                    login_payload = json.loads(login.stdout or "{}")
                except json.JSONDecodeError:
                    login_payload = {}
                check(
                    "frozen CLI signs in against the frozen backend",
                    login.returncode == 0 and login_payload.get("ok") is True,
                    login.stderr[-200:],
                )
                panel_show = subprocess.run(
                    [str(frozen_cli), "settings", "panel", "get", "--json"],
                    capture_output=True,
                    text=True,
                    timeout=60,
                    env=frozen_cli_env,
                    cwd=str(portable_dir),
                )
                try:
                    panel_payload = json.loads(panel_show.stdout or "{}")
                except json.JSONDecodeError:
                    panel_payload = {}
                check(
                    "frozen CLI reads panel settings from the frozen backend",
                    panel_show.returncode == 0 and isinstance(panel_payload.get("data"), dict) and "config" in panel_payload.get("data", {}),
                    panel_show.stderr[-200:],
                )
                servers_list = subprocess.run(
                    [str(frozen_cli), "servers", "list", "--json"],
                    capture_output=True,
                    text=True,
                    timeout=60,
                    env=frozen_cli_env,
                    cwd=str(portable_dir),
                )
                try:
                    servers_payload = json.loads(servers_list.stdout or "{}")
                except json.JSONDecodeError:
                    servers_payload = {}
                check(
                    "frozen CLI lists servers from the frozen backend",
                    servers_list.returncode == 0 and servers_payload.get("ok") is True,
                    servers_list.stderr[-200:],
                )
            stop_process_tree(backend_proc)
            backend_proc = None
            port_released = wait_port_free(8443)
            check("frozen backend process tree stops and releases port 8443", port_released, "" if port_released else "port still bound")
    except Exception as exc:
        check("clean-system verification completed without exception", False, f"{type(exc).__name__}: {exc}")
    finally:
        stop_process_tree(backend_proc)
        wait_port_free(8443)
        if not args.keep_temp:
            shutil.rmtree(temp_root, ignore_errors=True)
        else:
            print(f"kept temp directory: {temp_root}")

    failures = [item for item in RESULTS if not item[1]]
    print(f"\nTOTAL {len(RESULTS)} PASS {len(RESULTS) - len(failures)} FAIL {len(failures)}")
    for name, _ok, extra in failures:
        print(f"FAILED: {name} :: {extra}")
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
