# Mallard

Mallard is a self-hosted Minecraft server manager for one operator and a small group of friends. This repository is an independently branded derivative of **Crafty Controller 4** with a new Svelte 5 web interface served by the same Python backend on the same origin.

> **Derivative notice.** Based on Crafty Controller **v4.11.1** (`c5c08effa959d570075f951a364216ebd658ca22`, 18 November 2026), imported from [gitlab.com/crafty-controller/crafty-4](https://gitlab.com/crafty-controller/crafty-4) on 15 December 2026. Mallard modifies and extends that work on 15 December 2026 under the GNU General Public License v3.0. See [`docs/mallard/PROVENANCE.md`](docs/mallard/PROVENANCE.md) for exact provenance, license review and modifications, and [`docs/mallard/UPSTREAM_README.md`](docs/mallard/UPSTREAM_README.md) for the preserved upstream README.

Crafty Controller is © its respective authors and contributors; the original project and documentation live at [craftycontrol.com](https://craftycontrol.com) and [gitlab.com/crafty-controller/crafty-4](https://gitlab.com/crafty-controller/crafty-4). Mallard's duck mark, interface, local command catalogue and bridge boundary are original to this derivative. Legacy Crafty pages, assets and branding remain in place solely to keep the original administration workflows accessible.

## What works in this build (Item 107, first vertical slice)

Mallard is served at **`/mallard/`** by the Crafty Python backend (Tornado) on the same HTTPS origin as the preserved legacy panel. The compiled frontend is plain static HTML/CSS/JS; Node.js is only needed to build it.

- **Sign-in and server isolation** — Mallard uses Crafty's session cookie and `/api/v2/auth/login/`. Every new `/api/v3/mallard/*` route and `/ws/mallard` checks access and per-server permissions on the server: `Commands`, `Terminal`, `Logs`, `Backup`, `Files`, `Config`, `Players`, `Schedule`. Roles are enforced by the backend, not just hidden in the UI.
- **Overview** — reachability, online players and real names from the live Crafty ping sample, process CPU/memory, host snapshot, latest recorded backup state, active alerts derived from real state, real Crafty time-series samples in an aligned ECharts timeline (`15m`, `1h`, `6h`, `24h`), recent console lines, and honest offline/empty states. TPS/MSPT are explicitly shown as **Not reported** because Crafty's ping does not provide them; no value is invented.
- **Console** — live WebSocket log stream with reconnect/backoff and resync, bounded history (1000 lines client, bounded server tail), windowed rendering (only visible rows), local search, severity filters, pause/jump-to-latest, copy, and disabled submission while the server is offline or the live stream is disconnected.
- **Contextual local command completion** — VS Code-like dropdown with syntax, summary, active argument and origin (`Vanilla`, `Paper`, `local`, selector). Supports `ga` → `gamemode`/`gamerule`/`defaultgamemode`, `gamemode ` → modes, `gamemode creative ` → real online players + selectors, `whitelist add Al` → matching player, namespaced commands, quoted arguments and replacement of only the current token. Arrow keys move, **Tab** accepts, **Escape** dismisses, **Enter** accepts a selected suggestion without sending, and **Ctrl/Cmd+Enter** or the **Send** button is the explicit submit. With the dropdown closed, ↑/↓ navigate bounded in-memory history; sensitive command names are kept out of completion/history storage. Unknown/plugin commands stay freely typable and are never executed to discover suggestions.
- **Players** — real online list from Crafty's live ping, operator badges from `ops.json`, banned list from `banned-players.json`, and authorized moderation (Op/Deop, Kick/Ban with reason, Unban) through `/api/v3/mallard/servers/{id}/players/action`; requires both `Players` and `Commands` permissions and a running server. Session history/playtime remain honestly marked as not collected yet.
- **Retention & alerts** — `/mallard/settings/alerts` (superuser): a background collector writes bounded host/server samples to a separate SQLite store (`app/config/db/mallard_metrics.sqlite`, default 30-day retention, row caps/pruning, manual *Collect sample now*), exposes custom/15m/1h/6h/24h/7d/30d history and configurable alert rules (game unavailable, high process CPU/memory, low disk free space, slow ticks awaiting TPS/MSPT telemetry) with minimum durations, notice cooldowns, recovery messages and firing/resolved events. Optional write-only Discord webhook notifications (masked in API/UI, test endpoint) and active alert cards on Overview are audit-logged; secrets never appear in API responses, HTML or logs. The test suite uses a local stub webhook; `slow_ticks` honestly waits for telemetry rather than inventing values.
- **Performance** — real aligned ECharts timeline of process CPU %, process memory % and players across `15m/1h/6h/24h`, retained-history chart from Mallard's separate bounded store across `15m/1h/6h/24h/7d/30d` (downsampled buckets, gaps not zero), current metrics, separate host snapshot, recent warnings/errors with an explicit scope note, and a real **spark profiler diagnostics** card: detects Paper's bundled or plugin spark from logs/files honestly, runs a confirmation-gated profiling session with selectable timeout (30–120s) and external-upload warning, shows live running progress from real spark log markers, rejects concurrent sessions and unauthorized starts, and retains bounded report links discovered from spark's own log output (persisted per server). TPS/MSPT, GC, entities and chunks are shown as not reported/collected rather than invented.
- **Backups** — real Crafty policies/archives, run a backup now (with confirmation and live progress), download archives through Crafty's preserved route, and restore only when the server is stopped (strong confirmation; restores the server directory). Overview's latest backup now reflects the real newest archive.
- **Backup policy CRUD** — Backups page can create policies (name, Zip archive or Snapshot vault type, retention count, compression, stop-during-backup flag, before/after single-line commands, safe server-relative excluded directories), edit existing policies, and delete non-default policies with confirmation through Mallard endpoints/Crafty's validated backup API; the default policy cannot be deleted, linked schedules are removed with a deleted policy, archive files stay on disk, and all changes are audited.
- **Files** — safe server-directory browser and UTF-8 text editor (up to 512 KB) with breadcrumb navigation, create file/folder, rename, delete, upload (up to 25 MB in this stage), unsaved-change guards, Ctrl/Cmd+S save, traversal rejection and Files-permission checks. Binary/large files stay visible in the browser and can be renamed/deleted but not edited as text.
- **Host** — real machine-wide CPU, memory, server-drive free space, disk I/O, network I/O and uptime via psutil/stdlib, kept separate from the Java process, with live client-side CPU sparkline samples and Crafty's preserved host sample. Mobile/light/dark supported.
- **Worlds & plugins** — `/mallard/servers/{id}/plugins`: installed `plugins/*.jar` inspected from real `plugin.yml`/`paper-plugin.yml` metadata (name, version, authors, api-version, compatibility against the recorded server game version, size, SHA-512, invalid-jar diagnostics), real world folders containing `level.dat` with kind/default/size/file/modified metadata, live Modrinth plugin search and compatible version listing for the server's Minecraft version, confirmation-gated install from the official Modrinth CDN with SHA-512/size verification, free-space check and recoverable jar backup, opt-in Modrinth update check, backup-and-remove, and one-click rollback of install/remove snapshots (bounded under `plugins/.mallard-plugin-backups`). All mutating actions require Config permission, a stopped server, and audit logging; viewers get read-only data. Modrinth is an external service; no plugin code is executed by Mallard and installation never auto-updates.
- **Schedules** — real Crafty scheduled tasks: list, create/edit (start, restart, stop, backup policy or custom single-line command; simple minute/hour/day intervals or 5-field cron; enabled/one-time), enable/disable, run-now with confirmation and delete; reaction/chain tasks remain visible and link to the preserved Crafty page. Validated against croniter and Crafty's scheduler with audit logs.
- **Settings & integrations** — `/mallard/settings`: appearance switcher, account/session details, per-server permission matrix (Allowed/Denied), preserved OpenMetrics endpoint paths with copy buttons, Mallard Bridge status, real spark profiler integration status, honest Plan adapter next-stage detection (no fake integration) and detected plugin jars, plus links to preserved Users/Roles/Audit administration and self-service Security.
- **Config** — `/mallard/servers/{id}/config`: core server identity/launch/network/lifecycle settings (name, executable, execution command, log path, stop command, monitor host/port, autostart/delay, crash detection, status visibility, player counting, update watcher, shutdown timeout, log retention), dirty-state banner/reset/save through Crafty's validated `/api/v2/servers/{id}` PATCH with Config permission; links to the Mallard Update center and advanced ping presets stay linked to the preserved page.
- **Update center** — `/mallard/servers/{id}/update`: real executable update state from Crafty's update manager (current executable, masked source URL, update availability, next watcher check, updating state, backup-policy readiness), update watcher toggle, conforming big-bucket catalogue selection (category/server software/version, e.g. Paper 1.21.4), superuser-only custom HTTPS update URL with validation/masking, and a confirmation-gated Apply action that queues Crafty's preserved `update_executable` workflow (pre-update backup, safe stop, HTTPS download, restart, audit log). All reads/mutations require Config permission; the legacy Update Center stays linked for type-specific workflows.
- **Windows tray** — `tray/`: native Rust notification-area entry point (isolated Windows code in `platform_windows.rs`) that shows panel health and game health separately, supports Open Mallard, Server status…, Recent alerts… (derived honestly from real snapshot/observed transitions; no fake alerts feed), Refresh now, and explicit Exit. Exit closes only the tray, never stops the panel or Paper, and shows a real Win32 confirmation listing running/unknown servers with real player counts (or honest unknown reasons) if any server is active or unverified. Duplicate instances are blocked by a named mutex; config lives at `%APPDATA%\Mallard\tray.json` (URL, optional API token never logged, explicit opt-in `allow_invalid_certs` for self-signed local panels with documented trade-off, poll interval). **81/81** Rust unit tests pass, clippy is clean, release build succeeds, and `--print-status` was verified against the live Crafty 4.11.1 + Paper 1.21.4 profile; interactive menu/message-box clicks still need a manual desktop pass. See [`tray/README.md`](tray/README.md).
- **Audit log** — `/mallard/settings/audit` (superuser): real entries from Crafty's `logs/audit.log` with time, actor, target (Panel or server name), action, source IP, text search, target/actor filters, bounded progressive rendering and mobile layout; includes Mallard file/backup/schedule/access/webhook actions.
- **Security (self-service)** — `/mallard/settings/security`: own-account API key list/create/scoped masks/superuser-only full access, one-time token issuance (`Issue token`) with copy/close warning, delete with immediate invalidation; authenticator-app TOTP enrollment via setup key/otpauth URI + 6-digit verification, single-use recovery codes shown once, recovery-code renewal, MFA method removal; passkey list/delete with WebAuthn registration when enabled in Crafty (honest disabled state otherwise). Mallard login supports password + TOTP or backup code with an optional MFA field; secrets stay in browser state only until the dialog closes and are never logged or stored by Mallard.
- **Users & roles** — `/mallard/settings/access` (superuser): read real accounts and roles, create users with role assignments and optional superuser flag, enable/disable and delete users, create/edit/delete roles with per-server 8-bit permission matrices (Commands, Terminal, Logs, Schedule, Backup, Files, Config, Players), MFA-required flag and audit via Crafty's validated users/roles API. Passwords are never displayed or logged; non-superusers get an honest denied state and use preserved Crafty pages for delegated management.
- **Webhooks** — `/mallard/servers/{id}/webhooks`: real Crafty webhook CRUD for Discord, Slack, Mattermost and Teams (name, provider, bot name, color, trigger events, body template, enabled toggle, delete with confirmation). Stored webhook URLs are write-only secrets: the browser only receives a masked host (`https://discord.com/…`); setting or changing a URL requires entering it, and delivery remains on Crafty's preserved engine.
- **Lazy charts** — ECharts is split into an on-demand chunk (launched by Overview/Performance); the initial app bundle drops to ~282 KB JS (88 KB gzip).
- **Command palette** — Ctrl+K (Cmd+K on macOS) or the header search button opens the palette. It searches pages, servers, real online players, actions and preferences, shows target server/context/shortcuts, and supports `lag 15m`, `console survival`, `player Alex`, `backup now` (real policy confirmation and run), `restart`/`stop` with a confirmation that names the target server and affected players. File management and policy editing remain honest links to the preserved Crafty pages. Every action still goes through authorized backend routes.
- **Finished interface** — compact fixed Linear-inspired layout, Inter and JetBrains Mono bundled locally, original duck mark, graphite/emerald palette, Lucide icons, first-class light/dark themes persisted per browser, responsive navigation and console (tested at 390×844), reduced-motion support and visible keyboard focus. Legacy Crafty navigation remains available from the sidebar (`Files`, `Schedules`, `Crafty panel`).
- **Paper bridge boundary + enhanced mode client + real plugin** — `app/classes/mallard/bridge.py` implements the optional loopback HTTP client for the Mallard Bridge plugin with token kept backend-side, short timeouts, health cache and sequenced non-blocking fallback; `docs/mallard/BRIDGE.md` records the protocol. The optional Paper plugin source lives in `mallard/bridge-plugin/` (Gradle wrapper, Java 21, Paper API 1.21.4, GPLv3): loopback-only HTTP server on `127.0.0.1`, Bearer auth on every endpoint, read-only command catalog from real Bukkit command registrations, command-name/alias suggestions and bounded main-thread argument completions via registered `TabCompleter`s with a Brigadier fallback; it never executes commands or impersonates a player. Integrations tested live on Paper 1.21.4 (98 real command labels from 199 registry entries; `gamemode c` → `creative`; `gamemode ` → `Alex`, `Steve`, `adventure`, `creative`, `spectator`, `survival`) and with **30 JUnit tests** plus **17/17** live integration checks. The plugin jar is built into its ignored `build/libs/` directory and is not installed by default; with no bridge env configured (default), `NullBridgeProvider` reports Basic mode / "Paper bridge not installed" and nothing is faked.
- **Preserved OpenMetrics** — Crafty's authenticated `/metrics/`, `/metrics/host/` and `/metrics/servers/{serverID}/` endpoints remain untouched and were verified against the running test instance (see test report).

The approved product specification is [`MALLARD.md`](MALLARD.md); the function inventory and next-stage gaps are in [`docs/mallard/INVENTORY.md`](docs/mallard/INVENTORY.md).

## Quick start (local, no Docker)

Tested on Windows 11 with Python 3.14.5, Node 24.16 (build only) and Java 21 for a disposable Paper 1.21.4 server. Crafty itself supports Python 3.9+.

### 1. Build the frontend (Node is build-time only)

```powershell
Set-Location mallard\frontend
npm ci
npm run check
npm run build
```

`npm run build` writes the compiled SPA into `app/frontend/static/mallard/` (ignored by Git). The Python backend serves it directly; no Node process runs in production.

### 2. Run Mallard in a disposable profile

Crafty treats its working directory as the runtime root and writes `app/config/`, `logs/`, `servers/`, `backups/` and `temp/` there. To keep runtime data and secrets out of the source checkout, run from a throwaway copy and use a separate virtual environment:

```powershell
$repo = "C:\Users\Conta\OneDrive\Documentos\Projetos\Mallard"
$profile = Join-Path $env:TEMP "mallard-profile"
$venv = Join-Path $env:TEMP "mallard-venv"

New-Item -ItemType Directory -Force $profile | Out-Null
Copy-Item "$repo\*" $profile -Recurse -Force -Exclude ".git", "node_modules"
py -m venv $venv
& "$venv\Scripts\python.exe" -m pip install -r "$profile\requirements.txt"

Set-Location $profile
& "$venv\Scripts\python.exe" main.py -d
```

Open **`https://127.0.0.1:8443/mallard/`** (the local backend uses a self-signed certificate). On a fresh profile Crafty creates the initial `admin` account and writes its generated password to `$profile\app\config\default-creds.txt`; sign in with that password in Mallard's own sign-in screen. The legacy Crafty sign-in remains at `/login` and the legacy panel at `/panel/dashboard`.

To use a different panel port, edit `https_port` in `$profile\app\config\config.json` before starting (e.g. `8543`) and open the matching URL. Do not expose the management port publicly; the reference deployment keeps it private.

### 3. Create a local test game server (disposable only)

Create a Minecraft Java server in Crafty (legacy wizard or API) or import a small Paper jar. For the recorded test run we used **Paper 1.21.4 build 232** (`sha256 5ee4f542f628a14c644410b08c94ea42e772ef4d29fe92973636b6813d4eaffc`) in a throwaway offline-mode profile, with the Minecraft EULA explicitly accepted by the operator **for that disposable server only** (`eula=true` written manually in its server folder). Mallard does **not** add EULA auto-acceptance; Crafty's normal operator-driven flow is preserved and no EULA is accepted on anyone else's behalf.

When the server is running, its real log lines and ping sample appear in Mallard. No demo fixtures, fake players or fallback production data are shipped: a server with no players shows an honest empty state, and an offline server shows offline/unavailable states.

## Verification

Evidence, screenshots, test scripts and raw outputs are in [`docs/mallard/evidence/`](docs/mallard/evidence/) and summarized in [`docs/mallard/TEST-REPORT.md`](docs/mallard/TEST-REPORT.md).

```powershell
# Frontend types/check and production build
Set-Location mallard\frontend
npm run check
npm run build

# Upstream Crafty backend regression suite (run inside the disposable profile copy)
& "$venv\Scripts\python.exe" -m pytest -q

# Mallard E2E / lifecycle / benchmark scripts (Playwright for Python + Chrome)
# See docs/mallard/evidence/scripts/*.py and docs/mallard/TEST-REPORT.md
```

Recorded results: frontend type check **0 errors**, production build succeeded; upstream pytest **207 passed**; core Playwright suite **84/84**, lifecycle/offline/full-backend-restart/reconnect **15/15**, Players/Performance/Backups/moderation/restore parity **39/39**, Mallard Bridge protocol/timeout/permission suite **14/14** against a local test double, real Paper plugin live integration **17/17** (plus **30/30** plugin JUnit tests), Files/Host/Settings suite **30/30**, Schedules CRUD/run/toggle suite **23/23**, Config page suite **8/8**, Update center suite **37/37**, Webhooks CRUD/secret-masking suite **24/24**, Users & roles suite **17/17**, Security/MFA/API-key suite **35/35**, backup policy CRUD suite **27/27**, Audit log suite **8/8**, spark profiler integration suite **26/26** against real Paper 1.21.4 (real 30s profiling session + uploaded report reference), retention/alerts suite **50/50** (real collector samples, pruning, rule firing/cooldown/resolution, local Discord stub delivery, active alerts on Overview and UI forms), Worlds & plugins suite **44/44** (real jar metadata/worlds, real Modrinth search/versions and LuckPerms install with verification, update check, backup/remove/rollback semantics); Rust tray **81/81** tests + clippy clean + release build + live `--print-status` against the real profile; OpenMetrics checks recorded in `evidence/metrics.out`.

## Layout

| Path | Purpose |
| --- | --- |
| `app/classes/mallard/` | Mallard backend modules: `catalog.py` (version-aware local command index), `bridge.py` (optional Paper bridge client), `spark.py` (spark detection, log state and bounded report reference store), `monitoring.py` (bounded separate SQLite metrics history, downsample queries, alert rules/events and optional Discord delivery), `plugins.py` (real jar/world inspection, Modrinth client, verified installs and recoverable plugin backups) |
| `mallard/bridge-plugin/` | Optional Paper 1.21.4 Mallard Bridge plugin source (Gradle wrapper, Java 21, JUnit tests, README; built jar ignored) |
| `tray/` | Native Windows tray entry point in Rust (Win32 notification icon, single-instance mutex, health polling, alerts, guarded Exit; `target/` ignored) |
| `app/classes/web/mallard_handlers.py` | Authenticated Mallard page, `/api/v3/mallard/*` API and `/ws/mallard` live socket |
| `app/classes/web/tornado_handler.py` | Route registration alongside preserved Crafty handlers |
| `mallard/frontend/` | Svelte 5 + TypeScript + Vite + Tailwind source (Node build-time only) |
| `app/frontend/static/mallard/` | Generated frontend build (ignored by Git; produced by `npm run build`) |
| `docs/mallard/` | Provenance, inventory, test report, bridge protocol and evidence |
| `MALLARD.md` | Approved product specification (unchanged) |
| Rest of repository | Preserved Crafty Controller 4.11.1 backend and legacy frontend |

## License and credit

Mallard is distributed under **GNU GPL v3.0** — see [`LICENSE`](LICENSE) and [`NOTICE.md`](NOTICE.md). It is based on Crafty Controller 4; credit and links to the original project are retained in the README, the in-app **About & licenses** dialog and the preserved upstream files. Third-party frontend packages (Inter and JetBrains Mono under SIL OFL, Lucide under ISC, Apache ECharts under Apache-2.0, Svelte under MIT, Tailwind under MIT) are recorded in `docs/mallard/PROVENANCE.md`.

## Current limits (next stage of the same item)

Mallard now covers Overview (including active backend alerts), Console (Basic + optional Enhanced mode with the real Paper Mallard Bridge plugin), Players (online/ops/bans + moderation), Performance (real timeline, retained 7d/30d history, warnings and real spark profiler sessions/report retention), Host, Backups (run/download/restore/policy CRUD), Files, Worlds & plugins (installed jar inspection, world roster, Modrinth search/install, update checks, recoverable plugin backups/rollback), Schedules, Config, Update center, Webhooks, Settings & integrations, Retention & alerts (bounded separate SQLite history, configurable alert rules, firing/resolved events and optional Discord notifications), Security (self-service API keys, TOTP MFA/recovery codes, passkeys), Users & roles, Audit log, the optional Paper Bridge plugin, and the Windows Rust tray entry point, with OpenMetrics preserved and verified. Still next: support-log packaging, Plan integration, additional selective Rust components (host sampling/log parsing/backup processing), TPS/MSPT/GC/entities/chunks telemetry, session history/playtime, world editing and the full legacy workflow parity matrix. Windows tray menu clicks/dialogs and live passkey registration still need a manual pass; passkey list/delete/disabled state and the WebAuthn registration code path are implemented. These gaps and the preserved legacy routes are tracked in [`docs/mallard/INVENTORY.md`](docs/mallard/INVENTORY.md).
