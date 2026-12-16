<div align="center">

<img src="mallard/frontend/public/favicon.svg" width="56" alt="">

# Mallard

**A self-hosted Minecraft server panel for you and your friends.**

[Download](https://github.com/leobrqz/Mallard/releases/latest) · [Quick start](#quick-start) · [Panel tour](https://leonardobriquezi.me/Mallard/#tour) · [CLI](cli/README.md)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/mallard/evidence/screenshots/hero-overview-dark.png">
  <img src="docs/mallard/evidence/screenshots/hero-overview-light.png" width="100%" alt="Mallard showing two players online, server performance, console output and the latest backup">
</picture>

</div>

Run Mallard on the machine that hosts your servers. From a browser, you can check who’s online, trace a lag spike to the console logs, or restore a world from yesterday’s backup. Scheduled tasks keep running after you close the tab.

## Quick start

You’ll need **Python 3.11+** on Windows or Linux x64. For Minecraft Java Edition, install a compatible Java runtime on the host.

### Windows

Download the file ending in `-portable-win64.zip` from the [latest release](https://github.com/leobrqz/Mallard/releases/latest). Extract it and open PowerShell in the folder containing `main.py`.

```powershell
py -3 -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements.txt
.\venv\Scripts\python.exe main.py -d
```

### Linux

Download and extract the file ending in `-source.zip` from the [latest release](https://github.com/leobrqz/Mallard/releases/latest). Install **Node.js 20+** to build the interface, then run these commands from the folder containing `main.py`.

```bash
(cd mallard/frontend && npm ci && npm run build)
python3 -m venv venv
./venv/bin/python -m pip install -r requirements.txt
./venv/bin/python main.py -d
```

### First sign-in

1. Open [https://127.0.0.1:8443/mallard/](https://127.0.0.1:8443/mallard/) on the host. The local certificate is self-signed.
2. Sign in as `admin` with the password generated in `app/config/default-creds.txt`.
3. Select **New server** to create a server or import an existing one.

## Optional tools

- [Paper bridge](docs/mallard/BRIDGE.md) adds tick rates, player ping and plugin command suggestions for Paper 1.21.4.
- [Mallard CLI](cli/README.md) lets you stream logs, automate backups and manage servers from a terminal.
- [Windows tray](tray/README.md) shows panel and game server status separately.

[More screenshots](docs/mallard/evidence/screenshots/) · [Tests and benchmarks](docs/mallard/TEST-REPORT.md) · [Changelog](CHANGELOG.md)

## License and credits

Mallard is a [GPL-3.0-only](LICENSE) derivative of [Crafty Controller 4](https://gitlab.com/crafty-controller/crafty-4), imported on 15 December 2026 at [v4.11.1, commit `c5c08ef`](https://gitlab.com/crafty-controller/crafty-4/-/commit/c5c08effa959d570075f951a364216ebd658ca22). Mallard replaces the web interface and adds monitoring, a CLI, a Paper plugin and a Windows tray app. See the [copyright notices](NOTICE.md) and [source history](docs/mallard/PROVENANCE.md).
