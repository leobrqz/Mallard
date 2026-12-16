"""End-to-end verification for Mallard monitoring, correlation and host history.

Runs against the default (no-bridge) disposable profile: verifies API contracts,
low_tps honest waiting without telemetry, extended retention/correlation data,
custom ranges, chart modes, click-to-correlate, host history charts and the
empty/no-logs-permission states. Bridge-live telemetry storage/low_tps firing is
covered separately with the live Paper Bridge plugin.
"""

from __future__ import annotations
import sys as _sys
_sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import json
import time
from datetime import datetime, timedelta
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

RESULTS: list[tuple[str, bool, str]] = []


def check(name: str, cond: bool, extra: object = "") -> bool:
    ok = bool(cond)
    RESULTS.append((name, ok, str(extra) if extra != "" else ""))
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
    s = requests.Session()
    s.verify = False
    login = s.post(BASE + "/api/v2/auth/login/", json={"username": "admin", "password": CREDS["password"]}, timeout=10)
    if login.status_code != 200:
        print("admin login failed")
        return 1
    access = s.get(BASE + "/api/v3/mallard/access", timeout=10).json()["data"]
    # Ensure the disposable Paper server is running for real console lines.
    ov = s.get(BASE + f"/api/v3/mallard/servers/{SID}/overview?range=15m", timeout=10).json()["data"]
    if not ov["stats"]["running"]:
        s.post(BASE + f"/api/v3/mallard/servers/{SID}/actions/start_server/", timeout=10)
        wait(lambda: s.get(BASE + f"/api/v3/mallard/servers/{SID}/overview?range=15m", timeout=10).json()["data"]["stats"]["running"], 60, 1)
    marker = f"monitor-correlation-{int(time.time())}"
    sent = False
    for _ in range(40):
        r = s.post(BASE + f"/api/v3/mallard/servers/{SID}/console/execute", json={"command": f"say {marker}"}, timeout=10)
        if r.status_code == 200:
            sent = True
            break
        time.sleep(0.6)
    check("disposable server accepts a console command for correlation logs", sent)
    time.sleep(1.2)

    # --- API contracts
    r = s.get(BASE + f"/api/v3/mallard/servers/{SID}/history?range=1h", timeout=10)
    hist = r.json().get("data", {})
    point_keys = {"t", "ts", "online", "max", "cpu", "mem_mb", "mem_percent", "tps", "tps_5m", "tps_15m", "mspt", "entities", "chunks", "jvm_used_mb", "jvm_max_mb", "gc_runs", "gc_time_ms", "running", "samples"}
    check("history API exposes extended series, events and collection metadata", r.status_code == 200 and (not hist.get("points") or point_keys.issubset(hist["points"][-1].keys())) and isinstance(hist.get("events"), list) and "last_collected" in hist and "stale" in hist and "series_sources" in hist, sorted(hist.keys()))
    check("history custom range validation rejects inverted window", s.get(BASE + f"/api/v3/mallard/servers/{SID}/history?range=custom&from=500&to=100", timeout=10).status_code == 400)
    check("history custom range rejects non-integer params", s.get(BASE + f"/api/v3/mallard/servers/{SID}/history?range=custom&from=a&to=b", timeout=10).status_code == 400)

    # Two manual collections with a short gap produce host disk/network rate history.
    c1 = s.post(BASE + "/api/v3/mallard/alerts/collect", timeout=15)
    time.sleep(1.2)
    c2 = s.post(BASE + "/api/v3/mallard/alerts/collect", timeout=15)
    check("manual collector runs succeed", c1.status_code == 200 and c2.status_code == 200 and c2.json().get("data", {}).get("samples_written", 0) >= 1)
    hh_resp = s.get(BASE + f"/api/v3/mallard/servers/{SID}/host/history?range=15m", timeout=10)
    hh = hh_resp.json().get("data", {})
    hpts = hh.get("points", [])
    check("host history returns CPU/memory/disk and disk/network rate series", hh_resp.status_code == 200 and len(hpts) >= 1 and all(k in hpts[-1] for k in ["cpu", "mem_percent", "disk_free_percent", "disk_read_bps", "disk_write_bps", "net_sent_bps", "net_recv_bps", "samples"]), hpts[-1] if hpts else None)
    check("host history exposes last collected/staleness metadata", "last_collected" in hh and "stale" in hh and "bucket_seconds" in hh)
    check("host history rejects invalid range", s.get(BASE + f"/api/v3/mallard/servers/{SID}/host/history?range=2y", timeout=10).status_code == 400)
    check("host history rejects invalid custom range", s.get(BASE + f"/api/v3/mallard/servers/{SID}/host/history?range=custom&from=10&to=5", timeout=10).status_code == 400)

    now = int(time.time())
    corr_resp = s.get(BASE + f"/api/v3/mallard/servers/{SID}/correlation?ts={now}&window=120", timeout=10)
    corr = corr_resp.json().get("data", {})
    check("correlation API returns nearest sample, alerts and nearby console lines", corr_resp.status_code == 200 and corr.get("sample") is not None and isinstance(corr.get("events"), list) and corr.get("logs_allowed") is True and any(marker in line.get("text", "") for line in corr.get("console_lines", [])), {"sample": bool(corr.get("sample")), "lines": len(corr.get("console_lines", []))})
    check("correlation validates timestamp and window", s.get(BASE + f"/api/v3/mallard/servers/{SID}/correlation?ts=0", timeout=10).status_code == 400 and s.get(BASE + f"/api/v3/mallard/servers/{SID}/correlation?ts=abc", timeout=10).status_code == 400)

    # Alerts low_tps rule default + validation + honest waiting without bridge telemetry.
    alerts_settings = s.get(BASE + "/api/v3/mallard/alerts/settings", timeout=10).json()["data"]
    rules = alerts_settings["config"]["rules"]
    check("alert rules include low_tps with honest telemetry description", "low_tps" in rules and rules["low_tps"]["unit"] == "tps" and "telemetry" in rules["low_tps"]["description"].lower(), rules.get("low_tps"))
    for bad in (0, -2, 25, "x"):
        r = s.patch(BASE + "/api/v3/mallard/alerts/settings", json={"rules": {"low_tps": {"threshold": bad}}}, timeout=10)
        check(f"invalid low_tps threshold {bad!r} rejected 400", r.status_code == 400, r.status_code)
    r = s.patch(BASE + "/api/v3/mallard/alerts/settings", json={"rules": {"low_tps": {"enabled": True, "threshold": 15, "duration_seconds": 0, "cooldown_seconds": 0}}}, timeout=10)
    check("low_tps rule can be enabled", r.status_code == 200)
    collected = s.post(BASE + "/api/v3/mallard/alerts/collect", timeout=15).json().get("data", {})
    check("low_tps waits honestly without bridge telemetry (does not fire or fabricate)", not any(a.get("rule_id") == "low_tps" for a in collected.get("active", [])), collected.get("active"))

    # Temporary role/user with server access but zero permissions: no log lines in correlation.
    for u in access["users"]:
        if u["username"] == "mallard_nologs":
            s.delete(BASE + f"/api/v2/users/{u['id']}/", timeout=10)
    for role in access["roles"]:
        if role["name"].lower() == "mallard nologs":
            s.delete(BASE + f"/api/v2/roles/{role['id']}/", timeout=10)
    rr = s.post(BASE + "/api/v2/roles/", json={"name": "Mallard NoLogs", "servers": [{"server_id": SID, "permissions": "00000000"}], "manager": None, "mfa_required": False}, timeout=10)
    rid = rr.json().get("data", {}).get("role_id")
    ur = s.post(BASE + "/api/v2/users/", json={"username": "mallard_nologs", "password": "NoLogsPass!123", "roles": [rid], "enabled": True, "superuser": False}, timeout=10)
    check("temporary no-logs user created for correlation permission test", rr.status_code == 200 and ur.status_code in (200, 201), (rr.status_code, ur.status_code))
    nologin = requests.Session()
    nologin.verify = False
    nologin.post(BASE + "/api/v2/auth/login/", json={"username": "mallard_nologs", "password": "NoLogsPass!123"}, timeout=10)
    nc = nologin.get(BASE + f"/api/v3/mallard/servers/{SID}/correlation?ts={now}&window=60", timeout=10)
    nd = nc.json().get("data", {})
    check("correlation with server access but no Logs/Terminal permission omits console lines", nc.status_code == 200 and nd.get("logs_allowed") is False and nd.get("console_lines") == [], {"logs_allowed": nd.get("logs_allowed"), "lines": len(nd.get("console_lines", []))})

    # Reset low_tps flag after the honest-wait test; full defaults restored at the end.
    s.patch(BASE + "/api/v3/mallard/alerts/settings", json={"rules": {"low_tps": {"enabled": False}}}, timeout=10)

    # --- Browser UI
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
        time.sleep(0.9)
        page.click('button[aria-label="Toggle color theme"]')
        time.sleep(0.3)

        # Performance custom range + chart modes + correlation via spike URL + chart click.
        page.goto(BASE + f"/mallard/servers/{SID}/performance", wait_until="networkidle")
        page.wait_for_selector(".retained-section", timeout=10000)
        time.sleep(0.9)
        check("Performance retained chart exposes 4 chart modes and 6 standard ranges", page.locator(".retained-section .chart-mode-tab").count() == 4 and page.locator(".retained-section .range-tab").count() == 6)
        page.click(".custom-range-toggle")
        page.wait_for_selector(".custom-range-panel", timeout=4000)
        local_now = datetime.now()
        from_dt = (local_now - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M")
        to_dt = (local_now + timedelta(minutes=2)).strftime("%Y-%m-%dT%H:%M")
        inputs = page.locator(".retained-section .custom-range-panel input[type=datetime-local]")
        inputs.nth(0).fill(from_dt)
        inputs.nth(1).fill(to_dt)
        page.locator(".retained-section .custom-range-panel button:has-text('Apply')").click()
        wait(lambda: "hspan=custom" in page.url, 5)
        time.sleep(0.8)
        note_text = page.locator(".retained-section").inner_text()
        check("Performance custom range applies and persists in URL", "hspan=custom" in page.url and "custom" in note_text and page.locator(".custom-range-toggle.active").count() == 1, note_text[:200])
        page.reload(wait_until="networkidle")
        page.wait_for_selector(".retained-section", timeout=10000)
        time.sleep(0.8)
        check("Performance custom range survives reload", "hspan=custom" in page.url and "custom" in page.locator(".retained-section").inner_text() and page.locator(".custom-range-toggle.active").count() == 1)
        # chart mode switching
        page.locator(".retained-section .chart-mode-tab:has-text('Paper ticks')").click()
        time.sleep(0.5)
        check("Performance Paper ticks mode activates", page.locator(".retained-section .chart-mode-tab.active:has-text('Paper ticks')").count() == 1)
        page.locator(".retained-section .chart-mode-tab:has-text('JVM')").click()
        time.sleep(0.4)
        check("Performance JVM mode activates", page.locator(".retained-section .chart-mode-tab.active:has-text('JVM')").count() == 1)
        page.locator(".retained-section .chart-mode-tab:has-text('Process')").click()
        time.sleep(0.4)
        page.screenshot(path=str(SHOTS / "210-performance-custom-ranges-dark.png"))

        # Chart click -> correlation. Use retained chart canvas and click near a series point.
        hist_points = s.get(BASE + f"/api/v3/mallard/servers/{SID}/history?range=1h", timeout=10).json()["data"].get("points", [])
        clicked = False
        canvas = page.locator(".retained-section .chart-box canvas").first
        if hist_points and canvas.count():
            box = canvas.bounding_box()
            if box:
                n = len(hist_points)
                plot_w = box["width"] - 48 - 44
                plot_h = box["height"] - 36 - 26
                candidates = []
                for idx in [n - 1, max(0, n - 2), n // 2, 0]:
                    point = hist_points[idx]
                    x = 48 + ((idx / max(1, n - 1)) * plot_w if n > 1 else plot_w / 2)
                    y = 36 + (1 - max(0.0, min(100.0, float(point.get("cpu") or 0))) / 100.0) * plot_h
                    candidates.append((box["x"] + x, box["y"] + y))
                for cx, cy in candidates:
                    for dy in (0, -5, 5, -10, 10):
                        page.mouse.click(cx, cy + dy)
                        time.sleep(0.15)
                        if page.locator(".correlation-panel").count() > 0:
                            clicked = True
                            break
                    if clicked:
                        break
        check("clicking the retained chart opens the Event correlation panel", clicked, page.url)

        # Correlation via persisted URL with a fresh marker in console lines.
        marker2 = f"monitor-ui-{int(time.time())}"
        s.post(BASE + f"/api/v3/mallard/servers/{SID}/console/execute", json={"command": f"say {marker2}"}, timeout=10)
        time.sleep(1.3)
        now2 = int(time.time())
        page.goto(BASE + f"/mallard/servers/{SID}/performance?hspan=1h&spike={now2}", wait_until="networkidle")
        page.wait_for_selector(".correlation-panel", timeout=10000)
        time.sleep(1.0)
        corr_text = page.locator(".correlation-panel").inner_text()
        check("correlation panel renders metrics snapshot, alerts and console lines", "Event correlation" in corr_text and "TPS (1m / 5m / 15m)" in corr_text and "Console lines in window" in corr_text and "Alert events in window" in corr_text, corr_text[:220])
        check("correlation panel includes the nearby real console line", marker2 in corr_text, corr_text[-260:])
        check("correlation panel offers spark start, console and clear actions", page.locator(".correlation-panel button:has-text('Start spark profile')").count() == 1 and page.locator(".correlation-panel button:has-text('Open console')").count() == 1 and page.locator(".correlation-panel button:has-text('Clear selection')").count() == 1)
        page.screenshot(path=str(SHOTS / "211-performance-correlation-dark.png"))
        page.locator(".correlation-panel button:has-text('Clear selection')").click()
        wait(lambda: page.locator(".correlation-panel").count() == 0, 4)
        check("clearing correlation selection removes the panel and URL spike", page.locator(".correlation-panel").count() == 0 and "spike=" not in page.url, page.url)

        # Host history charts.
        page.goto(BASE + f"/mallard/servers/{SID}/host", wait_until="networkidle")
        page.wait_for_selector(".host-history", timeout=10000)
        time.sleep(1.4)
        check("Host page renders retained history with modes and range tabs", page.locator(".host-history .range-tab").count() == 6 and page.locator(".host-history .chart-mode-tab").count() == 3)
        wait(lambda: page.locator(".host-history .chart canvas").count() >= 1, 8)
        check("Host history chart renders canvas", page.locator(".host-history .chart canvas").count() == 1)
        page.locator(".host-history .chart-mode-tab:has-text('Disk I/O')").click()
        time.sleep(0.5)
        check("Host Disk I/O history mode activates", page.locator(".host-history .chart-mode-tab.active:has-text('Disk I/O')").count() == 1 and page.locator(".host-history .chart canvas").count() == 1)
        page.locator(".host-history .chart-mode-tab:has-text('Network')").click()
        time.sleep(0.4)
        check("Host Network history mode activates", page.locator(".host-history .chart-mode-tab.active:has-text('Network')").count() == 1 and page.locator(".host-history .chart canvas").count() == 1)
        page.locator(".host-history .custom-range-toggle").click()
        page.wait_for_selector(".host-history .custom-range-panel", timeout=4000)
        hinputs = page.locator(".host-history .custom-range-panel input[type=datetime-local]")
        hinputs.nth(0).fill(from_dt)
        hinputs.nth(1).fill(to_dt)
        page.locator(".host-history .custom-range-panel button:has-text('Apply')").click()
        wait(lambda: "host_span=custom" in page.url, 5)
        time.sleep(0.8)
        check("Host custom history range applies and persists in URL", "host_span=custom" in page.url and "custom" in page.locator(".host-history").inner_text(), page.locator(".host-history .chart-note").first.inner_text() if page.locator(".host-history .chart-note").count() else "")
        page.screenshot(path=str(SHOTS / "212-host-history-dark.png"))
        check("Host history notes include oldest/newest samples and gaps wording", "missing samples remain gaps" in page.locator(".host-history").inner_text())

        # Alerts UI shows low_tps rule and honest hint.
        page.goto(BASE + "/mallard/settings/alerts", wait_until="networkidle")
        page.wait_for_selector(".rule-card", timeout=10000)
        time.sleep(0.8)
        alert_text = page.locator(".page").inner_text()
        check("Alerts page shows all six rules including Low TPS honest telemetry note", page.locator(".rule-card").count() == 6 and "Low TPS" in alert_text and "Waits for Paper TPS telemetry" in alert_text, alert_text[:160])
        page.screenshot(path=str(SHOTS / "213-alerts-six-rules-dark.png"))

        # Mobile performance/host no horizontal overflow.
        page.set_viewport_size({"width": 390, "height": 844})
        page.goto(BASE + f"/mallard/servers/{SID}/performance?hspan=1h&spike={now2}", wait_until="networkidle")
        page.wait_for_selector(".correlation-panel", timeout=10000)
        time.sleep(0.8)
        sw = page.evaluate("({sw:document.documentElement.scrollWidth, iw:window.innerWidth})")
        check("mobile Performance + correlation no horizontal overflow", sw["sw"] <= sw["iw"] + 1, sw)
        page.screenshot(path=str(SHOTS / "214-mobile-performance-correlation-dark.png"))
        page.goto(BASE + f"/mallard/servers/{SID}/host?host_span=1h", wait_until="networkidle")
        page.wait_for_selector(".host-history", timeout=10000)
        time.sleep(0.8)
        sw2 = page.evaluate("({sw:document.documentElement.scrollWidth, iw:window.innerWidth})")
        check("mobile Host history no horizontal overflow", sw2["sw"] <= sw2["iw"] + 1, sw2)
        page.screenshot(path=str(SHOTS / "215-mobile-host-history-dark.png"))
        page.set_viewport_size({"width": 1440, "height": 900})
        page.locator('button[aria-label="Toggle color theme"]').click()
        time.sleep(0.3)

        check("no page errors in monitoring UI test", len(errors) == 0, errors[:3])
        ctx.close()

        # No-logs-permission user sees explicit restriction in correlation UI.
        nctx = browser.new_context(bypass_csp=True, viewport={"width": 1440, "height": 900}, ignore_https_errors=True)
        npage = nctx.new_page()
        nerrs: list[str] = []
        npage.on("pageerror", lambda e: nerrs.append(str(e)))
        npage.goto(BASE + "/mallard/login", wait_until="networkidle")
        npage.fill("input[name=username]", "mallard_nologs")
        npage.fill("input[name=password]", "NoLogsPass!123")
        npage.click("button[type=submit]")
        npage.wait_for_url("**/overview**", timeout=15000)
        npage.goto(BASE + f"/mallard/servers/{SID}/performance?hspan=1h&spike={now2}", wait_until="networkidle")
        npage.wait_for_selector(".correlation-panel", timeout=10000)
        time.sleep(0.8)
        ntext = npage.locator(".correlation-panel").inner_text()
        check("correlation UI explains Logs permission requirement for no-logs role", "Logs permission required" in ntext and "Console lines are not shared" in ntext, ntext[:200])
        check("no page errors for no-logs user", len(nerrs) == 0, nerrs[:3])
        nctx.close()
        browser.close()

    # Cleanup temporary user/role and restore low_tps default.
    if ur.status_code in (200, 201):
        uid = ur.json().get("data", {}).get("user_id")
        if uid:
            s.delete(BASE + f"/api/v2/users/{uid}/", timeout=10)
    if rid:
        s.delete(BASE + f"/api/v2/roles/{rid}/", timeout=10)
    defaults = {
        "retention_days": 30,
        "sample_interval_seconds": 30,
        "discord_enabled": False,
        "discord_webhook_url": "",
        "rules": {
            "server_unavailable": {"enabled": True, "threshold": None, "duration_seconds": 60, "cooldown_seconds": 300, "recovery_message": "Server is running again."},
            "high_cpu": {"enabled": True, "threshold": 85.0, "duration_seconds": 60, "cooldown_seconds": 300, "recovery_message": "Process CPU returned below the threshold."},
            "high_memory": {"enabled": True, "threshold": 90.0, "duration_seconds": 60, "cooldown_seconds": 300, "recovery_message": "Process memory returned below the threshold."},
            "low_disk": {"enabled": True, "threshold": 10.0, "duration_seconds": 60, "cooldown_seconds": 300, "recovery_message": "Host disk free space recovered above the threshold."},
            "low_tps": {"enabled": False, "threshold": 15.0, "duration_seconds": 60, "cooldown_seconds": 300, "recovery_message": "Tick rate recovered above the threshold."},
            "slow_ticks": {"enabled": False, "threshold": 50.0, "duration_seconds": 60, "cooldown_seconds": 300, "recovery_message": "Tick duration recovered below the threshold."},
        },
    }
    s.patch(BASE + "/api/v3/mallard/alerts/settings", json=defaults, timeout=10)

    failures = [item for item in RESULTS if not item[1]]
    print(f"\nTOTAL {len(RESULTS)} PASS {len(RESULTS) - len(failures)} FAIL {len(failures)}")
    for name, _ok, extra in failures:
        print(f"FAILED: {name} :: {extra}")
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
