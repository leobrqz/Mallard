#!/usr/bin/env python3
"""Verify Mallard release archives on a clean system profile.

Checks performed:
1. Archive manifests, SHA-256 digests and absence of legacy UI/runtime secrets.
2. Fresh Python virtual environment installation from requirements.txt.
3. Upstream/Mallard unit tests from the complete corresponding source archive.
4. Clean CLI installation from source and discovery/contract smoke checks.
5. First-run backend start from the portable bundle on a fresh profile:
   HTML SPA served, legacy routes 404, root redirect, security headers/cookie flags,
   login, authenticated Mallard API, static assets and CLI login/list against the
   clean backend.

Requires port 8443 to be free (stop any disposable test profile first).
"""

from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import os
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
FORBIDDEN_MARKERS = (
    "app/config/",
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


def verify_archive(zip_path: Path, kind: str, extract_dir: Path) -> dict:
    check(f"{kind} archive exists", zip_path.is_file(), str(zip_path))
    with zipfile.ZipFile(zip_path) as archive:
        names = archive.namelist()
        check(f"{kind} archive has no duplicate members", len(names) == len(set(names)), len(names))
        bad = [n for n in names if any(marker in n.replace("\\", "/") for marker in FORBIDDEN_MARKERS)]
        check(f"{kind} archive excludes legacy UI, build deps and runtime secrets", not bad, bad[:5])
        manifest = json.loads(archive.read("RELEASE-MANIFEST.json").decode("utf-8"))
        check(f"{kind} manifest declares Mallard product/license", manifest.get("product") == "Mallard" and manifest.get("license") == "GPL-3.0" and manifest.get("kind") == kind, manifest.get("kind"))
        listed = set(manifest.get("files", {}).keys())
        members = set(names) - {"RELEASE-MANIFEST.json"}
        check(f"{kind} manifest covers every member file", listed == members, f"missing={sorted(members - listed)[:3]} extra={sorted(listed - members)[:3]}")
        archive.extractall(extract_dir)
    extracted = {}
    for rel, meta in manifest.get("files", {}).items():
        target = extract_dir / rel
        if not target.is_file():
            check(f"{kind} manifest file exists: {rel}", False)
            break
        extracted[rel] = target
    digest_bad = []
    for rel, meta in manifest.get("files", {}).items():
        target = extract_dir / rel
        if target.is_file() and sha256_file(target) != meta.get("sha256"):
            digest_bad.append(rel)
    check(f"{kind} manifest SHA-256 digests match extracted files", not digest_bad, digest_bad[:5])
    return manifest


def free_port(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.3)
        return sock.connect_ex(("127.0.0.1", port)) != 0


def https_request(method: str, path: str, *, body: dict | None = None, cookie: str | None = None, headers: dict | None = None, port: int = 8443, timeout: float = 15):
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


def wait_backend(proc: subprocess.Popen, timeout: float = 90.0) -> bool:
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--portable", default=None)
    parser.add_argument("--source", default=None)
    parser.add_argument("--python", default=sys.executable)
    parser.add_argument("--skip-tests", action="store_true")
    parser.add_argument("--keep-temp", action="store_true")
    args = parser.parse_args(argv)
    version = "4.11.1"
    portable = Path(args.portable) if args.portable else ROOT / "dist" / f"Mallard-{version}-portable-win64.zip"
    source = Path(args.source) if args.source else ROOT / "dist" / f"Mallard-{version}-source.zip"
    portable = portable.resolve()
    source = source.resolve()

    if not free_port(8443):
        print("error: port 8443 is in use; stop the disposable test profile before running clean-system verification", file=sys.stderr)
        return 2

    temp_root = Path(tempfile.mkdtemp(prefix="mallard-release-verify-"))
    backend_proc: subprocess.Popen | None = None
    try:
        # 1. Archive extraction and manifest integrity
        portable_dir = temp_root / "portable"
        source_dir = temp_root / "source"
        portable_dir.mkdir()
        source_dir.mkdir()
        verify_archive(portable, "portable-win64", portable_dir)
        verify_archive(source, "complete-corresponding-source", source_dir)
        check(
            "portable includes compiled SPA, tray binary and provenance notices",
            (portable_dir / "app/frontend/static/mallard/index.html").is_file()
            and (portable_dir / "mallard-tray.exe").is_file()
            and (portable_dir / "docs/mallard/PROVENANCE.md").is_file()
            and (portable_dir / "NOTICE.md").is_file(),
        )
        check(
            "source archive contains frontend, CLI, tray and provenance sources",
            all(
                (source_dir / rel).is_file()
                for rel in (
                    "mallard/frontend/package.json",
                    "mallard/frontend/src/App.svelte",
                    "cli/pyproject.toml",
                    "cli/src/mallard_cli/main.py",
                    "tray/Cargo.toml",
                    "requirements.txt",
                    "LICENSE",
                    "NOTICE.md",
                    "docs/mallard/PROVENANCE.md",
                )
            ),
        )
        check("source archive omits compiled SPA output (built from source)", not (source_dir / "app/frontend/static/mallard/index.html").exists())

        # 2. Clean virtual environment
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
            [str(venv_python), "-m", "pip", "install", "--disable-pip-version-check", "-q", "-r", str(portable_dir / "requirements.txt")],
            capture_output=True,
            text=True,
            timeout=900,
        )
        check("installed runtime requirements in clean environment", pip.returncode == 0, (pip.stderr or pip.stdout)[-400:])
        if pip.returncode != 0:
            raise RuntimeError("pip install failed")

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

        # 4. Clean CLI install and discovery
        cli_install = subprocess.run(
            [str(venv_python), "-m", "pip", "install", "--disable-pip-version-check", "-q", str(source_dir / "cli")],
            capture_output=True,
            text=True,
            timeout=300,
        )
        check("installed mallard CLI from source archive", cli_install.returncode == 0, (cli_install.stderr or cli_install.stdout)[-300:])
        mallard_exe = clean_venv / ("Scripts/mallard.exe" if os.name == "nt" else "bin/mallard")
        ver = subprocess.run([str(mallard_exe), "--version"], capture_output=True, text=True, timeout=30)
        check("installed mallard executable runs --version", ver.returncode == 0 and "1.0.0" in ver.stdout, ver.stdout.strip())
        cmds = subprocess.run([str(mallard_exe), "commands", "--json"], capture_output=True, text=True, timeout=30)
        cmd_payload = json.loads(cmds.stdout) if cmds.returncode == 0 and cmds.stdout.strip() else {}
        command_names = [item.get("name") if isinstance(item, dict) else item for item in cmd_payload.get("data", {}).get("commands", [])] if isinstance(cmd_payload.get("data"), dict) else []
        # The envelope may place commands directly under data or under data.commands.
        if not command_names:
            raw_cmds = cmd_payload.get("data", []) if isinstance(cmd_payload.get("data"), list) else cmd_payload.get("commands", [])
            if isinstance(raw_cmds, list):
                command_names = [item.get("name") if isinstance(item, dict) else str(item) for item in raw_cmds]
        check("CLI discovery exposes commands including new worlds actions", cmds.returncode == 0 and len(command_names) > 90 and "worlds.delete" in command_names and "servers.create" in command_names, f"count={len(command_names)}")

        # 5. Clean first-run backend from the portable bundle
        runtime_log = temp_root / "clean-backend.log"
        env = os.environ.copy()
        for key in list(env):
            if key.startswith("MALLARD_"):
                env.pop(key, None)
        env["PYTHONUNBUFFERED"] = "1"
        with open(runtime_log, "wb") as log_handle:
            backend_proc = subprocess.Popen(
                [str(venv_python), "main.py", "-d"],
                cwd=str(portable_dir),
                env=env,
                stdout=log_handle,
                stderr=subprocess.STDOUT,
            )
            ready = wait_backend(backend_proc, 90)
            check("clean portable backend starts on a fresh profile", ready, runtime_log.read_text(encoding="utf-8", errors="replace")[-400:] if not ready else "")
            if ready:
                status, headers, body = https_request("GET", "/")
                check("root redirects to /mallard/", status in (301, 302) and headers.get("location") == "/mallard/", f"{status} {headers.get('location')}")
                status, headers, body = https_request("GET", "/mallard/")
                html = body.decode("utf-8", errors="replace")
                check("compiled SPA is served at /mallard/", status == 200 and "text/html" in headers.get("content-type", "") and 'id="app"' in html and "/static/mallard/" in html, status)
                check("response includes security headers without wildcard CORS", "access-control-allow-origin" not in headers and headers.get("x-frame-options") == "DENY" and headers.get("x-content-type-options") == "nosniff", headers.get("x-frame-options"))
                import re
                assets = re.findall(r"/static/mallard/assets/[A-Za-z0-9._-]+", html)
                check("SPA HTML references built static assets", bool(assets), assets[:3])
                if assets:
                    status, headers, body = https_request("GET", assets[0])
                    check("built SPA asset is served from the portable bundle", status == 200 and len(body) > 100, status)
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
                check("first-run admin can sign in through the clean backend", status == 200, status)
                check("session cookie is HttpOnly, Secure and SameSite=Lax", "httponly" in set_cookie.lower() and "secure" in set_cookie.lower() and "samesite=lax" in set_cookie.lower(), set_cookie[:140])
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
                check("authenticated Mallard API works on clean backend", status == 200 and me_payload.get("status") == "ok" and me_payload.get("data", {}).get("servers") == [], status)
                status, headers, body = https_request("GET", "/api/v3/mallard/server-options", cookie=token_cookie)
                opts = json.loads(body.decode("utf-8")) if body else {}
                check("native server creation options load on clean backend", status == 200 and opts.get("data", {}).get("can_create") is True and len(opts.get("data", {}).get("platforms", [])) == 5, status)
                status, headers, body = https_request("GET", "/api/v3/mallard/servers/overview", cookie=token_cookie)
                overview = json.loads(body.decode("utf-8")) if body else {}
                check("native servers overview endpoint loads on clean backend", status == 200 and overview.get("data", {}).get("servers") == [] and overview.get("data", {}).get("can_create_server") is True, status)

                # CLI login/smoke against the clean backend
                cli_config = temp_root / "cli-clean.json"
                cli_env = env.copy()
                cli_env["MALLARD_CONFIG"] = str(cli_config)
                profile = subprocess.run(
                    [str(mallard_exe), "config", "profile", "create", "clean", "--url", "https://127.0.0.1:8443", "--no-tls-verify", "--use", "--json"],
                    capture_output=True, text=True, timeout=30, env=cli_env,
                )
                check("CLI creates a profile against the clean backend", profile.returncode == 0, profile.stderr[-200:])
                login = subprocess.run(
                    [str(mallard_exe), "auth", "login", "--username", "admin", "--password-stdin", "--json"],
                    input=creds.get("password", "") + "\n",
                    capture_output=True, text=True, timeout=30, env=cli_env,
                )
                check("CLI signs in against the clean backend", login.returncode == 0 and json.loads(login.stdout or "{}").get("ok") is True, login.stderr[-200:])
                panel_show = subprocess.run(
                    [str(mallard_exe), "settings", "panel", "get", "--json"],
                    capture_output=True, text=True, timeout=30, env=cli_env,
                )
                check("CLI reads panel settings from the clean backend", panel_show.returncode == 0 and "config" in json.loads(panel_show.stdout or "{}").get("data", {}), panel_show.stderr[-200:])
            try:
                backend_proc.terminate()
                backend_proc.wait(timeout=15)
            except Exception:
                try:
                    backend_proc.kill()
                except Exception:
                    pass
            backend_proc = None
    except Exception as exc:
        check("clean-system verification completed without exception", False, f"{type(exc).__name__}: {exc}")
    finally:
        if backend_proc is not None and backend_proc.poll() is None:
            try:
                backend_proc.terminate()
                backend_proc.wait(timeout=10)
            except Exception:
                try:
                    backend_proc.kill()
                except Exception:
                    pass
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
