# Mallard

**Product specification · 15 December 2026 · Living document**

Mallard is a self-hosted Minecraft server manager. An operator should be able to check whether friends can join, investigate lag and run a command from one browser tab. One address, one sign-in and one visual language cover the whole experience. The host keeps running when the browser closes.

This document records design decisions and acceptance criteria. Implementation status, feature inventory and verified evidence live in [`docs/mallard/INVENTORY.md`](docs/mallard/INVENTORY.md) and [`docs/mallard/TEST-REPORT.md`](docs/mallard/TEST-REPORT.md). Update this document as decisions change, keeping implementation proposals separate from confirmed requirements.

## 1. Product boundaries

| Decision | Direction |
| --- | --- |
| Foundation | Build on Crafty Controller 4. Maintain Mallard as an independently branded derivative with its own repository and releases. |
| First supported use case | A small Paper server on an always-on Windows notebook, managed remotely from a desktop or phone. Keep the server core portable to Linux. |
| Interface | New English-language web UI in Svelte 5. Fixed layouts, keyboard-first interactions and mobile access. |
| Host footprint | Native operation without Docker. No Grafana. No separate monitoring service required. |
| Player experience | Players join Minecraft as usual. No client mod or panel account is required to play. |
| Integrations | Preserve native Prometheus compatibility. Integrate Plan and spark. Provide an optional Paper companion for live command suggestions. |
| Administration | Keep the management plane private. Game access grants no access to the panel. No automatic firewall, router or power-policy changes. |

**Example workflow.** A player reports lag. The operator opens Performance, selects the last 15 minutes and clicks a spike in milliseconds per tick. The player count, entity graph and console line up at that time. If the issue is still happening, the operator can start a spark profile. Returning from the report preserves the selected server, time range and filters.

## 2. What we reuse and what we build

| Area | Starting point | Mallard work |
| --- | --- | --- |
| Server operations | Crafty 4 Python backend | Preserve lifecycle management, console transport, files, backups, schedules, users and permissions. Adapt existing APIs for the new UI. |
| Web experience | New frontend | Build navigation, design system, dashboard, terminal input, command palette, metrics and mobile views. |
| Data | Existing Crafty records and server directories | Preserve access to existing worlds and settings. Keep bounded metric history separate from operational records. |
| Windows integration | Native tray entry point | Show panel and game health separately. Open the dashboard, view alerts and control the panel lifecycle. |
| Automation and AI agents | New official CLI | Provide a very complete `mallard` command-line interface over the same authenticated backend and permission model so operators and AI agents can inspect, diagnose, create and manage everything the panel can: servers, status, telemetry, diagnostics, logs, players, commands, files, backups, schedules, plugins/worlds, security, users/roles, alerts and support workflows. |
| Extensions | Local adapters | Connect Plan, spark and the optional Mallard Bridge through the backend. Keep credentials out of the browser. |

Before replacing existing screens, inventory the selected Crafty release by user role and feature. Track the replacement page and an end-to-end test for each workflow, including less common administration and recovery actions. Preserve current workflows through the transition.

### Source provenance and release policy

- Use the existing Mallard checkout. Import a reviewed stable [Crafty 4](https://gitlab.com/crafty-controller/crafty-4) tag from GitLab as a separate baseline change. Record its tag, commit SHA, URL and import date. Preserve history where practical. Keep the GitHub destination as `origin` and the GitLab project as `upstream`. A GitHub fork relationship is unnecessary.
- Review the exact revision's [license](https://gitlab.com/crafty-controller/crafty-4/-/blob/master/LICENSE), notices, dependencies, fonts, icons and bundled assets before importing or distributing them. Use Mallard's own brand and original documentation.
- Distribute the combined derivative under GPLv3 in compliance with the applicable upstream notices. Include the license, preserve copyright, warranty and other required notices, and prominently identify modifications and dates. Preserve applicable interactive legal notices. Credit Crafty and link to the original project in the README and About page.
- For downloadable binaries, provide the matching complete corresponding source, including required build and installation scripts, alongside the release. Check that a clean build can be reproduced from that source. Review upstream security updates before integrating them. See [GPLv3 sections 4–6](https://www.gnu.org/licenses/gpl-3.0.html#section5).

## 3. Technology decisions

| Layer | Choice | Constraint |
| --- | --- | --- |
| Client | Svelte 5, TypeScript, Vite | Build static assets and serve them through the Python backend. Node.js belongs in the build environment only. |
| UI | Tailwind CSS, shared design tokens, Lucide, Inter and JetBrains Mono | Bundle required assets locally. Load only used icons and font weights. |
| Charts | Apache ECharts | Load chart modules when needed. Pause off-screen updates and downsample large series. |
| Application | Crafty 4 Python backend | Reuse authentication, authorization and server lifecycle logic. Use HTTP for bounded requests and WebSockets for live events. |
| History | SQLite | Batch samples, aggregate older data and enforce time and storage limits. Keep the primary operations database responsive. |
| Native code | Selective Rust | First candidates are the Windows tray, host sampling, log parsing and backup processing. Adopt only where a measured benefit or native integration justifies the extra build and maintenance cost. No parallel backend. |
| Automation CLI | Official `mallard` CLI | First-class operator and AI-agent interface over the same authenticated backend/API and scoped permissions. Machine-readable JSON/JSONL output, stable exit codes, schema/help discovery, non-interactive safe defaults, structured errors and explicit confirmations for destructive actions; no permission bypass. Works on Windows and Linux. |
| Paper companion | Optional Java plugin, Mallard Bridge | Retrieve version-specific command metadata and completions. Keep the ordinary console usable without the plugin. |

The default deployment needs no Docker, Grafana, Prometheus server, Windows Exporter or other standalone metrics collector. Minecraft still requires a compatible Java runtime. Plan and spark features depend on the components available on the managed server.

## 4. Interface and visual identity

**Visual direction.** Use Linear as a reference for density, alignment, restrained color and keyboard interaction. Give Mallard its own minimalist duck mark. Use graphite surfaces, near-black backgrounds, subtle dividers, readable neutral text and emerald accents for selection and primary actions. Both light and dark themes are first-class. Pair color with an icon or text for every status.

Use Inter for the interface, tabular numerals for changing values and JetBrains Mono for commands and logs. Keep motion short, respect reduced motion, show focus clearly and support keyboard navigation. Use fixed, responsive layouts. No draggable widgets or dashboard editor.

**Desktop shell.** A compact sidebar holds the server switcher and global navigation. The header keeps the active server, state, search and common actions visible. Server sections have direct URLs. On narrow screens, collapse navigation, retain server identity and keep the console input above the on-screen keyboard.

| View | Main content and interactions |
| --- | --- |
| Overview | Reachability, online players, TPS, MSPT, latest successful backup, aligned performance timeline, active alerts and recent console lines. |
| Host | CPU, memory, free space, disk I/O, network and uptime. Distinguish the host from the Java process. |
| Console | Live logs, search, severity filters, paused scrolling, copy, history and contextual completion. |
| Players | Online list, skin, ping, current session, playtime, activity calendar, individual history and permitted moderation actions. |
| Performance | Tick rate and duration, JVM memory, garbage collection, entities, chunks and per-world statistics where available. Correlate events with logs. |
| Worlds and plugins | Installed versions, compatibility, Modrinth search, installation, optional updates, backup before change and rollback. |
| Operations | Files, backups, restore, scheduled tasks, restart history, alerts, logs and Discord notifications. |
| Settings | Accounts, server roles, integrations, retention, privacy and appearance. Show connection health and last successful collection. |

### Windows tray

Show a compact state summary that distinguishes a running panel from a running game. Provide Open Mallard, server status, recent alerts and explicit exit. Opening the panel uses the existing browser address. Closing a browser tab never stops Paper. Before an exit that would affect active servers, list affected servers, show player counts and require confirmation. Prevent duplicate instances. Keep Windows-specific code outside the cross-platform server core.

### Command-line interface (CLI) — essential

The official `mallard` CLI is an **essential product surface**, not an afterthought. It must be complete enough for both an operator at a terminal and an AI agent executing multi-step workflows without using the browser, and it must never bypass authentication, scoped permissions, confirmation rules or audit logging.

**Invocation and configuration.** A single installed executable `mallard` (with `mallard --help`, per-command `--help`, and `--version`), usable on Windows and Linux. It targets a configured backend URL with either a signed-in session or an API token supplied via config/env/OS keychain/credential helper; credentials stay out of command arguments where possible, stdout/stderr, logs, shell history examples and committed files. Profiles/contexts allow switching between local and remote panels. Connection failures, expired credentials, disabled accounts, missing permissions and offline servers return explicit, actionable errors.

**Machine-readable contract for agents.** Every read/write command supports a stable `--json` (and list/stream `--jsonl`/`--format json|table|plain`) contract with versioned schemas, `mallard schema`/`mallard commands` discovery, deterministic exit codes (success, usage, auth/permission, not found, conflict/offline, timeout, partial/unknown), non-interactive behavior when stdin is not a TTY, `--yes`/`--dry-run` for destructive operations, safe timeouts, pagination/cursors, and no decorative output contaminating JSON. Unknown or unavailable states are reported honestly (never fabricated zeros). Secrets and webhook/token values are redacted from all outputs and logs. Commands should be composable and idempotent where practical so agents can inspect state before acting and verify results afterward.

**Required command coverage — everything the panel can do:**
- **Panel/auth/config:** status/health/version, login/logout/session whoami, profiles/config, OpenMetrics endpoints, settings, integrations, retention/alert rules, support-log archive download.
- **Servers:** list/inspect/status (online/offline/crashed/stale/unknown, players, version, world, TPS/MSPT/ping when bridge available), create/import/configure/update-center inspect/select source/apply update (guarded), clone/EULA where supported, start/stop/restart/kill with confirmations, delete with safeguards, lifecycle history.
- **Diagnostics:** host and process metrics, performance timeline and retained ranges, live Paper telemetry, spark profiler start/status/reports, alert active/events/rules, log search/tail/follow and correlation, audit log, support diagnostics zip.
- **Console and commands:** read logs/tail follow, search/severity filters, command completion/suggest, validate/execute commands on the normal authorized Crafty path with audit logging, command history; never discover suggestions by executing commands.
- **Players:** online/known players, profiles, session history, playtime, 30-day activity, skins/reference data, Plan analytics when connected, ping via telemetry when available; Op/Deop/Kick/Ban/Unban with reasons/confirmations; whitelist/IP-ban and player management coverage wherever Crafty supports it.
- **Files:** list/read/edit text safely (bounded sizes/UTF-8), create/rename/delete, upload/download, path traversal and binary protections, diffs/backups where applicable.
- **Backups:** list policies/archives, create/edit/delete policies, run backups, stream/observe progress, download, restore only while stopped with strong confirmation, verify/rollback guidance.
- **Schedules/tasks:** list/create/edit/toggle/run-now/delete for start/stop/restart/backup/command/cron/interval/reaction tasks.
- **Worlds and plugins:** list worlds (size/type/default/last modified), list installed plugins with metadata/compatibility, search Modrinth, list versions, install/update/remove with SHA-512 verification, server-stopped enforcement, free-space checks, jar backup and rollback; backup-before-change rules.
- **Security and access:** own API keys (list/create/issue token/delete with one-time secret output), TOTP enrollment/recovery/removal, passkey metadata/registration where supported, users list/create/enable/disable/delete, roles list/create/edit/delete with per-server permission masks, audit visibility, MFA-required settings.
- **Webhooks/integrations/notifications:** webhook CRUD with write-only URL handling and redacted output, Discord test notification, Plan/spark/Mallard Bridge status and diagnostics, alert Discord configuration, notification rules.
- **AI-agent workflows:** an agent must be able to run end-to-end playbooks such as create/start a server, wait for readiness, watch logs, investigate lag (performance + TPS/MSPT + alerts + spark + Plan/sessions + console correlation), execute or suggest commands, kick/ban with evidence, backup/restore safely, install/update plugins with rollback, inspect/repair permissions, and export structured reports — verifying state after every mutating step and stopping for explicit human confirmation on destructive or external-impact actions.

**Safety and parity.** The CLI calls the same backend operations and authorization checks as the web UI/API; it must not use privileged local file/database shortcuts that bypass panel permissions unless explicitly operating in a documented local-owner recovery mode with audit. Destructive actions require `--yes`/explicit confirmation; the CLI refuses to silently stop/delete active servers or overwrite/restore backups. Secrets are write-only and never printed after creation except the intentional one-time token/recovery-code view; outputs are safe to paste into logs. Behavior, exit codes and output schemas are documented and covered by automated tests. A complete CLI is required before the product is considered complete.

## 5. Web console autocomplete

The target is the **command input inside Mallard's web console**. It should feel like VS Code suggestions. Nothing changes in the in-game chat or client.

| Typed text | Expected dropdown |
| --- | --- |
| `ga` | Matching commands such as `gamemode` and `gamerule`, with syntax and source. |
| `gamemode ` | Valid modes for this server and version. |
| `gamemode creative ` | Available players and selectors valid in the console context. |
| `whitelist add Al` | Matching player names from permitted sources, replacing only the current argument. |
| A plugin command | Registered aliases, subcommands and dynamic arguments when its provider exposes them. |

**Interaction contract**

1. Filter on each keystroke. Rank exact and prefix matches before fuzzy matches. Use recent selections as a tie-breaker. Show the active argument, usage, help and origin where known.
2. Preserve quoted arguments, whitespace, optional leading slash and edits in the middle of a line. Support namespaced commands. Do not overwrite text beyond the replacement range.
3. Arrow keys move through options. Tab accepts a suggestion. Escape dismisses. Enter with a selected suggestion accepts it without sending. A separate explicit submit sends the command. With the list closed, Up and Down navigate history.
4. Display syntax highlighting and nonblocking validation hints. Allow free typing for unknown commands. Never execute a command to discover suggestions.
5. Keep log rendering independent from typing. Bound the client log buffer, render only visible rows and preserve the user's scroll position when new lines arrive.

**Basic mode.** Maintain a version-aware local index of known commands, supported syntax, permitted server context and history. It must still work when the bridge is absent. Mark stale data and disable submission while disconnected.

**Enhanced mode.** The backend queries an authenticated, local, read-only completion channel from Mallard Bridge. Cover Brigadier and Bukkit command paths, plugin aliases and server-side suggestion providers. Refresh on startup and command changes. Filter suggestions by server and user permissions, invalidate on role changes and discard late responses. Keep command execution on the normal authorized Crafty path.

Target every command accessible to the console. Measure discovery, argument syntax and live suggestions separately. A plugin may expose a command without a completer. In that case, show known help and permit manual arguments. Never fabricate values. See [Paper argument suggestions](https://docs.papermc.io/paper/dev/command-api/basics/argument-suggestions/).

**Proposed performance targets.** On a warmed local network, measure keypress to painted dropdown. Aim for p95 under 50 ms for indexed results and 150 ms for live results. Record cold misses separately. Slow providers must not stall typing, block the game thread on network I/O or replace newer results.

## 6. Global command palette

Ctrl+K on Windows, Cmd+K on macOS and a visible search button on mobile open the palette from anywhere. Search pages, servers, players, files and actions. Show the target server, required context and shortcuts. The palette is separate from the game command input.

- `lag 15m` opens the last 15 minutes in Performance.
- `console survival` switches to the Survival console.
- `player Alex` opens the matching player profile.
- `backup now` prepares a backup for the selected server.
- `restart` shows the target and affected players before confirmation.

Enforce authorization on the backend for every action. Log actor, target, time and result without storing secrets. Sensitive commands must stay out of suggestion history.

## 7. Monitoring and integrations

**Default path.** Read existing Crafty statistics first. Collect missing host and process counters locally, store a bounded history in SQLite and render it in Svelte. No extra dashboard login, iframe or remote analytics service. Reuse a single collection stream across browser sessions. Reduce polling when no dashboard is open while retaining background history and alerts.

| Source | Role | Failure behavior |
| --- | --- | --- |
| [Crafty OpenMetrics](https://docs.craftycontrol.com/pages/user-guide/open-metrics/) | Preserve authenticated `/metrics`, `/metrics/host` and `/metrics/servers/{serverID}` for optional external Prometheus scraping. The server ID is a UUID. | Daily use, charts and alerts continue without a Prometheus instance. |
| [Plan](https://github.com/plan-player-analytics/Plan) | Integrate player sessions, activity, profiles and historical statistics into native pages. Validate the installed version's API in its own `/docs`. | Keep current player information where available and mark missing history. |
| [spark](https://docs.papermc.io/paper/profiling/) | Use the profiler bundled with supported Paper versions. Start an authorized diagnostic session, show progress and retain a report reference. | Preserve live monitoring and logs. Warn before sharing profiling data outside the host. |
| Paper and host telemetry | Collect supported tick, world, JVM and operating-system metrics. Record the source and timestamp of each series. | Mark unavailable values explicitly. Do not display a missing sample as zero. |

Provide 1-hour, 24-hour, 7-day, 30-day and custom ranges within retention. Use the same time axis across views. Distinguish the game being offline, the panel losing contact and telemetry becoming stale. Show last successful collection and gaps.

**Alerts.** Support configurable conditions, minimum durations, cooldowns and recovery messages for game availability, low TPS, slow ticks, high CPU or memory and low disk space. Deliver in-panel events and optional Discord notifications without Grafana. An independent external observer is needed to notify users when the entire host loses power or connectivity.

**Resource policy.** Keep expensive per-player counters opt-in. Bound log and metric storage and queue sizes. Load graphs and player details on demand. For any new native component, compare the same workload before and after, including idle CPU, peak memory, startup, package size and disk writes. Document the measured trade-off.

## 8. Trust, data and recovery

- Use one authenticated session and scoped permissions per server. Treat console access, file editing, plugin installation and restores as privileged actions. Do not expose integration tokens, command secrets or administrative credentials to frontend code or logs.
- Keep standalone services private. The reference deployment uses Tailscale for management and Radmin for gameplay. These are deployment choices, not application dependencies.
- Before data migrations or plugin updates, verify free space and make a recoverable backup. Test restoration in an isolated copy. Preserve worlds, player records, configuration and access controls.
- Make automatic plugin updates opt-in. Verify source, compatibility and published integrity metadata, preview affected versions and record the change. Restore the previous working version if validation fails.
- If a monitoring or analytics integration fails, keep the server manageable. Never restart a healthy game solely because a dashboard source stopped reporting.

## 9. Delivery and acceptance

| Stage | Evidence required before moving forward |
| --- | --- |
| 1. Baseline | Record the upstream revision, notices and feature inventory. Measure unmodified Crafty on a disposable Windows profile with an empty server and a representative test world. |
| 2. Interaction prototype | Review Overview, Console and the command palette with deterministic fixtures, desktop and phone layouts, light and dark themes and keyboard-only operation. |
| 3. Operational parity | Verify sign-in, role boundaries, server lifecycle, reconnects, live logs, files, schedules, backup and restore. Test the tray and browser close behavior on Windows and the shared backend on Linux. |
| 4. Command completion | Compare the discovered catalogue against a test server's actual registrations. Cover vanilla, Paper, Bukkit and Brigadier plugins, aliases, permissions, slow providers, missing completers and bridge loss. Record p50 and p95 under log load. |
| 5. Integrated monitoring | Complete the lag investigation workflow on one origin. Verify Plan and spark behavior, optional Prometheus scraping, local retention, Discord alerts and missing-data states. |
| 6. Release readiness | Validate updates and rollback on copies. Compare host and browser costs separately against the baseline. Verify the package and matching source distribution on a clean system. Verify the complete `mallard` CLI end to end on Windows and Linux: help/schema discovery, JSON/JSONL contracts, exit codes, permission isolation, secret redaction, confirmations, streaming logs and agent playbooks covering creation, diagnostics, players, commands and every management workflow. |

Measure with the UI closed, idle, streaming logs, loading a long history and running a backup. Report host CPU, private and resident memory, disk reads and writes, storage growth, startup to usable UI, client responsiveness and game tick impact. Publish observed results separately from targets.

## 10. Decision record

| Date | Decision |
| --- | --- |
| 2026-12-14 | Unified Crafty-based panel, fixed layouts, Linear-inspired interface, global palette and web console completion. |
| 2026-12-15 | Mallard identity, English UI and documentation, Svelte 5, selective Rust, Windows tray, Plan and spark, optional Paper bridge. Remove Grafana and Docker from the deployment. Keep native Prometheus export only. |
| 2026-12-15 | The complete `mallard` CLI is an essential product feature (operators and AI agents): full server creation/status/diagnostics/players/commands and management coverage over the same authenticated backend/permissions, with agent-friendly JSON/JSONL contracts, discovery, exit codes, confirmations and secret safety. |
| 2026-12-16 | Legacy Crafty panel UI removed completely: templates, static assets, panel/public/server/status handlers and `/panel/*`, `/server/*`, `/status` routes deleted; root redirects to `/mallard/` and unmatched paths return JSON 404. Native replacements added for Servers overview, Create Server, Panel configuration, passkeys sign-in, delegated Access, whitelist/IP bans, reaction schedules, world actions and non-Java update apply. Monitoring extended with telemetry retention, `low_tps`/`slow_ticks`, correlation and host disk/network history. Security hardened (cookie flags, CSRF, CSP, no wildcard CORS, passkey rate limiting, credential cleanup on user deletion). Shared background live-stats/host cache and lazy route chunks eliminate blocking stalls and shrink bundles. Release packaging/clean-system verification scripts added. |
| 2026-12-16 | Release gate satisfied on the disposable Windows profile: backend unit suite 253 passed, CLI contract 19/19 and live E2E 370/370, native browser suites green (core 87/87, monitoring UI 42/42, new features 53/53, passkeys 16/16, servers/create 19/19, custom update 9/9, permissions 14/14), live bridge/telemetry suites green, tray 81 unit + 14/14 interactive Win32 checks, and clean-system release archive verification. Measured results are recorded in [`docs/mallard/TEST-REPORT.md`](docs/mallard/TEST-REPORT.md). |

The exact upstream release and SHA are recorded in [`docs/mallard/PROVENANCE.md`](docs/mallard/PROVENANCE.md); the selected storage budgets, Rust component boundary and measured performance/host costs are recorded in [`docs/mallard/TEST-REPORT.md`](docs/mallard/TEST-REPORT.md). No live production server changes or real data were used during implementation or verification.
