<div align="center">

<img src="mallard/frontend/public/favicon.svg" width="56" alt="">

# [Mallard](https://leonardobriquezi.me/Mallard/)

**A self-hosted Minecraft server panel for you and your friends.**

[Download](https://github.com/leobrqz/Mallard/releases/latest) · [Quick start](#quick-start) · [Features](#features) · [Screenshots](#screenshots) · [Panel tour](https://leonardobriquezi.me/Mallard/#tour) · [CLI](cli/README.md)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/mallard/evidence/screenshots/hero-overview-dark.png">
  <img src="docs/mallard/evidence/screenshots/hero-overview-light.png" width="100%" alt="Mallard showing two players online, server performance, console output and the latest backup">
</picture>

</div>

Run Mallard on your **Windows or Linux** host and manage your servers from a browser. Backups, monitoring and alerts keep running when you close the tab. No Docker or separate monitoring service required.

## Features

| Area | What you can do |
| --- | --- |
| **Servers** | Create a Java or Bedrock server, import a Java ZIP, or run Hytale, SteamCMD and custom processes. |
| **Overview** | Check whether friends can join, who’s online, which alerts are active and when the last backup ran. |
| **Console** | Follow live logs, filter by severity and run commands with history and autocomplete. |
| **Performance** | Click a spike to see nearby logs and alerts. Compare server load with host CPU, memory, disk and network history. |
| **Players** | Review sessions and playtime, grant operator access and manage the whitelist, bans and IP bans. |
| **Worlds and files** | Browse files, rename worlds and back them up before deletion. Download or restore archived saves. |
| **Plugins** | Search Modrinth, install verified downloads, check for updates and roll back to a saved jar. |
| **Automation** | Schedule backups and restarts, chain tasks and save a backup before applying server updates. |
| **Alerts** | Get Discord notifications for outages, resource limits and recovery. The Paper bridge adds tick alerts. |
| **Access** | Assign roles per server, review the audit log and sign in with passkeys or two-factor authentication. |
| **Settings** | Configure log limits, metric retention, sign-in throttling, webhooks and scoped API keys. |
| **Updates** | Checks stable GitHub releases in the background; superusers review a newer version and click **Update to vX.Y.Z and restart**. Signed manifest + SHA-256 verification, profile data preserved and automatic rollback on failure. |

## Quick start

The Windows portable runs straight from a ZIP with **no Python, pip, virtualenv or Node.js**. For Minecraft Java Edition, install a compatible Java runtime on the host.

### Windows portable

Download `Mallard-4.12.0-portable-win64.zip` from the [latest release](https://github.com/leobrqz/Mallard/releases/latest) and extract it into a writable folder such as `Documents\Mallard`.

1. Double-click `Mallard.exe`. It starts the panel and opens [https://127.0.0.1:8443/mallard/](https://127.0.0.1:8443/mallard/) in your default browser.
2. Keep the console window open while Mallard runs. Close it or press `Ctrl+C` to stop the panel and its servers.
3. On first run, sign in as `admin` with the password generated in `app\config\default-creds.txt`, then change it in Settings.

All profile data (configuration, databases, worlds, backups, logs and certificates) stays beside `Mallard.exe` in the extracted folder. Command line options and the bundled `cli\mallard.exe` are listed in `PORTABLE-README.txt`.

```powershell
.\Mallard.exe --no-browser   # start without opening the browser
.\Mallard.exe -d             # daemon mode without prompt or browser
.\cli\mallard.exe --help     # frozen official CLI, no Python needed
```

`mallard-tray.exe` in the same folder adds an optional Windows notification-area companion. Future updates are detected in the background and offered in **Settings → Updates**; see [signed updates](docs/mallard/UPDATES.md) for how verification and rollback work.

### Linux or Windows from source

Download and extract the file ending in `-source.zip` from the [latest release](https://github.com/leobrqz/Mallard/releases/latest). Install **Python 3.11+** and **Node.js 20+** to build the interface, then run these commands from the folder containing `main.py`.

```bash
(cd mallard/frontend && npm ci && npm run build)
python3 -m venv venv
./venv/bin/python -m pip install -r requirements.txt
./venv/bin/python main.py -d
```

### First sign-in

1. Open [https://127.0.0.1:8443/mallard/](https://127.0.0.1:8443/mallard/) on the host if the browser did not open automatically. The local certificate is self-signed.
2. Sign in as `admin` with the password generated in `app/config/default-creds.txt`.
3. Select **New server** to create a server or import an existing one.

## Screenshots

| All servers | Create a server |
| --- | --- |
| ![Server cards with status and player counts](docs/mallard/evidence/screenshots/servers-overview-dark.png) | ![Server creation wizard](docs/mallard/evidence/screenshots/create-server-dark.png) |

| Console autocomplete | Investigating a lag spike |
| --- | --- |
| ![Console suggesting online players for a command](docs/mallard/evidence/screenshots/51-console-bridge-args-dark.png) | ![Performance sample with nearby alerts and console messages](docs/mallard/evidence/screenshots/performance-correlation-dark.png) |

<details>
<summary>Show 8 more screenshots</summary>

| Player moderation | Worlds and plugins |
| --- | --- |
| ![Whitelist and IP bans](docs/mallard/evidence/screenshots/233-players-whitelist-ipbans-dark.png) | ![Installed plugins and world backup controls](docs/mallard/evidence/screenshots/235-plugins-worlds-actions-dark.png) |

| Host history | Scheduled tasks |
| --- | --- |
| ![Host resource history](docs/mallard/evidence/screenshots/host-history-dark.png) | ![Adding a reaction to a scheduled task](docs/mallard/evidence/screenshots/234-schedules-reaction-modal-dark.png) |

| Panel settings | Backup archives |
| --- | --- |
| ![Panel configuration](docs/mallard/evidence/screenshots/panel-configuration-dark.png) | ![Dated backups with download and restore actions](docs/mallard/evidence/screenshots/62-backups-dark.png) |

| Passkey sign-in | Account security |
| --- | --- |
| ![Sign in with a passkey](docs/mallard/evidence/screenshots/login-passkey-dark.png) | ![Registered passkeys](docs/mallard/evidence/screenshots/240-security-passkey-registered-dark.png) |

</details>

[Mobile overview](docs/mallard/evidence/screenshots/mobile-overview-dark.png) · [Light theme](docs/mallard/evidence/screenshots/hero-overview-light.png) · [Full gallery](docs/mallard/evidence/screenshots/)

## Optional tools

- **[Paper bridge](mallard/bridge-plugin/README.md)** adds live plugin commands, TPS, tick duration, player ping, JVM memory and per-world entity counts on Paper 1.21.4. Without it, autocomplete uses a local command index. [Bridge protocol](docs/mallard/BRIDGE.md)
- **[Mallard CLI](cli/README.md)** uses the same permissions as the panel. Stream logs, script backups or list servers as JSON with `mallard servers list --json`. The Windows portable includes `cli\mallard.exe`; from source, install it with `python -m pip install ./cli` in your virtual environment.
- **[Windows tray](tray/README.md)** shows panel and game health separately. Before you exit, it lists affected servers and connected players. The portable bundle includes `mallard-tray.exe`.

## Performance and testing

In the [Windows benchmark](docs/mallard/TEST-REPORT.md#performance-measurements) with Paper 1.21.4 and two players, the time from login to a usable overview dropped from **788 ms to 498 ms**. The backend used **98 MB** of memory at idle.

<details>
<summary>Test results and release checks for 4.12.0</summary>

The Windows portable ZIP ships frozen `Mallard.exe` and `cli\mallard.exe` executables (built with PyInstaller in `scripts/build_windows_exe.py`), so end users need no Python installation. The release passed 284 backend/updater tests, 370 live CLI checks and 57 frozen-portable release checks run with Python removed from `PATH` (including signed update manifest verification and app-update status). The [test report](docs/mallard/TEST-REPORT.md) includes browser, bridge and tray results, benchmarks and raw logs.

Run these commands from the repository root to build and verify both release archives. Signing update metadata requires the offline Ed25519 key outside the repository (`~/.config/mallard/release-signing-key.pem` or `MALLARD_SIGNING_KEY`).

```bash
python scripts/build_windows_exe.py   # requires PyInstaller on the build host
python scripts/package_release.py
python scripts/verify_release.py
```

</details>

[Backend](app/classes/mallard/) · [Svelte interface](mallard/frontend/) · [Tests](tests/) · [Release scripts](scripts/) · [Changelog](CHANGELOG.md)

## License and credits

Mallard is a [GPL-3.0-only](LICENSE) derivative of [Crafty Controller 4](https://gitlab.com/crafty-controller/crafty-4), imported on 15 December 2026 at [v4.11.1, commit `c5c08ef`](https://gitlab.com/crafty-controller/crafty-4/-/commit/c5c08effa959d570075f951a364216ebd658ca22). Mallard replaces the web interface and adds monitoring, a CLI, a Paper plugin and a Windows tray app. See the [copyright notices](NOTICE.md), [source history](docs/mallard/PROVENANCE.md), [update guide](docs/mallard/UPDATES.md) and [third-party notices](docs/mallard/THIRD-PARTY-NOTICES.md).
