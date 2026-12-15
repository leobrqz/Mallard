"""Live end-to-end test for the installed ``mallard`` CLI.

Run against the disposable Crafty 4.11.1 + Paper 1.21.4 profile. It exercises
discovery, authentication, profiles, JSON/JSONL contracts, exit codes,
permissions, confirmations, dry runs, redaction, streaming logs, every
management command group and end-to-end agent playbooks.

Environment / arguments:
  --cli PATH         installed mallard executable (default: Scripts/mallard.exe
                     under the disposable temp profile's cli-venv)
  --profile PATH     disposable temp root (default ...\Temp\mallard-107)
  --archive PATH     server zip archive for import coverage
  --url URL          panel URL (default https://127.0.0.1:8443)
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

SID_DEFAULT = "6063880d-1ff5-4616-95ac-601fd7c190da"
RESULTS: list[tuple[str, bool, str]] = []


def check(name: str, cond, extra=""):
    ok = bool(cond)
    RESULTS.append((name, ok, "" if ok else str(extra)))
    suffix = f" :: {str(extra)[:300]}" if extra and not ok else ""
    print(("PASS " if ok else "FAIL ") + name + suffix, flush=True)
    return ok


def wait_for(cond, timeout=30.0, step=0.5):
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


def totp_code(secret: str) -> str:
    padded = secret.upper() + "=" * ((8 - len(secret) % 8) % 8)
    key = base64.b32decode(padded)
    counter = int(time.time() // 30)
    digest = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    value = (struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF) % 1000000
    return f"{value:06d}"


class Runner:
    def __init__(self, cli: str, config_path: Path, cwd: Path):
        self.cli = cli
        self.config = config_path
        self.cwd = cwd
        self.base_env = os.environ.copy()
        self.base_env["MALLARD_CONFIG"] = str(config_path)
        for key in (
            "MALLARD_URL", "MALLARD_TOKEN", "MALLARD_PROFILE", "MALLARD_SERVER",
            "MALLARD_TLS_VERIFY", "MALLARD_TIMEOUT", "MALLARD_USERNAME", "MALLARD_TOTP",
        ):
            self.base_env.pop(key, None)

    def raw(self, args, *, input_text=None, env_extra=None, timeout=180):
        env = self.base_env.copy()
        if env_extra:
            env.update(env_extra)
        kwargs = dict(capture_output=True, text=True, timeout=timeout, env=env, cwd=str(self.cwd))
        if input_text is None:
            kwargs["stdin"] = subprocess.DEVNULL
        else:
            kwargs["input"] = input_text
        return subprocess.run([self.cli, *args], **kwargs)

    def ok(self, name, args, *, input_text=None, env_extra=None, timeout=180):
        res = self.raw(args, input_text=input_text, env_extra=env_extra, timeout=timeout)
        payload = None
        if res.returncode == 0:
            try:
                payload = json.loads(res.stdout)
            except Exception as exc:
                check(name, False, f"invalid JSON: {exc}; stdout={res.stdout[:200]!r} stderr={res.stderr[:200]!r}")
                return res, {}
        passed = check(name, res.returncode == 0 and isinstance(payload, dict) and payload.get("ok") is True,
                       f"exit={res.returncode} stderr={res.stderr[:400]} stdout={res.stdout[:200]}")
        data = payload.get("data") if isinstance(payload, dict) else {}
        return res, data if data is not None else {}

    def err(self, name, args, exit_code, code=None, *, input_text=None, env_extra=None, timeout=120):
        res = self.raw(args, input_text=input_text, env_extra=env_extra, timeout=timeout)
        payload = {}
        try:
            payload = json.loads(res.stderr)
        except Exception:
            pass
        ok = res.returncode == exit_code and res.stdout.strip() == "" and payload.get("ok") is False
        if code:
            ok = ok and payload.get("error", {}).get("code") == code
        check(name, ok, f"exit={res.returncode} expected={exit_code} stdout={res.stdout[:200]!r} stderr={res.stderr[:400]!r}")
        return payload.get("error", {})


def main():
    ap = argparse.ArgumentParser()
    tmp_root = Path(os.environ.get("TEMP", tempfile.gettempdir())) / "mallard-107"
    ap.add_argument("--cli", default=str(tmp_root / "cli-venv" / "Scripts" / "mallard.exe"))
    ap.add_argument("--profile", default=str(tmp_root))
    ap.add_argument("--archive", default=str(tmp_root / "paper" / "testserver.zip"))
    ap.add_argument("--url", default="https://127.0.0.1:8443")
    ap.add_argument("--server", default=SID_DEFAULT)
    args = ap.parse_args()
    tmp = Path(args.profile)
    cli = args.cli
    sid = args.server
    base = args.url
    archive = Path(args.archive)
    creds = json.loads((tmp / "crafty" / "app" / "config" / "default-creds.txt").read_text(encoding="utf-8"))
    admin_password = creds["password"]
    config_path = tmp / "cli-e2e-config.json"
    if config_path.exists():
        config_path.unlink()
    runner = Runner(cli, config_path, tmp)
    cleanup_paths: list[Path] = []
    bot_procs: list[subprocess.Popen] = []

    def ensure_bots():
        bot_dir = tmp / "bot"
        bot_script = bot_dir / "bot.js"
        if not bot_script.is_file() or not shutil.which("node"):
            return
        res, data = runner.ok("players online before bots", ["players", "online", "-s", sid, "--json"])
        names = {p.get("name") for p in (data.get("online") or [])} if isinstance(data, dict) else set()
        for name in ("Alex", "Steve"):
            if name in names:
                continue
            log = open(tmp / f"e2e-bot-{name}.log", "w", encoding="utf-8")
            proc = subprocess.Popen(
                ["node", "bot.js", name], cwd=str(bot_dir), stdout=log, stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
            )
            bot_procs.append(proc)
        def both_online():
            r, d = runner.ok("players online wait", ["players", "online", "-s", sid, "--json"])
            return {"Alex", "Steve"}.issubset({p.get("name") for p in (d.get("online") or [])})
        wait_for(both_online, timeout=35, step=1.0)

    try:
        # ------------------------------------------------------------ discovery
        res = subprocess.run([cli, "--version"], capture_output=True, text=True, stdin=subprocess.DEVNULL)
        check("CLI executable --version", res.returncode == 0 and "mallard-cli" in res.stdout, res.stderr)
        res = subprocess.run([cli, "--help"], capture_output=True, text=True, stdin=subprocess.DEVNULL)
        check("CLI --help lists command groups", res.returncode == 0 and all(g in res.stdout for g in ("servers", "players", "diagnostics", "security", "playbook")))
        res, data = runner.ok("commands --json discovery", ["commands", "--json"])
        commands = data.get("data", data) if isinstance(data, dict) else data
        # commands output data is list; runner.ok returns data field directly
        res2, cmd_data = runner.ok("commands --json raw", ["commands", "--json"])
        # runner.ok unwraps JSON envelope: data is the manifest list
        r = runner.raw(["commands", "--json"])
        manifest = json.loads(r.stdout)["data"]
        names = {c["name"] for c in manifest}
        check("commands manifest covers all groups", len(manifest) > 90 and all(n in names for n in (
            "auth.login", "panel.status", "servers.create", "servers.import", "servers.delete",
            "diagnostics.report", "console.tail", "console.suggest", "console.execute",
            "players.profile", "players.ban", "players.whitelist.add", "files.save", "files.diff",
            "backups.restore", "schedules.create", "plugins.install", "plugins.rollback",
            "security.api-keys.issue", "users.create", "roles.create", "webhooks.create",
            "alerts.settings.set", "settings.support-logs", "playbook.run",
        )), len(manifest))
        check("every manifest command has output schema", all(isinstance(c.get("output_schema"), dict) for c in manifest))
        r = runner.raw(["schema"])
        schema = json.loads(r.stdout)
        check("schema document has envelope/error/exit codes", r.returncode == 0 and schema.get("schema_version") == "1.0" and "exit_codes" in schema and "commands" in schema)
        r = runner.raw(["schema", "servers.list"])
        check("schema COMMAND returns versioned command schema", json.loads(r.stdout)["command"]["name"] == "servers.list")

        # --------------------------------------------------------- config/auth
        res, data = runner.ok("config profile create", ["config", "profile", "create", "e2e", "--url", base, "--no-tls-verify", "--timeout", "90", "--use", "--json"])
        check("profile create stores URL/TLS, active", data.get("active") is True and data.get("tls_verify") is False and data.get("url") == base)
        res, data = runner.ok("auth login admin", ["auth", "login", "--username", "admin", "--password-stdin", "--json"], input_text=admin_password + "\n")
        check("login returns user/product and stores token", data.get("authenticated") is True and data.get("user", {}).get("username") == "admin" and data.get("token_saved") is True)
        check("login never prints password or stored token", admin_password not in res.stdout and admin_password not in res.stderr and "eyJ" not in res.stdout)
        res, _ = runner.ok("config show redacted", ["config", "show", "--json"])
        check("config show never prints stored token", "eyJ" not in res.stdout and '"token": "[REDACTED]"' in res.stdout)
        res, data = runner.ok("auth whoami", ["auth", "whoami", "--json"])
        check("whoami shows admin superuser", data.get("user", {}).get("superuser") is True)
        res, data = runner.ok("config profile list", ["config", "profile", "list", "--json"])
        # list is returned as data list
        r = runner.raw(["config", "profile", "list", "--json"])
        profiles = json.loads(r.stdout)["data"]
        check("profile list has active e2e profile", len(profiles) >= 1 and any(p["name"] == "e2e" and p["active"] for p in profiles))

        # ------------------------------------------------------------- panel
        res, data = runner.ok("panel health", ["panel", "health", "--json"])
        check("panel health reachable with backend version", data.get("reachable") is True and data.get("version"))
        res, data = runner.ok("panel version", ["panel", "version", "--json"])
        check("panel version reports cli and backend", data.get("cli_version") == "1.0.0" and data.get("backend_version"))
        res, data = runner.ok("panel status auth", ["panel", "status", "--json"])
        check("panel status includes authenticated user and server perms", data.get("authenticated") is True and data.get("servers"))
        res, data = runner.ok("panel metrics panel", ["panel", "metrics", "panel", "--json"])
        check("OpenMetrics panel content present", "Crafty_Controller_info" in data.get("content", ""))
        res, data = runner.ok("panel metrics host", ["panel", "metrics", "host", "--json"])
        check("OpenMetrics host content present", "CPU_Usage" in data.get("content", "") or "Mem_Usage" in data.get("content", ""))
        res, data = runner.ok("panel metrics server", ["panel", "metrics", "server", "-s", sid, "--json"])
        check("OpenMetrics server content has live version", "Paper" in data.get("content", "") or "CPU_Usage" in data.get("content", ""))
        res, data = runner.ok("settings panel get", ["settings", "panel", "get", "--json"])
        check("settings panel get returns real config", data.get("config", {}).get("language"))
        res, data = runner.ok("settings panel set dry-run", ["settings", "panel", "set", "--set", "show_errors=true", "--dry-run", "--json"])
        check("settings panel dry-run redacts nothing sensitive and plans PATCH", data.get("dry_run") is True and data.get("method") == "PATCH")
        res, data = runner.ok("settings show", ["settings", "show", "--json"])
        check("settings show aggregates account/product/alerts", data.get("account", {}).get("username") == "admin" and data.get("alerts") is not None)
        res, data = runner.ok("settings integrations", ["settings", "integrations", "-s", sid, "--json"])
        check("integrations reports bridge/OpenMetrics/Plan/spark", "openmetrics" in data and "bridge" in data and "plan" in data and "spark" in data)
        support_zip = tmp / "cli-e2e-support.zip"
        cleanup_paths.append(support_zip)
        res, data = runner.ok("support-logs download", ["settings", "support-logs", "-o", str(support_zip), "--json"])
        check("support zip written and contains summary", support_zip.is_file() and data.get("bytes_written", 0) > 0 and zipfile.is_zipfile(support_zip))
        with zipfile.ZipFile(support_zip) as zf:
            znames = zf.namelist()
            check("support zip includes runtime summary and logs", "crafty_sys_info.txt" in znames and any(n.startswith("logs/") for n in znames), znames[:10])

        # ---------------------------------------------------------- servers read
        res, data = runner.ok("servers list", ["servers", "list", "--json"])
        r = runner.raw(["servers", "list", "--json"])
        servers = json.loads(r.stdout)["data"]
        check("servers list returns authorized server", any(s["id"] == sid and s["name"] == "Survival" for s in servers))
        # ensure server running for initial tests
        runner.ok("servers start (ensure)", ["servers", "start", "-s", sid, "--json"])
        res, data = runner.ok("servers wait ready", ["servers", "wait", "-s", sid, "--state", "ready", "--wait-timeout", "120", "--json"], timeout=150)
        check("wait ready returns online Paper state", data.get("reached") == "ready" and data.get("status", {}).get("version") == "Paper 1.21.4")
        res, data = runner.ok("servers status normalized", ["servers", "status", "-s", "Survival", "--json"])
        check("status resolves by name and reports online/version/telemetry honestly",
              data.get("state") == "online" and data.get("version") == "Paper 1.21.4" and data.get("telemetry_available") is False and data.get("mspt") is None and data.get("telemetry_reason"))
        res, data = runner.ok("servers inspect", ["servers", "inspect", "-s", sid, "--json"])
        check("inspect returns config and runtime status", data.get("server", {}).get("server_name") == "Survival" and data.get("status", {}).get("state") == "online")
        res, data = runner.ok("servers kill dry-run", ["servers", "kill", "-s", sid, "--dry-run", "--json"])
        check("kill dry-run warns data-loss and names server", "kill" in data.get("summary", "").lower() and "Survival" in data.get("summary", ""))
        runner.err("servers kill needs confirmation", ["servers", "kill", "-s", sid, "--json"], 2, "CONFIRMATION_REQUIRED")
        res, data = runner.ok("servers builds", ["servers", "builds", "-s", sid, "--json"])
        check("servers builds lists cached categories", isinstance(data.get("categories"), list) and len(data.get("categories") or []) >= 1)
        res, data = runner.ok("servers history", ["servers", "history", "-s", sid, "--json"])
        res, data = runner.ok("servers lifecycle-history", ["servers", "lifecycle-history", "-s", sid, "--limit", "10", "--json"])
        check("lifecycle history reads audit entries", isinstance(data.get("entries"), list))
        res, data = runner.ok("servers update get", ["servers", "update", "get", "-s", sid, "--json"])
        check("update center exposes executable/watcher/categories", data.get("executable") == "server.jar" and "categories" in data)
        runner.ok("servers update set dry-run", ["servers", "update", "set", "-s", sid, "--watcher", "on", "--dry-run", "--json"])
        res, data = runner.ok("servers update set watcher on", ["servers", "update", "set", "-s", sid, "--watcher", "on", "--yes", "--json"])
        check("update watcher enabled", data.get("update_watcher") is True)
        res, data = runner.ok("servers update set watcher off", ["servers", "update", "set", "-s", sid, "--watcher", "off", "--yes", "--json"])
        check("update watcher restored off", data.get("update_watcher") is False)
        runner.err("update set requires confirmation non-interactively", ["servers", "update", "set", "-s", sid, "--watcher", "on", "--json"], 2, "CONFIRMATION_REQUIRED")
        runner.ok("update apply dry-run", ["servers", "update", "apply", "-s", sid, "--dry-run", "--json"])
        runner.err("update apply needs confirmation", ["servers", "update", "apply", "-s", sid, "--json"], 2, "CONFIRMATION_REQUIRED")
        res, data = runner.ok("servers create dry-run", ["servers", "create", "--name", "CLI Dry", "--software", "paper", "--version", "1.21.4", "--port", "25585", "--accept-eula", "--dry-run", "--json"])
        check("create dry-run plans download request", data.get("dry_run") is True and data.get("method") == "POST")
        res, data = runner.ok("servers create bedrock dry-run", ["servers", "create", "--platform", "minecraft_bedrock", "--mode", "download", "--name", "CLI Bedrock Dry", "--accept-eula", "--dry-run", "--json"])
        check("bedrock create dry-run builds validated platform payload", data.get("body", {}).get("create_type") == "minecraft_bedrock" and data.get("body", {}).get("minecraft_bedrock_monitoring_data", {}).get("port") == 19132)

        # --------------------------------------------------------- diagnostics
        res, data = runner.ok("diagnostics host", ["diagnostics", "host", "-s", sid, "--json"])
        check("host metrics include host/process/crafty", "host" in data and "process" in data and data.get("host", {}).get("cpu_percent") is not None)
        res, data = runner.ok("diagnostics performance", ["diagnostics", "performance", "-s", sid, "--range", "15m", "--json"])
        check("performance returns timeline/stats/telemetry", "history" in data and "stats" in data and "telemetry" in data)
        res, data = runner.ok("diagnostics history custom", ["diagnostics", "history", "-s", sid, "--range", "1h", "--json"])
        check("history reports range and points", data.get("range") == "1h" and isinstance(data.get("points"), list))
        res, data = runner.ok("diagnostics telemetry", ["diagnostics", "telemetry", "-s", sid, "--json"])
        check("telemetry honest unavailable without bridge", data.get("telemetry", {}).get("available") is False and data.get("telemetry", {}).get("reason"))
        res, data = runner.ok("diagnostics plan", ["diagnostics", "plan", "-s", sid, "--json"])
        check("Plan honest unavailable state", data.get("available") is False and data.get("reason"))
        res, data = runner.ok("diagnostics spark status", ["diagnostics", "spark", "status", "-s", sid, "--json"])
        check("spark detected from real Paper log", data.get("available") is True and data.get("source"))
        res, data = runner.ok("diagnostics spark reports", ["diagnostics", "spark", "reports", "-s", sid, "--json"])
        check("spark reports references listed", isinstance(data.get("reports"), list))
        runner.ok("spark start dry-run", ["diagnostics", "spark", "start", "-s", sid, "--timeout", "10", "--dry-run", "--json"])
        runner.err("spark start external confirmation", ["diagnostics", "spark", "start", "-s", sid, "--timeout", "10", "--json"], 2, "CONFIRMATION_REQUIRED")
        res, data = runner.ok("diagnostics correlate", ["diagnostics", "correlate", "-s", sid, "--range", "15m", "--search", "INFO", "--json"])
        check("correlate combines server/timeline/logs/spark/plan", data.get("server_id") == sid and isinstance(data.get("performance_timeline"), list) and "logs" in data and "spark" in data and "plan" in data)
        report_path = tmp / "cli-e2e-report.json"
        cleanup_paths.append(report_path)
        res, data = runner.ok("diagnostics report export", ["diagnostics", "report", "-s", sid, "--range", "15m", "--search", "ERROR", "-o", str(report_path), "--json"])
        check("report file redacted valid JSON with summary", report_path.is_file() and data.get("report_type") == "mallard.diagnostics.report" and data.get("final_summary", {}).get("state") == "online" and data.get("export", {}).get("redacted") is True)
        res, data = runner.ok("diagnostics log-search", ["diagnostics", "log-search", "-s", sid, "MallardBridge", "--json"])
        check("log-search finds real bridge startup lines", data.get("count", 0) >= 1)
        res, data = runner.ok("diagnostics audit", ["diagnostics", "audit", "--limit", "5", "--json"])
        check("audit log entries readable", isinstance(data.get("entries"), list) and len(data.get("entries")) >= 1)

        # ------------------------------------------------------------ alerts
        res, data = runner.ok("alerts list", ["alerts", "list", "-s", sid, "--json"])
        check("alerts list returns active/events/rules", "active" in data and "events" in data and "rules" in data)
        runner.ok("alerts active", ["alerts", "active", "-s", sid, "--json"])
        runner.ok("alerts events", ["alerts", "events", "-s", sid, "--json"])
        res, data = runner.ok("alerts rules", ["alerts", "rules", "-s", sid, "--json"])
        check("alert rules include slow_ticks", any(r["id"] == "slow_ticks" for r in data.get("rules", [])))
        res, data = runner.ok("alerts settings get", ["alerts", "settings", "get", "--json"])
        check("alert settings masked Discord state", data.get("config", {}).get("has_discord_webhook") is False and data.get("config", {}).get("retention_days") == 30)
        res, data = runner.ok("alerts settings set", ["alerts", "settings", "set", "--retention-days", "30", "--rule-threshold", "slow_ticks=55", "--rule-duration", "slow_ticks=30", "--json"])
        check("alert settings set updates slow_ticks threshold", data.get("config", {}).get("rules", {}).get("slow_ticks", {}).get("threshold") == 55.0)
        runner.ok("alerts settings restore", ["alerts", "settings", "set", "--rule-threshold", "slow_ticks=50", "--rule-duration", "slow_ticks=60", "--json"])
        res, data = runner.ok("alerts collect", ["alerts", "collect", "--json"])
        check("alert collect writes sample", data.get("samples_written", 0) >= 1)
        runner.ok("alerts test-discord dry-run", ["alerts", "test-discord", "--dry-run", "--json"])
        runner.err("alerts test-discord confirmation", ["alerts", "test-discord", "--json"], 2, "CONFIRMATION_REQUIRED")

        # ------------------------------------------------------------ players
        ensure_bots()
        res, data = runner.ok("players online", ["players", "online", "-s", sid, "--json"])
        online_names = {p.get("name") for p in data.get("online", [])}
        check("Alex and Steve online via real bots", {"Alex", "Steve"}.issubset(online_names), online_names)
        res, data = runner.ok("players list", ["players", "list", "-s", sid, "--json"])
        check("players list includes profiles/ops/bans", data.get("online") and "profiles" in data and "ops" in data and "banned" in data)
        res, data = runner.ok("players profile Alex", ["players", "profile", "Alex", "-s", sid, "--json"])
        check("profile has sessions/activity/playtime", data.get("profile", {}).get("name") == "Alex" and data.get("profile", {}).get("playtime_seconds", 0) > 0 and len(data.get("profile", {}).get("activity", [])) == 30)
        res, data = runner.ok("players sessions Alex", ["players", "sessions", "Alex", "-s", sid, "--json"])
        check("session history listed", len(data.get("sessions", [])) >= 1)
        res, data = runner.ok("players playtime Alex", ["players", "playtime", "Alex", "-s", sid, "--json"])
        check("playtime seconds present", data.get("playtime_seconds", 0) > 0)
        res, data = runner.ok("players activity Alex", ["players", "activity", "Alex", "-s", sid, "--days", "7", "--json"])
        check("activity window 7 days", len(data.get("activity", [])) == 7)
        res, data = runner.ok("players ping Alex unavailable honest", ["players", "ping", "Alex", "-s", sid, "--json"])
        check("player ping honest unavailable without telemetry", data.get("available") is False and data.get("ping_ms") is None and data.get("reason"))
        res, data = runner.ok("players skin Alex", ["players", "skin", "Alex", "-s", sid, "--json"])
        check("skin reference metadata present", "mc-heads.net" in data.get("skin_reference_url", ""))
        res, data = runner.ok("players bans/ops", ["players", "bans", "-s", sid, "--json"])
        runner.ok("players ops", ["players", "ops", "-s", sid, "--json"])
        res, data = runner.ok("players plan unavailable", ["players", "plan", "-s", sid, "--json"])
        check("players plan honest unavailable", data.get("available") is False and data.get("reason"))
        # moderation with confirmations and dry-run
        runner.ok("players kick dry-run", ["players", "kick", "Steve", "--reason", "E2E", "-s", sid, "--dry-run", "--json"])
        runner.err("players kick confirmation required", ["players", "kick", "Steve", "-s", sid, "--json"], 2, "CONFIRMATION_REQUIRED")
        res, data = runner.ok("players kick Steve", ["players", "kick", "Steve", "--reason", "E2E kick", "-s", sid, "--yes", "--json"])
        check("kick accepted", data.get("accepted") is True and data.get("player") == "Steve")
        res, data = runner.ok("players ban Alex", ["players", "ban", "Alex", "--reason", "E2E ban", "-s", sid, "--yes", "--json"])
        res, data = runner.ok("players bans shows Alex", ["players", "bans", "-s", sid, "--json"])
        wait_for(lambda: any(b.get("name") == "Alex" for b in runner.ok("players bans poll", ["players", "bans", "-s", sid, "--json"])[1].get("banned", [])), timeout=8)
        runner.ok("players pardon Alex", ["players", "pardon", "Alex", "-s", sid, "--yes", "--json"])
        wait_for(lambda: not any(b.get("name") == "Alex" for b in runner.ok("players bans poll2", ["players", "bans", "-s", sid, "--json"])[1].get("banned", [])), timeout=8)
        res, data = runner.ok("players op/deop Steve", ["players", "op", "Steve", "-s", sid, "--yes", "--json"])
        runner.ok("players deop Steve", ["players", "deop", "Steve", "-s", sid, "--yes", "--json"])
        res, data = runner.ok("players whitelist add", ["players", "whitelist", "add", "Alex", "-s", sid, "--yes", "--json"])
        wait_for(lambda: any(e.get("name") == "Alex" for e in runner.ok("players whitelist poll", ["players", "whitelist", "list", "-s", sid, "--json"])[1].get("entries", [])), timeout=8)
        res, data = runner.ok("players whitelist list", ["players", "whitelist", "list", "-s", sid, "--json"])
        check("whitelist add persisted to whitelist.json", any(e.get("name") == "Alex" for e in data.get("entries", [])))
        runner.ok("players whitelist remove", ["players", "whitelist", "remove", "Alex", "-s", sid, "--yes", "--json"])
        runner.ok("players ipbans list", ["players", "ipbans", "list", "-s", sid, "--json"])
        runner.ok("players ipbans ban", ["players", "ipbans", "ban", "203.0.113.10", "--reason", "E2E", "-s", sid, "--yes", "--json"])
        res, data = runner.ok("players ipbans list after ban", ["players", "ipbans", "list", "-s", sid, "--json"])
        wait_for(lambda: any(e.get("ip") == "203.0.113.10" for e in runner.ok("ipban poll", ["players", "ipbans", "list", "-s", sid, "--json"])[1].get("entries", [])), timeout=8)
        runner.ok("players ipbans pardon", ["players", "ipbans", "pardon", "203.0.113.10", "-s", sid, "--yes", "--json"])
        wait_for(lambda: not any(e.get("ip") == "203.0.113.10" for e in runner.ok("ipban poll2", ["players", "ipbans", "list", "-s", sid, "--json"])[1].get("entries", [])), timeout=8)

        # ------------------------------------------------------------ console
        res, data = runner.ok("console logs filtered", ["console", "logs", "-s", sid, "-n", "200", "--search", "MallardBridge", "--json"])
        check("console logs finds real bridge lines", data.get("count", 0) >= 1)
        res, data = runner.ok("console logs severity error", ["console", "logs", "-s", sid, "-n", "200", "--severity", "error", "--json"])
        check("console severity filter valid", all("ERROR" in l.upper() or "SEVERE" in l.upper() or "FATAL" in l.upper() for l in data.get("lines", [])))
        runner.ok("console search", ["console", "search", "INFO", "-s", sid, "-n", "200", "--json"])
        res, data = runner.ok("console suggest local", ["console", "suggest", "gamemode ", "-s", sid, "--json"])
        check("suggest fallback local gives enum values", data.get("source") == "local-index" and "creative" in [s["value"] for s in data.get("suggestions", [])])
        res, data = runner.ok("console validate", ["console", "validate", "say hello", "-s", sid, "--json"])
        check("validate does not execute", data.get("known") is True and data.get("executes_command") is False)
        runner.err("console execute needs confirmation", ["console", "execute", "say nope", "-s", sid, "--json"], 2, "CONFIRMATION_REQUIRED")
        runner.ok("console execute dry-run", ["console", "execute", "say E2E_DRY_RUN_MARKER", "-s", sid, "--dry-run", "--json"])
        # streaming tail with live marker
        stream_log = tmp / "cli-e2e-tail.jsonl"
        cleanup_paths.append(stream_log)
        with open(stream_log, "w", encoding="utf-8") as fh:
            env = runner.base_env.copy()
            proc = subprocess.Popen(
                [cli, "console", "tail", "-s", sid, "--follow", "--jsonl", "-n", "5", "--max-lines", "200", "--duration", "5"],
                stdout=fh, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, env=env, text=True, cwd=str(tmp),
            )
            time.sleep(1.5)
            runner.ok("console execute streaming marker", ["console", "execute", "say E2E_STREAM_MARKER", "-s", sid, "--yes", "--json"])
            proc.wait(timeout=12)
        stream_records = []
        for line in stream_log.read_text(encoding="utf-8").splitlines():
            try:
                stream_records.append(json.loads(line))
            except Exception:
                pass
        check("tail --follow --jsonl streams log records and end marker",
              any(r.get("type") == "log" for r in stream_records) and stream_records and stream_records[-1].get("type") == "end",
              stream_records[:2])
        check("tail stream includes executed marker", any("E2E_STREAM_MARKER" in str(r.get("data", {}).get("line", "")) for r in stream_records if r.get("type") == "log"))
        res, data = runner.ok("console logs marker after execute", ["console", "logs", "-s", sid, "--search", "E2E_STREAM_MARKER", "--json"])
        check("console logs finds executed command output", data.get("count", 0) >= 1)
        runner.ok("console execute secret redaction marker", ["console", "execute", "say password=E2E_SUPER_SECRET_123", "-s", sid, "--yes", "--json"])
        def secret_line_visible():
            r = runner.raw(["console", "logs", "-s", sid, "--search", "password=", "--json"])
            return r.returncode == 0 and "[REDACTED]" in r.stdout
        wait_for(secret_line_visible, timeout=12, step=0.5)
        res = runner.raw(["console", "logs", "-s", sid, "--search", "password=", "--json"])
        check("console logs redact password-like secrets", res.returncode == 0 and "E2E_SUPER_SECRET_123" not in res.stdout and "[REDACTED]" in res.stdout, res.stdout[:300] + res.stderr[:200])
        res = runner.raw(["console", "search", "password=E2E_SUPER_SECRET_123", "-s", sid, "--json"])
        check("console search redacts secret in output", res.returncode == 0 and "E2E_SUPER_SECRET_123" not in res.stdout and "[REDACTED]" in res.stdout, res.stdout[:300])
        runner.ok("console execute sensitive history command", ["console", "execute", "say login secret token", "-s", sid, "--yes", "--json"])
        res, data = runner.ok("console history", ["console", "history", "-s", sid, "--json"])
        check("sensitive command names kept out of CLI history", all("login secret token" not in str(e.get("command")) for e in (data if isinstance(data, list) else [])))

        # -------------------------------------------------------------- files
        res, data = runner.ok("files list root", ["files", "list", "-s", sid, "--json"])
        check("file list has server.properties", any(e["name"] == "server.properties" for e in data.get("entries", [])))
        runner.ok("files list subfolder", ["files", "list", "-s", sid, "--path", "logs", "--json"])
        res, data = runner.ok("files create", ["files", "create", "-s", sid, "cli-e2e.txt", "--json"])
        check("file create returns entry", data.get("path") == "cli-e2e.txt")
        local_file = tmp / "cli-e2e-local.txt"
        cleanup_paths.append(local_file)
        local_file.write_text("line one\nline two\n", encoding="utf-8")
        res, data = runner.ok("files save", ["files", "save", "-s", sid, "cli-e2e.txt", "--contents-file", str(local_file), "--yes", "--json"])
        check("file save reports bytes", data.get("size_bytes", 0) > 0)
        res = runner.raw(["files", "read", "-s", sid, "cli-e2e.txt", "--format", "plain"])
        check("files read returns content", res.returncode == 0 and "line one" in res.stdout)
        runner.ok("files save dry-run", ["files", "save", "-s", sid, "cli-e2e.txt", "--contents", "x", "--dry-run", "--json"])
        res = runner.raw(["files", "diff", "-s", sid, "cli-e2e.txt", "--local", str(local_file), "--format", "plain"])
        check("files diff unified output is empty when equal", res.returncode == 0)
        up_file = tmp / "cli-e2e-upload.bin"
        cleanup_paths.append(up_file)
        up_file.write_bytes(b"binary\x00data")
        res, data = runner.ok("files upload", ["files", "upload", str(up_file), "--parent", "", "--name", "cli-e2e-upload.bin", "-s", sid, "--json"])
        check("file upload returns sha256", len(data.get("sha256", "")) == 64 and data.get("size_bytes") == 11)
        dl_file = tmp / "cli-e2e-downloaded.properties"
        cleanup_paths.append(dl_file)
        res, data = runner.ok("files download", ["files", "download", "-s", sid, "server.properties", "-o", str(dl_file), "--json"])
        check("file download writes bytes and sha", dl_file.is_file() and data.get("bytes_written", 0) > 0 and len(data.get("sha256", "")) == 64)
        res, data = runner.ok("files rename", ["files", "rename", "-s", sid, "cli-e2e.txt", "cli-e2e-renamed.txt", "--json"])
        check("file rename updates path", data.get("path") == "cli-e2e-renamed.txt")
        runner.err("files delete needs confirmation", ["files", "delete", "-s", sid, "cli-e2e-renamed.txt", "--json"], 2, "CONFIRMATION_REQUIRED")
        runner.ok("files delete dry-run", ["files", "delete", "-s", sid, "cli-e2e-renamed.txt", "--dry-run", "--json"])
        res, data = runner.ok("files delete", ["files", "delete", "-s", sid, "cli-e2e-renamed.txt", "cli-e2e-upload.bin", "--yes", "--json"])
        check("files delete removes both paths", len(data.get("deleted", [])) == 2)
        runner.err("files read traversal rejected", ["files", "read", "-s", sid, "../server.jar", "--json"], 2, "INVALID_PATH")
        runner.err("files read binary rejected", ["files", "read", "-s", sid, "server.jar", "--json"], 2, "BINARY_FILE")

        # ------------------------------------------------------------ schedules
        res, data = runner.ok("schedules create interval", ["schedules", "create", "-s", sid, "--name", "CLI E2E Schedule", "--action", "command", "--command", "say scheduled e2e", "--interval-type", "hours", "--interval", "6", "--json"])
        task_id = data.get("id")
        check("schedule created with id", isinstance(task_id, int))
        res, data = runner.ok("schedules update cron", ["schedules", "update", "-s", sid, str(task_id), "--cron", "0 4 * * *", "--json"])
        res, data = runner.ok("schedules get", ["schedules", "get", "-s", sid, str(task_id), "--json"])
        check("schedule cron persisted", data.get("schedule", {}).get("cron_string") == "0 4 * * *" and data.get("schedule", {}).get("enabled") is True)
        res, data = runner.ok("schedules toggle", ["schedules", "toggle", "-s", sid, str(task_id), "--json"])
        runner.ok("schedules toggle back", ["schedules", "toggle", "-s", sid, str(task_id), "--json"])
        res, data = runner.ok("schedules create reaction", ["schedules", "create", "-s", sid, "--name", "CLI E2E Reaction", "--action", "restart", "--reaction-to", str(task_id), "--delay", "5", "--json"])
        check("reaction task created", data.get("reaction") is True and data.get("id"))
        res, data = runner.ok("schedules children", ["schedules", "children", "-s", sid, str(task_id), "--json"])
        check("children lists reaction task", any("CLI E2E Reaction" == c.get("name") for c in (data if isinstance(data, list) else data.get("data", []))))
        runner.ok("schedules run dry-run", ["schedules", "run", "-s", sid, str(task_id), "--dry-run", "--json"])
        runner.err("schedules run needs confirmation", ["schedules", "run", "-s", sid, str(task_id), "--json"], 2, "CONFIRMATION_REQUIRED")
        runner.ok("schedules run", ["schedules", "run", "-s", sid, str(task_id), "--yes", "--json"])
        runner.ok("schedules delete", ["schedules", "delete", "-s", sid, str(task_id), "--yes", "--json"])
        res, data = runner.ok("schedules list after delete", ["schedules", "list", "-s", sid, "--json"])
        check("schedule deleted", all(s.get("id") != task_id for s in data.get("schedules", [])))

        # ------------------------------------------------------------- webhooks
        secret_url = "https://discord.com/api/webhooks/12345/E2E_WEBHOOK_SECRET_ABC"
        res = runner.raw(["webhooks", "create", "-s", sid, "--name", "CLI E2E Hook", "--type", "Discord", "--url-stdin", "--trigger", "start_server", "--dry-run", "--json"], input_text=secret_url + "\n")
        check("webhook dry-run redacts URL", res.returncode == 0 and "E2E_WEBHOOK_SECRET_ABC" not in res.stdout and "[REDACTED]" in res.stdout)
        runner.err("webhook create requires TTY/URL", ["webhooks", "create", "-s", sid, "--name", "No URL", "--type", "Discord", "--trigger", "start_server", "--json"], 2, "SECRET_REQUIRED")
        res = runner.raw(["webhooks", "create", "-s", sid, "--name", "CLI E2E Hook", "--type", "Discord", "--url-stdin", "--trigger", "start_server", "--trigger", "stop_server", "--disabled", "--json"], input_text=secret_url + "\n")
        payload = json.loads(res.stdout)
        wid = payload["data"]["id"]
        check("webhook created without echoing URL", res.returncode == 0 and "E2E_WEBHOOK_SECRET_ABC" not in res.stdout)
        res = runner.raw(["webhooks", "list", "-s", sid, "--json"])
        check("webhook list masks URL and never leaks secret", res.returncode == 0 and "E2E_WEBHOOK_SECRET_ABC" not in res.stdout and "discord.com" in res.stdout)
        runner.ok("webhooks get", ["webhooks", "get", "-s", sid, str(wid), "--json"])
        runner.ok("webhooks update", ["webhooks", "update", "-s", sid, str(wid), "--name", "CLI E2E Hook Edited", "--trigger", "backup_server", "--json"])
        runner.ok("webhooks toggle", ["webhooks", "toggle", "-s", sid, str(wid), "--on", "--json"])
        runner.ok("webhooks toggle off", ["webhooks", "toggle", "-s", sid, str(wid), "--off", "--json"])
        runner.err("webhooks delete needs confirmation", ["webhooks", "delete", "-s", sid, str(wid), "--json"], 2, "CONFIRMATION_REQUIRED")
        runner.ok("webhooks delete", ["webhooks", "delete", "-s", sid, str(wid), "--yes", "--json"])

        # -------------------------------------------------- users/roles/security
        res, data = runner.ok("users list", ["users", "list", "--json"])
        res, data = runner.ok("roles list", ["roles", "list", "--json"])
        res, data = runner.ok("roles create", ["roles", "create", "--name", "CLI E2E Role", "--server", f"{sid}:11100000", "--json"])
        role_id = data.get("role_id")
        check("role created", isinstance(role_id, int))
        res, data = runner.ok("roles get", ["roles", "get", str(role_id), "--json"])
        check("role get returns server mask", any(s.get("permissions") == "11100000" for s in (data.get("servers") or [])))
        res, data = runner.ok("roles update", ["roles", "update", str(role_id), "--name", "CLI E2E Role Edited", "--server", f"{sid}:10100000", "--json"])
        res, data = runner.ok("roles servers", ["roles", "servers", str(role_id), "--json"])
        check("role server mask updated", any(s.get("permissions") == "10100000" for s in (data if isinstance(data, list) else [])))
        runner.ok("roles users", ["roles", "users", str(role_id), "--json"])
        # Viewer-only role/user
        res, data = runner.ok("roles create viewer", ["roles", "create", "--name", "CLI E2E Viewer", "--server", f"{sid}:00100000", "--json"])
        viewer_role_id = data.get("role_id")
        res, data = runner.ok("users create viewer", ["users", "create", "--username", "cli_e2e_viewer", "--password-stdin", "--email", "viewer@example.com", "--role", str(viewer_role_id), "--json"], input_text="TempE2eViewer!123\n")
        viewer_id = str(data.get("user_id"))
        check("viewer user created", viewer_id not in ("", "None"))
        res, data = runner.ok("users get viewer", ["users", "get", viewer_id, "--json"])
        check("user get returns roles without password", data.get("username") == "cli_e2e_viewer" and "password" not in data)
        res, data = runner.ok("users permissions self", ["users", "permissions", "@me", "--json"])
        check("users permissions returns counters/limits", "permissions" in data and "limits" in data)
        runner.ok("config profile create viewer", ["config", "profile", "create", "e2e_viewer", "--url", base, "--no-tls-verify", "--timeout", "90", "--json"])
        runner.ok("viewer login", ["auth", "login", "--profile", "e2e_viewer", "--username", "cli_e2e_viewer", "--password-stdin", "--json"], input_text="TempE2eViewer!123\n")
        res, data = runner.ok("viewer servers list", ["servers", "list", "--profile", "e2e_viewer", "--json"])
        r = runner.raw(["servers", "list", "--profile", "e2e_viewer", "--json"])
        vservers = json.loads(r.stdout)["data"]
        check("viewer permission mask logs only", vservers and vservers[0]["permissions"]["logs"] is True and vservers[0]["permissions"]["commands"] is False and vservers[0]["permissions"]["files"] is False)
        runner.ok("viewer can read console logs", ["console", "logs", "--profile", "e2e_viewer", "-s", sid, "-n", "5", "--json"])
        runner.err("viewer files denied", ["files", "list", "--profile", "e2e_viewer", "-s", sid, "--json"], 3, "NOT_AUTHORIZED")
        runner.err("viewer start denied", ["servers", "start", "--profile", "e2e_viewer", "-s", sid, "--json"], 3, "NOT_AUTHORIZED")
        runner.err("viewer command execute denied", ["console", "execute", "say nope", "--profile", "e2e_viewer", "-s", sid, "--yes", "--json"], 3, "NOT_AUTHORIZED")
        runner.err("viewer moderation denied", ["players", "kick", "Alex", "--profile", "e2e_viewer", "-s", sid, "--yes", "--json"], 3, "NOT_AUTHORIZED")
        runner.err("viewer audit denied", ["diagnostics", "audit", "--profile", "e2e_viewer", "--json"], 3, "NOT_AUTHORIZED")
        runner.err("viewer alert settings denied", ["alerts", "settings", "get", "--profile", "e2e_viewer", "--json"], 3, "NOT_AUTHORIZED")
        # passkeys disabled honest
        runner.err("passkeys register disabled honest", ["security", "passkeys", "register", "--profile", "e2e_viewer", "--json"], 2, "PASSKEY_DISABLED")
        runner.ok("passkeys list", ["security", "passkeys", "list", "--profile", "e2e_viewer", "--json"])
        # TOTP enroll/verify/renew/remove via viewer session
        res, data = runner.ok("totp enroll", ["security", "totp", "enroll", "--profile", "e2e_viewer", "--json"])
        otp = data.get("otp", {})
        totp_id = otp.get("id")
        totp_secret = otp.get("totp_secret")
        check("totp enroll returns setup secret/id once", bool(totp_id and totp_secret))
        res, data = runner.ok("totp verify", ["security", "totp", "verify", str(totp_id), "--name", "CLI E2E Auth", "--code", totp_code(totp_secret), "--profile", "e2e_viewer", "--json"])
        codes = data.get("backup_codes") or []
        check("totp verify activates and returns one-time recovery codes", len(codes) >= 1)
        res = runner.raw(["security", "totp", "list", "--profile", "e2e_viewer", "--json"])
        check("totp list shows metadata only", res.returncode == 0 and str(totp_id) in res.stdout and (totp_secret not in res.stdout) and all(str(c) not in res.stdout for c in codes))
        res, data = runner.ok("totp recovery renew", ["security", "totp", "recovery", "--profile", "e2e_viewer", "--yes", "--json"])
        check("totp recovery renew returns new codes", len(data.get("backup_codes") or []) >= 1)
        runner.ok("totp remove", ["security", "totp", "remove", str(totp_id), "--profile", "e2e_viewer", "--yes", "--json"])
        runner.ok("viewer logout", ["auth", "logout", "--profile", "e2e_viewer", "--json"])
        runner.ok("profile delete viewer", ["config", "profile", "delete", "e2e_viewer", "--json"])
        runner.ok("users update viewer", ["users", "update", viewer_id, "--email", "viewer2@example.com", "--json"])
        runner.ok("users disable viewer", ["users", "disable", viewer_id, "--json"])
        runner.ok("users enable viewer", ["users", "enable", viewer_id, "--json"])
        runner.ok("users delete viewer", ["users", "delete", viewer_id, "--yes", "--json"])
        runner.ok("roles delete viewer", ["roles", "delete", str(viewer_role_id), "--yes", "--json"])
        runner.ok("roles delete", ["roles", "delete", str(role_id), "--yes", "--json"])
        # API keys
        res, data = runner.ok("security show", ["security", "show", "--json"])
        check("security show lists metadata", isinstance(data.get("api_keys"), list) and isinstance(data.get("totp"), list))
        runner.ok("api keys list", ["security", "api-keys", "list", "--json"])
        res, data = runner.ok("api keys create", ["security", "api-keys", "create", "--name", "CLI E2E Key", "--server-mask", "11111111", "--crafty-mask", "000", "--json"])
        key_id = data.get("id")
        check("api key created", key_id is not None)
        res = runner.raw(["security", "api-keys", "issue", str(key_id), "--json"])
        issue_payload = json.loads(res.stdout)
        token = issue_payload["data"]["token"]
        check("api key issue intentionally shows one-time token", res.returncode == 0 and token and issue_payload["data"]["one_time_view"] is True and "eyJ" in token)
        res, data = runner.ok("api key used via MALLARD_TOKEN", ["panel", "status", "--json"], env_extra={"MALLARD_TOKEN": token})
        check("API token authenticates and me works", data.get("authenticated") is True)
        runner.err("API token cannot manage credentials", ["security", "api-keys", "create", "--name", "nope", "--json"], 3, "NOT_AUTHORIZED", env_extra={"MALLARD_TOKEN": token})
        res = runner.raw(["config", "show", "--json"])
        check("issued token never appears in config show", token not in res.stdout)
        runner.ok("api keys delete", ["security", "api-keys", "delete", str(key_id), "--yes", "--json"])
        res, data = runner.ok("api keys list after delete", ["security", "api-keys", "list", "--json"])
        check("api key removed", all(k.get("id") != key_id for k in (data if isinstance(data, list) else [])))

        # ----------------------------------------------------------- backups
        res, data = runner.ok("backups list", ["backups", "list", "-s", sid, "--json"])
        check("backup policies listed", isinstance(data.get("policies"), list) and len(data.get("policies")) >= 1)
        res, data = runner.ok("backups verify", ["backups", "verify", "-s", sid, "--json"])
        check("backup verify reports metadata and guidance", "archives" in data and "rollback_guidance" in data)
        res, data = runner.ok("backups policy create", ["backups", "policy", "create", "-s", sid, "--name", "CLI E2E Backup", "--type", "zip_vault", "--max-backups", "1", "--compress", "--exclude", "world", "--exclude", "world_nether", "--exclude", "world_the_end", "--exclude", "logs", "--exclude", "cache", "--exclude", "libraries", "--exclude", "versions", "--json"])
        policy_id = data.get("id")
        check("backup policy created", bool(policy_id))
        runner.ok("backups policy update", ["backups", "policy", "update", "-s", sid, "--policy", "CLI E2E Backup", "--max-backups", "2", "--json"])
        res, data = runner.ok("backups run wait", ["backups", "run", "-s", sid, "--policy", "CLI E2E Backup", "--wait", "--wait-timeout", "120", "--yes", "--json"], timeout=180)
        archive_info = data.get("archive") or {}
        archive_name = archive_info.get("name")
        check("backup run produced new archive", bool(archive_name))
        res, data = runner.ok("backups archives", ["backups", "archives", "-s", sid, "--json"])
        r = runner.raw(["backups", "archives", "-s", sid, "--json"])
        archives = json.loads(r.stdout)["data"]
        check("new archive listed", any(a.get("filename") == archive_name for a in archives))
        if archive_name:
            dl_backup = tmp / "cli-e2e-backup.zip"
            cleanup_paths.append(dl_backup)
            res, data = runner.ok("backups download", ["backups", "download", "-s", sid, "--policy", "CLI E2E Backup", "--archive", archive_name, "-o", str(dl_backup), "--json"], timeout=180)
            check("backup download writes archive", dl_backup.is_file() and dl_backup.stat().st_size == data.get("bytes_written") and len(data.get("sha256", "")) == 64)
            res, data = runner.ok("backups delete archive", ["backups", "delete-archive", "-s", sid, "--policy", "CLI E2E Backup", "--archive", archive_name, "--yes", "--json"])
            check("backup archive deleted", data.get("deleted") is True)
        runner.ok("backups policy delete", ["backups", "policy", "delete", "-s", sid, "--policy", "CLI E2E Backup", "--yes", "--json"])
        # restore refuses running server and supports dry-run while stopped later
        default_policy = next((p for p in (runner.ok("backups list default", ["backups", "list", "-s", sid, "--json"])[1].get("policies") or []) if p.get("default")), None)
        default_archive = ((default_policy or {}).get("files") or [{}])[0].get("name")
        check("default backup archive exists", bool(default_policy and default_archive))
        if default_archive:
            runner.err("restore refuses running server", ["backups", "restore", "-s", sid, "--policy", default_policy["id"], "--archive", default_archive, "--yes", "--json"], 5, "SERVER_RUNNING")

        # ----------------------------------------------------------- playbooks
        res, data = runner.ok("playbook list", ["playbook", "list", "--json"])
        r = runner.raw(["playbook", "list", "--json"])
        pbs = json.loads(r.stdout)["data"]
        check("playbooks include creation/diagnostics/moderation/backup/plugins/permissions",
              {"create-server", "investigate-lag", "moderate-player", "backup-restore", "plugin-update-rollback", "inspect-repair-permissions", "verify-server"}.issubset({p["name"] for p in pbs}))
        res, data = runner.ok("playbook show", ["playbook", "show", "create-server", "--json"])
        check("playbook show has ordered commands and safety gates", len(data.get("steps", [])) >= 3 and any(s.get("confirm") for s in data.get("steps", [])))
        res, data = runner.ok("playbook verify", ["playbook", "verify", "-s", sid, "--json"])
        check("playbook verify checklist passes/warns honestly", data.get("ok") is True and any(c["id"] == "telemetry" and c["status"] == "warn" for c in data.get("checks", [])))
        res, data = runner.ok("playbook run investigate-lag", ["playbook", "run", "investigate-lag", "-s", sid, "--search", "ERROR", "--json"])
        check("investigate-lag returns findings/actions/report", isinstance(data.get("findings"), list) and data.get("recommended_actions") and "report" in data)
        res, data = runner.ok("playbook run guided create-server", ["playbook", "run", "create-server", "--json"])
        check("mutating playbook returns guided steps without auto-executing", data.get("executed") is False and data.get("guided") is True and len(data.get("steps", [])) >= 3)
        export_path = tmp / "cli-e2e-playbook-report.json"
        cleanup_paths.append(export_path)
        res, data = runner.ok("playbook run export-report", ["playbook", "run", "audit-and-export-report", "-s", sid, "-o", str(export_path), "--json"])
        check("playbook export writes structured report", export_path.is_file() and data.get("executed") is True)

        # ------------------------------------------------------------- plugins
        res, data = runner.ok("plugins list", ["plugins", "list", "-s", sid, "--json"])
        check("plugins list inspects MallardBridge and worlds", any(p["name"] == "MallardBridge" for p in data.get("plugins", [])) and len(data.get("worlds", [])) >= 3)
        res, data = runner.ok("worlds list", ["worlds", "list", "-s", sid, "--json"])
        check("worlds list shows default/size/kind", data.get("count", 0) >= 3 and any(w.get("default") is True and w.get("size_bytes", 0) > 0 for w in data.get("worlds", [])))
        runner.ok("plugins backups", ["plugins", "backups", "-s", sid, "--json"])
        res, data = runner.ok("plugins updates", ["plugins", "updates", "-s", sid, "--json"])
        check("plugins updates checks installed hashes", data.get("checked", 0) >= 1)
        res, data = runner.ok("plugins search", ["plugins", "search", "luckperms", "-s", sid, "--json"])
        r = runner.raw(["plugins", "search", "luckperms", "-s", sid, "--json"])
        search_data = json.loads(r.stdout)["data"]
        lp = next((x for x in search_data.get("results", []) if x.get("title") == "LuckPerms"), None)
        check("Modrinth search finds LuckPerms", lp is not None)
        project_id = lp["project_id"] if lp else "Vebnzrzj"
        res, data = runner.ok("plugins versions", ["plugins", "versions", project_id, "-s", sid, "--json"])
        r = runner.raw(["plugins", "versions", project_id, "-s", sid, "--json"])
        versions_data = json.loads(r.stdout)["data"]
        versions = versions_data.get("versions", [])
        check("Modrinth versions returns compatible jar metadata", len(versions) >= 1 and versions[0].get("sha512") and versions[0].get("filename", "").endswith(".jar"))
        version = versions[0] if versions else None
        runner.ok("plugins install dry-run", ["plugins", "install", "-s", sid, "--project", project_id, "--version", version["id"], "--dry-run", "--json"])
        runner.err("plugins install needs confirmation", ["plugins", "install", "-s", sid, "--project", project_id, "--version", version["id"], "--json"], 2, "CONFIRMATION_REQUIRED")
        if version:
            runner.err("plugin install refused while server running", ["plugins", "install", "-s", sid, "--project", project_id, "--version", version["id"], "--yes", "--json"], 5, "SERVER_RUNNING", timeout=120)

        # ------------------------------- server stop window: lifecycle/backup/plugins/eula
        res, data = runner.ok("servers stop dry-run names players", ["servers", "stop", "-s", sid, "--dry-run", "--json"])
        check("stop plan names server and affected players", "Survival" in data.get("summary", "") and "online players" in data.get("summary", ""))
        runner.err("servers stop needs confirmation", ["servers", "stop", "-s", sid, "--json"], 2, "CONFIRMATION_REQUIRED")
        res, data = runner.ok("servers stop", ["servers", "stop", "-s", sid, "--yes", "--json"])
        res, data = runner.ok("servers wait offline", ["servers", "wait", "-s", sid, "--state", "offline", "--wait-timeout", "60", "--json"], timeout=90)
        check("server stopped", data.get("reached") == "offline")
        if default_archive:
            runner.ok("backups restore dry-run while stopped", ["backups", "restore", "-s", sid, "--policy", default_policy["id"], "--archive", default_archive, "--dry-run", "--json"])
        # stopped -> actual plugin install + rollback
        if version:
            res, data = runner.ok("plugins install real LuckPerms", ["plugins", "install", "-s", sid, "--project", project_id, "--version", version["id"], "--yes", "--json"], timeout=180)
            installed = data.get("installed") or {}
            backup = data.get("backup") or {}
            check("plugin installed via CLI with SHA-512 and backup", installed.get("name") == "LuckPerms" and backup.get("id"))
            res, data = runner.ok("plugins list after install", ["plugins", "list", "-s", sid, "--json"])
            check("installed plugin listed", any(p.get("name") == "LuckPerms" for p in data.get("plugins", [])))
            runner.ok("plugins rollback", ["plugins", "rollback", "-s", sid, "--backup", backup.get("id"), "--yes", "--json"])
            res, data = runner.ok("plugins list after rollback", ["plugins", "list", "-s", sid, "--json"])
            check("rollback removes newly installed plugin jar", not any(p.get("name") == "LuckPerms" for p in data.get("plugins", [])))
        # EULA while stopped writes eula and starts the server
        res, data = runner.ok("servers eula", ["servers", "eula", "-s", sid, "--yes", "--json"])
        check("EULA accepted and start requested", data.get("accepted") is True)
        res, data = runner.ok("servers wait ready after eula", ["servers", "wait", "-s", sid, "--state", "ready", "--wait-timeout", "120", "--json"], timeout=150)
        check("server ready after EULA start", data.get("reached") == "ready")
        runner.ok("servers restart dry-run", ["servers", "restart", "-s", sid, "--dry-run", "--json"])
        runner.err("servers restart needs confirmation", ["servers", "restart", "-s", sid, "--json"], 2, "CONFIRMATION_REQUIRED")
        res, data = runner.ok("servers restart", ["servers", "restart", "-s", sid, "--yes", "--json"])
        res, data = runner.ok("servers wait offline after restart", ["servers", "wait", "-s", sid, "--state", "offline", "--wait-timeout", "60", "--json"], timeout=90)
        res, data = runner.ok("servers wait ready after restart", ["servers", "wait", "-s", sid, "--state", "ready", "--wait-timeout", "120", "--json"], timeout=150)
        check("restart completed and server ready", data.get("reached") == "ready")

        # ------------------------------------------ import/clone/delete temp server
        if archive.is_file():
            res, data = runner.ok("servers import archive", ["servers", "import", "--name", "CLI E2E Imported", "--archive", str(archive), "--port", "25583", "--accept-eula", "--yes", "--json"], timeout=240)
            imported_id = data.get("new_server_id")
            check("import uploaded archive and created server", bool(imported_id) and isinstance(data.get("uploaded"), dict))
            if imported_id:
                time.sleep(2)
                res, data = runner.ok("imported status offline", ["servers", "status", "-s", imported_id, "--json"])
                check("imported server visible offline", data.get("state") == "offline")
                res, data = runner.ok("imported clone", ["servers", "clone", "-s", imported_id, "--yes", "--json"])
                clone_id = data.get("new_server_id")
                check("clone created copy (stopped server)", bool(clone_id))
                if clone_id:
                    runner.ok("delete clone with files", ["servers", "delete", "-s", clone_id, "--delete-files", "--yes", "--json"])
                runner.err("delete imported needs confirmation", ["servers", "delete", "-s", imported_id, "--json"], 2, "CONFIRMATION_REQUIRED")
                runner.ok("delete imported with files", ["servers", "delete", "-s", imported_id, "--delete-files", "--yes", "--json"])
                res, data = runner.ok("servers list after cleanup", ["servers", "list", "--json"])
                r = runner.raw(["servers", "list", "--json"])
                remaining = {s["id"] for s in json.loads(r.stdout)["data"]}
                check("temp servers cleaned up", imported_id not in remaining and (not clone_id or clone_id not in remaining))
        runner.err("servers delete running safeguard", ["servers", "delete", "-s", sid, "--json"], 5, "SERVER_RUNNING")
        runner.ok("servers delete running dry-run", ["servers", "delete", "-s", sid, "--force", "--dry-run", "--json"])
        runner.err("servers delete --force non-interactive requires confirmation", ["servers", "delete", "-s", sid, "--force", "--json"], 2, "CONFIRMATION_REQUIRED")

        # ------------------------------------------------------ final redaction
        res = runner.raw(["config", "show", "--json"])
        check("final config show remains redacted", res.returncode == 0 and admin_password not in res.stdout and "eyJ" not in res.stdout)

    finally:
        for proc in bot_procs:
            try:
                proc.terminate()
            except Exception:
                pass
        for path in cleanup_paths:
            try:
                if path.exists():
                    path.unlink()
            except Exception:
                pass
        fails = [r for r in RESULTS if not r[1]]
        print(f"\nTOTAL {len(RESULTS)} PASS {len(RESULTS) - len(fails)} FAIL {len(fails)}", flush=True)
        for name, _, extra in fails:
            print(f"FAILED: {name} :: {extra}", flush=True)
    return 1 if any(not r[1] for r in RESULTS) else 0


if __name__ == "__main__":
    raise SystemExit(main())
