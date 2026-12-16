# Mallard CLI (`mallard`)

The official `mallard` command-line interface gives operators and AI agents complete
control of Mallard without the browser. It is a small, dependency-free Python 3.9+
package that talks **only** to the same authenticated Mallard/Crafty backend API and
scoped server permissions used by the web UI. It never reads the panel database,
server directories or Crafty configuration files directly and never bypasses
permissions, confirmations, audit logging or the running-server safeguards.

## Install

From the repository root:

```bash
python -m pip install ./cli
mallard --version
```

This installs a single executable (`mallard` on Linux/macOS, `mallard.exe` on Windows).
The CLI has no third-party runtime dependencies (Python standard library only). To try
it without installing:

```bash
PYTHONPATH=cli/src python -m mallard_cli.main --help
```

## Quick start

```bash
# Create a profile for a local self-signed panel
mallard config profile create local --url https://127.0.0.1:8443 --no-tls-verify --use

# Sign in (password is read from stdin or an interactive prompt, never argv)
printf '%s\n' "$PASSWORD" | mallard auth login --username admin --password-stdin --json

# Discover commands and schemas
mallard commands --json
mallard schema servers.create

# Read state
mallard servers list --json
mallard servers status --server Survival --json
mallard diagnostics report --server Survival --search ERROR -o report.json --json

# Preview and confirm mutations
mallard servers stop --server Survival --dry-run --json
mallard servers stop --server Survival --yes --json
mallard servers wait --server Survival --state offline --json
```

## Profiles, credentials and configuration

Configuration lives in a per-user JSON file with restrictive permissions:

- Windows: `%APPDATA%\Mallard\cli.json`
- Linux/macOS: `$XDG_CONFIG_HOME/mallard/cli.json` or `~/.config/mallard/cli.json`
- Override path: `MALLARD_CONFIG=/path/to/cli.json`

Each profile stores `url`, `tls_verify`, `timeout`, optional default `server_id`, an
optional stored `token`, and an optional `credential_helper` command.

```bash
mallard config show --json                 # always redacts tokens
mallard config profile list
mallard config profile set local --url https://panel.example:8443
mallard config profile use local
mallard config profile delete old
```

Environment overrides:

| Variable | Purpose |
| --- | --- |
| `MALLARD_PROFILE` | Profile to use for this invocation |
| `MALLARD_URL` | Panel URL override |
| `MALLARD_TOKEN` | API token or session token (highest credential precedence) |
| `MALLARD_SERVER` | Default server ID/name for server-scoped commands |
| `MALLARD_TLS_VERIFY` | `true`/`false` TLS verification override |
| `MALLARD_TIMEOUT` | Request timeout seconds |
| `MALLARD_CONFIG` | CLI config file path |

Credential sources in precedence order: `MALLARD_TOKEN`, profile `credential_helper`
(stdout's first line is used as the token), then the stored profile token. Credentials
are never accepted as command arguments, never printed by config/auth commands, and
never logged by the CLI. `mallard auth login` stores the session token in the profile;
`mallard auth token set --from-env VAR` validates and stores an existing API token;
`mallard auth logout` clears it (with `--invalidate-all --yes` to invalidate every
session for the account).

TLS verification is on by default. Self-signed local panels require an explicit
`--no-tls-verify` on the profile (or `--insecure` per invocation).

`--server/-s` may be an ID or a server name; if omitted the profile/env default is used,
and when the account can access exactly one server it is selected automatically.

## Machine-readable contract for agents

Every command supports:

- `--json`: one versioned envelope on stdout. Human/progress output never contaminates it.
- `--jsonl`: newline-delimited records (`type: item|log|end`), ideal for lists and streaming.
- `--format table|plain|json|jsonl` (default: `table` on a TTY, `plain` when piped).
- `--quiet`: suppress successful stdout while keeping the exit code.
- `--help`: per-command help including safety flags, examples, schema reference and exit codes.

Success envelope:

```json
{
  "schema_version": "1.0",
  "ok": true,
  "command": "servers.status",
  "data": { "...": "command-specific payload" }
}
```

Errors go to stderr as structured JSON in JSON/JSONL mode (stdout stays empty on
pre-stream errors) and plain text otherwise:

```json
{
  "schema_version": "1.0",
  "ok": false,
  "command": "servers.delete",
  "error": {
    "code": "SERVER_RUNNING",
    "message": "Server Survival is running; refusing to delete it silently",
    "exit_code": 5,
    "hint": "..."
  }
}
```

Exit codes are deterministic:

| Code | Meaning |
| --- | --- |
| `0` | Success |
| `1` | Generic/local error (e.g. config/credential helper failure) |
| `2` | Usage/validation error, missing `--yes` confirmation (`CONFIRMATION_REQUIRED`), refused `--dry-run` |
| `3` | Authentication/credential error, permission denial, disabled account, rate limit |
| `4` | Not found |
| `5` | Conflict, offline/unavailable target server (e.g. restore while running), policy conflict, or user cancellation |
| `6` | Timeout |
| `7` | Network failure, internal/external service failure, malformed response, or partial stream |

Discovery:

- `mallard commands --json` lists every command with stable dotted id, path, summary,
  mutating/destructive/external/confirmation flags, `--dry-run` support, one-time secret
  output flag and output schema reference.
- `mallard schema` prints the full versioned contract (envelope, JSONL records, error
  shape, exit codes, command manifests and output schemas). `mallard schema servers.list`
  or `mallard schema security` prints one command or group. Schemas are version `1.0`.

## Safety, confirmations, dry runs and redaction

- **Non-interactive safe:** if stdin is not an interactive terminal, confirmation-gated
  commands fail with exit `2` (`CONFIRMATION_REQUIRED`) unless `--yes` is passed. They
  never hang waiting for input. `--no-input` enforces the same behavior even on a TTY.
- **Confirmations:** destructive/external actions prompt interactively (strong actions
  require typing `yes`) and name the affected server, online players, backup archive,
  webhook or policy. Non-interactive callers must pass `--yes` explicitly.
- **`--dry-run`:** every mutating command validates inputs and prints the planned
  method/path/redacted body/summary without sending the mutation. Read-only commands
  reject `--dry-run` with exit `2`.
- **Running-server safeguards:** `servers delete` refuses a running server unless
  `--force` is also given; `backups restore`, plugin changes and update apply enforce
  stopped/guarded states in both CLI preflight and backend.
- **Secret redaction:** output, dry-run plans, errors, streamed logs and local history
  redact tokens/JWTs, passwords, secret key/value patterns, query `token=`, Discord/Slack/
  Teams/Mattermost webhook URLs, and secret fields. Webhook/Discord URLs are read from
  stdin/env/prompt and are never accepted in argv or returned. The only intentional
  one-time secret views are documented `secret_output` commands: API key `issue`,
  TOTP `enroll`, TOTP `verify`/recovery codes; their outputs carry a warning and are never
  stored by the CLI. Local console history excludes sensitive command names.
- **Normal authorization path:** every request carries the configured session/API token,
  and the backend enforces roles, API key masks and superuser rules exactly as for the
  web UI. API keys cannot manage credentials (backend session-only guard).

## Command overview

Run `mallard <group> --help` or see `mallard commands --json`. Main groups:

| Group | Coverage |
| --- | --- |
| `auth`, `config` | login/logout/whoami/token set; profiles/config/env |
| `panel` | health, version, authenticated status, OpenMetrics (`metrics`/`openmetrics`: panel/host/server) |
| `servers` | list, status (online/offline/crashed/stale/unknown, players, version, world, TPS/MSPT/ping), inspect, builds, create (Minecraft Java download/import, Bedrock, Hytale, SteamCMD, custom or `--payload-json`), import (uploads zip), configure, update get/set/apply, start/stop/restart/kill, clone, eula, delete (safeguards + `--force`), history, lifecycle-history, wait (`online/offline/ready`) |
| `diagnostics` | host/process metrics, performance timeline, retained history (15m–30d/custom), live Paper telemetry, Plan, spark status/reports/start, audit, log-search, correlate, structured redacted report export, support logs |
| `console` | logs with search/severity, tail (`--follow`, `--jsonl` streaming), search, suggest (bridge enhanced or local catalogue fallback; never executes), validate, execute (confirm + audited), local history |
| `players` | list, online, profiles, profile, sessions, playtime, 30-day activity, ping (honest unavailable), skin reference, Plan, kick/ban/pardon/op/deop (confirmations/reasons), whitelist add/remove/list/on/off/reload, IP-ban list/ban/pardon |
| `files` | list, read (bounded UTF-8), save (confirm, stdin/file), create, rename, delete (strong confirm), upload, download (`-o -` raw stdout), diff; traversal/binary protections |
| `backups` | list policies/archives, policy create/update/delete, run (`--wait` observes progress), wait, download, delete-archive, restore (stopped + strong confirm), verify metadata/rollback guidance |
| `schedules` | list, get, create/update/delete, enable/disable/toggle, run (`--cascade`), children; interval/cron/start-time/one-time and reaction child tasks |
| `worlds`, `plugins` | worlds list, backup (recoverable zip), rename (folder + matching server.properties level-name), delete (backup first, strong confirmation, stopped enforcement); plugins list/backups, Modrinth search/versions/updates, install/update/remove/rollback with SHA-512, stopped enforcement, jar backup/rollback |
| `security`, `users`, `roles` | self-service show/API keys list/create/issue/delete, TOTP list/enroll/verify/remove/recovery renew, passkeys list/register/verify/delete; users CRUD/enable/disable/permissions; roles CRUD/servers/users with 8-bit per-server masks |
| `webhooks` | list/get/create/update/delete/toggle with write-only URL handling and masked output |
| `settings`, `alerts` | show, panel config get/set, integrations, support-logs; alerts list/active/events/rules/settings get/set/collect/test-discord; retention, rule thresholds/durations/cooldowns/recovery, write-only Discord webhook |
| `playbook` | list/show/run built-in operator/AI-agent playbooks and read-only verification/investigation/export runners |

### Command aliases / hierarchy

Multi-word subcommands are nested, for example:

```bash
mallard security api-keys create --name "Agent read-only" --server-mask 00100000 --crafty-mask 000 --json
mallard security api-keys issue 3 --json       # intentional one-time token view
mallard alerts settings set --rule-threshold slow_ticks=55 --json
mallard backups policy create --name Nightly --type zip_vault --max-backups 3 --compress --json
mallard schedules create --name "Restart" --action restart --cron "0 4 * * *" --json
mallard webhooks create --name Ops --type Discord --url-stdin --trigger start_server --json
mallard worlds backup world --server Survival --yes --json
mallard worlds rename world survival_world --server Survival --yes --json
mallard worlds delete survival_world --server Survival --yes --json
```

## Playbooks for AI agents

`mallard playbook list --json` and `mallard playbook show <name> --json` expose ordered
operator/agent workflows with explicit confirmation gates and verification commands:
`create-server`, `investigate-lag`, `watch-and-run-commands`, `moderate-player`,
`backup-restore`, `plugin-update-rollback`, `inspect-repair-permissions`,
`verify-server`, `audit-and-export-report`.

`mallard playbook run verify-server --server <id> --json` and
`mallard playbook run investigate-lag --server <id> --json` execute read-only
verification/investigation and return structured findings/checklists plus a redacted
report. `playbook run audit-and-export-report` exports a structured JSON report.
Mutating/external playbooks return their guided steps instead of auto-confirming
destructive actions; the agent executes those steps with explicit `--yes`/`--dry-run`
and verifies state after each mutation.

Example agent loop:

```bash
mallard playbook run investigate-lag --server "$SID" --search ERROR --json > investigation.json
mallard diagnostics report --server "$SID" --range 24h --history-range 24h -o report.json --json
mallard alerts active --server "$SID" --json
mallard console suggest 'gamemode ' --server "$SID" --json
mallard console validate 'say maintenance soon' --server "$SID" --json
mallard console execute 'say maintenance soon' --server "$SID" --yes --json
mallard diagnostics audit --search 'via Mallard' --limit 20 --json
```

## Backend support added for the CLI

The CLI uses existing Crafty/Mallard endpoints plus two small additive backend
improvements in `app/classes/web/mallard_handlers.py` and
`app/classes/shared/server.py`:

- `GET /api/v3/mallard/settings/panel/` (superuser read-only panel settings view; writes
  still go through Crafty's validated `/api/v2/crafty/config/` PATCH).
- Backup policy records include `in_progress` (derived from the real backup thread) so
  `backups run --wait`/`backups wait` do not return before archive finalization.
- `ServerInstance.agree_eula` falls back to the persisted server path for newly created
  servers whose in-memory path is not yet initialized.

## Tests and evidence

- Unit/contract suite (stdlib stub API, 19 tests): `python -m unittest discover -s cli/tests -v`
- Live end-to-end against the disposable Crafty 4.11.1 + Paper 1.21.4 profile (370 checks,
  installed `mallard.exe` working copy including all command groups, permissions, TOTP,
  API keys, redacted secrets, streaming logs, real backups, Modrinth plugin install/
  rollback, server import/clone/EULA/delete and playbooks):
  `python docs/mallard/evidence/scripts/test_cli_e2e.py ...` — archived output
  `docs/mallard/evidence/test_cli_e2e.out`.
- Archived Linux verification: the contract suite and a live Linux-to-host smoke test were
  previously exercised under Linux Python 3.11 (`docs/mallard/evidence/test_cli_linux_unit.out`,
  `test_cli_linux_live.out`); the current CLI remains standard-library-only and OS-independent.

See [`docs/mallard/TEST-REPORT.md`](../docs/mallard/TEST-REPORT.md) and
[`MALLARD.md`](../MALLARD.md) "Command-line interface (CLI) — essential".
