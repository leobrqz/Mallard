"""End-to-end verification for native Mallard admin, security and world flows.

Covers:
- security response headers, cookie flags, CSRF rejection and no wildcard CORS
- self-service password change from Settings
- native Panel configuration save/reset and non-superuser denial
- Access: superuser create/edit/password reset and delegated manager flow
- Players: whitelist and IP ban UI actions through real Paper commands
- Schedules: native reaction task create/toggle/edit/delete
- Worlds: backup/rename/delete UI with stopped-server guard and real files
"""

from __future__ import annotations

import sys as _sys

_sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import json
import re
import shutil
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
SERVER_PATH = TMP / "crafty" / "servers" / SID
SHOTS = TMP / "shots"
SHOTS.mkdir(parents=True, exist_ok=True)
RESULTS: list[tuple[str, bool, object]] = []


def check(name: str, cond: bool, extra: object = "") -> bool:
    ok = bool(cond)
    RESULTS.append((name, ok, extra))
    print(("PASS " if ok else "FAIL ") + name + (f" :: {extra}" if extra != "" else ""), flush=True)
    return ok


def wait(cond, timeout: float = 15, step: float = 0.25):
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


def api_login(username: str, password: str) -> requests.Session:
    s = requests.Session()
    s.verify = False
    r = s.post(BASE + "/api/v2/auth/login/", json={"username": username, "password": password}, timeout=10)
    if r.status_code != 200:
        raise RuntimeError(f"login failed for {username}: {r.status_code} {r.text[:120]}")
    return s


def admin_login() -> requests.Session:
    return api_login("admin", CREDS["password"])


def ui_login(page, username: str, password: str, expect_overview: bool = True):
    page.goto(BASE + "/mallard/login", wait_until="networkidle")
    page.fill("input[name=username]", username)
    page.fill("input[name=password]", password)
    page.click("button[type=submit]")
    if expect_overview:
        page.wait_for_url("**/overview**", timeout=15000)
    else:
        page.wait_for_url(re.compile(r"/mallard/(servers|overview)"), timeout=15000)


def cleanup(admin: requests.Session, users: list[str], roles: list[str]):
    access = admin.get(BASE + "/api/v3/mallard/access", timeout=10).json().get("data", {})
    for user in access.get("users", []):
        if user["username"] in users:
            try:
                admin.delete(BASE + f"/api/v2/users/{user['id']}/", timeout=10)
            except Exception:
                pass
    for role in access.get("roles", []):
        if role["name"].lower() in {r.lower() for r in roles}:
            try:
                admin.delete(BASE + f"/api/v2/roles/{role['id']}/", timeout=10)
            except Exception:
                pass


def main() -> int:
    admin = admin_login()
    test_users = ["mallard_pw", "mallard_ui_user", "mallard_mgr", "mallard_managed"]
    test_roles = ["mallard mgr role", "mallard managed role"]
    cleanup(admin, test_users, test_roles)
    # Remove leftover probe world/schedule/whitelist state if a prior run crashed.
    probe_worlds = [SERVER_PATH / "mallard_ui_world", SERVER_PATH / "mallard_ui_world2"]
    for world in probe_worlds:
        if world.exists():
            shutil.rmtree(world, ignore_errors=True)
    access = admin.get(BASE + "/api/v3/mallard/access", timeout=10).json()["data"]
    viewer_role = next((r["id"] for r in access["roles"] if r["name"].lower() == "mallard viewer"), None)
    check("viewer role exists for feature tests", viewer_role is not None, viewer_role)

    # ------------------------------------------------------------------ 1. Security
    r = requests.get(BASE + "/mallard/", verify=False, timeout=10)
    hdrs = {k.lower(): v for k, v in r.headers.items()}
    check(
        "SPA response has CSP and baseline security headers without wildcard CORS",
        r.status_code == 200
        and "default-src 'self'" in hdrs.get("content-security-policy", "")
        and hdrs.get("x-frame-options") == "DENY"
        and hdrs.get("x-content-type-options") == "nosniff"
        and hdrs.get("referrer-policy") == "no-referrer"
        and "access-control-allow-origin" not in hdrs,
        {k: hdrs.get(k) for k in ("content-security-policy", "x-frame-options", "referrer-policy")},
    )
    r = requests.post(
        BASE + "/api/v2/auth/login/",
        json={"username": "admin", "password": CREDS["password"]},
        headers={"Origin": "https://evil.example"},
        verify=False,
        timeout=10,
    )
    check("cross-site Origin login is rejected with CSRF_REJECTED 403", r.status_code == 403 and r.json().get("error") == "CSRF_REJECTED", (r.status_code, r.text[:120]))
    r = requests.post(
        BASE + "/api/v2/auth/login/",
        json={"username": "admin", "password": CREDS["password"]},
        headers={"Origin": BASE, "Referer": BASE + "/mallard/login"},
        verify=False,
        timeout=10,
    )
    cookie = r.headers.get("set-cookie", "")
    check("same-origin login succeeds with hardened session cookie", r.status_code == 200 and "token=" in cookie, (r.status_code, r.text[:80]))
    cl = cookie.lower()
    check("session cookie is HttpOnly, Secure, SameSite=Lax", "httponly" in cl and "secure" in cl and "samesite=lax" in cl, cookie[:160])
    check("auth response sets no-store and no wildcard CORS", "no-store" in r.headers.get("Cache-Control", "").lower() and "access-control-allow-origin" not in r.headers, r.headers.get("Cache-Control"))
    r = requests.options(BASE + "/api/v2/auth/login/", verify=False, timeout=10)
    check("OPTIONS returns 204 without CORS allow-origin", r.status_code == 204 and "access-control-allow-origin" not in r.headers, r.status_code)
    r = requests.post(
        BASE + "/api/v2/auth/login/",
        json={"username": "admin", "password": CREDS["password"]},
        headers={"Referer": "https://evil.example/attack"},
        verify=False,
        timeout=10,
    )
    check("cross-site Referer fallback is rejected 403", r.status_code == 403 and r.json().get("error") == "CSRF_REJECTED", r.status_code)

    # ------------------------------------------------------------------ 2. Own password change
    r = admin.post(
        BASE + "/api/v2/users/",
        json={"username": "mallard_pw", "password": "PwStart!1234", "roles": [viewer_role], "enabled": True, "superuser": False},
        timeout=10,
    )
    check("temporary user for password change created", r.status_code in (200, 201), (r.status_code, r.text[:120]))
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=r"C:\Program Files\Google\Chrome\Application\chrome.exe", headless=True, args=["--disable-gpu"])
        ctx = browser.new_context(bypass_csp=True, viewport={"width": 1440, "height": 900}, ignore_https_errors=True)
        page = ctx.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        ui_login(page, "mallard_pw", "PwStart!1234")
        page.goto(BASE + "/mallard/settings", wait_until="networkidle")
        page.wait_for_selector('button:has-text("Change password")', timeout=8000)
        page.click('button:has-text("Change password")')
        page.wait_for_selector("#password-modal-title", timeout=5000)
        # Mismatch validation first
        page.fill('input[placeholder="At least 8 characters"]', "PwUpdated!5678")
        page.fill('input[placeholder="Repeat new password"]', "PwDifferent!5678")
        page.click('button:has-text("Update password")')
        page.wait_for_selector(".modal .form-error", timeout=4000)
        check("password modal rejects mismatched confirmation", "do not match" in page.locator(".modal .form-error").inner_text())
        page.fill('input[placeholder="At least 8 characters"]', "PwUpdated!5678")
        page.fill('input[placeholder="Repeat new password"]', "PwUpdated!5678")
        page.click('button:has-text("Update password")')
        wait(lambda: page.locator(".toast:has-text('Password updated')").count() > 0, 6)
        check("own password changed with success toast and modal closed", page.locator(".toast:has-text('Password updated')").count() >= 1 and page.locator("#password-modal-title").count() == 0, page.locator(".toast").all_inner_texts()[:2])
        old = requests.post(BASE + "/api/v2/auth/login/", json={"username": "mallard_pw", "password": "PwStart!1234"}, verify=False, timeout=10)
        new = requests.post(BASE + "/api/v2/auth/login/", json={"username": "mallard_pw", "password": "PwUpdated!5678"}, verify=False, timeout=10)
        check("old password rejected and new password authenticates", old.status_code in (401, 403) and new.status_code == 200, (old.status_code, new.status_code))

        # -------------------------------------------------------------- 3. Panel config UI
        page.goto(BASE + "/mallard/settings/panel", wait_until="networkidle")
        page.wait_for_selector('h2:has-text("Superuser access required")', timeout=8000)
        check("non-superuser sees superuser-required state on Panel configuration", page.locator('h2:has-text("Superuser access required")').count() == 1)
        nr = requests.get(BASE + "/api/v3/mallard/settings/panel", verify=False, timeout=10)
        check("non-superuser panel settings API returns 403", nr.status_code == 403, nr.status_code)
        ctx.close()

        actx = browser.new_context(bypass_csp=True, viewport={"width": 1440, "height": 900}, ignore_https_errors=True)
        apage = actx.new_page()
        apage.on("pageerror", lambda e: errors.append(str(e)))
        ui_login(apage, "admin", CREDS["password"])
        apage.wait_for_selector("text=Performance timeline", timeout=10000)
        apage.click('button[aria-label="Toggle color theme"]')
        time.sleep(0.3)
        apage.goto(BASE + "/mallard/settings", wait_until="networkidle")
        apage.wait_for_selector('button.admin-row:has-text("Panel configuration")', timeout=8000)
        apage.click('button.admin-row:has-text("Panel configuration")')
        apage.wait_for_url("**/settings/panel", timeout=8000)
        apage.wait_for_selector('h1:has-text("Panel configuration")', timeout=8000)
        apage.wait_for_selector(".config-form", timeout=8000)
        time.sleep(0.6)
        cfg_before = admin.get(BASE + "/api/v3/mallard/settings/panel", timeout=10).json()["data"]["config"]
        original_privacy = bool(cfg_before.get("general_user_log_access"))
        original_rp = cfg_before.get("passkey_rp_name", "Mallard")
        check("Panel configuration loads real values in grouped sections", apage.locator(".form-card").count() >= 4 and apage.locator('input[name="passkey_rp_name"]').input_value() == str(original_rp), (apage.locator(".form-card").count(), apage.locator('input[name="passkey_rp_name"]').input_value()))
        apage.locator('input[name="general_user_log_access"]').set_checked(not original_privacy)
        apage.wait_for_selector(".dirty-banner", timeout=4000)
        check("Panel configuration shows unsaved-change banner", apage.locator(".dirty-banner").count() == 1 and "unsaved change" in apage.locator(".dirty-banner").inner_text())
        apage.screenshot(path=str(SHOTS / "230-panel-config-dark.png"))
        apage.click("button.save-btn")
        wait(lambda: apage.locator(".toast:has-text('Panel configuration saved')").count() > 0, 8)
        cfg_after = admin.get(BASE + "/api/v3/mallard/settings/panel", timeout=10).json()["data"]["config"]
        check("Panel configuration saves changed privacy setting through validated API", bool(cfg_after.get("general_user_log_access")) == (not original_privacy) and apage.locator(".dirty-banner").count() == 0)
        # restore original privacy setting via UI
        apage.locator('input[name="general_user_log_access"]').set_checked(original_privacy)
        apage.click("button.save-btn")
        wait(lambda: apage.locator(".dirty-banner").count() == 0, 8)
        cfg_restored = admin.get(BASE + "/api/v3/mallard/settings/panel", timeout=10).json()["data"]["config"]
        check("Panel configuration restores original privacy setting", bool(cfg_restored.get("general_user_log_access")) == original_privacy)

        # -------------------------------------------------------------- 4. Access superuser
        apage.goto(BASE + "/mallard/settings/access", wait_until="networkidle")
        apage.wait_for_selector(".user-row", timeout=8000)
        time.sleep(0.5)
        apage.click('button:has-text("Add user")')
        apage.wait_for_selector("#user-modal-title", timeout=5000)
        apage.fill('.modal input[placeholder="friend_name"]', "mallard_ui_user")
        apage.fill('.modal input[placeholder="At least 8 characters"]', "UiUserPass!123")
        apage.locator('.check-card:has-text("mallard viewer") input[type=checkbox]').check()
        apage.screenshot(path=str(SHOTS / "231-access-add-user-dark.png"))
        apage.click('.modal button:has-text("Create user")')
        wait(lambda: apage.locator('.user-row:has-text("mallard_ui_user")').count() == 1, 8)
        check("superuser creates a user with a role from Access UI", apage.locator('.user-row:has-text("mallard_ui_user")').count() == 1)
        # edit user and reset password
        apage.locator('.user-row:has-text("mallard_ui_user") button:has-text("Edit")').click()
        apage.wait_for_selector('#user-modal-title:has-text("Edit user")', timeout=5000)
        check("Edit user modal prefills username and explain password reset", apage.locator('.modal input[placeholder="friend_name"]').input_value() == "mallard_ui_user" and apage.locator('input[placeholder="Leave blank to keep current password"]').count() == 1)
        apage.fill('.modal input[placeholder="Leave blank to keep current password"]', "UiUserReset!456")
        apage.screenshot(path=str(SHOTS / "232-access-edit-user-dark.png"))
        apage.click('.modal button:has-text("Save changes")')
        wait(lambda: apage.locator("#user-modal-title").count() == 0, 8)
        login_reset = requests.post(BASE + "/api/v2/auth/login/", json={"username": "mallard_ui_user", "password": "UiUserReset!456"}, verify=False, timeout=10)
        login_old = requests.post(BASE + "/api/v2/auth/login/", json={"username": "mallard_ui_user", "password": "UiUserPass!123"}, verify=False, timeout=10)
        check("Edit user password reset works and old password is rejected", login_reset.status_code == 200 and login_old.status_code in (401, 403), (login_reset.status_code, login_old.status_code))

        # -------------------------------------------------------------- 5. Access delegated manager
        mgr_perm = [
            {"name": "USER_CONFIG", "enabled": True, "quantity": 1},
            {"name": "ROLES_CONFIG", "enabled": True, "quantity": 1},
            {"name": "SERVER_CREATION", "enabled": False, "quantity": 0},
        ]
        mr = admin.post(
            BASE + "/api/v2/users/",
            json={"username": "mallard_mgr", "password": "MgrPass!1234", "roles": [], "enabled": True, "superuser": False, "permissions": mgr_perm},
            timeout=10,
        )
        check("delegated manager account created with USER_CONFIG and ROLES_CONFIG", mr.status_code in (200, 201), (mr.status_code, mr.text[:140]))
        mgr = api_login("mallard_mgr", "MgrPass!1234")
        acc_mgr = mgr.get(BASE + "/api/v3/mallard/access", timeout=10)
        md = acc_mgr.json().get("data", {})
        check("delegated manager Access API reports scoped flags and hides admin accounts", acc_mgr.status_code == 200 and md.get("is_superuser") is False and md.get("can_manage_users") is True and md.get("can_manage_roles") is True and md.get("users") == [], md.get("users"))
        mctx = browser.new_context(bypass_csp=True, viewport={"width": 1440, "height": 900}, ignore_https_errors=True)
        mpage = mctx.new_page()
        mpage.on("pageerror", lambda e: errors.append(str(e)))
        ui_login(mpage, "mallard_mgr", "MgrPass!1234", expect_overview=False)
        mpage.goto(BASE + "/mallard/settings/access", wait_until="networkidle")
        mpage.wait_for_selector("h1:has-text('Users & roles')", timeout=8000)
        time.sleep(0.6)
        mtext = mpage.locator(".page").inner_text()
        check("delegated manager sees delegated Access heading and user/role controls", "Delegated administration" in mtext and mpage.locator('button:has-text("Add user")').count() == 1 and mpage.locator('button:has-text("Add role")').count() == 1 and "admin" not in [x.strip().split("\n")[0].lower() for x in mpage.locator(".user-row").all_inner_texts()], mtext[:200])
        mpage.click('button:has-text("Add role")')
        mpage.wait_for_selector("#role-modal-title", timeout=5000)
        mpage.fill('.modal input[placeholder="Moderator"]', "Mallard Managed Role")
        mpage.locator('.server-perm-card .server-toggle input').check()
        mpage.wait_for_selector('.server-perm-card .bit-grid', timeout=4000)
        mpage.locator('.server-perm-card .bit-check:has-text("Commands") input').check()
        mpage.click('.modal button:has-text("Create role")')
        wait(lambda: mpage.locator('.role-card:has-text("Mallard Managed Role")').count() == 1, 8)
        check("delegated manager creates a managed role from UI without superuser fields", mpage.locator('.role-card:has-text("Mallard Managed Role")').count() == 1)
        mpage.click('button:has-text("Add user")')
        mpage.wait_for_selector("#user-modal-title", timeout=5000)
        check("delegated manager Add user modal hides superuser toggle", mpage.locator('.modal .check-row:has-text("Superuser")').count() == 0)
        mpage.fill('.modal input[placeholder="friend_name"]', "mallard_managed")
        mpage.fill('.modal input[placeholder="At least 8 characters"]', "ManagedPass!123")
        mpage.locator('.check-card:has-text("Mallard Managed Role") input[type=checkbox]').check()
        mpage.click('.modal button:has-text("Create user")')
        wait(lambda: mpage.locator('.user-row:has-text("mallard_managed")').count() == 1, 8)
        check("delegated manager creates a managed user assigned to their role", mpage.locator('.user-row:has-text("mallard_managed")').count() == 1)
        check("delegated manager still cannot see superuser accounts in Access", "admin" not in [x.strip().split("\n")[0].lower() for x in mpage.locator(".user-row").all_inner_texts()])
        mctx.close()

        # -------------------------------------------------------------- 6. Whitelist and IP bans UI
        ov = admin.get(BASE + f"/api/v3/mallard/servers/{SID}/overview?range=15m", timeout=10).json()["data"]
        if not ov["stats"]["running"]:
            admin.post(BASE + f"/api/v3/mallard/servers/{SID}/actions/start_server/", timeout=10)
            wait(lambda: admin.get(BASE + f"/api/v3/mallard/servers/{SID}/overview?range=15m", timeout=10).json()["data"]["stats"]["running"], 60, 1)
            time.sleep(2)
        # remove leftover probe entries through API first
        for player in ("MallardProbe",):
            admin.post(BASE + f"/api/v3/mallard/servers/{SID}/players/action", json={"action": "whitelist_remove", "player": player}, timeout=10)
        admin.post(BASE + f"/api/v3/mallard/servers/{SID}/players/action", json={"action": "pardon_ip", "ip": "203.0.113.55"}, timeout=10)
        apage.goto(BASE + f"/mallard/servers/{SID}/players", wait_until="networkidle")
        apage.wait_for_selector('h2:has-text("Whitelist")', timeout=10000)
        apage.wait_for_selector('h2:has-text("IP bans")', timeout=10000)
        time.sleep(0.8)
        # Whitelist add
        apage.fill('input[placeholder="Player name"]', "MallardProbe")
        apage.click('button:has-text("Add player")')
        wait(lambda: apage.locator('.entry-row:has-text("MallardProbe")').count() == 1, 12)
        check("whitelist add sends command and lists player from whitelist.json", apage.locator('.entry-row:has-text("MallardProbe")').count() == 1 and any(x.get("name") == "MallardProbe" for x in json.loads((SERVER_PATH / "whitelist.json").read_text(encoding="utf-8"))), (SERVER_PATH / "whitelist.json").read_text(encoding="utf-8")[:160] if (SERVER_PATH / "whitelist.json").exists() else "missing")
        # Whitelist on/off/reload
        apage.click('button:has-text("Enable whitelist")')
        wait(lambda: apage.locator('section:has(h2:has-text("Whitelist")) .pill:has-text("Enabled")').count() == 1, 12)
        enabled_ok = "white-list=true" in (SERVER_PATH / "server.properties").read_text(encoding="utf-8")
        apage.click('button:has-text("Disable whitelist")')
        wait(lambda: apage.locator('section:has(h2:has-text("Whitelist")) .pill:has-text("Disabled")').count() == 1, 12)
        disabled_ok = "white-list=false" in (SERVER_PATH / "server.properties").read_text(encoding="utf-8")
        apage.click('button:has-text("Reload whitelist")')
        time.sleep(0.8)
        check("whitelist enable/disable/reload update status from server.properties", enabled_ok and disabled_ok, (enabled_ok, disabled_ok))
        # Whitelist remove with confirmation
        apage.locator('.entry-row:has-text("MallardProbe") button:has-text("Remove")').click()
        apage.wait_for_selector(".dialog", timeout=5000)
        check("whitelist removal asks confirmation naming player", "Remove MallardProbe from the whitelist?" in apage.locator(".dialog").inner_text())
        apage.click('.dialog button:has-text("Remove from whitelist")')
        wait(lambda: apage.locator('.entry-row:has-text("MallardProbe")').count() == 0, 12)
        check("whitelist remove updates whitelist.json", not any(x.get("name") == "MallardProbe" for x in json.loads((SERVER_PATH / "whitelist.json").read_text(encoding="utf-8"))))
        # IP ban
        apage.fill('input[placeholder="IP address"]', "203.0.113.55")
        apage.fill('input[placeholder="Reason (optional)"]', "Mallard UI probe")
        apage.screenshot(path=str(SHOTS / "233-players-whitelist-ipbans-dark.png"))
        apage.click('.ip-form button:has-text("Ban IP")')
        apage.wait_for_selector(".dialog", timeout=5000)
        check("IP ban asks confirmation naming address", "Ban IP 203.0.113.55?" in apage.locator(".dialog").inner_text())
        apage.click('.dialog button:has-text("Ban IP")')
        wait(lambda: apage.locator('.ban-table tr:has-text("203.0.113.55")').count() == 1, 12)
        check("IP ban appears in banned-ips.json and UI", any(x.get("ip") == "203.0.113.55" for x in json.loads((SERVER_PATH / "banned-ips.json").read_text(encoding="utf-8"))))
        apage.locator('.ban-table tr:has-text("203.0.113.55") button:has-text("Pardon")').click()
        apage.wait_for_selector(".dialog", timeout=5000)
        check("IP pardon asks confirmation naming address", "Pardon IP 203.0.113.55?" in apage.locator(".dialog").inner_text())
        apage.click('.dialog button:has-text("Pardon IP")')
        wait(lambda: apage.locator('.ban-table tr:has-text("203.0.113.55")').count() == 0, 12)
        check("IP pardon removes entry from banned-ips.json", not any(x.get("ip") == "203.0.113.55" for x in json.loads((SERVER_PATH / "banned-ips.json").read_text(encoding="utf-8"))))

        # -------------------------------------------------------------- 7. Reactions UI
        parent_resp = admin.post(
            BASE + f"/api/v3/mallard/servers/{SID}/schedules",
            json={"name": "Reaction parent probe", "action": "command", "command": "say reaction-parent", "interval": 1, "interval_type": "hours", "start_time": "04:00", "cron_string": "", "enabled": False, "one_time": False},
            timeout=10,
        )
        parent_id = parent_resp.json().get("data", {}).get("id")
        check("parent task created for reaction UI", parent_resp.status_code == 200 and parent_id, (parent_resp.status_code, parent_resp.text[:120]))
        apage.goto(BASE + f"/mallard/servers/{SID}/schedules", wait_until="networkidle")
        apage.wait_for_selector('.task:has-text("Reaction parent probe")', timeout=10000)
        time.sleep(0.4)
        apage.locator('.task:has-text("Reaction parent probe") button:has-text("Add reaction")').click()
        apage.wait_for_selector('#schedule-form-title:has-text("New reaction task")', timeout=5000)
        check("reaction modal hides timing controls and shows parent/delay fields", apage.locator('.modal input[placeholder="Reaction name"]').count() == 1 and apage.locator('.modal input[type=number][placeholder="0"]').count() == 1 and apage.locator('.modal .segmented').count() == 0 and apage.locator('.modal select').first.locator('option').count() >= 1)
        apage.fill('.modal input[placeholder="Reaction name"]', "Reaction probe")
        apage.fill('.modal input[type=number][placeholder="0"]', "5")
        apage.fill('.modal input[placeholder="say Server restarting in 5 minutes"]', "say reaction-child")
        apage.screenshot(path=str(SHOTS / "234-schedules-reaction-modal-dark.png"))
        apage.click('.modal button:has-text("Create task")')
        wait(lambda: apage.locator('.task:has-text("Reaction probe")').count() == 1, 8)
        scheds = admin.get(BASE + f"/api/v3/mallard/servers/{SID}/schedules", timeout=10).json()["data"]["schedules"]
        reaction = next((s for s in scheds if s["name"] == "Reaction probe"), None)
        check("reaction task persists interval_type reaction, parent and delay", reaction is not None and reaction["interval_type"] == "reaction" and reaction["parent"] == parent_id and reaction["delay"] == 5 and reaction["command"] == "say reaction-child", reaction)
        card = apage.locator('.task:has-text("Reaction probe")').inner_text()
        check("reaction card shows Reaction pill and parent/delay summary", "Reaction" in card and "Delay 5s" in card and f"task #{parent_id}" in card, card[:200])
        # toggle reaction
        apage.locator('.task:has-text("Reaction probe") .toggle-btn').click()
        wait(lambda: apage.locator('.task:has-text("Reaction probe") .pill:has-text("Disabled")').count() == 1, 6)
        scheds = admin.get(BASE + f"/api/v3/mallard/servers/{SID}/schedules", timeout=10).json()["data"]["schedules"]
        reaction = next((s for s in scheds if s["name"] == "Reaction probe"), None)
        check("reaction task toggles enabled state through API", reaction is not None and reaction["enabled"] is False and reaction["parent"] == parent_id)
        # edit reaction
        apage.locator('.task:has-text("Reaction probe") button:has-text("Edit")').click()
        apage.wait_for_selector('#schedule-form-title:has-text("Edit reaction task")', timeout=5000)
        apage.fill('.modal input[placeholder="Reaction name"]', "Reaction probe edited")
        apage.fill('.modal input[type=number][placeholder="0"]', "9")
        apage.click('.modal button:has-text("Save changes")')
        wait(lambda: apage.locator('.task:has-text("Reaction probe edited")').count() == 1, 8)
        scheds = admin.get(BASE + f"/api/v3/mallard/servers/{SID}/schedules", timeout=10).json()["data"]["schedules"]
        reaction = next((s for s in scheds if s["name"] == "Reaction probe edited"), None)
        check("reaction task edits name and delay natively", reaction is not None and reaction["delay"] == 9 and reaction["interval_type"] == "reaction")
        # delete reaction and parent
        apage.locator('.task:has-text("Reaction probe edited") button:has-text("Delete")').click()
        apage.wait_for_selector(".dialog", timeout=5000)
        apage.click('.dialog button:has-text("Delete task")')
        wait(lambda: apage.locator('.task:has-text("Reaction probe edited")').count() == 0, 8)
        admin.delete(BASE + f"/api/v3/mallard/servers/{SID}/schedules/{parent_id}", timeout=10)
        check("reaction task deletes from UI and parent cleanup succeeds", not any(s["name"].startswith("Reaction probe") for s in admin.get(BASE + f"/api/v3/mallard/servers/{SID}/schedules", timeout=10).json()["data"]["schedules"]))

        # -------------------------------------------------------------- 8. Worlds UI (stopped server)
        apage.goto(BASE + f"/mallard/servers/{SID}/plugins", wait_until="networkidle")
        apage.wait_for_selector('h1:has-text("Worlds & plugins")', timeout=10000)
        apage.wait_for_selector(".world-table", timeout=10000)
        time.sleep(0.6)
        running_guard = apage.locator('.world-table button:has-text("Backup")').first.is_disabled()
        check("worlds actions are disabled while the server is running", running_guard)
        # create probe world directly on disk (real server folder)
        probe = SERVER_PATH / "mallard_ui_world"
        (probe / "region").mkdir(parents=True, exist_ok=True)
        (probe / "level.dat").write_bytes(b"mallard-probe-level")
        (probe / "region" / "r.0.0.mca").write_bytes(b"probe-region-data")
        # stop server via API
        admin.post(BASE + f"/api/v3/mallard/servers/{SID}/actions/stop_server/", timeout=10)
        stopped = wait(lambda: admin.get(BASE + f"/api/v3/mallard/servers/{SID}/overview?range=15m", timeout=10).json()["data"]["stats"]["running"] is False, 45, 0.8)
        check("server stops for world maintenance", bool(stopped))
        apage.goto(BASE + f"/mallard/servers/{SID}/plugins", wait_until="networkidle")
        apage.wait_for_selector('.world-table tr:has-text("mallard_ui_world")', timeout=10000)
        time.sleep(0.5)
        # backup world
        apage.locator('.world-table tr:has-text("mallard_ui_world") button:has-text("Backup")').click()
        apage.wait_for_selector(".dialog", timeout=5000)
        check("world backup confirmation names world", "Back up world mallard_ui_world?" in apage.locator(".dialog").inner_text())
        apage.click('.dialog button:has-text("Back up world")')
        wait(lambda: apage.locator(".toast:has-text('Backed up world mallard_ui_world')").count() > 0, 10)
        backup_dir = TMP / "crafty" / "backups" / "worlds" / SID
        backups = list(backup_dir.glob("mallard_ui_world-*.zip")) if backup_dir.exists() else []
        check("world backup creates recoverable zip archive in backend backup store", len(backups) >= 1 and backups[-1].stat().st_size > 0, [b.name for b in backups][-2:])
        apage.screenshot(path=str(SHOTS / "235-plugins-worlds-actions-dark.png"))
        # rename world
        apage.locator('.world-table tr:has-text("mallard_ui_world") button:has-text("Rename")').click()
        apage.wait_for_selector(".dialog", timeout=5000)
        dialog = apage.locator(".dialog").inner_text()
        check("world rename confirmation offers folder name input", "Rename world mallard_ui_world?" in dialog and apage.locator(".dialog input").count() == 1)
        apage.locator(".dialog input").fill("mallard_ui_world2")
        apage.click('.dialog button:has-text("Rename world")')
        wait(lambda: (SERVER_PATH / "mallard_ui_world2").is_dir(), 10)
        check("world rename moves folder on disk and updates UI", (SERVER_PATH / "mallard_ui_world2").is_dir() and not (SERVER_PATH / "mallard_ui_world").exists() and wait(lambda: apage.locator('.world-table tr:has-text("mallard_ui_world2")').count() == 1, 8))
        # delete world (backup first + exact confirmation)
        apage.locator('.world-table tr:has-text("mallard_ui_world2") button:has-text("Delete")').click()
        apage.wait_for_selector(".dialog", timeout=5000)
        apage.locator(".dialog input").fill("mallard_ui_world2")
        apage.click('.dialog button:has-text("Delete world")')
        wait(lambda: not (SERVER_PATH / "mallard_ui_world2").exists(), 10)
        backups2 = list(backup_dir.glob("mallard_ui_world2-*.zip")) if backup_dir.exists() else []
        check("world delete backs up first, removes folder, and UI refreshes", not (SERVER_PATH / "mallard_ui_world2").exists() and len(backups2) >= 1 and wait(lambda: apage.locator('.world-table tr:has-text("mallard_ui_world2")').count() == 0, 8), [b.name for b in backups2][-1:])
        # cleanup world backups we created
        for archive in list(backup_dir.glob("mallard_ui_world-*.zip")) + list(backup_dir.glob("mallard_ui_world2-*.zip")):
            try:
                archive.unlink()
            except OSError:
                pass

        # Start server again for subsequent suites.
        admin.post(BASE + f"/api/v3/mallard/servers/{SID}/actions/start_server/", timeout=10)
        restarted = wait(lambda: admin.get(BASE + f"/api/v3/mallard/servers/{SID}/overview?range=15m", timeout=10).json()["data"]["stats"]["running"], 60, 1)
        check("server restarts after world tests", bool(restarted))
        check("no page errors in new feature UI tests", len(errors) == 0, errors[:3])
        actx.close()
        browser.close()

    # Cleanup users/roles after browser work (manager role manager etc.)
    cleanup(admin, test_users, test_roles)
    remaining_users = {u["username"] for u in admin.get(BASE + "/api/v3/mallard/access", timeout=10).json()["data"]["users"]}
    remaining_roles = {r["name"].lower() for r in admin.get(BASE + "/api/v3/mallard/access", timeout=10).json()["data"]["roles"]}
    check("temporary users and roles cleaned up", not any(u in remaining_users for u in test_users) and not any(r.lower() in remaining_roles for r in test_roles))

    failures = [item for item in RESULTS if not item[1]]
    print(f"\nTOTAL {len(RESULTS)} PASS {len(RESULTS) - len(failures)} FAIL {len(failures)}")
    for name, _ok, extra in failures:
        print(f"FAILED: {name} :: {extra}")
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
