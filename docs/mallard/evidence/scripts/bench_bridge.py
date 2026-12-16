"""Benchmark Mallard Bridge completion phases against a live disposable profile.

Measures, separately:
- discovery (`/console/context` catalogue merge and direct plugin `/catalog`)
- argument completions (`gamemode c` -> creative)
- live command suggestions (`ga` -> gamemode/gamerule)
- live command suggestions under console log load (`say` command burst)

Run with the disposable Crafty profile and Paper Mallard Bridge plugin live.
Outputs JSON and prints a concise summary; pass `--out PATH` to archive it.
"""

from __future__ import annotations
import sys as _sys
_sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import argparse
import json
import math
import os
import statistics
import threading
import time
from pathlib import Path

import requests
import urllib3

urllib3.disable_warnings()

DEFAULT_SID = "6063880d-1ff5-4616-95ac-601fd7c190da"
DEFAULT_TMP = Path(os.environ.get("MALLARD_BENCH_TMP", r"C:\Users\Conta\AppData\Local\Temp\mallard-107"))


def percentile(sorted_values: list[float], pct: float) -> float:
    if not sorted_values:
        return 0.0
    index = max(0, min(len(sorted_values) - 1, math.ceil(pct * len(sorted_values)) - 1))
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


def measure(fn, iterations: int, warmup: int = 3) -> tuple[dict, list[int]]:
    for _ in range(warmup):
        fn()
    durations: list[float] = []
    statuses: list[int] = []
    for _ in range(iterations):
        start = time.perf_counter()
        status = fn()
        durations.append((time.perf_counter() - start) * 1000)
        statuses.append(int(status))
    return summarize(durations), statuses


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default=os.environ.get("MALLARD_BENCH_URL", "https://127.0.0.1:8443"))
    parser.add_argument("--sid", default=os.environ.get("MALLARD_SERVER_ID", DEFAULT_SID))
    parser.add_argument("--tmp", default=str(DEFAULT_TMP))
    parser.add_argument("--bridge-url", default=os.environ.get("MALLARD_BRIDGE_URL", "http://127.0.0.1:8765"))
    parser.add_argument("--bridge-token", default=os.environ.get("MALLARD_BRIDGE_TOKEN", "live-test-token"))
    parser.add_argument("--iterations", type=int, default=30)
    parser.add_argument("--load-iterations", type=int, default=20)
    parser.add_argument("--load-commands", type=int, default=60)
    parser.add_argument("--out", default=None)
    args = parser.parse_args()

    tmp = Path(args.tmp)
    creds = json.loads((tmp / "crafty" / "app" / "config" / "default-creds.txt").read_text(encoding="utf-8"))
    base = args.base.rstrip("/")
    sid = args.sid
    session = requests.Session()
    session.verify = False
    login = session.post(base + "/api/v2/auth/login/", json={"username": "admin", "password": creds["password"]}, timeout=10)
    if login.status_code != 200:
        raise SystemExit(f"login failed: {login.status_code}")

    plugin_headers = {"Authorization": f"Bearer {args.bridge_token}"}
    plugin_base = args.bridge_url.rstrip("/")

    def context() -> int:
        response = session.get(base + f"/api/v3/mallard/servers/{sid}/console/context", timeout=10)
        data = response.json()
        if response.status_code != 200 or not data.get("data", {}).get("bridge", {}).get("available"):
            raise RuntimeError(f"bridge context not available: {response.status_code} {response.text[:120]}")
        return response.status_code

    def suggest_live() -> int:
        response = session.get(
            base + f"/api/v3/mallard/servers/{sid}/console/suggest",
            params={"line": "ga", "cursor": 2},
            timeout=10,
        )
        data = response.json()
        if response.status_code != 200 or not any(x.get("value") == "gamemode" for x in data.get("data", {}).get("suggestions", [])):
            raise RuntimeError(f"live suggestion failed: {response.status_code} {response.text[:120]}")
        return response.status_code

    def suggest_arg() -> int:
        response = session.get(
            base + f"/api/v3/mallard/servers/{sid}/console/suggest",
            params={"line": "gamemode c", "cursor": 10},
            timeout=10,
        )
        data = response.json()
        if response.status_code != 200 or not any(x.get("value") == "creative" for x in data.get("data", {}).get("suggestions", [])):
            raise RuntimeError(f"argument suggestion failed: {response.status_code} {response.text[:120]}")
        return response.status_code

    def plugin_catalog() -> int:
        return requests.get(f"{plugin_base}/catalog", params={"server_id": sid}, headers=plugin_headers, timeout=5).status_code

    def plugin_suggest_live() -> int:
        return requests.get(
            f"{plugin_base}/suggest",
            params={"server_id": sid, "user_id": 1, "line": "ga", "cursor": 2},
            headers=plugin_headers,
            timeout=5,
        ).status_code

    def plugin_suggest_arg() -> int:
        return requests.get(
            f"{plugin_base}/suggest",
            params={"server_id": sid, "user_id": 1, "line": "gamemode c", "cursor": 10},
            headers=plugin_headers,
            timeout=5,
        ).status_code

    # Server must be online for the log-load phase.
    overview = session.get(base + f"/api/v3/mallard/servers/{sid}/overview?range=15m", timeout=10).json().get("data", {})
    if not overview.get("stats", {}).get("running"):
        session.post(base + f"/api/v3/mallard/servers/{sid}/actions/start_server/", timeout=10)
        deadline = time.time() + 45
        while time.time() < deadline:
            time.sleep(1)
            state = session.get(base + f"/api/v3/mallard/servers/{sid}/overview?range=15m", timeout=10).json().get("data", {})
            if state.get("stats", {}).get("running"):
                break
        # Wait for Paper port + plugin health.
        health_deadline = time.time() + 45
        while time.time() < health_deadline:
            try:
                if requests.get(f"{plugin_base}/health", headers=plugin_headers, timeout=1).status_code == 200:
                    break
            except Exception:
                pass
            time.sleep(0.5)
        time.sleep(3)

    result: dict = {
        "environment": {
            "backend": base,
            "server_id": sid,
            "bridge_plugin": plugin_base,
            "iterations": args.iterations,
            "load_iterations": args.load_iterations,
            "load_commands": args.load_commands,
            "host": os.environ.get("COMPUTERNAME", "windows"),
        },
        "phases": {},
        "load": {},
        "sources": {
            "discovery": "GET /console/context merges bridge /catalog into the local index; direct plugin /catalog also measured",
            "argument_suggestion": "line='gamemode c' cursor=10 (creative via real Paper TabCompleter)",
            "live_suggestion": "line='ga' cursor=2 (gamemode/gamerule command labels)",
        },
    }

    result["phases"]["backend_context_discovery"] = measure(context, args.iterations)
    result["phases"]["plugin_catalog_discovery"] = measure(plugin_catalog, args.iterations)
    result["phases"]["backend_live_suggestion"] = measure(suggest_live, args.iterations)
    result["phases"]["plugin_live_suggestion"] = measure(plugin_suggest_live, args.iterations)
    result["phases"]["backend_argument_suggestion"] = measure(suggest_arg, args.iterations)
    result["phases"]["plugin_argument_suggestion"] = measure(plugin_suggest_arg, args.iterations)

    # Log load: send say commands in a background thread while timing suggestions.
    token = f"bridgebench{int(time.time())}"
    stop_load = threading.Event()
    load_stats = {"commands_sent": 0, "failures": 0}
    load_session = requests.Session()
    load_session.verify = False
    load_session.post(base + "/api/v2/auth/login/", json={"username": "admin", "password": creds["password"]}, timeout=10)
    before = session.get(base + f"/api/v3/mallard/servers/{sid}/console/logs?limit=500", timeout=10).json().get("data", {})
    before_lines = len(before.get("lines", []))

    def log_sender() -> None:
        for i in range(args.load_commands):
            if stop_load.is_set():
                break
            try:
                response = load_session.post(
                    base + f"/api/v3/mallard/servers/{sid}/console/execute",
                    json={"command": f"say {token}-{i}"},
                    timeout=10,
                )
                if response.status_code == 200:
                    load_stats["commands_sent"] += 1
                else:
                    load_stats["failures"] += 1
            except Exception:
                load_stats["failures"] += 1

    load_started = time.perf_counter()
    sender = threading.Thread(target=log_sender, daemon=True)
    sender.start()
    time.sleep(0.15)
    under_load, statuses = measure(suggest_live, args.load_iterations, warmup=2)
    result["phases"]["backend_live_suggestion_under_log_load"] = under_load
    stop_load.set()
    sender.join(timeout=15)
    load_duration = time.perf_counter() - load_started
    time.sleep(0.6)
    after = session.get(base + f"/api/v3/mallard/servers/{sid}/console/logs?limit=500", timeout=10).json().get("data", {})
    after_lines = len(after.get("lines", []))
    marker_lines = sum(1 for line in after.get("lines", []) if token in str(line))
    result["load"] = {
        "commands_sent": load_stats["commands_sent"],
        "command_failures": load_stats["failures"],
        "load_duration_s": round(load_duration, 2),
        "log_lines_before": before_lines,
        "log_lines_after": after_lines,
        "marker_lines_in_tail": marker_lines,
        "statuses": sorted(set(statuses)),
    }

    text = json.dumps(result, indent=2)
    print(text)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
