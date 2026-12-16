# Mallard Tray (Windows)

Native Windows notification-area entry point for Mallard, implemented in Rust under `tray/` only. It reports **panel health** and **game health** separately, opens the Mallard dashboard, shows request-time status and locally observed alerts, and provides an explicit Exit guarded by a real Windows confirmation dialog.

- Original Mallard branding: the tray mark is an original duck graphic rasterised in code (`src/branding.rs`); no upstream or third-party artwork is bundled.
- English UI.
- License: GPLv3 (`GPL-3.0-only`; see [`../LICENSE`](../LICENSE) and [`../NOTICE.md`](../NOTICE.md)). All source files carry an SPDX header.
- Windows-specific code is isolated in `src/platform_windows.rs` and the Windows-only path in `src/main.rs`. The configuration, API payload, health, alert, exit-confirmation and state modules are platform-independent and unit tested.

## Layout

| Path | Purpose |
| --- | --- |
| `Cargo.toml`, `Cargo.lock` | Crate manifest and pinned dependency graph |
| `src/main.rs` | Entry point, CLI flags (`--print-status`, `--version`, `--help`), Windows GUI startup |
| `src/platform_windows.rs` | Single-instance mutex, hidden Win32 window, `Shell_NotifyIconW` tray icon/menu, `MessageBoxW` dialogs, `ShellExecuteW` browser launch, GDI icon creation, polling worker |
| `src/api.rs` | Blocking reqwest client for the Mallard/Crafty v2 API |
| `src/config.rs` | `%APPDATA%\Mallard\tray.json` loading, validation, env overrides, URL normalization |
| `src/payload.rs` | Parsers for `/api/v2/`, `/api/v2/servers/`, `/api/v2/servers/{id}/stats/` |
| `src/model.rs`, `src/state.rs` | Health data model and thread-safe tray state |
| `src/health.rs` | Panel/game summaries, menu lines, tooltip, "Server status..." dialog text |
| `src/alerts.rs` | Active alert derivation, observed transition log, "Recent alerts..." dialog text |
| `src/exit_flow.rs` | Exit confirmation decision and dialog text |
| `src/branding.rs` | Original 32x32 duck icon generator (RGBA) |
| `src/util.rs` | Truncation, age formatting, menu escaping, wide fixed-buffer copy, percent encoding |

## Requirements and build

Tested on Windows 11 with `cargo 1.99.0` and `rustc 1.99.0` (Rust edition 2021). No Docker, Node.js, Python or Mingw toolchain is needed to build the tray; the MSVC Rust toolchain is used.

```powershell
cd tray
cargo test
cargo build --release
```

The release binary is `tray\target\release\mallard-tray.exe`. Release builds use the Windows GUI subsystem, so no console window appears when the tray starts. Debug builds keep the console subsystem for development.

Dependencies:

- `reqwest 0.12` (blocking, rustls TLS, no default features), `serde`, `serde_json`, `url`
- `windows 0.58` (target-gated to Windows) with Foundation, GDI, Security, LibraryLoader, Threading, Shell and WindowsAndMessaging features

The tray uses the `windows` crate directly instead of `tray-icon` + `winit`/`tao`: the Win32 surface needed is small (one hidden window, `Shell_NotifyIconW`, `TrackPopupMenu`, `MessageBoxW`, `ShellExecuteW`), and this keeps the dependency graph and binary startup work smaller. `tray-icon`/`winit` are not required at runtime.

### Run

```powershell
# Start the tray (single instance per signed-in Windows session)
.\target\release\mallard-tray.exe

# One-shot health poll for automation or diagnostics
.\target\release\mallard-tray.exe --print-status > status.txt
.\target\release\mallard-tray.exe --version
.\target\release\mallard-tray.exe --help
```

`--print-status` prints the configuration path/URL (never the token), the Server status text, Recent alerts text and the Exit confirmation text from one real poll, then exits. Because release builds are GUI-subsystem binaries, run it with redirected/captured stdout (as above) or use the debug binary from an interactive console.

## Configuration

File: `%APPDATA%\Mallard\tray.json` (fallback `%USERPROFILE%\AppData\Roaming\Mallard\tray.json`). A missing file is normal and uses defaults. Malformed JSON, invalid values or an unreadable file show a startup error dialog and exit with code 1. Unknown keys are ignored.

| Key | Type | Default | Notes |
| --- | --- | --- | --- |
| `url` | string | `https://127.0.0.1:8443` | Must be `http://` or `https://`, have a host, no embedded credentials, no query/fragment. Trailing `/` normalized; a path prefix is preserved for API calls. |
| `api_token` | string, optional | none | Crafty/Mallard API key sent as `Authorization: Bearer <token>` only to the configured origin. Empty/whitespace is treated as not configured. Never logged, displayed, or included in `Debug` output. Control characters are rejected. |
| `allow_invalid_certs` | boolean, optional | `false` | Explicit opt-in to disable TLS certificate verification. See trade-off below. |
| `poll_interval_seconds` | integer, optional | `10` | Allowed range 3..3600 seconds. |

Environment overrides (take precedence over the file; whitespace-only/empty values are ignored):

- `MALLARD_URL` — must pass the same URL validation as `url`
- `MALLARD_API_TOKEN` — replaces the file token; never log or commit it

Example `%APPDATA%\Mallard\tray.json`:

```json
{
  "url": "https://127.0.0.1:8443",
  "api_token": "paste-your-api-key-here",
  "allow_invalid_certs": true,
  "poll_interval_seconds": 10
}
```

### TLS and `allow_invalid_certs` trade-off

TLS verification is **enabled by default** (`allow_invalid_certs` defaults to `false`). Nothing bypasses certificate checks implicitly.

The stock local Mallard/Crafty backend serves `https://127.0.0.1:8443` with a **self-signed certificate** (see `../README.md` and `app/classes/helpers/helpers.py`). With the secure default, the tray reports `Panel: Unreachable` with the certificate error until you either:

1. explicitly opt in for a panel you trust by setting `"allow_invalid_certs": true` in `tray.json`, or
2. put a trusted certificate / local TLS-terminating proxy in front of the panel and point `url` at it.

Trade-off: setting `allow_invalid_certs: true` disables certificate and hostname verification for **all** requests to the configured URL, including the request carrying the bearer token. That makes the token and health data impersonable by anyone able to intercept or redirect that connection. Only enable it for a trusted local/private panel (loopback or private overlay such as Tailscale). It is never enabled by default and cannot be enabled through environment variables. If you need verification with a private CA, use a trusted certificate/proxy instead.

Other transport hardening:

- Redirects are disabled (`Policy::none()`), so a redirect cannot forward the bearer token to another origin.
- Environment/system HTTP proxies are disabled (`no_proxy`), so the token is only sent directly to the configured origin.
- `/api/v2/` is requested without an `Authorization` header.
- Protect the config file with appropriate Windows account ACLs; it holds the API key in plain text because no Windows Credential Manager integration exists yet.

## Backend API and polling

Endpoints and payload shapes were verified against the repository's backend code (read-only, no backend changes):

- `app/classes/web/routes/api/index_handler.py` — `GET /api/v2/` returns `{status:"ok", data:{version, message}}` without auth
- `app/classes/web/routes/api/api_handlers.py` — routes for `/api/v2/servers/`, `/api/v2/servers/{id}/`, `/api/v2/servers/{id}/stats/`
- `app/classes/web/routes/api/servers/index.py` — `GET /api/v2/servers/` returns the authorized server rows
- `app/classes/web/routes/api/servers/server/stats.py` + `app/classes/models/server_stats.py` — latest stats row fields
- `app/classes/web/base_handler.py` — `_auth_get_api_token()` accepts the `Authorization` header and strips the `Bearer ` prefix; API keys authenticate through the same path (also covered by `tests/classes/web/api/test_user_api_keys.py`)

One poll runs immediately at startup and then every `poll_interval_seconds`; **Refresh now** wakes the worker immediately. The sequence for each poll is:

1. `GET {base}/api/v2/` (no token). A valid `status:"ok"` response gives `Panel: Online (version)`; missing version is allowed. Non-2xx, non-JSON/non-ok payloads, timeouts and connection/TLS failures give `Panel: Unreachable` with the HTTP status or root cause (for example the certificate error).
2. If panel health is unreachable, game health is `Unknown — panel unreachable`; no game requests are made and no fake states are shown.
3. If panel health is online and no `api_token` is configured, game health is `Unknown — API token required`; no authenticated request is sent.
4. With a token, `GET {base}/api/v2/servers/` with `Authorization: Bearer <token>`. HTTP 401/403 gives `Unknown — API token rejected (HTTP n)`; other HTTP/network/parse failures give `Unknown — server list unavailable` with detail.
5. An empty server list gives `Game: No servers configured`. Otherwise, for every server row the tray calls `GET {base}/api/v2/servers/{percent-encoded-id}/stats/` with the same header.

Server-state rules (all honest about missing data):

- `running: true` → Running. If `int_ping_results` is explicitly `false`, the player count is **unknown** (Crafty stores placeholder false/zero values when its game ping fails), never 0.
- Player counts come from numeric `online`/`max` only (or a nested `players` JSON object when top-level fields are absent). Booleans/missing values become unknown.
- Player names are parsed from the `players` field as a JSON array/object, a JSON string, or a Python-style list string (the stats column has stored several shapes across versions); names are shown as "reported", never as a complete online list unless the server reported them.
- `running: false` with `crashed: true` → Crashed (0 players online); `running: false` otherwise → Stopped (0 players online).
- Per-server stats failures, absent stats (`data` empty/null), or malformed stats mark only that server `Unknown` with a reason; other servers still report normally.

Game health and panel health are separate lines in the menu, tooltip and dialogs: an online panel with a missing token is shown as `Panel: Online (...) | Game: Unknown — API token required`.

## Tray menu, dialogs, alerts and Exit

Right-clicking the tray icon opens the native popup menu (left double-click opens Mallard):

- `Panel: ...` and `Game: ...` — disabled status lines updated on every poll
- **Open Mallard** — launches the configured `url` in the default browser via `ShellExecuteW("open", ...)`
- **Server status…** — native information dialog with panel status/URL/token state/last-checked age, game summary, and every server with status, player counts/names, crash/unknown reasons, version, world and last sample timestamp
- **Recent alerts…** (shows active count when non-zero) — native dialog with active alerts derived from the latest real snapshot plus transition events observed since the tray process started
- **Refresh now** — immediate poll
- **Exit Mallard Tray** — explicit, confirmation-guarded exit

### Recent alerts

The repository's backend has **no alerts feed endpoint** (the Overview page derives its own alerts from server data). The tray does not invent an endpoint or fabricate history. "Recent alerts" has two sections:

1. **Active alerts from the latest check** — panel unreachable, token missing/rejected, server-list failure, crashed servers, stopped servers, servers with unknown status, and running servers whose player count is unavailable.
2. **Recent events observed by the tray** — real transitions between consecutive polls while this tray process has been running: panel became unreachable / reachable again, game health unavailable / available again, server started/stopped/crashed/lost status/recovered. At most 20 events are kept in memory; the first poll is baseline only (active alerts still show startup problems). Nothing is persisted across restarts.

### Exit behavior and confirmation

Exiting the tray **never stops the Mallard panel or any Paper/game server**, and closing a browser tab never stops Paper either. The tray is an observer/launcher, not the panel process supervisor.

Even though exit only closes the tray icon, the Exit action is guarded conservatively so an operator never leaves active players unnoticed:

- If at least one server is Running, or any server's status is Unknown, or game health itself is Unknown (panel unreachable, token required, token rejected, server-list request failed), or no health check has completed yet, clicking **Exit Mallard Tray** opens a real Win32 `MessageBoxW` confirmation (`OK`/`Cancel`, warning icon, **Cancel is the default**).
- The dialog lists every running server with its real player count (`2/20 players online (reported: Alex, Steve)`), explicitly says `player count unknown` when the ping did not report one, lists unknown-state servers with their reason, or — when game health is unknown — says honestly that the tray cannot verify which servers are active and why. It never shows fabricated servers or zero player counts.
- The dialog states that exiting only closes the tray and that the panel, game servers and connected players are unaffected. Exit proceeds only if the user confirms; Cancel keeps the tray running.
- If every server is known Stopped/Crashed (or the authenticated panel reports no servers), Exit closes immediately without a dialog.
- The decision uses the latest completed poll snapshot and the confirmation dialog runs on the UI thread; clicking Exit never blocks on network timeouts. If the first poll has not finished yet, state is treated as unknown and confirmation is still required.

### Duplicate-instance guard

On Windows startup the GUI path acquires the named mutex `Local\MallardTray.SingleInstance.v1` (per signed-in session, so separate Windows users can each run their own tray). If it already exists, a native message box says Mallard Tray is already running and the second process exits without creating a tray icon. The mutex handle is released on clean exit. `--print-status` and `--help`/`--version` do not acquire the mutex, so they work while a tray instance is running.

## Limitations

- **Interactive menus/dialogs verified through Win32 automation**: `docs/mallard/evidence/scripts/test_tray_interactive.py` launches the real release `mallard-tray.exe` against the live disposable profile and drives the actual Win32 popup menu and `MessageBoxW`/`#32770` dialogs (**14/14**): hidden host window creation, duplicate-instance dialog, Server status dialog, Recent alerts dialog, Refresh now, Exit confirmation listing the running server and real player count, Cancel keeping the tray alive, OK exiting cleanly, and backend staying online after tray exit. The `Open Mallard` browser launch was intentionally not clicked during automation to avoid opening desktop browser windows.
- **No panel process lifecycle control**: the tray opens the dashboard but does not start, stop or restart the Mallard/Python backend process; "Exit" only exits the tray. MALLARD.md's "control the panel lifecycle" is therefore limited to observing panel health and opening the panel.
- **Alerts are local and in-memory in the tray**: the tray derives active alerts and transition events from real Crafty v2 responses; Mallard also has its own native alerts API/UI in the browser, and tray events are lost on tray exit.
- **Polling is sequential**: per poll, stats are fetched one server at a time; worst-case latency scales with server count × timeout. The minimum interval is 3 seconds, with no exponential backoff.
- **Tray-only activation**: launching a second instance shows a message box instead of signalling the existing instance to open its menu.
- **No installer/autostart/signing**: no Start-with-Windows shortcut, installer, code signing or auto-update is included.
- **Release CLI output needs redirection**: release binaries are GUI-subsystem; `--print-status` works when stdout is redirected or captured (as in the verification below), but an interactive console may not display it. Use `> status.txt` or the debug build.
- **Timestamps are shown verbatim**: `created` is displayed as supplied by the backend; the tray does not infer stale telemetry from it because timezone semantics of that field are ambiguous across hosts.
- Stats `online`/`max` from a running server whose ping failed are intentionally reported as unknown rather than 0; some legacy non-Minecraft server types may report fewer player fields, which then show as unknown.

## Observed verification

Environment: Windows 11, `cargo 1.99.0 (5f94df478 2026-08-27)`, `rustc 1.99.0 (b940084d7 2026-09-28)`, run from `tray/` on 2026-12-15.

### `cargo test` (after `cargo clean`)

The full log had 205 lines including dependency compilation (106 lines) before the final segment below. This is the exact observed final segment:

```text
    Finished `test` profile [unoptimized + debuginfo] target(s) in 1m 10s
     Running unittests src\lib.rs (target\debug\deps\mallard_tray-e5de3aa04e0c33f2.exe)

running 81 tests
test alerts::tests::healthy_snapshot_has_no_active_alerts ... ok
test alerts::tests::dialog_text_formats_active_and_recent_events ... ok
test alerts::tests::active_alerts_cover_panel_and_game_problems_honestly ... ok
test alerts::tests::first_observation_is_baseline_only ... ok
test alerts::tests::dialog_text_handles_empty_states ... ok
test alerts::tests::event_capacity_drops_oldest ... ok
test alerts::tests::menu_label_reflects_active_count ... ok
test alerts::tests::panel_outage_and_recovery_are_logged_once ... ok
test alerts::tests::token_issue_transitions_are_logged ... ok
test alerts::tests::server_transitions_are_logged ... ok
test api::tests::no_token_reports_panel_online_and_game_unknown_without_game_requests ... ok
test api::tests::panel_http_error_is_unreachable ... ok
test api::tests::invalid_panel_payload_is_unreachable_not_online ... ok
test api::tests::empty_server_list_reports_no_servers ... ok
test api::tests::fetches_panel_then_servers_and_stats_with_bearer_token ... ok
test api::tests::rejected_token_reports_unknown_game ... ok
test branding::tests::icon_contains_emerald_head_amber_bill_and_pale_body ... ok
test api::tests::server_list_http_error_is_request_failed ... ok
test config::tests::config_path_from_appdata_or_profile ... ok
test config::tests::debug_output_redacts_token ... ok
test config::tests::defaults_are_safe ... ok
test config::tests::empty_env_overrides_are_ignored ... ok
test config::tests::empty_token_is_treated_as_missing ... ok
test config::tests::endpoint_join_preserves_base_path ... ok
test config::tests::env_overrides_file_values ... ok
test config::tests::invalid_env_url_is_reported ... ok
test config::tests::missing_file_uses_defaults_and_env ... ok
test branding::tests::icon_has_transparent_corners_and_opaque_body ... ok
test branding::tests::icon_has_expected_dimensions_and_deterministic_output ... ok
test config::tests::parses_full_json_config ... ok
test config::tests::partial_json_uses_defaults ... ok
test api::tests::server_ids_are_percent_encoded_in_stats_path ... ok
test config::tests::rejects_bad_json_types_and_poll_intervals ... ok
test config::tests::rejects_control_characters_in_token ... ok
test config::tests::rejects_unsupported_or_dangerous_urls ... ok
test config::tests::truncates_trailing_slash_normalization ... ok
test exit_flow::tests::active_plus_unknown_player_listing ... ok
test exit_flow::tests::active_servers_require_confirmation_with_counts ... ok
test exit_flow::tests::all_servers_stopped_or_crashed_needs_no_confirmation ... ok
test exit_flow::tests::missing_or_rejected_token_requires_confirmation_without_fake_servers ... ok
test exit_flow::tests::no_servers_needs_no_confirmation ... ok
test exit_flow::tests::panel_unreachable_requires_confirmation_and_is_honest ... ok
test exit_flow::tests::pending_first_check_requires_confirmation_and_admits_unknown ... ok
test exit_flow::tests::request_failure_requires_confirmation ... ok
test exit_flow::tests::solo_unknown_status_requires_confirmation ... ok
test exit_flow::tests::unknown_player_count_is_explicit_never_zero ... ok
test exit_flow::tests::unknown_server_status_requires_confirmation_and_is_listed_honestly ... ok
test health::tests::names_are_capped_with_tail ... ok
test health::tests::all_running_and_all_stopped_phrases ... ok
test health::tests::no_servers_and_rejected_token_texts ... ok
test health::tests::panel_and_game_are_reported_separately_when_token_missing ... ok
test health::tests::panel_unreachable_keeps_game_unknown ... ok
test config::tests::reads_file_and_applies_env ... ok
test health::tests::status_dialog_lists_servers_players_and_extras ... ok
test health::tests::single_server_phrases ... ok
test health::tests::summarises_mixed_known_servers ... ok
test health::tests::tooltip_is_bounded_to_127_chars ... ok
test health::tests::unknown_player_count_text_is_honest ... ok
test payload::tests::server_list_parsing ... ok
test api::tests::stats_failure_marks_only_that_server_unknown ... ok
test payload::tests::panel_root_ok_with_and_without_version ... ok
test payload::tests::stats_crashed_and_stopped ... ok
test payload::tests::stats_missing_online_is_unknown_not_zero ... ok
test payload::tests::stats_missing_or_malformed_is_unknown ... ok
test payload::tests::stats_players_array_and_object_shapes ... ok
test payload::tests::stats_players_python_like_list_string ... ok
test payload::tests::stats_running_with_failed_ping_has_unknown_players_not_zero ... ok
test payload::tests::stats_running_with_json_object_players_string ... ok
test payload::tests::stats_running_zero_players_is_known_zero ... ok
test platform_windows::tests::single_instance_blocks_second_acquisition_until_released ... ok
test state::tests::starts_empty_and_then_tracks_snapshots ... ok
test util::tests::age_formatting ... ok
test util::tests::menu_label_escaping ... ok
test util::tests::percent_encoding ... ok
test util::tests::shorten_collapses_whitespace ... ok
test util::tests::truncation_respects_unicode_chars ... ok
test util::tests::wide_copy_does_not_split_surrogates ... ok
test util::tests::wide_copy_fits_and_terminates ... ok
test util::tests::wide_copy_keeps_short_string ... ok
test platform_windows::tests::duck_gdi_icon_is_created ... ok
test api::tests::connection_refused_is_panel_unreachable_and_game_unknown ... ok

test result: ok. 81 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 2.04s

     Running unittests src\main.rs (target\debug\deps\mallard_tray-2efbd5b938ac3081.exe)

running 0 tests

test result: ok. 0 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.00s

   Doc-tests mallard_tray

running 0 tests

test result: ok. 0 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.00s
```

### `cargo build --release`

The full log had 106 lines; the final lines are the exact observed end of the build:

```text
   Compiling base64 v0.22.1
   Compiling log v0.4.35
   Compiling reqwest v0.12.28
   Compiling windows v0.58.0
   Compiling mallard-tray v0.1.0 (C:\Users\Conta\OneDrive\Documentos\Projetos\Mallard\tray)
    Finished `release` profile [optimized] target(s) in 53.42s
```

### One-shot CLI and TLS verification (`--print-status`, release binary)

A Python harness (`verify_tray.py`, kept outside the repository) ran the release binary against a local mock backend implementing the verified v2 responses. Observed results:

```text
CASE DONE: HTTP with token + 3 servers exit=0 enc=utf-8
[ASSERTIONS OK] HTTP + token
CASE DONE: HTTP without token exit=0 enc=utf-8
[ASSERTIONS OK] HTTP no token
CASE DONE: HTTP with wrong token exit=0 enc=utf-8
[ASSERTIONS OK] HTTP rejected token
CASE DONE: Unreachable panel exit=0 enc=utf-8
[ASSERTIONS OK] unreachable
CASE DONE: HTTPS self-signed, allow_invalid_certs default false exit=0 enc=utf-8
[ASSERTIONS OK] HTTPS self-signed rejected by default
CASE DONE: HTTPS self-signed, allow_invalid_certs true (explicit opt-in) exit=0 enc=utf-8
[ASSERTIONS OK] HTTPS self-signed accepted only when opted in
ALL CHECKS PASSED
```

What those cases asserted:

- Panel request `/api/v2/` carried no `Authorization` header; `/api/v2/servers/` and each `/api/v2/servers/{id}/stats/` carried `Authorization: Bearer <token>`.
- With the token and three mock servers (one Running with 2/20 players Alex and Steve, one Stopped, one Crashed), output showed `Panel: Online (4.11.1)` and `Game: 1 of 3 running, 1 crashed — 2 players online`; Exit confirmation listed only `Survival — running — 2/20 players online (reported: Alex, Steve)` and not the stopped/crashed servers.
- Without a token only `/api/v2/` was called; output showed panel online and `Game: Unknown — API token required`; exit confirmation stated it cannot verify active servers.
- With a wrong token, the server list 403 produced `Game: Unknown — API token rejected (HTTP 403)`.
- Against a refused port, output showed `Panel: Unreachable — connection failed: ...` and `Game: Unknown — panel unreachable`.
- Against a Python HTTPS server with a fresh self-signed certificate (`openssl req -x509 ...`), default `allow_invalid_certs: false` failed at TLS (`invalid peer certificate: ...`) and reported panel unreachable, while explicit `"allow_invalid_certs": true` in a temporary `tray.json` succeeded and reported the same panel/game results.
- The token string never appeared in stdout in any case.

### GUI process smoke test (release binary)

A second harness launched `mallard-tray.exe` with no arguments against the mock backend, waited 4 seconds, checked the named mutex from Python via `CreateMutexW`/`GetLastError`, sent `WM_CLOSE` to the hidden window `MallardTrayHostWindow` (`FindWindowW`), and observed clean exit:

```text
alive_after_4s: True
mutex_before: False mutex_during: True err: 183
hidden_window_found: True WM_CLOSE_posted: True exit_code: 0
requests_seen: ['/api/v2/', '/api/v2/servers/', '/api/v2/servers/srv-1/stats/']
mutex_after_clean_exit: False
GUI SMOKE PASSED
```

This confirms the real release process creates its hidden window, adds the tray icon path without crashing, starts polling with the configured token, holds the single-instance mutex (`ERROR_ALREADY_EXISTS` = 183 for a second open), handles a clean close, and releases the mutex. Menu clicks, dialogs and browser launch remain untested interactively as noted under Limitations.

### Live profile verification (coordinator run)

After the unit tests and release build were re-run from the repository (`cargo test` **81 passed, 0 failed**; `cargo clippy --all-targets` clean; `cargo build --release` succeeded), `--print-status` was also run against the real disposable Crafty **4.11.1** HTTPS profile with Paper **1.21.4** running, using a temporary admin API key and a temporary `%APPDATA%` profile (deleted after the check; the token was redacted from output and is not committed). Raw output is archived as [`../docs/mallard/evidence/tray_live_status.out`](../docs/mallard/evidence/tray_live_status.out):

```text
Panel: Online (4.11.1)
Game: Running — 0 players online
Servers monitored: 1 server (1 running, 0 stopped, 0 crashed, 0 unknown)
• Survival — Running
    Players: 0/10 players online
    version Paper 1.21.4 · world Survival · last sample ...
... Exit confirmation lists: Survival — running — 0/10 players online
```

The run confirmed TLS opt-in only for the self-signed profile, bearer-token use for server/stats calls, honest separate panel/game health, and real player count/version from Crafty's stats API. Unit-test evidence archived in `docs/mallard/evidence/tray_test.out`, `tray_clippy.out` and `tray_build.out`.



### Interactive Windows tray verification (2026-12-16)

`docs/mallard/evidence/scripts/test_tray_interactive.py` ran the real release binary against the disposable HTTPS Mallard profile with Paper Survival running and a temporary admin API key; archived result is [`../docs/mallard/evidence/test_tray_interactive.out`](../docs/mallard/evidence/test_tray_interactive.out): **14/14 PASS**. It posted the tray callback message to the hidden `MallardTrayHostWindow`, navigated the real `#32768` popup menu with posted key messages, read the real Win32 dialogs, and confirmed:

- `Server status` dialog shows the panel URL/version, game running state and monitored server counts.
- `Recent alerts` dialog shows active/recent sections.
- `Refresh now` keeps the tray responsive.
- `Exit Mallard Tray` opens a real confirmation dialog listing `Survival` as running with the live player count, Cancel keeps the tray process/window alive, and confirming OK exits the tray with code 0 while `/api/v2/` on the backend keeps returning 200.
- A second instance is blocked by the real single-instance message box while the first stays alive.

## License

Mallard Tray is part of Mallard and is distributed under the GNU General Public License v3 (`GPL-3.0-only`); see [`../LICENSE`](../LICENSE). It is an original implementation with original branding and no copied upstream tray code or assets. Crafty Controller 4 attribution and modification notices for the combined derivative are in [`../NOTICE.md`](../NOTICE.md) and [`../README.md`](../README.md).
