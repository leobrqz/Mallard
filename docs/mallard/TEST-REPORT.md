# Mallard Item 107 — verification report and measurements

Date: 2026-12-15 (local Windows 11). Upstream baseline: Crafty Controller `v4.11.1`, commit `c5c08effa959d570075f951a364216ebd658ca22`.

## How it was tested

- Isolated disposable profile copy in `%TEMP%\mallard-107\crafty`, separate venv, local HTTPS port **8443**, Crafty self-signed cert.
- Real disposable Minecraft server managed by Crafty: **Paper 1.21.4 build 232** (SHA-256 verified), offline mode, flat world, port 25577. Real player `Alex` connected with an independent Node `minecraft-protocol` test client so player names in the overview, completion and palette came from the live Crafty ping, not fixtures.
- Headless Chrome via Playwright for Python (`executable_path` system Chrome, isolated browser contexts/profiles per role, `ignore_https_errors`), desktop 1440×900 and phone 390×844, light and dark themes.
- Three disposable test accounts/roles in the profile: admin (superuser), `viewer` (`Mallard Viewer`, Logs only), `operator` (role created though not separately browser-tested; admin + viewer cover superuser and restricted read-only), `outsider` (no roles).

## Automated checks and results

| Check | Command | Result |
| --- | --- | --- |
| Frontend type/Svelte check | `cd mallard/frontend && npm run check` | **0 errors** (12 non-blocking unused-CSS / a11y warnings) |
| Frontend production build | `npm run build` | **passed**; output `app/frontend/static/mallard/` (ignored) |
| Upstream Crafty test suite in profile copy | `python -m pytest -q` | **207 passed**, 281 warnings (10.69s) — see `evidence/pytest_upstream.out` |
| Mallard E2E + API + roles + themes + mobile | `python test_full.py` | **84 / 84 passed** — raw output `evidence/test_full.out` |
| Lifecycle / offline / full backend restart / reconnect | `python test_lifecycle.py` | **15 / 15 passed** — raw output `evidence/test_lifecycle.out` |
| Players / Performance / Backups / moderation / restore parity | `python test_parity.py` | **39 / 39 passed** — raw output `evidence/test_parity.out` |
| Mallard Bridge protocol + timeout + permissions (local test double) | `python test_bridge.py` | **14 / 14 passed** — raw output `evidence/test_bridge.out` |
| Real Paper Mallard Bridge plugin build + unit tests | `cd mallard/bridge-plugin && ./gradlew.bat clean build` | **BUILD SUCCESSFUL**, **30 / 30 JUnit tests passed**; jar `build/libs/MallardBridge-1.0.0.jar` (ignored) |
| Real Paper plugin live integration (Paper 1.21.4) | `python test_bridge_live.py` | **17 / 17 passed** — raw output `evidence/test_bridge_live.out` |
| Preserved OpenMetrics endpoints | `python test_metrics.py` | panel/host/server metrics 200 with real values; viewer host 403; viewer server 200 — `evidence/metrics.out` |
| Files / Host / Settings & integrations | `python test_files_host_settings.py` | **30 / 30 passed** — raw output `evidence/test_files_host_settings.out` |
| Schedules create/edit/toggle/run/delete | `python test_schedules.py` | **23 / 23 passed** — raw output `evidence/test_schedules.out` |
| Config page read/save/permission/mobile | `python test_config.py` | **8 / 8 passed** — raw output `evidence/test_config.out` |
| Update center state/build selection/custom URL/apply guard/permissions/mobile | `python test_update.py` | **37 / 37 passed** — raw output `evidence/test_update.out` |
| Webhooks CRUD / secret masking / permission / mobile | `python test_webhooks.py` | **24 / 24 passed** — raw output `evidence/test_webhooks.out` |
| Users & roles CRUD / permission masks / auth / mobile | `python test_access.py` | **17 / 17 passed** — raw output `evidence/test_access.out` |
| Security self-service: API keys / TOTP MFA / recovery / backup-code login / mobile | `python test_security.py` | **35 / 35 passed** — raw output `evidence/test_security.out` |
| Backup policy CRUD / validation / persistence / permission / mobile | `python test_backup_policy.py` | **27 / 27 passed** — raw output `evidence/test_backup_policy.out` |
| Audit log list/search/filters/permission/mobile | `python test_audit.py` | **8 / 8 passed** — raw output `evidence/test_audit.out` |
| Windows tray unit tests / clippy / release build | `cd tray && cargo test && cargo clippy --all-targets && cargo build --release` | **81 / 81 passed**, clippy clean, release build succeeded — outputs `evidence/tray_test.out`, `tray_clippy.out`, `tray_build.out` |
| Windows tray one-shot live status against real profile | `mallard-tray.exe --print-status` (temporary API key + temp APPDATA) | exit 0; panel online 4.11.1, Paper 1.21.4 running server real players/version, exit confirmation lists running server — `evidence/tray_live_status.out` |
| Initial measurements | `python bench.py` | `evidence/benchmark.json` |

Test scripts as executed are archived in `evidence/scripts/` (`test_full.py`, `test_lifecycle.py`, `bench.py`). They read the disposable profile's generated admin password from its `app/config/default-creds.txt`; no real credentials are stored in them.

### Notable E2E assertions covered (84 + 15)

- Login screen at `/mallard/`; sign-in sets Crafty session cookie; redirect to Overview; reload preserves dark theme; logout works.
- Real Overview values: `Paper 1.21.4`, real player `Alex`, real process CPU/memory, backup state `Standby` shown as no completed backup, TPS/MSPT honestly `Not reported`, real timeline samples with gaps, real recent console lines.
- Console: live badge; real log lines; **no empty live-log artifacts**; `ga` ranks gamemode/gamerule/defaultgamemode; arrows move active row; Escape dismisses; Tab accepts command with trailing space; `gamemode ` lists modes; `gamemode creative ` lists real `Alex` and selectors `@a @p @r @s`; `Al` filters to `Alex`; Tab replaces only current argument; `whitelist add Al` → `Alex`; **Enter accepts without sending**; **Enter with no popup does not send**; unknown command gets non-blocking hint; Ctrl+Enter executes via backend and live WebSocket log arrives; Send button executes; ↑/↓ history bounded and sensitive `op Alex` excluded; severity filter + search; pause keeps scroll position and counts new lines; jump-to-latest; clipboard copy; socket drop shows reconnecting banner + disabled Send + reconnects + resyncs and commands work again.
- Palette: Ctrl+K opens; `lag 15m` → Overview range 15m; `console survival` → Console; `player Alex` → Overview selected player detail; `restart` shows target + "1 player online: Alex" and cancel closes; `backup now` honestly says not wired and offers preserved Crafty panel; Escape closes.
- Mobile 390×844: no page horizontal overflow on Overview or Console; nav drawer opens; console autocomplete popup visible; light/dark captures inspected.
- Role isolation: viewer sees Overview read-only (actions disabled), Console Snapshot/Read-only, disabled input, no live socket; backend returns **403** for viewer execute/action/unknown-server; live socket closed with **1008** for viewer; outsider shows "No servers assigned yet", `/me` returns zero servers, backend overview **403**; unauthenticated overview/execute **403**.
- Backend validation: empty, multiline, >512 char and non-string commands **400**; unknown action / `clone_server` **404**; leading slash normalized and accepted **200**; execute while offline **409 SERVER_OFFLINE**; action whitelist only start/stop/restart.
- Lifecycle: Stop via confirmation names target + affected player; Overview flips offline with honest empty player/alert states; Console offline banner and disabled Send; Ctrl+Enter refuses with hint; full Crafty process restart while Console is open shows Reconnecting then reconnects; UI Start brings server online; Console live logs and `say lifecycle-…` work after restart.
- Legacy preservation: `/login` 200; `/panel/dashboard` 302/200; `/mallard/` served by same Python origin as `text/html`.
- **Parity (39/39):** Players page shows two real online players (`Alex`, `Steve`); real operator badge from `ops.json`; Op/Deop Steve through confirmations updates `ops.json` and UI; Ban with reason adds `banned-players.json` row (reason + source), removes player from live online list, Unban removes row; viewer/operator moderation rejected 403, banned list hidden without `Players`. Performance page renders real ECharts canvas, range `15m` updates URL/chart, honest Not reported/Not collected states, host snapshot, warnings list. Backups page lists real policy and real archives; palette `backup now` opens policy confirmation; Run backup creates a real ~236.7 MB zip shown in table and on Overview; archive downloads through preserved Crafty route (HTTP 200, 248 MB); Restore confirmation warns about replacing server directory; server stopped, restore queued and files restored on disk, server started again successfully. Viewer/operator denied backups list/run 403.
- **Bridge (14/14):** with backend env pointing to a local protocol test double (not bundled in production), Console shows `Enhanced mode · Mallard Bridge`; bridge supplies plugin commands and contextual args with `BRIDGE` origin before local fallbacks; Tab accepts bridge suggestion; slow stub triggers non-blocking timeout notice while local suggestions remain usable; suggest endpoint returns bridge suggestions 200, timeout 504, context merges bridge catalogue command; viewer (Logs only) 403, operator (Commands+Terminal+Logs) 200, unauthenticated 403. Without env the bridge reports Basic mode / "Paper bridge not installed".
- **Real Paper Bridge plugin (17/17):** jar built from `mallard/bridge-plugin` installed into the disposable Paper 1.21.4 profile (`plugins/MallardBridge/config.yml` token, Crafty started with `MALLARD_BRIDGE_URL=http://127.0.0.1:8765` + `MALLARD_BRIDGE_TOKEN`). Plugin `/health` requires Bearer auth (401 missing/wrong token), returns `{"status":"ok","version":"1"}`, rejects POST 405; `/catalog` returned **98 real command labels** from 199 registry entries (`advancement`, `attribute`, `ban`, …, `gamemode`, …); `/suggest?line=gamemode c&cursor=10` returned `creative` from real TabCompleter; backend reported `enhanced` / `mallard-bridge-http`; console context merged 20 bridge-labeled commands; backend `/console/suggest` proxied `creative` and `gamemode`/`gamerule` prefixes; viewer (Logs only) 403; Console UI showed `Enhanced mode — Mallard Bridge`, `BRIDGE` origin suggestions ranked before local `VANILLA` fallbacks, real `gamemode ` args (`Alex`, `Steve`, `adventure`, `creative`, `spectator`, `survival`), Tab accepted (`gamemode Alex `), and normal command execution still went through Crafty's audited path; no page errors. Integration fixes: namespaced Bukkit keys (`minecraft:gamemode` etc.) mapped to plain labels, Brigadier completion fallback restored for vanilla args, backend suggest handler reads raw query args so trailing spaces survive for argument context.
- **Windows Rust tray (81/81 + live):** unit tests cover config defaults/parsing/env overrides/token redaction/control-char rejection/URL validation, API payload parsing and bearer headers (never auth on `/api/v2/`), panel/game health summarization and honest unknown states, alerts derivation/transition log, exit-confirmation decisions (running with real counts, unknown status/player count, missing/rejected token, unreachable panel, pending first poll), menu escaping/truncation/wide copy, original duck icon pixels, real Win32 named mutex exclusion and GDI icon creation. Clippy clean and release build succeeded. Live `--print-status` against the disposable Crafty 4.11.1 HTTPS profile (self-signed, `allow_invalid_certs: true`, temporary admin API key deleted afterwards) reported `Panel: Online (4.11.1)`, `Game: Running — 0 players online`, `Survival — Running`, `0/10 players online`, `Paper 1.21.4`, no active alerts, and Exit confirmation listing `Survival — running — 0/10 players online`; token was not present in output. Interactive tray menu clicks, message-box button interaction and browser launch were not click-tested (manual desktop pass pending); alerts are local in-memory, no persistence.
- Screenshots: `129-security-empty-dark.png` / `130-security-key-form-dark.png` / `131-security-token-dark.png` / `132-security-totp-setup-dark.png` / `133-security-recovery-codes-dark.png` / `134-login-mfa-dark.png` / `135-mobile-security-dark.png`.
- **OpenMetrics:** admin session gets 200 `text/plain; version=0.0.4` from `/metrics/` (panel Python metrics), `/metrics/host/` (`CPU_Usage`, `Mem_Usage`) and `/metrics/servers/{id}/` (`CPU_Usage`, `Mem_Usage`, `Minecraft_Version_info` = `Paper 1.21.4`, `online_players` real). Viewer: host 403; server metrics 200 because upstream requires server access only.
- **Files/Host/Settings (30/30):** traversal `../` rejected 400; binary `server.jar` content 415; viewer files/create 403, host/integrations read allowed with membership; real directory listing; real `server.properties` opened, edited, saved to disk via Ctrl+S; create/rename/upload/delete files verified on disk; folder breadcrumb navigation; Host live psutil/stdlib counters + sparkline paths + distinct Java process section; Settings theme switching, account/permissions, OpenMetrics paths + clipboard copy, honest bridge/Plan/spark statuses; mobile 390×844 no page overflow on Files/Settings/Host.
- **Schedules (23/23):** invalid start/cron/backup policy/action/multiline rejected 400; API-created disabled backup schedule deleted; viewer/unauth 403; UI created cron command task persisted with `next_run`; Run now confirmation named task/target/command and executed the command via Crafty queue (verified in console log); disable/enable persisted; edit updated name/interval/start time/enabled; backup action form listed real policy; mobile no overflow; delete removed from UI and DB; no page errors.

## Measured initial readings (same local machine, warm run)

Raw data: `evidence/benchmark.json`.

| Measurement | Observed | Notes |
| --- | --- | --- |
| Upstream fresh-profile startup to "Crafty has fully started" | ~9 s (10:11:14 → 10:11:23 in baseline log) | warm restart ~7 s (10:38:00 → 10:38:07) |
| Login page load (goto networkidle) | **693.1 ms** | headless Chrome, local HTTPS |
| Login submit → Overview usable (timeline rendered) | **892.5 ms** | includes first live on-demand stats ping (psutil CPU sample ~0.5 s) on cache miss; cached polls are faster |
| Console local autocomplete input event → painted dropdown (2 rAF) | **p50 33.5 ms / p95 34.5 ms** (29 query states) | includes two ~16.7 ms headless animation frames; under the 50 ms indexed target on this machine; indicative only, not a warmed-network benchmark |
| API `/api/v3/mallard/me` | p50 8.6 ms / p95 9.4 ms | 25 local requests |
| API Overview 1h (history + logs + host + live stats cache) | p50 83.9 ms / p95 86.0 ms | Crafty history SQLite + host stats + log tail; live ping cache 3.5 s |
| API Console context | p50 14.4 ms / p95 15.3 ms | catalog + initial logs + stats |
| API Console logs limit 200 | p50 5.4 ms / p95 5.7 ms | terminal buffer / log tail |
| Crafty Python backend memory | **~89.4 MB RSS** (~70.7 MB private) | measured main `main.py` process; separate 4.1 MB launcher shim also present |
| Paper 1.21.4 Java process memory | **~847 MB RSS** | separate from panel process |
| Host at measurement | CPU ~5–8% (6 cores), RAM ~55–57% (18.3 / 31.9 GB) | Crafty host sample |
| Backend real backup measurement | 236.7 MB archive created in ~9–10 s; restore + UI re-start verified | disposable flat world + Paper libraries/jar included in server directory |
| Frontend build | initial JS 286.9 KB (gzip ~91 KB), CSS 111.6 KB (gzip ~20 KB), lazy ECharts chunk 482.8 KB (gzip 162.2 KB) + tiny chart wrappers, whole dist **1172.0 KB** with local font subsets | final production build; ECharts loads only on Overview/Performance |

**Comparable baseline caveat:** a rigorous before/after of the unmodified Crafty legacy UI (idle CPU, peak memory, legacy page weight, long-history rendering and backup workload) was not captured in this slice; the startup timings above and the current backend/process/API figures are the initial comparable numbers for the next stage. Publish observed results separately from the spec targets.

## Curated screenshots (absolute paths)

All under `C:\Users\Conta\OneDrive\Documentos\Projetos\Mallard\docs\mallard\evidence\screenshots\`:

- `01-login.png` — Mallard sign-in, light theme
- `10-overview-light.png` — Overview light, real Paper 1.21.4 / Alex / timeline
- `18-overview-dark-15m.png` — Overview dark, `15m` timeline
- `18-overview-player-dark.png` — Overview dark, player `Alex` selected from palette
- `19-confirm-restart-dark.png` — palette restart confirmation with target and affected player
- `13-console-log-light.png` — Console light, live logs
- `11-console-autocomplete-player-light.png` — `gamemode creative` completion with real `Alex` + selectors
- `14-console-autocomplete-dark.png` — Console dark, `ga` completion
- `12-console-reconnecting-light.png` — socket drop, reconnecting banner, Send disabled
- `16-palette-lag-dark.png` — Ctrl+K palette `lag 15m`
- `20-mobile-overview-dark.png` — phone 390×844 Overview dark
- `23-mobile-console-autocomplete-dark.png` — phone Console autocomplete
- `25-mobile-overview-light.png` — phone Overview light
- `26-viewer-console-light.png` — Logs-only role snapshot/read-only console
- `27-outsider-empty-light.png` — no-role user honest empty state
- `31-overview-offline-dark.png` — server stopped: offline Overview
- `32-console-offline-dark.png` — server stopped: offline Console
- `33-overview-online-after-restart-dark.png` — Overview online after full backend restart + UI Start
- `34-console-online-after-restart-dark.png` — Console live again after full backend restart
- `40-players-dark.png` / `60-players-dark.png` — Players dark: real online players, operator badge, moderation controls
- `41-players-banned-dark.png` — Players with real ban row (reason + source) and Unban
- `42-performance-dark.png` / `61-performance-dark.png` — Performance dark: real aligned CPU %/memory %/players timeline, warnings, host snapshot
- `44-backups-archive-dark.png` / `62-backups-dark.png` / `63-backups-light.png` — Backups policies, real archives, run/download/restore states
- `45-restore-confirm-dark.png` — restore confirmation warning about replacing server directory
- `50-console-bridge-plugin-dark.png` — Enhanced mode bridge plugin command suggestions (`BRIDGE` origin, local test double)
- `51-console-bridge-args-dark.png` — Enhanced mode bridge contextual arguments ahead of local fallbacks (local test double)
- `110-console-bridge-live-dark.png` — real Paper plugin suggestions in Console (`ga` → `gamemode`/`gamerule` with `BRIDGE` origin)
- `111-console-bridge-live-args-dark.png` — real Paper plugin argument completions for `gamemode `
- `64-players-light.png` / `65-overview-light-with-backup.png` — Players light; Overview light with real latest backup archive
- `66-mobile-performance-dark.png` / `67-mobile-backups-dark.png` / `68-mobile-players-dark.png` — phone 390×844 new pages
- `70-host-dark.png` — Host page: real host counters, CPU sparkline vs Java process, disk/network I/O, uptime
- `71-files-dark.png` / `72-files-plugins-dark.png` — Files directory browser + editor and plugins folder navigation
- `73-settings-dark.png` / `74-settings-light.png` — Settings: theme, account, permissions matrix, OpenMetrics endpoints, bridge/Plan/spark status
- `75-mobile-files-dark.png` / `76-mobile-settings-dark.png` — phone Files and Settings
- `80-schedules-empty-dark.png` / `81-schedule-form-dark.png` / `82-schedules-list-dark.png` / `83-mobile-schedules-dark.png` — Schedules empty state, create/edit modal, real task list, phone view
- `90-config-dark.png` / `91-mobile-config-dark.png` — Config page desktop and phone (real server fields, dirty/save flow via Crafty API)
- **Config (8/8):** viewer PATCH rejected 403; admin page loaded real name/jar/launch command/log paths; autostart delay 10→12 saved via PATCH and persisted in Crafty API, then restored to 10; unsaved banner; mobile no overflow; no page errors.
- **Update center (37/37):** viewer GET/PATCH 403, unauth apply 403; admin GET exposes 2 real cached categories (71 Paper versions including 1.21.4), executable `server.jar`, initial source-empty state; 7 malformed PATCH bodies rejected 400 (unknown field, non-boolean watcher, incomplete/unknown build selection, non-HTTPS URL, whitespace URL, selection+custom URL conflict); apply without URL 400 `NO_UPDATE_URL`; temporary non-superuser config role/user could read (with `superuser:false`, no URL disclosure), toggle watcher, and was rejected 403 `NOT_AUTHORIZED` for custom URL; cleanup verified. UI: Config links to Mallard Update center; real categories/types/versions populated; enabled/source-empty states; saved Paper 1.21.4 -> persisted `https://jars.arcadiatech.org/paper/1.21.4/paper.jar` masked as `https://jars.arcadiatech.org/…`; watcher enabled + next check; Apply confirmation named server/executable/source/player impact and Cancel queued nothing; non-HTTPS custom URL inline error; superuser custom URL saved/masked/custom-selected; clearing URL disabled apply; disabling watcher restored original empty URL + watcher false; mobile 390px no overflow; viewer sees restricted state; no page errors. Screenshots `120-update-center-dark.png` / `121-update-source-saved-dark.png` / `122-mobile-update-dark.png`.
- **Webhooks (24/24):** viewer/unauth 403; invalid URL/provider/trigger/color/empty triggers 400; API create/toggle/partial PATCH (keeps stored URL)/delete; secret token NEVER present in list JSON, page text or page HTML (only masked `https://discord.com/…`); real providers and trigger event list with variables; UI create/edit (empty password input + stored masked hint)/toggle/delete confirmation; mobile no overflow; no page errors.
- **Audit log (8/8):** real entries loaded; columns time/actor/target/action/source IP; search `via Mallard` finds Mallard actions; panel target filter excludes server entries; actor filter narrows; mobile no overflow; non-superuser denied state; no page errors. Screenshots `105-audit-dark.png` / `106-mobile-audit-dark.png`.
- **Backup policy CRUD (27/27):** viewer PATCH/create 403, unauth create 403, default delete 405; validation 400 for short name, unknown type, negative/boolean max_backups, multiline before command, `..` traversal and absolute excluded dirs, unknown fields; API create persisted real name/type/retention/compress/shutdown/before/after/excluded dirs/default false/enabled true; duplicate name 409; API delete; UI edit modal real values, max_backups 0→3 + before command saved/restored; default policy has no Delete action; UI create with retention/compress/before/excluded dirs persisted; Delete confirmation names policy and warns about linked schedules/archives on disk; UI/DB delete removed policy; inline short-name error; mobile no overflow; no page errors. Screenshots `103-backup-policy-dark.png` / `123-create-backup-policy-dark.png` / `124-mobile-backups-policy-dark.png`.
- **Security / MFA / API keys (35/35):** temp non-superuser user; unauth `/security` 403; security API contains no token/secret fields; disabled-passkey state links preserved config; non-superuser key modal hides full-access and disables unheld Crafty bits; created API key `Security Test Key` issued a JWT shown once (not present in page text/HTML after close), authenticated external API calls as the user, remained limited by the account role (console execute 403 without Commands) and could not mint another key; token reissue confirmation + secret modal; delete confirmation; key removed and old token rejected 403. TOTP setup modal showed secret + `otpauth://totp/Mallard%3Amallard_sec?...`; wrong code rejected inline; real `pyotp` code verified; six one-time recovery codes shown then removed from DOM; backend state showed 1 method + count 6; password-only Mallard login failed and revealed MFA field (no session); TOTP login succeeded; recovery-code renewal issued six fresh codes persisted; backup-code login succeeded and burned one code (count 5); method removal restored password-only login; mobile 390px no overflow; no page errors; temp user/keys cleaned up.
- **Users & roles (17/17):** viewer/unauth `/access` 403; real users/roles loaded; UI-created user assigned a role could sign in through Crafty auth and received exactly that role's server access; disabling blocked login (`ACCOUNT_DISABLED`); delete removed user; UI-created role persisted mask `00100100` (Logs+Files), edit added Commands, delete removed role; mobile no overflow; non-superuser page shows honest denied state; no page errors.
- `100-access-dark.png` / `101-role-form-dark.png` / `102-mobile-access-dark.png` — Users & roles list, role permission-matrix modal, phone view.
- `95-webhooks-empty-dark.png` / `96-webhook-form-dark.png` / `97-webhooks-list-dark.png` / `98-mobile-webhooks-dark.png` — Webhooks empty state, create modal, masked list, phone view.

## Limits observed / not covered

- Paper Bridge enhanced completion is implemented end-to-end: backend/client/protocol, optional Paper plugin source in `mallard/bridge-plugin/`, 30 JUnit tests and 17/17 live Paper 1.21.4 integration. The plugin jar is built into an ignored directory and is not installed by default; without both bridge env vars Mallard stays in Basic mode. Argument suggestions use registered command `TabCompleter`s on the server thread with a 150 ms timeout plus a Brigadier completion fallback; completers that need a player context may return nothing, and suggestions are not filtered per Mallard user (the backend still enforces session/server/Commands permissions, and the plugin never executes commands). TPS/MSPT, GC, entities, chunks are unavailable and shown honestly as Not reported/Not collected.
- Local command catalogue is curated vanilla + Paper subset; with the real plugin installed, bridge suggestions come from the live command registry and real completers. Player UUIDs not supplied by Crafty's live ping sample.
- Update center Apply was intentionally not fired against the disposable Paper server (it would back up and replace the live test jar); the confirmation/cancel path, backend validation, permission gates and `NO_UPDATE_URL` guard were tested, while Crafty's own executable update pipeline remains covered by upstream behavior. Apply is restricted to Minecraft Java servers in Mallard; other types use the linked legacy Update Center.
- Windows tray GUI menu clicks/dialogs/browser launch were not click-tested interactively (CLI end-to-end, GUI process smoke test, mutex and real Win32 dialog code compile/unit-tested); tray Exit only closes the tray and never stops panel/Paper; alerts are local in-memory only; no installer/autostart/signing.
- Passkey registration is implemented (WebAuthn options conversion + `navigator.credentials.create` + verify endpoint) and list/delete plus the honest disabled state were tested, but live hardware/platform-authenticator registration was not exercised in headless Chrome because passkey auth is disabled in the disposable profile; passkey sign-in remains on the preserved Crafty login page (Mallard login covers password + TOTP/backup code).
- Remaining next-stage areas: support-log packaging, session history/playtime, Plan/spark adapters, Discord alerts, additional selective Rust components (host sampling/log parsing/backup processing) and full legacy workflow parity matrix. OpenMetrics endpoints are preserved and verified but no Prometheus server was deployed.
- Live stats now ping on demand with a short cache for Overview/Players freshness (CPU sample ~0.5 s on cache miss); monitor host cost under multi-session load and consider a shared collector stream next.
- Frontend check has non-blocking warnings (unused CSS selectors and one noninteractive tabindex warning on the log scroller); no type errors.
- Self-signed certificate warning on local HTTPS is expected; production TLS/proxy setup is unchanged from upstream.
