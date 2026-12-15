"""Stdlib-only unit/integration tests for the Mallard CLI contract.

These tests run a local HTTP stub that mimics the Mallard/Crafty API surface
and invoke the real CLI subprocess for each assertion. They cover discovery,
profiles/credentials, JSON/JSONL contracts, exit codes, confirmations, dry
runs, redaction and permission/error handling without touching live data.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parents[2]
CLI_SRC = ROOT / "cli" / "src"
SID = "11111111-2222-3333-4444-555555555555"
SECRET_JWT = "eyJhbGciOiJIUzI1NiJ9.eyJ1c2VyX2lkIjoxfQ.SIGNATURE12345"
RAW_WEBHOOK_TOKEN = "WEBHOOKSECRET789"


class StubState:
    def __init__(self):
        self.requests: list[dict] = []
        self.lock = threading.Lock()

    def add(self, method: str, path: str, body: bytes, headers: dict):
        with self.lock:
            self.requests.append({"method": method, "path": path, "body": body, "headers": dict(headers)})

    def clear(self):
        with self.lock:
            self.requests.clear()


STATE = StubState()


class StubHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):  # silence test output
        return

    def _send(self, status: int, payload, content_type: str = "application/json"):
        if isinstance(payload, (dict, list)):
            data = json.dumps(payload).encode("utf-8")
        elif isinstance(payload, bytes):
            data = payload
        else:
            data = str(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
            pass

    def _ok(self, data):
        self._send(200, {"status": "ok", "data": data})

    def _err(self, status: int, code: str, msg: str):
        self._send(status, {"status": "error", "error": code, "error_data": msg})

    def _auth(self):
        header = self.headers.get("Authorization", "")
        token = header[7:] if header.startswith("Bearer ") else ""
        if token == "denied":
            self._err(403, "NOT_AUTHORIZED", "Permission Error: Forbidden")
            return None
        if token == "boom":
            self._err(500, "INTERNAL_ERROR", "Something exploded")
            return None
        if token == "slow":
            time.sleep(1.2)
        if token != "testtoken" and token != "slow":
            self._err(401, "INVALID_TOKEN", "Invalid token")
            return None
        return token

    def _json_body(self):
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b""
        if not raw:
            return {}
        try:
            return json.loads(raw.decode("utf-8"))
        except ValueError:
            return {}

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)
        STATE.add("GET", self.path, b"", dict(self.headers))
        if path == "/api/v2/crafty/check/":
            return self._send(200, {"status": "ok"})
        if path == "/api/v2/":
            return self._ok({"version": "9.9.9-stub", "message": "stub API"})
        auth = self._auth()
        if auth is None:
            return
        if path == "/api/v3/mallard/me/":
            return self._ok(
                {
                    "user": {"id": "1", "username": "tester", "superuser": True, "roles": ["Super User"]},
                    "servers": [
                        {
                            "id": SID,
                            "name": "Test Server",
                            "type": "minecraft-java",
                            "running": True,
                            "online": 1,
                            "max": 20,
                            "version": "Paper 1.21.4",
                            "permissions": {
                                "commands": True, "terminal": True, "logs": True, "schedule": True,
                                "backup": True, "files": True, "config": True, "players": True,
                            },
                        }
                    ],
                    "product": {"name": "Mallard", "version": "9.9.9-stub", "upstream": "Crafty Controller 4"},
                    "bridge": {"available": False, "mode": "basic", "reason": "stub", "provider": "local-index"},
                }
            )
        if path == "/api/v2/servers/":
            return self._ok(
                [
                    {
                        "server_id": SID,
                        "server_name": "Test Server",
                        "type": "minecraft-java",
                        "path": "/tmp/test-server",
                    }
                ]
            )
        if path == f"/api/v2/servers/{SID}/":
            return self._ok(
                {
                    "server_id": SID,
                    "server_name": "Test Server",
                    "type": "minecraft-java",
                    "executable": "server.jar",
                    "server_port": 25565,
                    "status": {"update_available": False, "updating": False, "backing_up": False},
                }
            )
        if path == f"/api/v3/mallard/servers/{SID}/overview/":
            return self._ok(
                {
                    "server": {
                        "id": SID, "name": "Test Server", "type": "minecraft-java",
                        "running": True, "online": 1, "max": 20, "version": "Paper 1.21.4",
                        "description": "Stub server", "sampled_at": "2026-01-01T00:00:00", "stale": False,
                    },
                    "stats": {
                        "running": True, "crashed": False, "online": 1, "max": 20,
                        "players": [{"name": "Alex", "id": None}],
                        "version": "Paper 1.21.4", "description": "Stub server",
                        "cpu": 3.5, "mem_bytes": 123456789, "mem_percent": 12.5,
                        "world_name": "world", "started": "2026-01-01 00:00:00",
                        "sampled_at": "2026-01-01T00:00:00", "stale": False, "available": True,
                    },
                    "permissions": {
                        "commands": True, "terminal": True, "logs": True, "schedule": True,
                        "backup": True, "files": True, "config": True, "players": True,
                    },
                    "host": None,
                    "backup": {"latest_success": None, "configured": []},
                    "history": {"range": "1h", "points": []},
                    "recent_logs": ["[12:00:00 INFO] ready"],
                    "logs_allowed": True,
                    "active_alerts": [],
                    "telemetry": {"available": False, "reason": "stub bridge not configured"},
                }
            )
        if path == f"/api/v3/mallard/servers/{SID}/console/logs/":
            lines = [
                "[12:00:00 INFO] Server started",
                "[12:00:01 WARN] Something odd",
                "[12:00:02 ERROR] Broken token=SECRETVALUE here",
                f"[12:00:03 INFO] jwt {SECRET_JWT}",
                "[12:00:04 INFO] ready",
            ]
            return self._ok({"lines": lines[-int(query.get("limit", ["200"])[0]):], "source": "terminal-buffer", "truncated": False, "permission": True})
        if path == f"/api/v3/mallard/servers/{SID}/console/context/":
            return self._ok(
                {
                    "server": {"id": SID, "name": "Test Server", "running": True},
                    "permissions": {"commands": True, "terminal": True, "logs": True},
                    "stats": {"running": True, "players": [{"name": "Alex"}]},
                    "logs": {"lines": []},
                    "catalog": {
                        "version": "Paper 1.21.4",
                        "edition": "paper",
                        "commands": [
                            {
                                "name": "gamemode",
                                "syntax": "/gamemode <mode> [player]",
                                "summary": "Set game mode.",
                                "source": "vanilla",
                                "args": [
                                    {"name": "mode", "kind": "enum", "values": ["survival", "creative", "adventure", "spectator"], "required": True},
                                    {"name": "player", "kind": "players"},
                                ],
                            },
                            {"name": "say", "syntax": "/say <message>", "summary": "Broadcast.", "source": "vanilla", "args": [{"name": "message", "kind": "free", "required": True}]},
                        ],
                    },
                    "players": [{"name": "Alex"}],
                    "bridge": {"available": False, "mode": "basic", "reason": "stub"},
                }
            )
        if path == f"/api/v3/mallard/servers/{SID}/files/content/":
            rel = query.get("path", [""])[0]
            if rel == "missing.txt":
                return self._err(404, "NOT_FOUND", "File not found")
            return self._ok({"path": rel, "contents": "password=SUPERSECRET\nnormal line\n", "size_bytes": 35, "modified_at": "2026-01-01T00:00:00"})
        if path == f"/api/v3/mallard/servers/{SID}/files/":
            return self._ok({"path": "", "parent": None, "entries": [{"name": "server.properties", "path": "server.properties", "type": "file", "size_bytes": 10, "modified_at": "2026-01-01T00:00:00", "editable_hint": True}], "truncated": False, "limits": {"text_bytes": 524288, "upload_bytes": 26214400}})
        if path == f"/api/v3/mallard/servers/{SID}/webhooks/":
            return self._ok(
                {
                    "server": {"id": SID, "name": "Test Server"},
                    "permissions": {"config": True},
                    "webhooks": [
                        {
                            "id": 1, "name": "Ops", "webhook_type": "Discord",
                            "url_masked": "https://discord.com/api/webhooks/1/...",
                            "has_url": True, "bot_name": "Mallard", "triggers": ["start_server"],
                            "body": "", "color": "#005cd1", "enabled": True,
                        }
                    ],
                    "providers": ["Discord"],
                    "events": [{"id": "start_server", "variables": []}],
                }
            )
        if path == f"/api/v3/mallard/servers/{SID}/plugins/":
            return self._ok({"server": {"id": SID}, "permissions": {}, "running": False, "server_version": "Paper 1.21.4", "game_version": "1.21.4", "plugins": [], "worlds": [], "backups": []})
        if path == f"/api/v3/mallard/servers/{SID}/plugins/updates/":
            return self._ok({
                "checked": 1,
                "updates": [
                    {
                        "installed_filename": "LuckPerms.jar",
                        "installed_sha512": "a" * 128,
                        "latest": {
                            "id": "version123",
                            "project_id": "Vebnzrzj",
                            "version_number": "5.5",
                            "filename": "LuckPerms-5.5.jar",
                        },
                    }
                ],
            })
        if path == f"/api/v3/mallard/servers/{SID}/backups/":
            return self._ok({"server": {"id": SID, "name": "Test Server"}, "permissions": {}, "running": True, "policies": []})
        if path == f"/api/v3/mallard/servers/{SID}/telemetry/":
            return self._ok({"server": {"id": SID}, "permissions": {}, "telemetry": {"available": False, "reason": "stub bridge not configured"}, "sampled_at": None})
        if path == "/api/v2/users/1/key/1/":
            return self._ok(SECRET_JWT)
        if path == "/api/v2/users/1/key/":
            return self._ok([{"id": 1, "name": "cli key", "server_permissions": "00100000", "crafty_permissions": "000", "full_access": False}])
        if path == "/api/v3/mallard/settings/panel/":
            return self._ok({"config": {"language": "en_EN", "show_errors": True}})
        if path == "/api/v2/users/1/totp/":
            return self._ok([])
        if path == "/api/v3/mallard/alerts/settings/":
            return self._ok({"config": {"retention_days": 30, "sample_interval_seconds": 30, "discord_enabled": False, "discord_webhook_url_masked": "", "has_discord_webhook": False, "rules": {}}, "stats": {}})
        return self._err(404, "API_HANDLER_NOT_FOUND", f"{path.lstrip('/')} not found")

    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path
        body = self._json_body()
        STATE.add("POST", self.path, json.dumps(body).encode(), dict(self.headers))
        if path == "/api/v2/auth/login/":
            if body.get("username") == "tester" and body.get("password") == "correct horse":
                return self._send(200, {"status": "ok", "data": {"token": "testtoken", "user_id": "1", "page": "/panel/dashboard"}})
            return self._err(401, "INCORRECT_CREDENTIALS", "Incorrect username or password")
        auth = self._auth()
        if auth is None:
            return
        if path == f"/api/v3/mallard/servers/{SID}/console/execute/":
            if body.get("command") == "fail":
                return self._err(409, "SERVER_OFFLINE", "Server is offline; the command was not sent")
            return self._ok({"accepted": True})
        if path.startswith(f"/api/v3/mallard/servers/{SID}/actions/"):
            return self._ok({"queued": True, "action": path.rsplit("/", 2)[-2]})
        if path == f"/api/v3/mallard/servers/{SID}/files/delete/":
            return self._ok({"deleted": body.get("paths", [])})
        if path == f"/api/v3/mallard/servers/{SID}/files/create/":
            return self._ok({"name": body.get("name"), "path": body.get("name"), "type": "dir" if body.get("directory") else "file", "size_bytes": 0, "modified_at": "2026-01-01T00:00:00", "editable_hint": True})
        if path == f"/api/v3/mallard/servers/{SID}/webhooks/":
            return self._ok({"id": 9})
        if path == f"/api/v3/mallard/servers/{SID}/plugins/install/":
            return self._ok({
                "installed": {"name": "LuckPerms", "version": "5.5", "filename": "LuckPerms-5.5.jar"},
                "backup": {"id": "b-install"},
                "plugins": [],
            })
        if path == f"/api/v3/mallard/servers/{SID}/backups/":
            return self._ok({"id": "b1", "policies": []})
        if path == "/api/v2/users/1/totp/":
            return self._ok({"otp": {"id": "totp-1", "totp_secret": "TOTPSECRETABCDEF", "user_id": 1}})
        if path == "/api/v3/mallard/alerts/settings/":
            return self._ok({"config": {"retention_days": body.get("retention_days", 30), "rules": {}}})
        if path.startswith("/api/v2/servers/") and path.endswith("/action/eula/"):
            return self._send(200, {"status": "ok"})
        return self._err(404, "API_HANDLER_NOT_FOUND", f"{path.lstrip('/')} not found")

    def do_PATCH(self):
        parsed = urlparse(self.path)
        path = parsed.path
        body = self._json_body()
        STATE.add("PATCH", self.path, json.dumps(body).encode(), dict(self.headers))
        auth = self._auth()
        if auth is None:
            return
        if path == f"/api/v3/mallard/servers/{SID}/update/":
            return self._ok({"saved": True, "update_watcher": body.get("update_watcher", False), "update_url_masked": "", **({"update_url": body.get("executable_update_url")} if "executable_update_url" in body else {})})
        if path == "/api/v2/crafty/config/":
            return self._send(200, {"status": "ok"})
        if path == "/api/v2/users/1/key/":
            return self._ok({"id": 2})
        if path == f"/api/v3/mallard/servers/{SID}/webhooks/1/":
            return self._ok({"id": 1})
        if path == "/api/v3/mallard/alerts/settings/":
            return self._ok({"config": {"retention_days": body.get("retention_days", 30), "rules": body.get("rules", {})}})
        if path.startswith("/api/v2/users/") and path.endswith("/key/"):
            return self._ok({"id": 2})
        return self._err(404, "API_HANDLER_NOT_FOUND", f"{path.lstrip('/')} not found")

    def do_DELETE(self):
        parsed = urlparse(self.path)
        path = parsed.path
        STATE.add("DELETE", self.path, b"", dict(self.headers))
        auth = self._auth()
        if auth is None:
            return
        if path == f"/api/v3/mallard/servers/{SID}/webhooks/1/":
            return self._ok({"deleted": 1})
        if path == f"/api/v3/mallard/servers/{SID}/files/delete/":
            return self._ok({"deleted": []})
        if path == "/api/v2/servers/12345678-1234-1234-1234-123456789012/".replace("12345678-1234-1234-1234-123456789012", SID):
            return self._send(200, {"status": "ok"})
        if path.startswith("/api/v2/users/"):
            return self._ok({"id": "1"})
        return self._err(404, "API_HANDLER_NOT_FOUND", f"{path.lstrip('/')} not found")


class CliTestBase(unittest.TestCase):
    server: ThreadingHTTPServer
    thread: threading.Thread
    base_url: str
    tmpdir: tempfile.TemporaryDirectory
    config_path: Path

    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), StubHandler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        port = cls.server.server_address[1]
        cls.base_url = f"http://127.0.0.1:{port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        STATE.clear()
        self.tmpdir = tempfile.TemporaryDirectory()
        self.config_path = Path(self.tmpdir.name) / "cli.json"
        cfg = {
            "version": 1,
            "active_profile": "default",
            "profiles": {
                "default": {
                    "url": self.base_url,
                    "tls_verify": True,
                    "timeout": 5,
                    "token": "testtoken",
                    "credential_helper": None,
                    "server_id": None,
                }
            },
        }
        self.config_path.write_text(json.dumps(cfg), encoding="utf-8")

    def tearDown(self):
        self.tmpdir.cleanup()

    def run_cli(self, *args, input_text=None, env_extra=None, timeout=30):
        env = os.environ.copy()
        env["PYTHONPATH"] = str(CLI_SRC)
        env["MALLARD_CONFIG"] = str(self.config_path)
        for key in ("MALLARD_URL", "MALLARD_TOKEN", "MALLARD_PROFILE", "MALLARD_SERVER", "MALLARD_TLS_VERIFY", "MALLARD_TIMEOUT"):
            env.pop(key, None)
        if env_extra:
            env.update(env_extra)
        kwargs = {"capture_output": True, "text": True, "timeout": timeout, "env": env, "cwd": str(ROOT)}
        if input_text is None:
            kwargs["stdin"] = subprocess.DEVNULL
        else:
            kwargs["input"] = input_text
        return subprocess.run([sys.executable, "-m", "mallard_cli.main", *args], **kwargs)

    def json_ok(self, result):
        self.assertEqual(result.returncode, 0, f"stderr={result.stderr}\nstdout={result.stdout}")
        payload = json.loads(result.stdout)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["schema_version"], "1.0")
        self.assertIn("command", payload)
        self.assertIn("data", payload)
        return payload

    def json_err(self, result, exit_code: int):
        self.assertEqual(result.returncode, exit_code, f"stderr={result.stderr}\nstdout={result.stdout}")
        self.assertEqual(result.stdout.strip(), "")
        payload = json.loads(result.stderr)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["error"]["exit_code"], exit_code)
        return payload


class DiscoveryAndConfigTests(CliTestBase):
    def test_version_help_and_discovery(self):
        res = self.run_cli("--version")
        self.assertEqual(res.returncode, 0)
        self.assertIn("mallard-cli 1.0.0", res.stdout)
        res = self.run_cli("--help")
        self.assertEqual(res.returncode, 0)
        for group in ("servers", "players", "diagnostics", "files", "backups", "schedules", "plugins", "security", "webhooks", "playbook"):
            self.assertIn(group, res.stdout)
        payload = self.json_ok(self.run_cli("commands", "--json"))
        names = {item["name"] for item in payload["data"]}
        self.assertIn("servers.create", names)
        self.assertIn("security.api-keys.issue", names)
        self.assertIn("playbook.run", names)
        self.assertIn("schema", names)
        for item in payload["data"]:
            self.assertIn("output_schema", item)
            self.assertIn("summary", item)
        schema = json.loads(self.run_cli("schema", "servers.list").stdout)
        self.assertEqual(schema["schema_version"], "1.0")
        self.assertIn("exit_codes", schema)
        self.assertEqual(schema["command"]["name"], "servers.list")
        full = json.loads(self.run_cli("schema").stdout)
        self.assertIn("commands", full)
        self.assertIn("servers.create", full["commands"])
        group = json.loads(self.run_cli("schema", "playbook").stdout)
        self.assertTrue(all(k.startswith("playbook.") for k in group["commands"]))

    def test_profiles_and_secret_redaction(self):
        res = self.run_cli("config", "profile", "create", "work", "--url", self.base_url, "--token-stdin", "--json", input_text="supertoken123\n")
        payload = self.json_ok(res)
        self.assertEqual(payload["data"]["name"], "work")
        self.assertNotIn("supertoken123", res.stdout)
        self.assertTrue(payload["data"]["token_configured"])
        # config show must redact stored tokens
        res = self.run_cli("config", "show", "--json")
        self.json_ok(res)
        self.assertNotIn("supertoken123", res.stdout)
        self.assertNotIn("testtoken", res.stdout)
        # use/delete
        self.json_ok(self.run_cli("config", "profile", "use", "work", "--json"))
        self.assertEqual(json.loads(self.config_path.read_text(encoding="utf-8"))["active_profile"], "work")
        self.json_ok(self.run_cli("config", "profile", "use", "default", "--json"))
        self.json_ok(self.run_cli("config", "profile", "delete", "work", "--json"))

    def test_credential_helper_and_env_precedence(self):
        helper = Path(self.tmpdir.name) / "helper.py"
        helper.write_text("print('testtoken')\n", encoding="utf-8")
        cfg = json.loads(self.config_path.read_text())
        cfg["profiles"]["default"]["token"] = None
        cfg["profiles"]["default"]["credential_helper"] = f'"{sys.executable}" "{helper}"'
        self.config_path.write_text(json.dumps(cfg), encoding="utf-8")
        payload = self.json_ok(self.run_cli("auth", "whoami", "--json"))
        self.assertEqual(payload["data"]["user"]["username"], "tester")
        # Environment token overrides config/helper
        res = self.run_cli("auth", "whoami", "--json", env_extra={"MALLARD_TOKEN": "denied"})
        self.json_err(res, 3)

    def test_auth_login_and_token_not_printed(self):
        cfg = json.loads(self.config_path.read_text())
        cfg["profiles"]["default"]["token"] = None
        self.config_path.write_text(json.dumps(cfg), encoding="utf-8")
        res = self.run_cli("auth", "login", "--username", "tester", "--password-stdin", "--json", input_text="correct horse\n")
        payload = self.json_ok(res)
        self.assertTrue(payload["data"]["authenticated"])
        self.assertEqual(payload["data"]["user"]["username"], "tester")
        self.assertNotIn("testtoken", res.stdout)
        self.assertNotIn("correct horse", res.stdout)
        stored = json.loads(self.config_path.read_text())
        self.assertEqual(stored["profiles"]["default"]["token"], "testtoken")
        # bad login is an auth error and prints no credentials
        bad = self.run_cli("auth", "login", "--username", "tester", "--password-stdin", "--json", input_text="wrong pass\n")
        err = self.json_err(bad, 3)
        self.assertEqual(err["error"]["code"], "INCORRECT_CREDENTIALS")
        self.assertNotIn("wrong pass", bad.stderr)
        # logout clears stored token and is dry-runnable
        self.json_ok(self.run_cli("auth", "logout", "--dry-run", "--json"))
        self.assertEqual(json.loads(self.config_path.read_text())["profiles"]["default"]["token"], "testtoken")
        payload = self.json_ok(self.run_cli("auth", "logout", "--json"))
        self.assertTrue(payload["data"]["logged_out"])
        self.assertIsNone(json.loads(self.config_path.read_text())["profiles"]["default"]["token"])


class OutputAndServerTests(CliTestBase):
    def test_health_version_and_json_contract(self):
        payload = self.json_ok(self.run_cli("panel", "health", "--json"))
        self.assertTrue(payload["data"]["reachable"])
        self.assertEqual(payload["data"]["version"], "9.9.9-stub")
        payload = self.json_ok(self.run_cli("panel", "version", "--json"))
        self.assertEqual(payload["data"]["backend_version"], "9.9.9-stub")
        payload = self.json_ok(self.run_cli("panel", "status", "--json"))
        self.assertTrue(payload["data"]["authenticated"])

    def test_servers_list_status_resolution_and_jsonl(self):
        payload = self.json_ok(self.run_cli("servers", "list", "--json"))
        self.assertEqual(payload["data"][0]["id"], SID)
        # resolve by name
        payload = self.json_ok(self.run_cli("servers", "status", "--server", "Test Server", "--json"))
        self.assertEqual(payload["data"]["state"], "online")
        self.assertEqual(payload["data"]["online"], 1)
        self.assertIsNone(payload["data"]["mspt"])
        self.assertFalse(payload["data"]["telemetry_available"])
        self.assertTrue(payload["data"]["telemetry_reason"])
        # single-server auto resolve
        payload = self.json_ok(self.run_cli("servers", "status", "--json"))
        self.assertEqual(payload["data"]["name"], "Test Server")
        # jsonl items + end record
        res = self.run_cli("servers", "list", "--jsonl")
        self.assertEqual(res.returncode, 0, res.stderr)
        records = [json.loads(line) for line in res.stdout.splitlines()]
        self.assertEqual(records[0]["type"], "item")
        self.assertEqual(records[0]["data"]["id"], SID)
        self.assertEqual(records[-1]["type"], "end")
        self.assertEqual(records[-1]["data"]["count"], 1)
        # plain/table formats produce non-empty non-JSON output
        res = self.run_cli("servers", "list", "--format", "table")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("Test Server", res.stdout)
        res = self.run_cli("servers", "list", "--format", "plain")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("Test Server", res.stdout)

    def test_servers_inspect_and_redaction(self):
        payload = self.json_ok(self.run_cli("servers", "inspect", "--json"))
        self.assertEqual(payload["data"]["server"]["executable"], "server.jar")
        self.assertEqual(payload["data"]["status"]["state"], "online")
        res = self.run_cli("console", "logs", "--json")
        payload = self.json_ok(res)
        joined = "\n".join(payload["data"]["lines"])
        self.assertNotIn("SECRETVALUE", joined)
        self.assertNotIn(SECRET_JWT, joined)
        self.assertIn("[REDACTED]", joined)
        res = self.run_cli("files", "read", "config.txt", "--format", "plain")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertNotIn("SUPERSECRET", res.stdout)
        self.assertIn("[REDACTED]", res.stdout)

    def test_console_filters_suggest_validate_and_execute(self):
        payload = self.json_ok(self.run_cli("console", "logs", "--search", "odd", "--json"))
        self.assertEqual(len(payload["data"]["lines"]), 1)
        self.assertIn("odd", payload["data"]["lines"][0])
        payload = self.json_ok(self.run_cli("console", "logs", "--severity", "error", "--json"))
        self.assertEqual(len(payload["data"]["lines"]), 1)
        payload = self.json_ok(self.run_cli("console", "search", "ready", "--json"))
        self.assertEqual(payload["data"]["count"], 1)
        payload = self.json_ok(self.run_cli("console", "suggest", "gamemode ", "--json"))
        values = [s["value"] for s in payload["data"]["suggestions"]]
        self.assertIn("creative", values)
        self.assertEqual(payload["data"]["source"], "local-index")
        payload = self.json_ok(self.run_cli("console", "suggest", "gamemode creative Al", "--json"))
        self.assertIn("Alex", [s["value"] for s in payload["data"]["suggestions"]])
        payload = self.json_ok(self.run_cli("console", "validate", "say hello", "--json"))
        self.assertTrue(payload["data"]["known"])
        self.assertTrue(payload["data"]["valid_syntax"])
        self.assertFalse(payload["data"]["executes_command"])
        # execute requires --yes non-interactively and dry-run makes no request
        STATE.clear()
        res = self.run_cli("console", "execute", "say hello", "--json")
        self.json_err(res, 2)
        self.assertFalse(any("/console/execute/" in r["path"] for r in STATE.requests))
        payload = self.json_ok(self.run_cli("console", "execute", "say hello", "--dry-run", "--json"))
        self.assertTrue(payload["data"]["dry_run"])
        self.assertFalse(any("/console/execute/" in r["path"] for r in STATE.requests))
        payload = self.json_ok(self.run_cli("console", "execute", "say hello", "--yes", "--json"))
        self.assertTrue(payload["data"]["accepted"])
        self.assertTrue(any("/console/execute/" in r["path"] for r in STATE.requests))
        # history: recorded non-sensitive command, sensitive command excluded
        self.json_ok(self.run_cli("console", "execute", "say hello", "--yes", "--json"))
        payload = self.json_ok(self.run_cli("console", "history", "--json"))
        self.assertEqual(payload["data"][0]["command"], "say hello")
        # execute failure maps 409 -> exit 5
        res = self.run_cli("console", "execute", "fail", "--yes", "--json")
        err = self.json_err(res, 5)
        self.assertEqual(err["error"]["code"], "SERVER_OFFLINE")

    def test_console_tail_follow_jsonl_stream(self):
        res = self.run_cli("console", "tail", "--follow", "--jsonl", "--max-lines", "1", "--duration", "0.3")
        self.assertEqual(res.returncode, 0, res.stderr)
        records = [json.loads(line) for line in res.stdout.splitlines()]
        self.assertEqual(records[0]["type"], "log")
        self.assertEqual(records[-1]["type"], "end")
        self.assertNotIn("SECRETVALUE", res.stdout)


class SafetyAndErrorTests(CliTestBase):
    def test_confirmation_dry_run_and_yes_semantics(self):
        STATE.clear()
        res = self.run_cli("files", "delete", "server.properties", "--json")
        err = self.json_err(res, 2)
        self.assertEqual(err["error"]["code"], "CONFIRMATION_REQUIRED")
        self.assertFalse(any("/files/delete/" in r["path"] for r in STATE.requests))
        payload = self.json_ok(self.run_cli("files", "delete", "server.properties", "--dry-run", "--json"))
        self.assertTrue(payload["data"]["dry_run"])
        self.assertTrue(payload["data"]["requires_confirmation"])
        self.assertFalse(any("/files/delete/" in r["path"] for r in STATE.requests))
        payload = self.json_ok(self.run_cli("files", "delete", "server.properties", "--yes", "--json"))
        self.assertEqual(payload["data"]["deleted"], ["server.properties"])
        self.assertTrue(any("/files/delete/" in r["path"] for r in STATE.requests))

    def test_stop_confirmation_names_server_and_players(self):
        payload = self.json_ok(self.run_cli("servers", "stop", "--dry-run", "--json"))
        summary = payload["data"]["summary"]
        self.assertIn("Test Server", summary)
        self.assertIn("Alex", summary)
        self.assertTrue(payload["data"]["destructive"])
        res = self.run_cli("servers", "stop", "--json")
        self.json_err(res, 2)
        STATE.clear()
        payload = self.json_ok(self.run_cli("servers", "stop", "--yes", "--json"))
        self.assertTrue(payload["data"]["queued"])
        self.assertTrue(any("/actions/stop_server/" in r["path"] for r in STATE.requests))

    def test_delete_running_server_safeguard(self):
        res = self.run_cli("servers", "delete", "--json")
        err = self.json_err(res, 5)
        self.assertEqual(err["error"]["code"], "SERVER_RUNNING")
        self.assertFalse(any(r["method"] == "DELETE" and r["path"].startswith("/api/v2/servers/") for r in STATE.requests))
        payload = self.json_ok(self.run_cli("servers", "delete", "--force", "--dry-run", "--json"))
        self.assertIn("DELETE", payload["data"]["summary"])

    def test_dry_run_rejected_on_read_only(self):
        res = self.run_cli("servers", "list", "--dry-run", "--json")
        err = self.json_err(res, 2)
        self.assertEqual(err["error"]["code"], "DRY_RUN_UNSUPPORTED")

    def test_error_exit_codes_and_json_errors(self):
        # 404 not found
        res = self.run_cli("files", "read", "missing.txt", "--json")
        err = self.json_err(res, 4)
        self.assertEqual(err["error"]["code"], "NOT_FOUND")
        # 403 permission
        res = self.run_cli("servers", "list", "--json", env_extra={"MALLARD_TOKEN": "denied"})
        err = self.json_err(res, 3)
        self.assertEqual(err["error"]["http_status"], 403)
        # 500 server error -> partial/unknown exit 7
        res = self.run_cli("servers", "list", "--json", env_extra={"MALLARD_TOKEN": "boom"})
        err = self.json_err(res, 7)
        self.assertEqual(err["error"]["http_status"], 500)
        # timeout -> exit 6
        res = self.run_cli("panel", "status", "--timeout", "0.2", "--json", env_extra={"MALLARD_TOKEN": "slow"})
        self.json_err(res, 6)
        # unknown command/flag -> usage exit 2 with JSON error when requested
        res = self.run_cli("does-not-exist", "--json")
        self.json_err(res, 2)
        res = self.run_cli("servers", "list", "--bogus-flag", "--json")
        self.json_err(res, 2)

    def test_webhook_secret_never_leaks_and_dry_run_redacts(self):
        res = self.run_cli(
            "webhooks", "create", "--name", "Ops", "--type", "Discord",
            "--url-stdin", "--trigger", "start_server", "--dry-run", "--json",
            input_text=f"https://discord.com/api/webhooks/1/{RAW_WEBHOOK_TOKEN}\n",
        )
        payload = self.json_ok(res)
        self.assertNotIn(RAW_WEBHOOK_TOKEN, res.stdout)
        self.assertEqual(payload["data"]["body"]["url"], "[REDACTED]")
        STATE.clear()
        res = self.run_cli(
            "webhooks", "create", "--name", "Ops", "--type", "Discord",
            "--url-stdin", "--trigger", "start_server", "--json",
            input_text=f"https://discord.com/api/webhooks/1/{RAW_WEBHOOK_TOKEN}\n",
        )
        payload = self.json_ok(res)
        self.assertNotIn(RAW_WEBHOOK_TOKEN, res.stdout)
        body_req = next(r for r in STATE.requests if r["method"] == "POST" and r["path"].endswith("/webhooks/"))
        sent = json.loads(body_req["body"].decode())
        self.assertIn(RAW_WEBHOOK_TOKEN, sent["url"])

    def test_api_key_issue_is_intentional_one_time_secret(self):
        payload = self.json_ok(self.run_cli("security", "api-keys", "issue", "1", "--json"))
        self.assertEqual(payload["data"]["token"], SECRET_JWT)
        self.assertTrue(payload["data"]["one_time_view"])
        warnings = payload.get("warnings") or []
        self.assertTrue(any("One-time" in w for w in warnings))
        # create/delete work through resolved numeric self user
        payload = self.json_ok(self.run_cli("security", "api-keys", "create", "--name", "cli key", "--json"))
        self.assertEqual(payload["data"]["id"], 2)
        payload = self.json_ok(self.run_cli("security", "api-keys", "delete", "1", "--yes", "--json"))
        self.assertEqual(payload["data"]["id"], "1")

    def test_totp_enroll_secret_output_and_settings_panel_dry_run(self):
        res = self.run_cli("security", "totp", "enroll", "--json")
        payload = self.json_ok(res)
        self.assertEqual(payload["data"]["otp"]["totp_secret"], "TOTPSECRETABCDEF")
        self.assertNotIn("enrollment secret", res.stderr.lower())
        # second output path (e.g. settings) must not echo secret
        res = self.run_cli("security", "totp", "list", "--json")
        self.assertNotIn("TOTPSECRETABCDEF", res.stdout)
        # panel settings dry-run does not call backend PATCH
        STATE.clear()
        payload = self.json_ok(self.run_cli("settings", "panel", "set", "--set", "show_errors=false", "--dry-run", "--json"))
        self.assertTrue(payload["data"]["dry_run"])
        self.assertFalse(any(r["method"] == "PATCH" and r["path"] == "/api/v2/crafty/config/" for r in STATE.requests))

    def test_plugins_update_uses_backup_and_confirmation(self):
        res, data = self.run_cli("plugins", "update", "--filename", "LuckPerms.jar", "--dry-run", "--json"), None
        self.assertEqual(res.returncode, 0, res.stderr)
        payload = json.loads(res.stdout)
        self.assertEqual(payload["data"]["body"]["project_id"], "Vebnzrzj")
        self.assertEqual(payload["data"]["body"]["version_id"], "version123")
        self.assertEqual(payload["data"]["body"]["replace_filename"], "LuckPerms.jar")
        res = self.run_cli("plugins", "update", "--filename", "LuckPerms.jar", "--json")
        self.json_err(res, 2)
        res = self.run_cli("plugins", "update", "--filename", "LuckPerms.jar", "--yes", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        payload = json.loads(res.stdout)
        self.assertEqual(payload["data"]["updated"][0]["installed_filename"], "LuckPerms.jar")

    def test_update_settings_dry_run_redacts_custom_url(self):
        res = self.run_cli(
            "servers", "update", "set", "--update-url-stdin", "--dry-run", "--json",
            input_text="https://example.com/server.jar?token=SECRET123\n",
        )
        payload = self.json_ok(res)
        self.assertEqual(payload["data"]["body"]["executable_update_url"], "[REDACTED]")
        self.assertNotIn("SECRET123", res.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
