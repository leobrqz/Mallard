"""Verify extended telemetry retention, correlation and low_tps with the live Paper Bridge plugin."""

from __future__ import annotations
import sys as _sys
_sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import json
import time
from pathlib import Path

import requests
import urllib3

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


def wait(cond, timeout: float = 20, step: float = 0.25):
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
    s.post(BASE + "/api/v2/auth/login/", json={"username": "admin", "password": CREDS["password"]}, timeout=10)
    ov = s.get(BASE + f"/api/v3/mallard/servers/{SID}/overview?range=15m", timeout=10).json()["data"]
    if not ov["stats"]["running"]:
        s.post(BASE + f"/api/v3/mallard/servers/{SID}/actions/start_server/", timeout=10)
        wait(lambda: s.get(BASE + f"/api/v3/mallard/servers/{SID}/overview?range=15m", timeout=10).json()["data"]["stats"]["running"], 60, 1)
    # Wait for real plugin health and backend bridge recovery.
    wait(lambda: requests.get("http://127.0.0.1:8765/health", headers={"Authorization": "Bearer live-test-token"}, timeout=1).status_code == 200, 45, 0.5)
    wait(lambda: s.get(BASE + f"/api/v3/mallard/servers/{SID}/telemetry", timeout=10).json().get("data", {}).get("telemetry", {}).get("available") is True, 20, 0.6)
    telemetry = s.get(BASE + f"/api/v3/mallard/servers/{SID}/telemetry", timeout=10).json()["data"]["telemetry"]
    check("live Paper Bridge telemetry is available", telemetry.get("available") is True and telemetry.get("source") == "mallard-bridge", {k: telemetry.get(k) for k in ("available", "source", "tps", "mspt")})

    # Collect with low_tps enabled at threshold 20 (fires honestly on real 1m TPS <= 20);
    # then raise/lower to 0.1 below live TPS to resolve.
    live_mspt = float(telemetry.get("mspt") or 1.0)
    r = s.patch(
        BASE + "/api/v3/mallard/alerts/settings",
        json={"rules": {"low_tps": {"enabled": True, "threshold": 20.0, "duration_seconds": 0, "cooldown_seconds": 0, "recovery_message": "TPS recovered in live test"}, "slow_ticks": {"enabled": False}}},
        timeout=10,
    )
    check("low_tps rule enabled with threshold 20", r.status_code == 200, r.status_code)
    col = s.post(BASE + "/api/v3/mallard/alerts/collect", timeout=15)
    got = col.json().get("data", {})
    active_low = [a for a in got.get("active", []) if a.get("rule_id") == "low_tps"]
    check("collector fires low_tps using real Paper 1m TPS", col.status_code == 200 and bool(active_low) and active_low[0].get("value") is not None and "tps" in active_low[0].get("message", ""), active_low[:1])

    hist = s.get(BASE + f"/api/v3/mallard/servers/{SID}/history?range=15m", timeout=10).json()["data"]
    pts = [p for p in hist.get("points", []) if p.get("entities") is not None or p.get("tps") is not None]
    pt = pts[-1] if pts else None
    check(
        "retained history stores TPS 1m/5m/15m, MSPT, entities, chunks, JVM heap and GC",
        pt is not None
        and pt.get("tps") is not None
        and pt.get("tps_5m") is not None
        and pt.get("tps_15m") is not None
        and pt.get("mspt") is not None
        and pt.get("entities") is not None
        and pt.get("chunks") is not None
        and pt.get("jvm_used_mb") is not None
        and pt.get("jvm_max_mb") is not None
        and pt.get("gc_runs") is not None
        and pt.get("gc_time_ms") is not None,
        pt,
    )
    check("history events include low_tps firing and series sources identify bridge", any(e.get("rule_id") == "low_tps" and e.get("kind") == "firing" for e in hist.get("events", [])) and hist.get("series_sources", {}).get("tick") == "mallard-bridge" and hist.get("stale") is False, hist.get("series_sources"))

    # Correlation near now should carry real telemetry sample, latest log lines and the firing event.
    now = int(time.time())
    corr = s.get(BASE + f"/api/v3/mallard/servers/{SID}/correlation?ts={now}&window=180", timeout=10).json()["data"]
    sample = corr.get("sample") or {}
    check("correlation sample carries retained TPS/entities/chunks/JVM fields", sample.get("tps") is not None and sample.get("entities") is not None and sample.get("chunks") is not None and sample.get("jvm_used_mb") is not None, {k: sample.get(k) for k in ("tps", "entities", "chunks", "jvm_used_mb", "mspt")})
    check("correlation returns nearby real console lines and alert events", corr.get("logs_allowed") is True and len(corr.get("console_lines", [])) > 0 and any(e.get("rule_id") == "low_tps" for e in corr.get("events", [])), {"lines": len(corr.get("console_lines", [])), "events": len(corr.get("events", []))})

    # Host history real disk/network rate fields.
    time.sleep(1.2)
    s.post(BASE + "/api/v3/mallard/alerts/collect", timeout=15)
    hh = s.get(BASE + f"/api/v3/mallard/servers/{SID}/host/history?range=15m", timeout=10).json()["data"]
    hp = hh.get("points", [{}])[-1] if hh.get("points") else {}
    check("host history stores real disk and network rates (bytes/sec)", all(hp.get(k) is not None for k in ("disk_read_bps", "disk_write_bps", "net_sent_bps", "net_recv_bps")), {k: hp.get(k) for k in ("disk_read_bps", "disk_write_bps", "net_sent_bps", "net_recv_bps")})

    # Resolve low_tps by lowering threshold well below live TPS, then restore defaults.
    r = s.patch(BASE + "/api/v3/mallard/alerts/settings", json={"rules": {"low_tps": {"threshold": 0.1}}}, timeout=10)
    col2 = s.post(BASE + "/api/v3/mallard/alerts/collect", timeout=15)
    alerts2 = s.get(BASE + f"/api/v3/mallard/alerts?server_id={SID}", timeout=10).json()["data"]
    check("low_tps resolves when live TPS is above the threshold", r.status_code == 200 and col2.status_code == 200 and not any(a.get("rule_id") == "low_tps" for a in alerts2.get("active", [])) and any(e.get("rule_id") == "low_tps" and e.get("kind") == "resolved" and "TPS recovered in live test" in e.get("message", "") for e in alerts2.get("events", [])), alerts2.get("events", [])[:2])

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
    rest = s.patch(BASE + "/api/v3/mallard/alerts/settings", json=defaults, timeout=10)
    check("alert defaults restored after live low_tps test", rest.status_code == 200 and rest.json()["data"]["config"]["rules"]["low_tps"]["enabled"] is False)

    failures = [item for item in RESULTS if not item[1]]
    print(f"\nTOTAL {len(RESULTS)} PASS {len(RESULTS) - len(failures)} FAIL {len(failures)}")
    for name, _ok, extra in failures:
        print(f"FAILED: {name} :: {extra}")
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
