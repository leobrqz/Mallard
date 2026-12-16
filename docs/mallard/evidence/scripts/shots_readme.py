"""Capture curated product screenshots for README/release docs.

Requires the disposable profile with Survival online and the Alex/Steve bots
connected for realistic player/telemetry data.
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
TMP = r"C:\Users\Conta\AppData\Local\Temp\mallard-107"
SID = "6063880d-1ff5-4616-95ac-601fd7c190da"
CREDS = json.load(open(TMP + r"\crafty\app\config\default-creds.txt", encoding="utf-8"))
OUT = Path(TMP) / "shots_readme"
OUT.mkdir(parents=True, exist_ok=True)


def ensure_theme(page, theme: str) -> None:
    current = page.evaluate("document.documentElement.dataset.theme")
    if current != theme:
        page.click('button[aria-label="Toggle color theme"]')
        time.sleep(0.5)


def main() -> int:
    admin = requests.Session()
    admin.verify = False
    admin.post(BASE + "/api/v2/auth/login/", json={"username": "admin", "password": CREDS["password"]}, timeout=15)
    overview = admin.get(BASE + f"/api/v3/mallard/servers/{SID}/overview?range=1h", timeout=15).json()["data"]
    hist = admin.get(BASE + f"/api/v3/mallard/servers/{SID}/history?range=1h", timeout=15).json()["data"]
    points = [p for p in hist.get("points", []) if p.get("ts")]
    spike_ts = int(points[-1]["ts"]) if points else int(time.time())

    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=r"C:\Program Files\Google\Chrome\Application\chrome.exe", headless=True, args=["--disable-gpu"])
        ctx = browser.new_context(bypass_csp=True, viewport={"width": 1440, "height": 900}, ignore_https_errors=True, device_scale_factor=1)
        page = ctx.new_page()
        page_errors: list[str] = []
        page.on("pageerror", lambda e: page_errors.append(str(e)))

        # Login page dark/light with passkey button
        page.goto(BASE + "/mallard/login", wait_until="networkidle")
        page.wait_for_selector("button.passkey-submit", timeout=10000)
        ensure_theme(page, "dark")
        time.sleep(0.4)
        page.screenshot(path=str(OUT / "login-dark.png"))
        ensure_theme(page, "light")
        time.sleep(0.3)
        page.screenshot(path=str(OUT / "login-light.png"))
        ensure_theme(page, "dark")
        page.fill("input[name=username]", "admin")
        page.fill("input[name=password]", CREDS["password"])
        page.click("button[type=submit]")
        page.wait_for_url("**/overview**", timeout=15000)
        page.wait_for_selector("text=Performance timeline", timeout=10000)
        time.sleep(1.8)
        # Dark Overview hero
        ensure_theme(page, "dark")
        time.sleep(0.5)
        page.screenshot(path=str(OUT / "hero-overview-dark.png"))
        ensure_theme(page, "light")
        time.sleep(0.5)
        page.screenshot(path=str(OUT / "hero-overview-light.png"))
        ensure_theme(page, "dark")

        # Servers overview dark/light
        page.goto(BASE + "/mallard/servers", wait_until="networkidle")
        page.wait_for_selector(".server-card", timeout=10000)
        ensure_theme(page, "dark")
        time.sleep(0.8)
        page.screenshot(path=str(OUT / "servers-overview-dark.png"))
        ensure_theme(page, "light")
        time.sleep(0.6)
        page.screenshot(path=str(OUT / "servers-overview-light.png"))
        ensure_theme(page, "dark")

        # Create server (Java download + import archive view)
        page.goto(BASE + "/mallard/servers/new", wait_until="networkidle")
        page.wait_for_selector(".create-form", timeout=10000)
        time.sleep(0.6)
        page.screenshot(path=str(OUT / "create-server-dark.png"))
        page.locator('.mode-tab:has-text("Import archive")').click()
        time.sleep(0.5)
        page.screenshot(path=str(OUT / "create-server-import-dark.png"))

        # Panel configuration
        page.goto(BASE + "/mallard/settings/panel", wait_until="networkidle")
        page.wait_for_selector(".config-form", timeout=10000)
        time.sleep(0.6)
        page.screenshot(path=str(OUT / "panel-configuration-dark.png"))

        # Performance correlation panel
        page.goto(BASE + f"/mallard/servers/{SID}/performance?hspan=1h&spike={spike_ts}", wait_until="networkidle")
        page.wait_for_selector(".retained-section", timeout=12000)
        page.wait_for_selector(".correlation-panel", timeout=12000)
        time.sleep(1.2)
        page.locator(".correlation-panel").scroll_into_view_if_needed()
        time.sleep(0.5)
        page.screenshot(path=str(OUT / "performance-correlation-dark.png"))
        page.locator(".correlation-panel button:has-text('Clear selection')").click()
        time.sleep(0.5)
        page.locator('.retained-section .chart-mode-tab:has-text("Paper ticks")').click()
        time.sleep(0.8)
        page.locator(".retained-section").scroll_into_view_if_needed()
        time.sleep(0.4)
        page.screenshot(path=str(OUT / "performance-paper-ticks-dark.png"))

        # Host retained history
        page.goto(BASE + f"/mallard/servers/{SID}/host", wait_until="networkidle")
        page.wait_for_selector(".host-history", timeout=12000)
        time.sleep(1.5)
        page.locator(".host-history").scroll_into_view_if_needed()
        time.sleep(0.5)
        page.screenshot(path=str(OUT / "host-history-dark.png"))

        # Access admin user list and edit-user modal
        page.goto(BASE + "/mallard/settings/access", wait_until="networkidle")
        page.wait_for_selector(".user-row", timeout=10000)
        time.sleep(0.7)
        page.screenshot(path=str(OUT / "access-dark.png"))
        page.locator('.user-row:has-text("viewer") button:has-text("Edit")').click()
        page.wait_for_selector("#user-modal-title", timeout=5000)
        time.sleep(0.4)
        page.screenshot(path=str(OUT / "access-edit-user-dark.png"))
        page.locator('.modal button:has-text("Cancel")').click()
        time.sleep(0.3)

        # Mobile hero servers and performance
        page.set_viewport_size({"width": 390, "height": 844})
        page.goto(BASE + "/mallard/servers", wait_until="networkidle")
        page.wait_for_selector(".server-card", timeout=10000)
        time.sleep(0.8)
        page.screenshot(path=str(OUT / "mobile-servers-dark.png"))
        page.goto(BASE + f"/mallard/servers/{SID}/overview", wait_until="networkidle")
        page.wait_for_selector("text=Performance timeline", timeout=12000)
        time.sleep(1.2)
        page.screenshot(path=str(OUT / "mobile-overview-dark.png"))

        print("players online in overview:", [p.get("name") for p in overview["stats"].get("players", [])])
        print("page errors:", page_errors[:5])
        ctx.close()
        browser.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
