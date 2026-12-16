# Mallard final test and verification report

Date: 2026-12-16. Profile: disposable Windows 11 copy of this working tree at `%TEMP%\mallard-107\crafty` with Crafty/Mallard 4.11.1, Paper 1.21.4 build 232 (offline mode, port 25577), real Node `minecraft-protocol` clients Alex and Steve, and the original `MallardBridge-1.0.0.jar` plugin for live bridge runs. No production credentials, worlds or servers were used.

## Automated suites

| Suite | Result | Evidence |
| --- | --- | --- |
| Backend unit tests (`pytest tests/classes`) | **284 passed** | [`pytest_upstream.out`](evidence/pytest_upstream.out) |
| Signed self-update unit tests (manifest/signature, archive validation, staging, helper swap + rollback, manager) | **31 passed** | [`test_updater.out`](evidence/test_updater.out) |
| CLI contract/unit tests (`pytest cli/tests`) | **19 passed** | [`test_cli_unit.out`](evidence/test_cli_unit.out) |
| CLI live end-to-end against real backend + Paper | **370/370 passed** | [`test_cli_e2e.out`](evidence/test_cli_e2e.out) |
| Core browser flow, permissions, palette, console, mobile | **87/87 passed** | [`test_full.out`](evidence/test_full.out) |
| Alerts/retention UI and API | **50/50 passed** | [`test_alerts.out`](evidence/test_alerts.out) |
| Access users/roles | **17/17 passed** | [`test_access.out`](evidence/test_access.out) |
| New native features: security headers/CSRF, password change, Panel configuration, delegated Access, whitelist/IP bans, reaction schedules, worlds actions | **53/53 passed** | [`test_new_features.out`](evidence/test_new_features.out) |
| Passkey registration, sign-in (username + discoverable), deletion and login rate limiting using Chrome virtual authenticator | **16/16 passed** | [`test_passkeys_virtual.out`](evidence/test_passkeys_virtual.out) |
| Dedicated Servers page and native Create Server (custom raw + Java import with chunked >5 MB upload) | **19/19 passed** | [`test_servers_create.out`](evidence/test_servers_create.out) |
| Permissions live: role change invalidates API, bridge suggestions and open Console WebSocket | **14/14 passed** | [`test_permissions_live.out`](evidence/test_permissions_live.out) |
| Monitoring UI: custom ranges, chart modes, click correlation, host history, low_tps UI, no-logs correlation restriction | **42/42 passed** | [`test_monitoring_ui.out`](evidence/test_monitoring_ui.out) |
| Live bridge monitoring: extended telemetry retention, low_tps fire/resolve, correlation, host I/O rates | **10/10 passed** | [`test_monitoring_bridge_live.out`](evidence/test_monitoring_bridge_live.out) |
| Live telemetry alerts (TPS/MSPT history, slow_ticks fire/resolve) | **9/9 passed** | [`test_telemetry_alerts_live.out`](evidence/test_telemetry_alerts_live.out) |
| Bridge protocol test double (context merge, suggestions, timeout, permissions) | **14/14 passed** | [`test_bridge.out`](evidence/test_bridge.out) |
| Live Paper bridge completion | **17/17 passed** | [`test_bridge_live.out`](evidence/test_bridge_live.out) |
| Live Paper telemetry (Performance/Players/Overview) | **17/17 passed** | [`test_telemetry_live.out`](evidence/test_telemetry_live.out) |
| Executable update apply for non-Java Custom server + backup + audit | **9/9 passed** | [`test_update_custom_live.out`](evidence/test_update_custom_live.out) |
| Schedules UI/API | **23/23 passed** | [`test_schedules.out`](evidence/test_schedules.out) |
| Plugins and worlds metadata/Modrinth/rollback | **44/44 passed** | [`test_plugins.out`](evidence/test_plugins.out) |
| Security page (API keys, TOTP, recovery codes, MFA login) | **35/35 passed** | [`test_security.out`](evidence/test_security.out) |
| Update center (Java cached catalogue, source save/restore, guards) | **37/37 passed** | [`test_update.out`](evidence/test_update.out) |
| Backup policies/archives/restore | **27/27 passed** | [`test_backup_policy.out`](evidence/test_backup_policy.out) |
| Webhooks CRUD/write-only secrets | **24/24 passed** | [`test_webhooks.out`](evidence/test_webhooks.out) |
| Config page | **8/8 passed** | [`test_config.out`](evidence/test_config.out) |
| Players profiles/sessions/playtime/Plan | **16/16 passed** | [`test_players_profiles.out`](evidence/test_players_profiles.out) |
| Support logs archive | **14/14 passed** | [`test_support_logs.out`](evidence/test_support_logs.out) |
| Spark profiler integration | **26/26 passed** | [`test_spark.out`](evidence/test_spark.out) |
| Lifecycle stop/start/backend restart/reconnect | **15/15 passed** | [`test_lifecycle.out`](evidence/test_lifecycle.out) |
| Audit log UI/API | **8/8 passed** | [`test_audit.out`](evidence/test_audit.out) |
| Legacy parity workflows | **39/39 passed** | [`test_parity.out`](evidence/test_parity.out) |
| Files, Host, Settings, integrations | **30/30 passed** | [`test_files_host_settings.out`](evidence/test_files_host_settings.out) |
| OpenMetrics endpoints | All live assertions passed | [`test_metrics.out`](evidence/test_metrics.out) |
| Rust tray unit tests | **81 passed** | [`tray_test.out`](evidence/tray_test.out) |
| Tray interactive Win32 menus/dialogs/single-instance/Exit guard | **14/14 passed** | [`test_tray_interactive.out`](evidence/test_tray_interactive.out) |
| Frozen Windows portable release checks (fresh profile, no Python on `PATH`, port 8443) | **57/57 passed** | [`release-verify.out`](evidence/release-verify.out) |
| Signed self-update UI card (frozen portable; real idle status + mocked available/downloading progress) | **Passed, 0 page errors** | [`test_app_update_ui.out`](evidence/test_app_update_ui.out) |
| Frozen portable self-update helper swap (local signed 4.12.0 package, 4.11.1 -> 4.12.0, preserved profile data, cleanup) | **Passed** | [`test_app_update_apply.out`](evidence/test_app_update_apply.out) |
| Live GitHub signed-update check/download/install from published release (older disposable copy updated in place) | **Passed** | [`test_app_update_live.out`](evidence/test_app_update_live.out) |

Additional verified security/cleanup behaviors:

- Cross-site `Origin` and `Referer` mutations are rejected `403 CSRF_REJECTED`; same-origin login succeeds; response cookies are `HttpOnly`, `Secure`, `SameSite=Lax`; auth responses use `Cache-Control: no-store`; `OPTIONS` returns 204 without wildcard CORS; page/API responses include CSP and baseline headers.
- Passkey login options/verify rate limit returns `429 TOO_MANY_ATTEMPTS` with `Retry-After`; discoverable passkey sign-in works without a username.
- Deleting a user removes their API keys, passkeys, passkey challenges, TOTP methods, recovery codes and Crafty permission rows; covered by `tests/classes/models/test_user_cleanup.py` so a reused numeric user ID cannot inherit credentials.
- Deleting a parent schedule removes its reaction children instead of orphaning them.
- Background monitoring collector was verified not to crash when a server is stopped or runtime stats are unavailable (`test_collector_handles_stopped_server_without_stats`).
- Legacy paths `/panel/dashboard`, `/login`, `/server/step1`, `/status` return `404`; `/` redirects to `/mallard/`.

## Performance measurements

All latency figures are from [`benchmark-baseline.json`](evidence/benchmark-baseline.json) (before) and [`benchmark.json`](evidence/benchmark.json) (after) measured with paper server running and two real players connected. Bridge phases are in [`bench_bridge.json`](evidence/bench_bridge.json).

| Metric | Before | After |
| --- | ---: | ---: |
| `/me` p50 / max | 9.00 / 533.77 ms | 9.49 / **11.33 ms** |
| First `/me` after 12 s idle | blocked on process sampling | **10.15 ms** |
| First Overview after 12 s idle | — | **24.62 ms** |
| First Host call (diagnostic before fix) | ~577 ms | **10.85 ms** |
| Host warm p50 / p95 | — | 9.39 / 10.17 ms |
| `/servers/overview` p50 | — | 12.24 ms |
| Overview 1h p50 / p95 | 24.73 / 25.88 ms | **20.77 / 23.40 ms** |
| Console context p50 / p95 | 15.44 / 16.91 ms | 15.29 / 16.02 ms |
| Console logs 200 p50 / p95 | 5.42 / 6.46 ms | 5.10 / 5.84 ms |
| Retained history 1h p50 | — | 8.62 ms |
| Host history 1h p50 | — | 8.77 ms |
| Login → Overview usable | 788.4 ms | **498.2 ms** |
| Initial main JS / CSS | 302.0 / 119.0 KB | **120.54 / 39.14 KB** |
| Autocomplete key → next paint (2 rAF) p50 / p95 | 33.30 / 33.90 ms | 33.30 / 34.00 ms |
| Backend RSS / idle CPU (4 s quiet) | — | 97.7 MB / 0.4% |
| Paper RSS (reference server) | — | 903.3 MB |

Bridge phases (`bench_bridge.json`, 30 iterations each, 50–59 commands under log load):

| Phase | p50 | p95 |
| --- | ---: | ---: |
| Backend console context discovery | 18.24 ms | 20.53 ms |
| Backend live suggestion (`ga`) | **6.11 ms** | **6.70 ms** |
| Backend live suggestion under log load | **13.01 ms** | **21.59 ms** |
| Backend argument completion (`gamemode c`) | 100.07 ms | 100.94 ms |
| Direct plugin live suggestion | 1.95 ms | 26.52 ms |
| Direct plugin argument completion | 99.88 ms | 101.11 ms |

Interpretation: the old intermittent 500 ms stalls were caused by synchronous process CPU sampling and game-port ping inside request handling; they are eliminated from the request path by the shared demand-aware background live-stats cache. Host first-call WMI swap sampling is likewise off-request. The `get_history_stats_adaptive` hot path was changed from per-row `model_to_dict()` FK traversal to scalar `.tuples()` queries, reducing 1h Overview work while preserving all returned fields. Route-level code splitting cut the initial JS/CSS payload by ~2.5×/3×. Steady-state request latencies are bounded by loopback/TLS/session overhead (single-digit ms); the former 0.5 s blocking work is gone rather than moved to another request. Paper's own argument completer takes ~100 ms; Mallard times it separately and keeps the UI responsive by discarding late responses and falling back to local suggestions.

The system is not uniformly 100× faster on every metric because simple endpoints were already ~5–15 ms before the blocking paths were removed; the honest gains are concentrated in worst-case stalls (~47× on the measured `/me` max, and eliminating the ~0.5 s blocking compute entirely), Host first call, 37% faster login-to-overview, and ~2.5–3× smaller initial bundles. Steady-state endpoints and the 60 Hz autocomplete floor show no regression.

## Clean-system release verification

`scripts/build_windows_exe.py` builds frozen PyInstaller onefile executables into ignored `build/windows-portable/`: `Mallard.exe` (backend + CPython 3.14.5 runtime + bundled dependencies, ~30 MiB) and `cli/mallard.exe` (official CLI, ~9 MiB). `scripts/package_release.py` builds `dist/Mallard-4.12.0-source.zip` (complete corresponding source) and `dist/Mallard-4.12.0-portable-win64.zip` (frozen `Mallard.exe`, `cli/mallard.exe`, `mallard-tray.exe`, compiled SPA, migrations, translations, seed config, docs and `THIRD-PARTY-NOTICES.md`; no Python sources, `main.py`, `requirements.txt` or runtime secrets) plus Ed25519-signed `dist/update-manifest.json`, `dist/update-manifest.sig` and `dist/SHA256SUMS.txt` using the offline release key outside the repository. `scripts/verify_release.py` was run with port 8443 free after stopping the disposable profile, extracting the portable into the stable already-approved runtime path (no new firewall prompt): **57/57 checks passed** (`release-verify.out`). It verifies archive SHA-256 manifests and portable layout/PE executables, signature verification of the update manifest against the portable archive, a clean virtual environment install from the source archive's `requirements.txt` plus the **284-test** unit suite, source CLI install, then runs frozen `cli/mallard.exe` (`--version` 1.0.0, 182 discovered commands including `worlds.delete`, `servers.create`) and frozen `Mallard.exe --no-browser` with `PATH` restricted to Windows system directories and no `PYTHON*`/`MALLARD_*` app variables (auto update check disabled for determinism): first-run profile data beside the exe, root redirect, SPA and assets, legacy routes 404, security headers/cookie flags, cross-site Origin rejection, login, `/api/v3/mallard/me`, server options (5 platforms), servers overview, app-update status endpoint (current `4.12.0`, portable, idle), passkey options (bundled webauthn/cbor2), native custom server create/delete, frozen CLI profile/login/panel settings/servers list, then process-tree termination and port release. Build-host packaging requires PyInstaller and the release signing key (`~/.config/mallard/release-signing-key.pem` or `MALLARD_SIGNING_KEY`); end users need neither.

## Disposable profile notes

- Test users and temporary roles/servers/schedules passed cleanup assertions; disposable alert configuration restored to defaults after alert tests.
- The Windows tray interactive test used a temporary admin API key and temporary `%APPDATA%` directory, both removed afterwards; `Open Mallard` browser launch was intentionally not clicked during automation to avoid opening desktop windows.
- All test profile data, server jars, backups, SQLite metrics, generated credentials and caches remain outside the repository under the temporary profile directory and are not committed or packaged.
