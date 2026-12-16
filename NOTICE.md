# NOTICE

Mallard
Copyright (C) 2026 Mallard contributors

This repository is a modified derivative of **Crafty Controller 4**:

- Project: Crafty Controller 4
- Source: https://gitlab.com/crafty-controller/crafty-4
- Imported revision: tag `v4.11.1`
- Commit SHA: `c5c08effa959d570075f951a364216ebd658ca22`
- Commit date: 2026-11-18 22:40:51 +0000
- Import date: 2026-12-15
- License: GNU General Public License v3.0 (`LICENSE` preserved from upstream)

Modifications made on 2026-12-15 and 2026-12-16 by Mallard:

- Added the independent Mallard Svelte 5 / TypeScript / Vite interface under `mallard/frontend` and compiled assets under `app/frontend/static/mallard` (generated output ignored by Git and included in the portable release bundle).
- Added native Mallard functionality in `app/classes/mallard/` and `app/classes/web/mallard_handlers.py`: servers overview and creation, overview/console/players/performance/host/backups/files/worlds/plugins/schedules/config/update/webhooks/settings/panel configuration/security/access/audit/alerts pages, shared background live-statistics cache, bounded SQLite metric retention and alert engine (including TPS/MSPT/GC/entities/chunks and host disk/network history), correlation data, loopback bridge client and optional original Paper plugin in `mallard/bridge-plugin/`.
- Removed the original Crafty panel web interface: deleted `app/frontend/templates/`, `app/frontend/static/assets/`, legacy panel/server/public/status handlers, legacy `/panel/*`, `/server/*` and `/status` web routes, and the unused legacy credits page/config. Root `/` redirects to `/mallard/` and unmatched legacy paths return JSON 404. Backend `/api/v2/*`, `/api/v3/*`, OpenMetrics and `/ws*` endpoints remain.
- Hardened authentication and web security: HttpOnly/Secure/SameSite=Lax session cookies, same-origin CSRF checks for unsafe API methods, removal of wildcard CORS, CSP and baseline security headers, passkey login rate limiting, same-second token issuance fix, user deletion cleanup of passkeys/API keys/TOTP/permissions and cascade deletion of reaction schedule children.
- Added the official dependency-free `mallard` CLI in `cli/`, the original Windows Rust tray in `tray/`, release packaging/verification scripts in `scripts/`, and extensive tests, benchmarks, screenshots and documentation in `docs/mallard/`.
- Added frozen Windows portable executables built from this source with PyInstaller onefile: `Mallard.exe` (backend + embedded CPython runtime) and `cli/mallard.exe` (CLI), plus the Rust `mallard-tray.exe`, so the portable ZIP requires no Python, virtualenv, pip or Node.js. Third-party component licenses are listed in `docs/mallard/THIRD-PARTY-NOTICES.md`.
- Added signed self-update support for the Windows portable: GitHub stable release detection, signed Ed25519 manifest/SHA-256 verification, explicit **Settings → Updates** download/install/restart action, safe application-file swap preserving profile data and automatic rollback. The public key is embedded in `app/classes/mallard/updater.py`; the private release key is kept outside the repository. See `docs/mallard/UPDATES.md`.
- Updated upstream branding references and paths to Mallard's original mark and `/mallard/*` routes; retained Crafty copyright, warranty and license notices and the upstream README at `docs/mallard/UPSTREAM_README.md`.

Crafty Controller's original license, copyright, warranty and attribution notices are preserved. Mallard's interface uses its own branding and assets. See `docs/mallard/PROVENANCE.md` for the full provenance and modification record.

This program is free software: you can redistribute it and/or modify it under the terms of the GNU General Public License as published by the Free Software Foundation, version 3. It is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See `LICENSE` for the full text.
