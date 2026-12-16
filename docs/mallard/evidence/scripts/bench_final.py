"""Final Mallard performance benchmark (disposable profile).

Measures:
- first-call latency after an idle period (the old live-stats/process-sampling stall path)
- warm API latency across Mallard v3 endpoints (p50/p95/min/max over 25 requests)
- login page load and login -> overview usable time in headless Chrome
- console autocomplete input-to-next-paint (2 rAF) over 29 realistic queries
- initial SPA/main bundle sizes, total lazy-loaded route chunk sizes, and route load timing
- backend and Paper process memory + idle CPU observed over a quiet window

Run from the disposable profile root (the directory containing ``crafty/``) so
the default credentials/profile paths resolve, or pass ``--profile-root``.
"""

from __future__ import annotations

import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import argparse
import json
import os
import statistics
import time
from pathlib import Path

import psutil
import requests
import urllib3
from playwright.sync_api import sync_playwright

urllib3.disable_warnings()

SID = "6063880d-1ff5-4616-95ac-601fd7c190da"


def percentile(sorted_values: list[float], pct: float) -> float:
    if not sorted_values:
        return 0.0
    index = max(0, min(len(sorted_values) - 1, int(len(sorted_values) * pct) - 1))
    return sorted_values[index]


def summarize(samples_ms: list[float]) -> dict:
    ordered = sorted(samples_ms)
    return {
        "n": len(ordered),
        "p50_ms": round(statistics.median(ordered), 2),
        "p95_ms": round(percentile(ordered, 0.95), 2),
        "min_ms": round(ordered[0], 2),
        "max_ms": round(ordered[-1], 2),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile-root", default=os.environ.get("MALLARD_BENCH_TMP", r"C:\Users\Conta\AppData\Local\Temp\mallard-107"))
    parser.add_argument("--base", default="https://127.0.0.1:8443")
    parser.add_argument("--sid", default=SID)
    parser.add_argument("--out", default="benchmark.json")
    parser.add_argument("--idle-seconds", type=float, default=12.0)
    parser.add_argument("--iterations", type=int, default=25)
    args = parser.parse_args()

    root = Path(args.profile_root)
    base = args.base.rstrip("/")
    sid = args.sid
    creds = json.loads((root / "crafty" / "app" / "config" / "default-creds.txt").read_text(encoding="utf-8"))

    session = requests.Session()
    session.verify = False
    t0 = time.perf_counter()
    login = session.post(base + "/api/v2/auth/login/", json={"username": "admin", "password": creds["password"]}, timeout=15)
    login_ms = round((time.perf_counter() - t0) * 1000, 2)
    login.raise_for_status()

    def timed_get(path: str, timeout: float = 15) -> tuple[float, int]:
        start = time.perf_counter()
        response = session.get(base + path, timeout=timeout)
        return (time.perf_counter() - start) * 1000, response.status_code

    def warm(path: str) -> dict:
        durations: list[float] = []
        for _ in range(3):
            timed_get(path)
        for _ in range(args.iterations):
            duration, status = timed_get(path)
            assert status == 200, (path, status)
            durations.append(duration)
        return summarize(durations)

    endpoints = {
        "me": "/api/v3/mallard/me",
        "servers_overview": "/api/v3/mallard/servers/overview",
        "overview_1h": f"/api/v3/mallard/servers/{sid}/overview?range=1h",
        "console_context": f"/api/v3/mallard/servers/{sid}/console/context",
        "console_logs_limit200": f"/api/v3/mallard/servers/{sid}/console/logs?limit=200",
        "history_1h": f"/api/v3/mallard/servers/{sid}/history?range=1h",
        "host_history_1h": f"/api/v3/mallard/servers/{sid}/host/history?range=1h",
        "host": f"/api/v3/mallard/servers/{sid}/host",
        "alerts_settings": "/api/v3/mallard/alerts/settings",
    }

    # Prime demand so the shared background worker is in its active cadence,
    # then stay completely idle longer than the old per-request stats window.
    timed_get(endpoints["overview_1h"])
    time.sleep(args.idle_seconds)
    idle_first = {}
    for name in ("me", "overview_1h", "host", "servers_overview"):
        duration, status = timed_get(endpoints[name])
        idle_first[name] = {"ms": round(duration, 2), "status": status}

    api = {name: warm(path) for name, path in endpoints.items()}

    out: dict = {
        "environment": {
            "base_url": base,
            "server_id": sid,
            "platform": sys.platform,
            "python": sys.version.split()[0],
            "iterations_per_endpoint": args.iterations,
            "idle_seconds_before_first_calls": args.idle_seconds,
        },
        "auth_login_ms": login_ms,
        "idle_first_call_ms": idle_first,
        "api": api,
    }

    # Process memory and idle CPU sample over 4 seconds (no benchmark traffic).
    backend_procs = []
    paper_procs = []
    for proc in psutil.process_iter(["pid", "name", "cmdline", "cwd"]):
        try:
            cmd = " ".join(proc.info.get("cmdline") or [])
            cwd = proc.info.get("cwd") or ""
            if "main.py" in cmd and "python" in (proc.info.get("name") or "").lower():
                # only include the disposable profile's backend
                if str(root).lower() in (cmd + " " + cwd).lower() or str(root).lower() in cmd.lower():
                    backend_procs.append(proc)
            if (proc.info.get("name") or "").lower() == "java.exe" and "server.jar" in cmd.lower():
                paper_procs.append(proc)
        except Exception:
            continue
    for proc in backend_procs + paper_procs:
        try:
            proc.cpu_percent(interval=None)
        except Exception:
            pass
    time.sleep(4.0)
    out["processes"] = []
    for proc in backend_procs:
        try:
            mem = proc.memory_info()
            out["processes"].append(
                {
                    "kind": "backend",
                    "pid": proc.pid,
                    "rss_mb": round(mem.rss / 1024 / 1024, 1),
                    "cpu_percent_idle_4s": round(proc.cpu_percent(interval=None), 2),
                }
            )
        except Exception:
            pass
    for proc in paper_procs:
        try:
            mem = proc.memory_info()
            out["processes"].append(
                {
                    "kind": "paper_server",
                    "pid": proc.pid,
                    "rss_mb": round(mem.rss / 1024 / 1024, 1),
                    "cpu_percent_idle_4s": round(proc.cpu_percent(interval=None), 2),
                }
            )
        except Exception:
            pass

    # Browser measurements.
    with sync_playwright() as p:
        browser = p.chromium.launch(
            executable_path=r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            headless=True,
            args=["--disable-gpu"],
        )
        ctx = browser.new_context(bypass_csp=True, viewport={"width": 1440, "height": 900}, ignore_https_errors=True)
        page = ctx.new_page()
        page_errors: list[str] = []
        page.on("pageerror", lambda e: page_errors.append(str(e)))
        page.on("response", lambda r: None)
        t0 = time.perf_counter()
        page.goto(base + "/mallard/", wait_until="networkidle")
        out["login_page_load_ms"] = round((time.perf_counter() - t0) * 1000, 1)
        # Login page bundle resource transfer
        out["login_assets"] = page.evaluate(
            """() => {
              const res = performance.getEntriesByType('resource').filter(r => r.name.includes('/static/mallard/assets/'));
              return {
                count: res.length,
                transfer_kb: Math.round(res.reduce((a, r) => a + (r.transferSize || 0), 0) / 1024 * 10) / 10,
                encoded_kb: Math.round(res.reduce((a, r) => a + (r.encodedBodySize || 0), 0) / 1024 * 10) / 10,
                files: res.map(r => ({name: r.name.split('/').pop(), transfer_kb: Math.round((r.transferSize || 0) / 1024 * 10) / 10}))
              };
            }"""
        )
        page.fill("input[name=username]", "admin")
        page.fill("input[name=password]", creds["password"])
        t0 = time.perf_counter()
        page.click("button[type=submit]")
        page.wait_for_url("**/overview**", timeout=20000)
        page.wait_for_selector("text=Performance timeline", timeout=15000)
        out["login_to_overview_usable_ms"] = round((time.perf_counter() - t0) * 1000, 1)
        page.wait_for_selector(".log-row, .timeline, canvas", timeout=10000)
        # Overview asset transfer (lazy route + shared/echarts chunks)
        out["overview_assets"] = page.evaluate(
            """() => {
              const res = performance.getEntriesByType('resource').filter(r => r.name.includes('/static/mallard/assets/'));
              return {count: res.length, transfer_kb: Math.round(res.reduce((a, r) => a + (r.transferSize || 0), 0) / 1024 * 10) / 10};
            }"""
        )

        t0 = time.perf_counter()
        page.goto(base + f"/mallard/servers/{sid}/console", wait_until="networkidle")
        page.wait_for_selector('.stream-pill:has-text("Live")', timeout=15000)
        page.wait_for_selector(".log-row", timeout=10000)
        time.sleep(0.8)
        out["console_navigation_ms"] = round((time.perf_counter() - t0) * 1000, 1)
        out["console_navigation_transfer"] = page.evaluate(
            """() => {
              const res = performance.getEntriesByType('resource').filter(r => r.name.includes('/static/mallard/assets/'));
              return {count: res.length, transferKB: Math.round(res.reduce((a, r) => a + (r.transferSize || 0), 0) / 1024)};
            }"""
        )
        out["autocomplete_input_to_next_paint_2raf_ms"] = page.evaluate(
            """async () => {
              const input = document.querySelector('input.cmd-input');
              input.focus();
              const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
              const queries = ['g','ga','gam','game','gamer','gameru','gamerul','gamerule','gamerule ','gamerule k','gamerule keep','gamerule keepInventory','whitelist ','whitelist a','whitelist add ','whitelist add A','whitelist add Al','gamemode ','gamemode c','gamemode creative ','gamemode creative A','tp ','tp A','give A','say hello','execute ','time ','weather ','effect '];
              const durations = [];
              for (const q of queries) {
                const t0 = performance.now();
                setter.call(input, q);
                input.dispatchEvent(new InputEvent('input', {bubbles: true, inputType: 'insertText', data: q.slice(-1)}));
                await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
                durations.push(performance.now() - t0);
              }
              durations.sort((a, b) => a - b);
              return {
                n: durations.length,
                p50: Math.round(durations[Math.floor(durations.length * 0.5)] * 100) / 100,
                p95: Math.round(durations[Math.floor(durations.length * 0.95)] * 100) / 100,
                max: Math.round(durations[durations.length - 1] * 100) / 100
              };
            }"""
        )
        out["browser_page_errors"] = page_errors
        browser.close()

    # Bundle sizes from the served compiled SPA directory.
    dist = root / "crafty" / "app" / "frontend" / "static" / "mallard" / "assets"
    main_js = []
    main_css = []
    total_size = 0
    for entry in sorted(dist.iterdir()):
        if not entry.is_file():
            continue
        total_size += entry.stat().st_size
        if entry.name.startswith("index-") and entry.suffix == ".js":
            main_js.append((entry.name, round(entry.stat().st_size / 1024, 2)))
        if entry.name.startswith("index-") and entry.suffix == ".css":
            main_css.append((entry.name, round(entry.stat().st_size / 1024, 2)))
    out["bundle_kb"] = {name: size for name, size in main_js + main_css}
    out["bundle_total_kb"] = round(total_size / 1024, 1)
    out["route_chunks"] = sorted(
        f"{entry.name}:{round(entry.stat().st_size / 1024, 1)}kB"
        for entry in dist.iterdir()
        if entry.is_file() and entry.suffix == ".js" and not entry.name.startswith(("index-", "installCanvas", "echarts"))
    )[:40]

    text = json.dumps(out, indent=2)
    print(text)
    Path(args.out).write_text(text + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
