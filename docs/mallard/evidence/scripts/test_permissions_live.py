"""Live role-change invalidation and permission filtering test.

Creates a temporary role/user in the disposable profile, verifies backend
enforcement, live role-change invalidation for open tabs/sockets and bridge
suggestion permission filtering (works with or without the bridge plugin).
"""

from __future__ import annotations
import sys as _sys
_sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import json
import time
from pathlib import Path

import requests
import urllib3
from playwright.sync_api import sync_playwright

urllib3.disable_warnings()

BASE = "https://127.0.0.1:8443"
TMP = Path(r"C:\Users\Conta\AppData\Local\Temp\mallard-107")
SID = "6063880d-1ff5-4616-95ac-601fd7c190da"
CREDS = json.loads((TMP / "crafty" / "app" / "config" / "default-creds.txt").read_text(encoding="utf-8"))
RESULTS: list[tuple[str, bool, object]] = []


def check(name: str, cond: bool, extra: object = "") -> bool:
    ok = bool(cond)
    RESULTS.append((name, ok, extra))
    print(("PASS " if ok else "FAIL ") + name + (f" :: {extra}" if extra != "" else ""), flush=True)
    return ok


def wait(cond, timeout: float = 15, step: float = 0.2):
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
    admin.post(BASE + "/api/v2/auth/login/", json={"username": "admin", "password": CREDS["password"]}, timeout=10)
    access = admin.get(BASE + "/api/v3/mallard/access", timeout=10).json()["data"]
    for u in access["users"]:
        if u["username"] == "mallard_perm":
            admin.delete(BASE + f"/api/v2/users/{u['id']}/", timeout=10)
    for role in access["roles"]:
        if role["name"].lower() == "mallard perm role":
            admin.delete(BASE + f"/api/v2/roles/{role['id']}/", timeout=10)
    rr = admin.post(
        BASE + "/api/v2/roles/",
        json={"name": "Mallard Perm Role", "servers": [{"server_id": SID, "permissions": "11100000"}], "manager": None, "mfa_required": False},
        timeout=10,
    )
    rid = rr.json().get("data", {}).get("role_id")
    ur = admin.post(
        BASE + "/api/v2/users/",
        json={"username": "mallard_perm", "password": "PermPass!123", "roles": [rid], "enabled": True, "superuser": False},
        timeout=10,
    )
    uid = ur.json().get("data", {}).get("user_id")
    check("temporary role and user created", rr.status_code == 200 and ur.status_code in (200, 201) and rid and uid, (rr.status_code, ur.status_code))
    if not (rid and uid):
        print("setup failed")
        return 1
    user = requests.Session()
    user.verify = False
    rlogin = user.post(BASE + "/api/v2/auth/login/", json={"username": "mallard_perm", "password": "PermPass!123"}, timeout=10)
    check("temporary user signs in", rlogin.status_code == 200, rlogin.status_code)
    r = user.get(BASE + "/api/v3/mallard/me", timeout=10)
    check("new role grants Commands/Terminal/Logs on server", r.status_code == 200 and r.json()["data"]["servers"][0]["permissions"]["commands"] is True and r.json()["data"]["servers"][0]["permissions"]["terminal"] is True, r.text[:120])

    # Ensure server online for command + socket checks.
    ov = admin.get(BASE + f"/api/v3/mallard/servers/{SID}/overview?range=15m", timeout=10).json()["data"]
    if not ov["stats"]["running"]:
        admin.post(BASE + f"/api/v3/mallard/servers/{SID}/actions/start_server/", timeout=10)
        wait(lambda: admin.get(BASE + f"/api/v3/mallard/servers/{SID}/overview?range=15m", timeout=10).json()["data"]["stats"]["running"], 60, 1)
    time.sleep(0.8)

    # Suggest endpoint permission filter (before and after role change).
    suggest = lambda: user.get(BASE + f"/api/v3/mallard/servers/{SID}/console/suggest", params={"line": "ga", "cursor": 2}, timeout=10)
    before = suggest()
    check("user with Commands/Terminal passes suggestion permission filter", before.status_code in (200, 503, 504), before.status_code)
    allowed_exec = user.post(BASE + f"/api/v3/mallard/servers/{SID}/console/execute", json={"command": "list"}, timeout=10)
    check("user with Commands can execute a console command", allowed_exec.status_code == 200, (allowed_exec.status_code, allowed_exec.text[:100]))

    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=r"C:\Program Files\Google\Chrome\Application\chrome.exe", headless=True, args=["--disable-gpu"])
        ctx = browser.new_context(bypass_csp=True, viewport={"width": 1440, "height": 900}, ignore_https_errors=True)
        page = ctx.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(BASE + "/mallard/login", wait_until="networkidle")
        page.fill("input[name=username]", "mallard_perm")
        page.fill("input[name=password]", "PermPass!123")
        page.click("button[type=submit]")
        page.wait_for_url("**/overview**", timeout=15000)
        page.goto(BASE + f"/mallard/servers/{SID}/console", wait_until="networkidle")
        page.wait_for_selector('.stream-pill:has-text("Live")', timeout=12000)
        check("user with Terminal opens live console socket", page.locator('.stream-pill:has-text("Live")').count() == 1)

        # Downgrade role to Logs-only (bit 2) via the real admin API while the tab stays open.
        patch = admin.patch(
            BASE + f"/api/v2/roles/{rid}/",
            json={"servers": [{"server_id": SID, "permissions": "00100000"}]},
            timeout=10,
        )
        check("admin downgrades role to Logs-only", patch.status_code == 200, (patch.status_code, patch.text[:100]))
        # Same session token enforces new role without re-login.
        denied_exec = user.post(BASE + f"/api/v3/mallard/servers/{SID}/console/execute", json={"command": "list"}, timeout=10)
        check("existing session is denied console execute immediately after role change", denied_exec.status_code == 403, denied_exec.status_code)
        denied_suggest = suggest()
        check("existing session is denied bridge suggestions after role downgrade", denied_suggest.status_code == 403, denied_suggest.status_code)
        check("user loses Commands/Terminal in /me permissions", wait(lambda: (lambda d: d["data"]["servers"][0]["permissions"]["commands"] is False and d["data"]["servers"][0]["permissions"]["terminal"] is False)(user.get(BASE + "/api/v3/mallard/me", timeout=10).json()), 5))

        # Open console tab must be invalidated over WebSocket, not remain stale.
        live_gone = wait(lambda: page.locator('.stream-pill:has-text("Live")').count() == 0, 10)
        check("open console tab is invalidated over WebSocket after role change", bool(live_gone), page.locator('.console-state, .stream-banner, .readonly-banner').all_inner_texts()[:2] if page.locator('.console-state').count() else '')
        body_text = page.locator("body").inner_text()
        check("invalidated console no longer shows command input as writable", page.locator("input.cmd-input").is_disabled() if page.locator("input.cmd-input").count() else "Read-only console" in body_text or "Snapshot" in body_text or "Logs" in body_text, body_text[:220])
        check("no page errors during live permission invalidation", len(errors) == 0, errors[:3])
        ctx.close()
        browser.close()

    # Cleanup
    admin.delete(BASE + f"/api/v2/users/{uid}/", timeout=10)
    admin.delete(BASE + f"/api/v2/roles/{rid}/", timeout=10)
    check("temporary role and user cleaned up", not any(u["username"] == "mallard_perm" for u in admin.get(BASE + "/api/v3/mallard/access", timeout=10).json()["data"]["users"]))

    failures = [item for item in RESULTS if not item[1]]
    print(f"\nTOTAL {len(RESULTS)} PASS {len(RESULTS) - len(failures)} FAIL {len(failures)}")
    for name, _ok, extra in failures:
        print(f"FAILED: {name} :: {extra}")
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
