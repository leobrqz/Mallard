"""Live verification that executable update apply works for a non-Java type.

Creates a temporary Custom-process server in the disposable profile, uses the
real native update endpoints with a public HTTPS source, waits for the backup
+ download thread to replace the configured executable, then deletes the
temporary server. Confirms the previous Java-only guard no longer blocks
non-Java servers and the new custom type is handled by the update pipeline.
"""

from __future__ import annotations

import sys as _sys

_sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import gzip
import json
import time
from pathlib import Path

import requests
import urllib3

urllib3.disable_warnings()

BASE = "https://127.0.0.1:8443"
TMP = Path(r"C:\Users\Conta\AppData\Local\Temp\mallard-107")
CREDS = json.loads((TMP / "crafty" / "app" / "config" / "default-creds.txt").read_text(encoding="utf-8"))
RESULTS: list[tuple[str, bool, object]] = []


def check(name: str, cond: bool, extra: object = "") -> bool:
    ok = bool(cond)
    RESULTS.append((name, ok, extra))
    print(("PASS " if ok else "FAIL ") + name + (f" :: {extra}" if extra != "" else ""), flush=True)
    return ok


def wait(cond, timeout: float = 30, step: float = 0.4):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            value = cond()
            if value:
                return value
        except Exception:
            pass
        time.sleep(step)
    return None


def main() -> int:
    admin = requests.Session()
    admin.verify = False
    admin.post(BASE + "/api/v2/auth/login/", json={"username": "admin", "password": CREDS["password"]}, timeout=20)
    # cleanup leftovers from aborted runs
    for srv in admin.get(BASE + "/api/v2/servers/", timeout=20).json().get("data", []):
        if str(srv.get("server_name", "")).startswith("Mallard Update Probe"):
            admin.delete(BASE + f"/api/v2/servers/{srv['server_id']}/?files=true", timeout=30)

    name = f"Mallard Update Probe {int(time.time()) % 100000}"
    payload = {
        "name": name,
        "monitoring_type": "none",
        "create_type": "custom",
        "custom_create_data": {
            "working_directory": "",
            "executable_update": {"enabled": False, "file": "", "url": ""},
            "create_type": "raw_exec",
            "raw_exec_create_data": {"command": "cmd /c echo mallard-custom-update-probe"},
        },
        "auto_start": False,
        "auto_start_delay": 10,
        "crash_detection": False,
    }
    created = admin.post(BASE + "/api/v2/servers/", json=payload, timeout=30)
    sid = (created.json().get("data") or {}).get("new_server_id")
    check("temporary Custom-process server created", created.status_code in (200, 201) and bool(sid), (created.status_code, created.text[:180]))
    if not sid:
        return 1
    try:
        detail = admin.get(BASE + f"/api/v2/servers/{sid}/", timeout=20).json().get("data", {})
        check("custom server defaults executable to server.jar and keeps command", detail.get("executable") == "server.jar" and "mallard-custom-update-probe" in str(detail.get("execution_command")), {"type": detail.get("type"), "executable": detail.get("executable")})
        state = admin.get(BASE + f"/api/v3/mallard/servers/{sid}/update", timeout=20).json().get("data", {})
        check(
            "native update center loads for non-Java custom server with backup policy",
            state.get("server_type") == "custom" and state.get("executable") == "server.jar" and state.get("has_backup_policy") is True and state.get("has_update_url") is False,
            {k: state.get(k) for k in ("server_type", "executable", "has_backup_policy", "has_update_url")},
        )
        url = "https://raw.githubusercontent.com/octocat/Hello-World/master/README"
        patched = admin.patch(BASE + f"/api/v3/mallard/servers/{sid}/update", json={"executable_update_url": url}, timeout=30)
        pdata = patched.json().get("data", {})
        check(
            "custom HTTPS update URL accepted for custom server",
            patched.status_code == 200 and pdata.get("has_update_url") is True and pdata.get("update_url") == url and pdata.get("saved") is True,
            (patched.status_code, patched.text[:160]),
        )
        applied = admin.post(BASE + f"/api/v3/mallard/servers/{sid}/update/apply", timeout=20)
        check("apply update accepted (not blocked by server type) and queued", applied.status_code == 200 and applied.json().get("data", {}).get("queued") is True, (applied.status_code, applied.text[:160]))
        server_dir = Path(detail.get("path") or "")
        target = server_dir / "server.jar"
        def _downloaded_ok() -> bool:
            if not target.is_file() or target.stat().st_size < 10:
                return False
            raw = target.read_bytes()
            if raw[:2] == bytes([0x1f, 0x8b]):
                try:
                    raw = gzip.decompress(raw)
                except OSError:
                    pass
            return b"Hello World!" in raw[:500]

        downloaded = wait(_downloaded_ok, 40, 0.5)
        check("backup + HTTPS download replaced custom server executable", bool(downloaded), f"{target} exists={target.exists()} size={target.stat().st_size if target.exists() else 0}")
        final = admin.get(BASE + f"/api/v3/mallard/servers/{sid}/update", timeout=20).json().get("data", {})
        check("update pipeline clears updating state and completion is audited", final.get("updating") is False, {k: final.get(k) for k in ("updating", "update_available", "has_update_url")})
        audit_resp = admin.get(BASE + "/api/v2/crafty/logs/audit/", timeout=20)
        audit_rows = audit_resp.json().get("data", []) if audit_resp.status_code == 200 else []
        if isinstance(audit_rows, dict):
            audit_rows = audit_rows.get("entries", []) or audit_rows.get("lines", [])
        check(
            "audit records executable update completion",
            any(
                "Executable update finished" in str(entry.get("log_msg", ""))
                and (name in str(entry.get("log_msg", "")) or str(entry.get("server_id")) == str(sid))
                for entry in audit_rows
                if isinstance(entry, dict)
            ),
            [str(x)[:120] for x in audit_rows[:2]],
        )
        # cleanup temp server & backups
        deleted = admin.delete(BASE + f"/api/v2/servers/{sid}/?files=true", timeout=30)
        check("temporary update server deleted with files", deleted.status_code == 200, (deleted.status_code, deleted.text[:120]))
        sid = None
    finally:
        if sid:
            try:
                admin.delete(BASE + f"/api/v2/servers/{sid}/?files=true", timeout=30)
            except Exception:
                pass

    failures = [item for item in RESULTS if not item[1]]
    print(f"\nTOTAL {len(RESULTS)} PASS {len(RESULTS) - len(failures)} FAIL {len(failures)}")
    for n, _ok, extra in failures:
        print(f"FAILED: {n} :: {extra}")
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
