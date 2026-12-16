<div align="center">

<img src="mallard/frontend/public/favicon.svg" width="64" alt="Mallard duck mark">

# Mallard

**A self-hosted Minecraft server panel for one operator and a small group of friends.**

<p>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-GPL--3.0--only-3C9827" alt="GPL-3.0-only license"></a>
  <img src="https://img.shields.io/badge/Windows-x64-0078D4?logo=windows&logoColor=white" alt="Windows x64">
  <img src="https://img.shields.io/badge/Linux-x64-FCC624?logo=linux&logoColor=black" alt="Linux x64">
  <img src="https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white" alt="Python 3.11 or later">
  <img src="https://img.shields.io/badge/Svelte-5-FF3E00?logo=svelte&logoColor=white" alt="Svelte 5">
  <img src="https://img.shields.io/badge/CLI-stdlib%20Python-3C9827" alt="Official stdlib Python CLI">
</p>

<p>
  <a href="#quick-start">Quick start</a> ·
  <a href="#what-you-get">Features</a> ·
  <a href="#screenshots">Screenshots</a> ·
  <a href="#optional-paper-bridge-plugin">Paper Bridge</a> ·
  <a href="#mallard-cli">CLI</a> ·
  <a href="#windows-tray">Tray</a> ·
  <a href="#performance-and-verification">Verification</a> ·
  <a href="cli/README.md">CLI docs</a> ·
  <a href="docs/mallard/BRIDGE.md">Bridge protocol</a>
</p>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/mallard/evidence/screenshots/hero-overview-dark.png">
  <img src="docs/mallard/evidence/screenshots/hero-overview-light.png" width="100%" alt="Mallard server overview showing live players, TPS and MSPT, performance timeline, console and host snapshot">
</picture>

</div>

Mallard is a complete, browser-based operations panel for Minecraft servers. Check whether friends can join, investigate lag, read the console, run a command, manage players, restore a backup, install a plugin or create a new server from one tab. The panel runs on the same Python process as the Crafty 4 backend it is built on, serves its own compiled Svelte 5 interface from the same origin, and keeps working while the browser is closed. No Docker, Grafana, Prometheus server or external monitoring stack is required.

## Quick start

### Requirements

- Python **3.11+** and a compatible Java runtime for the Minecraft server itself
- Node.js **20+** only when building the web interface from source
- Windows x64 or Linux x64 (the optional tray companion is Windows-only)

### From source

```bash
# 1. Build the Svelte interface into app/frontend/static/mallard/
cd mallard/frontend
npm ci
npm run build
cd ../..

# 2. Create a virtual environment and install backend requirements
python -m venv .venv
# Windows: .venv\Scripts\python.exe    Linux: .venv/bin/python
.venv/Scripts/python.exe -m pip install -r requirements.txt

# 3. Start Mallard in the foreground (daemon flag keeps logs in the terminal)
.venv/Scripts/python.exe main.py -d
```

Open **`https://127.0.0.1:8443/mallard/`**. The first run creates `app/config/default-creds.txt` with the generated `admin` password. The certificate is self-signed for local use; your browser will ask you to trust it once.

On Linux use `.venv/bin/python` and the same commands. Use a separate writable working copy for each profile if you want to keep production and test servers isolated.

### Official CLI

```bash
python -m pip install ./cli
mallard --version
mallard config profile create local --url https://127.0.0.1:8443 --no-tls-verify --use
printf '%s\n' "$PASSWORD" | mallard auth login --username admin --password-stdin
mallard servers list --json
```

The CLI is dependency-free Python (standard library only) and talks only to the same authenticated backend and permission model as the web interface. See [`cli/README.md`](cli/README.md) for the full command reference, JSON/JSONL contracts, exit codes, dry runs, confirmations and agent playbooks.

### Release archives

`scripts/package_release.py` builds a complete corresponding source archive and a portable Windows bundle. Every archive includes a `RELEASE-MANIFEST.json` with SHA-256 digests for every member. `scripts/verify_release.py` verifies the manifests on a clean system, installs from the archives into a fresh virtual environment, runs the unit suite and exercises a clean first-run backend and CLI.

```bash
python scripts/package_release.py
python scripts/verify_release.py
```

## What you get

| Area | What Mallard gives you |
| --- | --- |
| **Servers** | Dedicated `/mallard/servers` page with a live card for every server: status, players, TPS/MSPT, active alerts, latest backup and permissions. One click opens that server's overview or console. |
| **Create server** | Native creation wizard for Minecraft Java (download from the cached build catalogue or import a `.zip`), Bedrock, Hytale, SteamCMD and fully custom processes. Supports chunked browser uploads, EULA acknowledgement, ports, memory, autostart and optional role assignment. |
| **Overview** | Reachability, online players, live TPS/MSPT when the bridge is active, memory/CPU, aligned performance timeline, recent console output, active alerts, host snapshot and latest backup status. |
| **Console** | Live log stream with reconnect handling, search, severity filters, pause/copy, command history and VS Code-style contextual completion. Basic mode ships a local version-aware command index; an optional Paper bridge adds live plugin commands, argument completers and real telemetry. |
| **Performance & Host** | Retained history charts for process, Paper ticks (TPS 1m/5m/15m and MSPT), world entities/chunks and JVM heap/GC, with custom ranges, alert markers, click-to-correlate panels and host CPU/memory/disk/network history. |
| **Players** | Real online players, ops/bans moderation, Playtime and session history from log joins/leaves, 30-day activity, optional Plan analytics and per-player Paper ping, plus native whitelist and IP-ban management. |
| **Worlds & plugins** | Plugin metadata/compatibility from real jars, Modrinth search, version install with SHA-512 verification and jar backups, update checks, rollback, plus world backup, rename and backup-before-delete. |
| **Operations** | Backups (policies, archives, download, restore), file manager, schedules with cron/interval and native reaction tasks, config, update center with backup-before-apply for every server type, webhooks, audit log and Discord alert notifications. |
| **Access & security** | Superuser and delegated user/role management, per-server permission masks, password change, WebAuthn passkey registration/sign-in with discoverable credentials, TOTP MFA with recovery codes, scoped API keys, hardened session cookies, CSRF protection, CSP and passkey login rate limiting. |
| **Panel configuration** | Native settings for base URL, update catalogue, passkey RP name/enablement, login throttling, privacy, log bounds, retention and monitoring defaults. |
| **Health & alerts** | Bounded local SQLite metric retention with host and per-server history, six alert rules (server unavailable, high CPU, high memory, low disk, low TPS, slow ticks), durations, cooldowns, recovery messages and optional Discord delivery. |
| **Automation** | Complete `mallard` CLI for operators and AI agents, and a native Windows tray companion (`mallard-tray.exe`) for panel/game health, alerts and guarded exit. |

## Screenshots

| Servers overview | Create server |
| --- | --- |
| ![Servers overview](docs/mallard/evidence/screenshots/servers-overview-dark.png) | ![Create server](docs/mallard/evidence/screenshots/create-server-dark.png) |

| Performance and event correlation | Host retained history |
| --- | --- |
| ![Performance correlation](docs/mallard/evidence/screenshots/performance-correlation-dark.png) | ![Host history](docs/mallard/evidence/screenshots/host-history-dark.png) |

| Panel configuration | Players whitelist and IP bans |
| --- | --- |
| ![Panel configuration](docs/mallard/evidence/screenshots/panel-configuration-dark.png) | ![Players whitelist and IP bans](docs/mallard/evidence/screenshots/233-players-whitelist-ipbans-dark.png) |

| Worlds and plugins | Reaction schedules |
| --- | --- |
| ![Worlds and plugin actions](docs/mallard/evidence/screenshots/235-plugins-worlds-actions-dark.png) | ![Reaction task modal](docs/mallard/evidence/screenshots/234-schedules-reaction-modal-dark.png) |

| Passkey sign-in | Security and passkeys |
| --- | --- |
| ![Sign-in with passkey](docs/mallard/evidence/screenshots/login-passkey-dark.png) | ![Registered passkey](docs/mallard/evidence/screenshots/240-security-passkey-registered-dark.png) |

More screenshots, including light theme, mobile layouts and additional server pages, live in [`docs/mallard/evidence/screenshots/`](docs/mallard/evidence/screenshots/).

## Optional Paper Bridge plugin

Mallard works out of the box in **Basic mode**. Installing the optional original Paper 1.21.4 companion plugin from [`mallard/bridge-plugin/`](mallard/bridge-plugin/) enables **Enhanced mode**:

- loopback-only, Bearer-authenticated read-only HTTP endpoint (`/health`, `/catalog`, `/suggest`, `/telemetry`)
- real plugin commands, aliases and Brigadier/TabCompleter argument suggestions in the console
- live Paper telemetry: TPS 1m/5m/15m, MSPT, JVM heap/GC, per-player ping and per-world entity/chunk counts
- retained telemetry samples and `low_tps` / `slow_ticks` alert evaluation

Configure a token in the plugin's `config.yml`, install the jar into Paper's `plugins/` folder, and start the backend with matching environment variables:

```bash
MALLARD_BRIDGE_URL=http://127.0.0.1:8765 \
MALLARD_BRIDGE_TOKEN=your-token \
python main.py -d
```

The token never reaches the browser. Without the bridge, Mallard honestly reports telemetry as unavailable instead of showing fabricated zeros. The full protocol is in [`docs/mallard/BRIDGE.md`](docs/mallard/BRIDGE.md).

## Mallard CLI

The official CLI lives in [`cli/`](cli) and installs a single `mallard` executable on Windows and Linux. It covers every management surface through the same authenticated API and scoped permissions:

- **Discovery & contracts:** `commands --json`, `schema`, `--help`, stable JSON envelopes, JSONL streams, table/plain output, deterministic exit codes, `--dry-run`, confirmations and secret redaction
- **Servers:** create/import (Java, Bedrock, Hytale, SteamCMD, custom), configure, update center, lifecycle, clone, EULA, delete safeguards, history, wait
- **Diagnostics:** host/process metrics, retained history, telemetry, Plan, spark, alerts, audit, log search, correlation, support archives and redacted reports
- **Console & players:** logs, follow, search, suggest, validate, execute, history; online/profiles/sessions/playtime/activity/skins/moderation/whitelist/IP bans
- **Operations:** files, backups, schedules (including reactions), worlds (`list`, `backup`, `rename`, `delete`), plugins (Modrinth install/update/remove/rollback), security (API keys/TOTP/passkeys/users/roles), webhooks, settings and built-in agent playbooks

Latest verification: **19/19** CLI unit contracts and **370/370** live end-to-end checks against a real Paper profile. See [`cli/README.md`](cli/README.md) and [`docs/mallard/TEST-REPORT.md`](docs/mallard/TEST-REPORT.md).

## Windows tray

The native tray companion is a small Rust/Win32 application in [`tray/`](tray) (GPL-3.0-only). It reports **panel health** and **game health** separately, opens Mallard in the default browser, shows request-time server status and locally observed alerts, prevents duplicate instances, and guards Exit with a real Windows confirmation dialog listing affected servers and live player counts. Configuration lives at `%APPDATA%\Mallard\tray.json`; API tokens are read from the file or environment and never printed.

```powershell
# Build once (Rust + MSVC on Windows)
cd tray
cargo test
cargo build --release
.\target\release\mallard-tray.exe --print-status
```

See [`tray/README.md`](tray/README.md) for configuration and behavior details.

## Performance and verification

Performance was measured on the same disposable Windows profile with Paper 1.21.4 running, two real players connected, and the Mallard Bridge plugin active where noted. The baseline is preserved at [`docs/mallard/evidence/benchmark-baseline.json`](docs/mallard/evidence/benchmark-baseline.json); the final run is [`docs/mallard/evidence/benchmark.json`](docs/mallard/evidence/benchmark.json) and bridge phases are in [`docs/mallard/evidence/bench_bridge.json`](docs/mallard/evidence/bench_bridge.json).

| Measurement | Before | After | Notes |
| --- | ---: | ---: | --- |
| `/api/v3/mallard/me` max latency (old cache-miss stall) | 533.77 ms | **11.33 ms** | **~47× lower worst-case latency**; the old 0.5 s synchronous CPU/process sampling and game-port ping are no longer on the request path |
| First `/me` call after 12 s idle | — | **10.15 ms** | Previously the idle cache window triggered the blocking sample |
| First Overview call after 12 s idle | — | **24.62 ms** | Shared background live-statistics cache keeps snapshots warm |
| Host endpoint first call / p50 | 577 ms first call during investigation | **9.39 ms p50**, 10.17 ms p95 | The first `swap_memory` WMI call moved off-request to the background worker |
| Overview 1h API p50 | 24.73 ms | **20.77 ms** | Legacy per-row foreign-key history conversion replaced with scalar tuple queries |
| Console context p50 | 15.44 ms | **15.29 ms** | Preserved |
| Console logs (200 lines) p50 | 5.42 ms | **5.10 ms** | Preserved |
| Login → Overview usable | 788.4 ms | **498.2 ms** | **~37% faster** with lazy route chunks |
| Initial main JS bundle | 302.0 KB | **120.5 KB** | **~2.5× smaller**; route components are code-split |
| Initial main CSS bundle | 119.0 KB | **39.1 KB** | **~3× smaller** |
| Autocomplete input → next paint (2 rAF) | 33.3 ms p50 | **33.3 ms p50** | At the 60 Hz two-frame floor; no regression |

Bridge live phases on Paper 1.21.4 (`bench_bridge.json`): backend live suggestions **6.11 ms p50 / 6.70 ms p95**, **13.01 ms p50 / 21.59 ms p95** under console log load, context discovery **18.24 ms p50**, and Paper argument completion **~100 ms** (dominated by Paper's own `TabCompleter` execution; p50 99.9 ms). The streaming/live stats path is fast; the remaining ~100 ms argument phase is the target server's completer, measured and reported separately rather than hidden.

Verification summary (full details and archived outputs in [`docs/mallard/TEST-REPORT.md`](docs/mallard/TEST-REPORT.md)):

- Backend unit suite: **253 passed** (`docs/mallard/evidence/pytest_upstream.out`)
- CLI unit contracts: **19 passed**; CLI live E2E: **370/370** (`test_cli_e2e.out`)
- Playwright suites: core **87/87**, monitoring UI **42/42**, new native features **53/53**, passkeys virtual authenticator **16/16**, permissions live **14/14**, servers/create **19/19**, custom executable update **9/9**, bridge stub **14/14**, bridge live **17/17**, telemetry live **17/17**, monitoring bridge live **10/10**, telemetry alerts live **9/9**
- Native tray: **81/81** Rust tests, release build, and **14/14** real Win32 interactive menu/dialog checks
- Clean-system release verification: **42/42 passed** (`docs/mallard/evidence/release-verify.out`) — archive manifests/SHA-256, legacy/secrets exclusion, clean virtualenv install, **253** unit tests from the source archive, CLI install/discovery (including worlds actions), and a fresh portable backend smoke covering SPA, root redirect, legacy 404s, security headers/cookie, CSRF rejection, authenticated API, server options/overview and CLI login/panel settings

## Repository layout

| Path | Purpose |
| --- | --- |
| `main.py` | Mallard/Crafty backend entry point |
| `app/` | Python backend, migrations, configuration and compiled SPA output |
| `mallard/frontend/` | Svelte 5 + TypeScript + Vite source for the Mallard interface |
| `app/classes/mallard/` | Mallard monitoring/retention, live-stats cache, bridge client, plugins/worlds, Plan and spark helpers |
| `mallard/bridge-plugin/` | Original optional Paper 1.21.4 Mallard Bridge plugin (Java 21, Gradle, JUnit tests) |
| `cli/` | Official `mallard` command-line interface (Python standard library only) |
| `tray/` | Native Windows tray companion (Rust, Win32) |
| `tests/` | Backend unit tests (including Mallard retention, cleanup, auth and security tests) |
| `docs/mallard/` | Provenance, inventory, test report, bridge protocol and reproducible evidence/benchmarks/screenshots |
| `scripts/` | Release packaging and clean-system verification scripts |

## License and provenance

Mallard is distributed under the **GNU General Public License v3.0** (`GPL-3.0-only`); see [`LICENSE`](LICENSE).

Mallard is an independently branded derivative of **Crafty Controller 4**. Upstream baseline: Crafty Controller **v4.11.1**, commit `c5c08effa959d570075f951a364216ebd658ca22` (18 November 2026), imported from [gitlab.com/crafty-controller/crafty-4](https://gitlab.com/crafty-controller/crafty-4) on 15 December 2026. Crafty Controller is © its respective authors and contributors; the original project and documentation live at [craftycontrol.com](https://craftycontrol.com) and [gitlab.com/crafty-controller/crafty-4](https://gitlab.com/crafty-controller/crafty-4).

This derivative replaces the original Crafty web panel interface with Mallard's own Svelte interface and native pages, removes the legacy Crafty templates/assets, and adds native server/monitoring/security features, the Mallard CLI, optional Paper bridge plugin, Windows tray and release tooling. The upstream copyright, warranty and license notices are preserved. See [`docs/mallard/PROVENANCE.md`](docs/mallard/PROVENANCE.md), [`NOTICE.md`](NOTICE.md), [`docs/mallard/UPSTREAM_README.md`](docs/mallard/UPSTREAM_README.md) and the in-app **About & licenses** dialog for full attribution and modification details.
