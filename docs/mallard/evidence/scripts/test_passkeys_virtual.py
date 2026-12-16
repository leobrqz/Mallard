"""End-to-end passkey registration and sign-in with a Chrome virtual authenticator.

Uses the Chrome DevTools Protocol WebAuthn domain to exercise Mallard's real
WebAuthn flows without hardware: register a passkey from Security, sign out,
sign in with username + passkey, then sign in via discoverable credentials,
then verify the backend passkey login rate limiter returns 429.
"""

from __future__ import annotations

import sys as _sys

_sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import json
import time

import requests
import urllib3
from playwright.sync_api import sync_playwright

urllib3.disable_warnings()

BASE = "https://127.0.0.1:8443"
WEB_BASE = "https://localhost:8443"
TMP = r"C:\Users\Conta\AppData\Local\Temp\mallard-107"
SID = "6063880d-1ff5-4616-95ac-601fd7c190da"
CREDS = json.load(open(TMP + r"\crafty\app\config\default-creds.txt", encoding="utf-8"))
SHOTS = TMP + r"\shots"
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


def main() -> int:
    admin = requests.Session()
    admin.verify = False
    admin.post(BASE + "/api/v2/auth/login/", json={"username": "admin", "password": CREDS["password"]}, timeout=10)
    # cleanup old temp user/role state
    access = admin.get(BASE + "/api/v3/mallard/access", timeout=10).json()["data"]
    for user in access["users"]:
        if user["username"] == "mallard_passkey":
            admin.delete(BASE + f"/api/v2/users/{user['id']}/", timeout=10)
    access = admin.get(BASE + "/api/v3/mallard/access", timeout=10).json()["data"]
    viewer_role = next((r["id"] for r in access["roles"] if r["name"].lower() == "mallard viewer"), None)
    check("viewer role exists for passkey user", viewer_role is not None, viewer_role)

    # Save original panel config and set test WebAuthn origin settings.
    cfg_orig = admin.get(BASE + "/api/v3/mallard/settings/panel", timeout=10).json()["data"]["config"]
    original = {
        "base_url": cfg_orig.get("base_url", "localhost:8443"),
        "enable_passkey_auth": bool(cfg_orig.get("enable_passkey_auth", False)),
        "passkey_rp_name": cfg_orig.get("passkey_rp_name", "Mallard"),
    }
    r = admin.patch(
        BASE + "/api/v2/crafty/config/",
        json={"base_url": "localhost:8443", "enable_passkey_auth": True, "passkey_rp_name": "Mallard"},
        timeout=10,
    )
    check("passkey authentication enabled with matching base URL", r.status_code == 200, (r.status_code, r.text[:140]))

    ur = admin.post(
        BASE + "/api/v2/users/",
        json={"username": "mallard_passkey", "password": "PasskeyUser!123", "roles": [viewer_role], "enabled": True, "superuser": False},
        timeout=10,
    )
    uid = ur.json().get("data", {}).get("user_id")
    check("temporary passkey user created", ur.status_code in (200, 201) and bool(uid), (ur.status_code, ur.text[:140]))

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=r"C:\Program Files\Google\Chrome\Application\chrome.exe", headless=True, args=["--disable-gpu"])
            ctx = browser.new_context(bypass_csp=True, viewport={"width": 1440, "height": 900}, ignore_https_errors=True)
            page = ctx.new_page()
            errors: list[str] = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            cdp = ctx.new_cdp_session(page)
            cdp.send("WebAuthn.enable")
            auth = cdp.send(
                "WebAuthn.addVirtualAuthenticator",
                {
                    "options": {
                        "protocol": "ctap2",
                        "ctpa2Version": "ctap2_1",
                        "transport": "internal",
                        "hasResidentKey": True,
                        "hasUserVerification": True,
                        "isUserVerified": True,
                        "automaticPresenceSimulation": True,
                    }
                },
            )
            check("virtual authenticator attached to browser context", bool(auth.get("authenticatorId")), auth)

            # Password login -> Security page -> register passkey
            page.goto(WEB_BASE + "/mallard/login", wait_until="networkidle")
            page.fill("input[name=username]", "mallard_passkey")
            page.fill("input[name=password]", "PasskeyUser!123")
            page.click("button[type=submit]")
            page.wait_for_url("**/overview**", timeout=15000)
            page.goto(WEB_BASE + "/mallard/settings/security", wait_until="networkidle")
            page.wait_for_selector('h1:has-text("Security")', timeout=10000)
            page.wait_for_selector(".passkey-form", timeout=8000)
            time.sleep(0.5)
            check("Security page shows enabled passkey registration form", page.locator('input[placeholder="Laptop fingerprint"]').count() == 1 and page.locator('.pill:has-text("Enabled")').count() >= 1)
            page.fill('input[placeholder="Laptop fingerprint"]', "Virtual key")
            page.click('button:has-text("Register passkey")')
            wait(lambda: page.locator('.toast:has-text("Registered passkey Virtual key")').count() > 0, 10)
            registered = page.locator('.method-row:has-text("Virtual key")').count() == 1
            check("passkey registers through real WebAuthn attestation", registered and page.locator('.toast:has-text("Registered passkey Virtual key")').count() >= 1, page.locator(".form-error").all_inner_texts()[:1] if page.locator(".form-error").count() else "")
            # admin session cannot read other user's security; use browser evaluate for API state
            sec_state = page.evaluate("fetch('/api/v3/mallard/security',{credentials:'same-origin'}).then(r=>r.json()).then(j=>j.data)")
            check("passkey API reports registered credential without private material", len(sec_state.get("passkeys", [])) == 1 and sec_state["passkeys"][0]["name"] == "Virtual key" and "public_key" not in json.dumps(sec_state["passkeys"][0]), sec_state.get("passkeys"))
            page.screenshot(path=SHOTS + r"\240-security-passkey-registered-dark.png")

            # Logout through UI and sign in with username + passkey
            page.goto(WEB_BASE + "/mallard/settings", wait_until="networkidle")
            page.wait_for_selector('button:has-text("Sign out")', timeout=8000)
            page.click('button:has-text("Sign out")')
            page.wait_for_url("**/login**", timeout=10000)
            # Simulate signed-out state inside the same browser context by clearing cookies
            # (the same virtual authenticator remains attached to the context/page).
            ctx.clear_cookies()
            page.goto(WEB_BASE + "/mallard/login", wait_until="networkidle")
            page.wait_for_selector(".passkey-submit", timeout=8000)
            page.fill("input[name=username]", "mallard_passkey")
            page.screenshot(path=SHOTS + r"\241-login-passkey-dark.png")
            page.click(".passkey-submit")
            page.wait_for_url("**/overview**", timeout=15000)
            check("passkey sign-in with username succeeds and reaches overview", "/overview" in page.url and page.locator(".login-error").count() == 0, page.url)
            me = page.evaluate("fetch('/api/v3/mallard/me',{credentials:'same-origin'}).then(r=>r.json()).then(j=>j.data)")
            check("passkey-authenticated session belongs to the passkey user", me.get("user", {}).get("username") == "mallard_passkey" and bool(me.get("user")), me.get("user"))

            # Sign out and sign in with empty username (discoverable credential / userHandle)
            ctx.clear_cookies()
            page.goto(WEB_BASE + "/mallard/login", wait_until="networkidle")
            page.wait_for_selector(".passkey-submit", timeout=8000)
            page.fill("input[name=username]", "")
            page.click(".passkey-submit")
            page.wait_for_url("**/overview**", timeout=15000)
            check("passkey sign-in without username uses discoverable credential", "/overview" in page.url, page.url)

            # Delete passkey through UI with confirmation
            page.goto(WEB_BASE + "/mallard/settings/security", wait_until="networkidle")
            page.wait_for_selector('.method-row:has-text("Virtual key")', timeout=8000)
            page.locator('.method-row:has-text("Virtual key") button:has-text("Delete")').click()
            page.wait_for_selector(".dialog", timeout=5000)
            check("passkey deletion asks confirmation naming credential", "Delete passkey Virtual key?" in page.locator(".dialog").inner_text())
            page.click('.dialog button:has-text("Delete passkey")')
            wait(lambda: page.locator('.method-row:has-text("Virtual key")').count() == 0, 8000)
            check("passkey deletion removes credential", page.locator('text=No passkeys registered').count() == 1)
            check("no page errors in passkey test", len(errors) == 0, errors[:3])
            ctx.close()

            # Rate limit check (after browser passkey work is complete).
            statuses = []
            limit_headers = {}
            for _ in range(36):
                rr = requests.post(
                    BASE + "/api/v2/auth/passkey/login/options/",
                    json={"username": "mallard_passkey"},
                    verify=False,
                    timeout=10,
                )
                statuses.append(rr.status_code)
                if rr.status_code == 429:
                    limit_headers = {"body": rr.json(), "retry_after": rr.headers.get("Retry-After")}
                    break
            check(
                "passkey login options endpoint rate-limits per IP with 429 and Retry-After",
                429 in statuses and limit_headers.get("body", {}).get("error") == "TOO_MANY_ATTEMPTS" and bool(limit_headers.get("retry_after")),
                {"count": len(statuses), "last": statuses[-1], **limit_headers},
            )
            browser.close()
    finally:
        # Cleanup user and restore config regardless of browser outcome.
        r = admin.patch(BASE + "/api/v2/crafty/config/", json=original, timeout=10)
        check("original passkey/panel config restored", r.status_code == 200, (r.status_code, r.text[:120]))
        access = admin.get(BASE + "/api/v3/mallard/access", timeout=10).json()["data"]
        for user in access["users"]:
            if user["username"] == "mallard_passkey":
                admin.delete(BASE + f"/api/v2/users/{user['id']}/", timeout=10)
        remaining = [u["username"] for u in admin.get(BASE + "/api/v3/mallard/access", timeout=10).json()["data"]["users"]]
        check("temporary passkey user cleaned up", "mallard_passkey" not in remaining)

    failures = [item for item in RESULTS if not item[1]]
    print(f"\nTOTAL {len(RESULTS)} PASS {len(RESULTS) - len(failures)} FAIL {len(failures)}")
    for name, _ok, extra in failures:
        print(f"FAILED: {name} :: {extra}")
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
