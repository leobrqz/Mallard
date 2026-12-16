# Mallard feature inventory and replacement record

Reviewed upstream revision: Crafty Controller `v4.11.1` (`c5c08effa959d570075f951a364216ebd658ca22`, imported 2026-12-15).

Mallard keeps Crafty's backend data model, authorization model, server lifecycle engine, OpenMetrics routes and operational APIs, and replaces the entire original web interface with Mallard's own Svelte 5 application. All original Crafty panel HTML templates, static assets, legacy panel handlers and legacy web routes (`/panel/*`, `/server/*`, `/status`, `/login`, `/reset`, `/register`) were removed. `/` redirects to `/mallard/`; unknown legacy paths return JSON `404 {"status":"error","error":"NOT_FOUND"}`.

## Authorization model (preserved and verified)

- **Super User** — account flag granting all Crafty and server permissions; all servers authorized.
- **Role-scoped user** — roles map users to servers with an 8-bit per-server mask: `COMMANDS`, `TERMINAL`, `LOGS`, `SCHEDULE`, `BACKUP`, `FILES`, `CONFIG`, `PLAYERS`. Crafty-level role permissions cover server creation, user config and roles config.
- **Delegated manager** — non-superuser with `USER_CONFIG` and/or `ROLES_CONFIG` manages only accounts/roles they own through the native Access page; superuser accounts stay hidden.
- **API key** — optional narrowed credential intersected with account permissions; full-access keys carry superuser authority only for superusers. Keys are cleaned up when their user is deleted.
- **No-role user** — signed in with zero server access; sees the honest "No servers assigned yet" state and can create a server only with `SERVER_CREATION`.

## Native Mallard surfaces

| Area | Mallard implementation | Verification evidence |
| --- | --- | --- |
| Authentication | `/mallard/login` with password, TOTP/backup-code MFA, passkey sign-in with username or discoverable credentials; hardened HttpOnly/Secure/SameSite=Lax cookie, CSRF same-origin checks, no wildcard CORS, CSP and security headers, passkey login rate limiting | `test_security.out` (35/35), `test_passkeys_virtual.out` (16/16), `test_new_features.out` (53/53), `pytest_upstream.out` (253 passed) |
| Servers overview | `/mallard/servers` — server cards with status, players, telemetry, alerts, latest backup, sample age, permission chips and open overview/console actions; sidebar "All servers"/"New server" | `test_servers_create.out` (19/19), `test_new_features.out` |
| Create server | `/mallard/servers/new` — Minecraft Java download/import, Bedrock download/import, Hytale download/import, SteamCMD, custom raw/import; chunked `.zip` upload, EULA, ports, memory, autostart, roles | `test_servers_create.out` (19/19) |
| Overview | `/mallard/servers/{id}/overview` — reachability, players, live TPS/MSPT when bridge active, memory/CPU, aligned process timeline, recent console, active alerts, host snapshot, latest backup | `test_full.out` (87/87), `test_parity.out` (39/39), `test_telemetry_live.out` (17/17) |
| Console | `/mallard/servers/{id}/console` — live WebSocket stream, search/filter/pause/copy, history, version-aware local completion; optional Paper Bridge enhanced completion and live argument providers; role-change invalidation closes stale sockets | `test_full.out`, `test_bridge.out` (14/14), `test_bridge_live.out` (17/17), `test_permissions_live.out` (14/14), `test_lifecycle.out` (15/15) |
| Command palette | Ctrl/Cmd+K overlay for pages, servers, players, actions and confirmations; `lag 15m` opens Performance 15m; destructive actions show target/affected players and backend enforces permissions | `test_full.out` |
| Performance & monitoring | `/mallard/servers/{id}/performance` — live Paper telemetry card, spark diagnostics, retained history modes (Process, Paper ticks, World, JVM), standard + custom ranges persisted in URL, alert event markers, click-to-correlate panel with metrics/alerts/console lines, spark start button | `test_monitoring_ui.out` (42/42), `test_monitoring_bridge_live.out` (10/10), `test_telemetry_alerts_live.out` (9/9), `test_spark.out` (26/26) |
| Host | `/mallard/servers/{id}/host` — host vs Java process snapshot, live sparkline, retained history chart modes (CPU/memory/disk, disk I/O, network), custom ranges, oldest/newest samples and gap notes | `test_monitoring_ui.out`, `test_files_host_settings.out` (30/30) |
| Players | `/mallard/servers/{id}/players` — online/ops/bans moderation, profiles with playtime/sessions/30-day activity/skins, optional Plan analytics and Paper ping, native whitelist add/remove/on/off/reload and IP ban/pardon | `test_parity.out`, `test_players_profiles.out` (16/16), `test_new_features.out` |
| Worlds & plugins | `/mallard/servers/{id}/plugins` — real jar metadata/compatibility, Modrinth search/versions/install with SHA-512 + backup, update checks, remove/rollback; world listing plus backup/rename/backup-before-delete through native API and CLI | `test_plugins.out` (44/44), `test_new_features.out`, `pytest_upstream.out` (`test_world_actions.py`) |
| Backups | `/mallard/servers/{id}/backups` — real policies/archives, run, download, stopped-only restore, create/edit/delete non-default policies, default policy protected | `test_backup_policy.out` (27/27), `test_parity.out` |
| Files | `/mallard/servers/{id}/files` — browse, edit bounded UTF-8 text, create/rename/delete/upload, traversal and binary protections | `test_files_host_settings.out` (30/30) |
| Schedules | `/mallard/servers/{id}/schedules` — start/stop/restart/backup/command tasks, cron/interval, enable/disable, run-now, edit/delete, native reaction tasks (parent/delay) with cascade cleanup | `test_schedules.out` (23/23), `test_cli_e2e.out` |
| Config & update center | `/mallard/servers/{id}/config`, `/update` — validated core config; cached build selection, watcher, superuser custom HTTPS URL, confirmation-gated apply with backup for Java, Bedrock, Hytale, SteamCMD and Custom types | `test_config.out` (8/8), `test_update.out` (37/37), `test_update_custom_live.out` (9/9) |
| Webhooks | `/mallard/servers/{id}/webhooks` — CRUD/toggle with write-only masked URLs and real delivery engine | `test_webhooks.out` (24/24) |
| Alerts & retention | `/mallard/settings/alerts` — bounded SQLite metric store, six rules (`server_unavailable`, `high_cpu`, `high_memory`, `low_disk`, `low_tps`, `slow_ticks`) with durations/cooldowns/recovery messages, firing/resolved events, Discord webhook (write-only) and test delivery | `test_alerts.out` (50/50), `test_monitoring_bridge_live.out`, `test_telemetry_alerts_live.out`, `pytest_upstream.out` (`test_monitoring_extra.py`) |
| Settings | `/mallard/settings` — theme, integrations/OpenMetrics, signed self-update card (superuser), support log archive download, change password, Security link, sign out, admin links | `test_files_host_settings.out`, `test_new_features.out`, `test_support_logs.out` (14/14), `test_app_update_ui.out` |
| Signed self-update | Background GitHub stable release check; superusers see **Settings → Updates** with version/status/progress and **Update to vX.Y.Z and restart**; Ed25519 manifest + SHA-256 verification, strict archive validation, helper swap preserving profile data and rollback; endpoints `/api/v3/mallard/app-update/{status,check,install}` | `test_updater.py` (31 passed), `release-verify.out` (signed manifest + status), live update helper swap/rollback verified |
| Panel configuration | `/mallard/settings/panel` — base URL, update catalogue, passkey enablement/RP name, superuser MFA, cookie lifetime, login attempts, OTP skew, secret reset, trusted proxies, privacy controls, log/retention settings; superuser-only API and UI | `test_new_features.out` |
| Access | `/mallard/settings/access` — superuser and delegated user/role management, per-server permission bits, edit user/password reset, enable/disable/delete, no secret display | `test_access.out` (17/17), `test_new_features.out` |
| Security | `/mallard/settings/security` — self-service API keys with scoped masks and one-time token view, TOTP enrollment/recovery codes/renewal/removal, passkey registration/list/delete, passkey sign-in on login page | `test_security.out`, `test_passkeys_virtual.out` |
| Audit | `/mallard/settings/audit` — real `logs/audit.log` entries with search/actor/target/server filters; Mallard mutations write audit entries | `test_audit.out` (8/8) |
| OpenMetrics | Preserved authenticated `/metrics`, `/metrics/host`, `/metrics/servers/{serverID}` endpoints for optional Prometheus scraping | `test_metrics.out` (live checks) |
| Official CLI | `cli/` — dependency-free stdlib Python package covering auth, servers, diagnostics, console, players, files, backups, schedules, worlds/plugins, security/users/roles, webhooks, settings/alerts and playbooks with JSON/JSONL contracts, confirmations, dry runs, redaction and exit codes | `test_cli_unit.out` (19 passed), `test_cli_e2e.out` (370/370) |
| Paper Bridge plugin | `mallard/bridge-plugin/` — original Paper 1.21.4 plugin (health, catalog, suggest, telemetry), loopback Bearer auth; backend persistent session client with fast timeouts and non-blocking fallback | `test_bridge.out` (14/14), `test_bridge_live.out` (17/17), `test_telemetry_live.out` (17/17) |
| Windows tray | `tray/` — original Rust/Win32 tray with panel/game health, Open Mallard, Server status, Recent alerts, Refresh now, duplicate-instance guard and guarded Exit with live player counts | `tray_test.out` (81 passed), `test_tray_interactive.py` (14/14 real Win32 menus/dialogs) |
| Release tooling | `scripts/build_windows_exe.py` builds frozen `Mallard.exe` (backend + CPython runtime) and `cli/mallard.exe`; `scripts/package_release.py` builds complete source + portable bundle with SHA-256 manifests and signs `update-manifest.json`/`.sig` with the offline Ed25519 key; `scripts/verify_release.py` verifies manifests/layout and signed update metadata, clean venv source tests, frozen CLI/backend with no Python on `PATH` (stable reusable `--runtime-dir`), app-update status, WebAuthn passkey options, custom server create/delete and CLI smoke, then process-tree/port cleanup | `release-verify.out` (57/57, see TEST-REPORT.md), `release-package.out`, `docs/mallard/THIRD-PARTY-NOTICES.md`, `docs/mallard/UPDATES.md` |

## Removed legacy surface

The following original Crafty web UI items were deleted rather than left linked or hidden:

- `app/frontend/templates/` (all legacy Jinja/HTML pages and partials)
- `app/frontend/static/assets/` (legacy Crafty CSS, JS, fonts, images, vendor editor bundles and themes)
- `app/classes/web/panel_handler.py`, `server_handler.py`, `public_handler.py`, `status_handler.py`
- `/panel/*`, `/server/*`, `/status` web routes; the root no longer redirects to a legacy dashboard
- unused legacy credits page/config (`app/config/credits.json`)

Preserved backend compatibility that is not a legacy UI: `/api/v2/*` Crafty APIs, `/api/v3/mallard/*`, `/metrics` OpenMetrics endpoints, `/ws` internal Crafty websocket and `/ws/mallard` authenticated live console socket. Legal credit and upstream provenance remain in `README.md`, `NOTICE.md`, `docs/mallard/PROVENANCE.md` and the in-app About dialog.
