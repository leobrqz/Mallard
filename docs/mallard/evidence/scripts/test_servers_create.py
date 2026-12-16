"""End-to-end verification for the dedicated Servers page and native Create Server flow."""

from __future__ import annotations
import sys as _sys
_sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import json
import os
import re
import shutil
import time
import zipfile
from pathlib import Path

import requests
import urllib3
from playwright.sync_api import sync_playwright

urllib3.disable_warnings()

BASE = "https://127.0.0.1:8443"
TMP = Path(r"C:\Users\Conta\AppData\Local\Temp\mallard-107")
SID = "6063880d-1ff5-4616-95ac-601fd7c190da"
CREDS = json.loads((TMP / "crafty" / "app" / "config" / "default-creds.txt").read_text(encoding="utf-8"))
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


def delete_server(admin: requests.Session, server_id: str) -> None:
    try:
        admin.delete(BASE + f"/api/v2/servers/{server_id}/?files=true", timeout=20)
    except Exception:
        pass


def main() -> int:
    admin = requests.Session()
    admin.verify = False
    admin.post(BASE + "/api/v2/auth/login/", json={"username": "admin", "password": CREDS["password"]}, timeout=10)
    # Ensure the disposable reference server is online for the card status.
    ov = admin.get(BASE + f"/api/v3/mallard/servers/{SID}/overview?range=15m", timeout=10).json()["data"]
    if not ov["stats"]["running"]:
        admin.post(BASE + f"/api/v3/mallard/servers/{SID}/actions/start_server/", timeout=10)
        wait(lambda: admin.get(BASE + f"/api/v3/mallard/servers/{SID}/overview?range=15m", timeout=10).json()["data"]["stats"]["running"], 60, 1)
        time.sleep(2)

    tag = str(int(time.time()))[-6:]
    custom_id = None
    import_id = None
    zip_path = TMP / f"mallard-ui-import-{tag}.zip"
    try:
        # Build a >5 MB zip so the browser's chunked upload protocol assembles two chunks.
        payload = os.urandom(5 * 1024 * 1024 + 128 * 1024)
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_STORED) as archive:
            archive.writestr("server.jar", payload)
            archive.writestr("server.properties", "server-port=25565\nmotd=Mallard UI import probe\n")

        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=r"C:\Program Files\Google\Chrome\Application\chrome.exe", headless=True, args=["--disable-gpu"])
            ctx = browser.new_context(bypass_csp=True, viewport={"width": 1440, "height": 900}, ignore_https_errors=True)
            page = ctx.new_page()
            errors: list[str] = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(BASE + "/mallard/", wait_until="networkidle")
            page.fill("input[name=username]", "admin")
            page.fill("input[name=password]", CREDS["password"])
            page.click("button[type=submit]")
            page.wait_for_url("**/overview**", timeout=15000)
            page.wait_for_selector("text=Performance timeline", timeout=10000)
            time.sleep(0.8)
            page.click('button[aria-label="Toggle color theme"]')
            time.sleep(0.3)

            # --- Dedicated Servers overview page
            page.goto(BASE + "/mallard/servers", wait_until="networkidle")
            page.wait_for_selector('h1:has-text("Servers")', timeout=10000)
            page.wait_for_selector(".server-card", timeout=10000)
            time.sleep(0.8)
            card_count = page.locator(".server-card").count()
            card_text = page.locator(".server-card").first.inner_text()
            check("Servers page lists real server cards with overview details", card_count >= 1 and "Survival" in card_text and "Players" in card_text and "Telemetry" in card_text and "Alerts" in card_text and "Backup" in card_text, card_text[:220])
            check("Servers page exposes Create server action for superuser", page.locator('button:has-text("New server")').count() >= 1)
            check("sidebar exposes All servers navigation", page.locator('button.nav-item:has-text("All servers")').count() == 1)
            page.screenshot(path=str(SHOTS / "220-servers-overview-dark.png"))
            # Light theme screenshot
            page.click('button[aria-label="Toggle color theme"]')
            time.sleep(0.4)
            page.screenshot(path=str(SHOTS / "221-servers-overview-light.png"))
            page.click('button[aria-label="Toggle color theme"]')
            time.sleep(0.3)

            # --- Native Create Server: custom raw command
            page.click('button:has-text("New server")')
            page.wait_for_url("**/servers/new", timeout=8000)
            page.wait_for_selector(".create-form", timeout=10000)
            page.locator('.platform-tab:has-text("Custom process")').click()
            time.sleep(0.3)
            check("Custom platform offers raw command and import modes", page.locator('.mode-tab:has-text("Raw command")').count() == 1 and page.locator('.mode-tab:has-text("Import archive")').count() == 1)
            # Validation: empty name rejected inline without creating a server.
            page.locator(".submit-create").click()
            page.wait_for_selector(".form-error", timeout=4000)
            check("Create server form shows inline validation error", "Server name" in page.locator(".form-error").inner_text(), page.locator(".form-error").inner_text())
            custom_name = f"Mallard UI Custom {tag}"
            page.fill('input[name="name"]', custom_name)
            page.fill('input[name="command"]', "cmd /c echo mallard-custom-probe")
            time.sleep(0.2)
            page.screenshot(path=str(SHOTS / "222-create-server-custom-dark.png"))
            page.locator(".submit-create").click()
            page.wait_for_url(re.compile(r"/mallard/servers/[a-z0-9-]+/overview"), timeout=15000)
            custom_id = page.url.split("/mallard/servers/")[1].split("/")[0]
            check("custom raw-command server is created from the UI", bool(re.match(r"^[a-z0-9-]+$", custom_id)), custom_id)
            check("created server overview opens and lists in API", wait(lambda: any(str(s.get("server_id")) == custom_id for s in admin.get(BASE + "/api/v2/servers/", timeout=10).json().get("data", [])), 8))
            detail = admin.get(BASE + f"/api/v2/servers/{custom_id}/", timeout=10).json().get("data", {})
            check("custom server persists its execution command and custom type", "mallard-custom-probe" in str(detail.get("execution_command", "")) and str(detail.get("type", "")) in ("custom", "none"), {"type": detail.get("type"), "cmd": detail.get("execution_command")})
            page.goto(BASE + "/mallard/servers", wait_until="networkidle")
            page.wait_for_selector(".server-card", timeout=10000)
            time.sleep(0.8)
            check("new custom server appears on Servers page", any(custom_name in t for t in page.locator(".server-card").all_inner_texts()), page.locator(".server-grid").inner_text()[:200])

            # --- Native Create Server: Minecraft Java import archive via chunked upload
            page.goto(BASE + "/mallard/servers/new", wait_until="networkidle")
            page.wait_for_selector(".create-form", timeout=10000)
            page.locator('.mode-tab:has-text("Import archive")').click()
            time.sleep(0.4)
            page.set_input_files('input[name="archive_file"]', str(zip_path))
            time.sleep(0.4)
            page.locator('button.upload-btn:has-text("Upload archive")').click()
            wait(lambda: page.locator(".upload-ok:has-text('Uploaded')").count() == 1, 20, 0.4)
            upload_text = page.locator(".upload-ok").inner_text() if page.locator(".upload-ok").count() else ""
            check("browser chunked upload completes for a >5 MB server archive", upload_text == f"Uploaded {zip_path.name}", upload_text)
            import_name = f"Mallard UI Import {tag}"
            page.fill('input[name="name"]', import_name)
            page.fill('input[name="port"]', "25595")
            page.fill('input[name="jarfile"]', "server.jar")
            time.sleep(0.3)
            page.screenshot(path=str(SHOTS / "223-create-server-import-dark.png"))
            page.locator(".submit-create").click()
            page.wait_for_url(re.compile(r"/mallard/servers/[a-z0-9-]+/overview"), timeout=15000)
            import_id = page.url.split("/mallard/servers/")[1].split("/")[0]
            check("Java import server is created from the UI", bool(re.match(r"^[a-z0-9-]+$", import_id)) and import_id != custom_id, import_id)
            server_detail = admin.get(BASE + f"/api/v2/servers/{import_id}/", timeout=10).json().get("data", {})
            server_path = Path(server_detail.get("path") or "")
            check("imported server directory receives extracted server.jar", bool(str(server_path)) and wait(lambda: (server_path / "server.jar").is_file(), 15, 0.5), str(server_path))
            time.sleep(8)  # allow the import thread's finish step to settle before cleanup

            # --- Mobile layout checks
            page.set_viewport_size({"width": 390, "height": 844})
            page.goto(BASE + "/mallard/servers", wait_until="networkidle")
            page.wait_for_selector(".server-card", timeout=10000)
            time.sleep(0.7)
            sw = page.evaluate("({sw:document.documentElement.scrollWidth, iw:window.innerWidth})")
            check("mobile Servers page no horizontal overflow", sw["sw"] <= sw["iw"] + 1, sw)
            page.screenshot(path=str(SHOTS / "224-mobile-servers-dark.png"))
            page.goto(BASE + "/mallard/servers/new", wait_until="networkidle")
            page.wait_for_selector(".create-form", timeout=10000)
            time.sleep(0.7)
            sw2 = page.evaluate("({sw:document.documentElement.scrollWidth, iw:window.innerWidth})")
            check("mobile Create server page no horizontal overflow", sw2["sw"] <= sw2["iw"] + 1, sw2)
            page.screenshot(path=str(SHOTS / "225-mobile-create-server-dark.png"))
            page.set_viewport_size({"width": 1440, "height": 900})
            check("no page errors in servers/create test", len(errors) == 0, errors[:3])
            ctx.close()

            # Viewer role has no server creation permission: no button and denied page.
            vctx = browser.new_context(bypass_csp=True, viewport={"width": 1440, "height": 900}, ignore_https_errors=True)
            vpage = vctx.new_page()
            vpage.goto(BASE + "/mallard/login", wait_until="networkidle")
            vpage.fill("input[name=username]", "viewer")
            vpage.fill("input[name=password]", "ViewerPass!123")
            vpage.click("button[type=submit]")
            vpage.wait_for_url("**/overview**", timeout=15000)
            vpage.goto(BASE + "/mallard/servers", wait_until="networkidle")
            vpage.wait_for_selector(".server-card", timeout=10000)
            time.sleep(0.5)
            check("viewer without SERVER_CREATION does not see New server button", vpage.locator('button:has-text("New server")').count() == 0)
            vpage.goto(BASE + "/mallard/servers/new", wait_until="networkidle")
            vpage.wait_for_selector('h2:has-text("Server creation permission required")', timeout=8000)
            check("viewer sees honest permission-required state on Create server", vpage.locator('h2:has-text("Server creation permission required")').count() == 1)
            vctx.close()
            browser.close()
    finally:
        for sid in (custom_id, import_id):
            if sid:
                delete_server(admin, sid)
        try:
            zip_path.unlink(missing_ok=True)
        except OSError:
            pass
    if custom_id:
        check("temporary custom server deleted with files", wait(lambda: not any(str(s.get("server_id")) == custom_id for s in admin.get(BASE + "/api/v2/servers/", timeout=10).json().get("data", [])), 8))
    if import_id:
        check("temporary imported server deleted with files", wait(lambda: not any(str(s.get("server_id")) == import_id for s in admin.get(BASE + "/api/v2/servers/", timeout=10).json().get("data", [])), 12))

    failures = [item for item in RESULTS if not item[1]]
    print(f"\nTOTAL {len(RESULTS)} PASS {len(RESULTS) - len(failures)} FAIL {len(failures)}")
    for name, _ok, extra in failures:
        print(f"FAILED: {name} :: {extra}")
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
