# Mallard source provenance and license review

## Upstream baseline

| Field | Value |
| --- | --- |
| Upstream project | Crafty Controller 4 — https://gitlab.com/crafty-controller/crafty-4 |
| Reviewed stable tag | `v4.11.1` |
| Commit SHA | `c5c08effa959d570075f951a364216ebd658ca22` |
| Commit date | 2026-11-18 22:40:51 +0000 (Iain Powrie, "Merge branch 'dev' into 'master'") |
| Import date | 2026-12-15 (local Windows machine) |
| Upstream Git remote | `upstream` → `https://gitlab.com/crafty-controller/crafty-4.git` |
| Destination remote | `origin` → `https://github.com/leobrqz/Mallard.git` |
| Branch | `main` |
| Upstream history | `git rev-list --count v4.11.1` = 6489 commits |
| License | GNU General Public License v3.0 (`LICENSE` preserved from upstream) |

Mallard is distributed under GPLv3. Crafty Controller is © its respective authors and contributors. The original project and documentation live at [craftycontrol.com](https://craftycontrol.com) and [gitlab.com/crafty-controller/crafty-4](https://gitlab.com/crafty-controller/crafty-4). The upstream README is preserved at [`UPSTREAM_README.md`](UPSTREAM_README.md).

## What was imported and what Mallard changed

Original Mallard work (not upstream):

- `mallard/frontend/` — independent Svelte 5 / TypeScript / Vite interface, design system and pages (Overview, Servers, Create Server, Console, Players, Performance, Host, Backups, Files, Worlds & Plugins, Schedules, Config, Update center, Webhooks, Settings, Panel configuration, Retention & alerts, Security, Users & roles, Audit log, Login, command palette).
- `app/classes/mallard/` — command catalogue, optional loopback bridge client, shared background live-stats cache, bounded SQLite monitoring/retention + alert engine + player session tracking, Plan adapter, spark report references, plugin/world inspection + Modrinth/backup/world-action helpers, and signed Windows portable self-update engine (`updater.py`: Ed25519 manifest verification, strict ZIP validation, GitHub release resolution, staging, `--apply-update` file swap/rollback helper and background update manager).
- `app/classes/web/mallard_handlers.py` — `/mallard/*` SPA page route, `/ws/mallard` authenticated live console socket, and `/api/v3/mallard/*` native API (including Server options/overview, Panel configuration, history/correlation/host history, telemetry, world actions, whitelist/IP bans, reaction schedules, delegated Access, support logs).
- `mallard/bridge-plugin/` — original optional Paper 1.21.4 companion plugin (Java 21, Gradle, JUnit tests; GPLv3, no upstream Crafty code). Jar builds to ignored `build/libs/` and is not committed.
- `cli/` — official dependency-free Python 3.9+ `mallard` CLI (stdlib only), contract tests and README.
- `tray/` — original Rust/Win32 Windows tray companion (GPL-3.0-only, 81 unit tests, original duck icon).
- `docs/mallard/` — this provenance, feature inventory, update guide (`UPDATES.md`), bridge protocol, test report, reproducible evidence scripts, benchmarks and screenshots.
- `scripts/package_release.py`, `scripts/build_windows_exe.py`, `scripts/verify_release.py` — release archive manifest builder (complete source + frozen Windows portable) with Ed25519 signing of `update-manifest.json`/`update-manifest.sig`, PyInstaller onefile builder for `Mallard.exe`/`cli/mallard.exe`, and clean-system verifier; `scripts/windows_cli_entry.py` is the frozen CLI entry point. The release signing private key is kept outside the repository (`~/.config/mallard/release-signing-key.pem`, override via `MALLARD_SIGNING_KEY`/`--signing-key`); only its public key is embedded in `updater.py`.
- `main.py` — frozen Windows builds change into the executable's directory so profile data stays beside `Mallard.exe`; double-click/`--no-browser` starts daemon mode and opens the dashboard when HTTPS is ready unless `--no-browser` is passed; an early `--apply-update <request>` branch runs the verified self-update helper before app/database initialization.

Removed original Crafty web UI files (intentional derivative modification):

- `app/frontend/templates/` — all original Crafty Jinja/HTML panel/public/server pages and partials.
- `app/frontend/static/assets/` — all original Crafty CSS, JavaScript, fonts, images, theme files and vendored legacy editor bundles.
- `app/classes/web/panel_handler.py`, `server_handler.py`, `public_handler.py`, `status_handler.py` — legacy panel page handlers.
- Legacy web routes `/panel/*`, `/server/*`, `/status`; `/` now redirects to `/mallard/` and unmatched paths return JSON `404 NOT_FOUND`.
- Unused `app/config/credits.json` and the dead `credits_cache` path for the removed legacy credits page.

Added after the upstream import (Mallard self-update):

- `app/classes/mallard/updater.py`, `main.py --apply-update`, `/api/v3/mallard/app-update/*` handlers and `mallard/frontend/src/components/AppUpdate.svelte` add signed Windows portable self-updates; the embedded Ed25519 public key verifies release manifests while the private key stays outside the repository. `scripts/package_release.py` signs `update-manifest.json`/`update-manifest.sig`; see `docs/mallard/UPDATES.md`.

Modified upstream files (representative final state):

- `app/classes/web/tornado_handler.py` — registers Mallard handlers, starts background live-cache/monitoring services at boot, removes legacy panel/server/public/status route handlers and template rendering, keeps API/OpenMetrics/websocket routes and a JSON fallback handler.
- `app/classes/web/default_handler.py` — root redirect to `/mallard/` and JSON 404 fallback (no templates).
- `app/classes/web/base_handler.py`, `base_api_handler.py` — hardened session cookie helper (`HttpOnly`, `Secure`, `SameSite=Lax`), same-origin CSRF checks on unsafe API methods (`403 CSRF_REJECTED`), removal of wildcard CORS, security headers, no-store helper for auth responses, MFA link updated to Mallard Security.
- `app/classes/web/routes/api/auth/login.py`, `passkey.py`, `controllers/passkey_controller.py` — hardened login cookie/headers, passkey login rate limiting (429 + `Retry-After`), default RP name `Mallard`, correct transport enum handling for real WebAuthn descriptors.
- `app/classes/shared/authentication.py` — inclusive same-second token-issue boundary (`valid_tokens_from` microseconds vs JWT integer `iat`) so newly created/rotated accounts can authenticate immediately.
- `app/classes/controllers/users_controller.py` — deleting a user removes API keys, passkeys/challenges, TOTP/recovery codes and Crafty permissions in the same transaction (prevents credential inheritance on SQLite id reuse).
- `app/classes/shared/main_controller.py`, `shared/server.py` — custom-process server creation command/executable handling, default `server.jar` executable, non-Java/custom executable update support, branding paths updated from removed legacy assets to Mallard mark, Mallard URLs in notifications.
- `app/classes/models/server_stats.py` — adaptive history queries use scalar tuple selection/window aggregation instead of per-row foreign-key `model_to_dict()` conversion, keeping adaptive ranges fast.
- `app/classes/helpers/` (`helpers.py`, `brand_helpers.py`, `embed_helpers.py`, `file_helpers.py`), `models/users.py`, `models/management.py`, `shared/backup_mgr.py`, `shared/tasks.py`, `shared/websocket_manager.py`, installers, `webhooks/base_webhook.py`, migrations/config routes — dead legacy asset paths removed, default user pfp/embed/brand assets point to Mallard mark, default webhook name `Mallard Webhooks`, schedule cascade/reaction behavior and custom server support updated.
- `app/classes/mallard/monitoring.py`, `bridge.py`, `plugins.py` — extended bounded retention/telemetry/low_tps/correlation/host history, persistent-session bridge client with fast loopback timeouts/caching, world backup/rename/delete helpers.
- `app/config/credits.json` deleted; `.gitignore`, `sonar-project.properties`, Docker/unraid icon, tests adjusted for the fresh product.

Generated/build output and runtime data excluded from versionable paths by `.gitignore`: `mallard/frontend/node_modules/`, `mallard/frontend/.vite/`, `app/frontend/static/mallard/` (compiled SPA delivered in release portable bundle; reproducible from source), `tray/target/`, `build/` (frozen Windows executables and PyInstaller work paths), `dist/`, CLI build artifacts. Runtime profile data (SQLite DBs, logs, server jar/world, certs, generated password, backups) lives in the disposable test profile under `%TEMP%` and is never committed or packaged.

## License and notices review

- Upstream `LICENSE` is GNU GPLv3 and is preserved at the repository root. `NOTICE.md` and `README.md` prominently identify the derivative, upstream project, exact revision, import date and modifications; the upstream README is preserved in `docs/mallard/UPSTREAM_README.md`; the in-app About & licenses dialog carries attribution and license text.
- Frozen Windows portable executables embed CPython 3.14.5 (PSF-2.0) and the PyInstaller bootloader (GPL-2.0-or-later with bundling exception). Runtime Python packages are GPLv3-compatible, including `libgravatar` (GPL-3.0); the full bundled-component inventory and licenses are in `docs/mallard/THIRD-PARTY-NOTICES.md`. Portable archives contain no Python source tree (only runtime migrations and compiled frozen executables).
- Mallard's own Svelte interface uses its own duck mark (`mallard/frontend/public/favicon.svg`, `DuckLogo.svelte`), Inter and JetBrains Mono via local bundled fonts, Lucide icons and Apache ECharts. No legacy Crafty images/fonts/vendors remain in `app/frontend/static/assets` because that directory was deleted.
- Original upstream source files retain their GPL headers/notices. Where upstream referenced its own deleted logo/profile images, Mallard substitutes its own original mark as noted above.
- The canonical upstream test suite and additional Mallard tests now pass: **284 passed** (`docs/mallard/evidence/pytest_upstream.out`, including 31 signed-updater tests). The legacy Crafty web page handlers/templates were removed; backend API, authorization, server lifecycle, backup, migration, metrics and update verification/rollback tests remain.

### Frontend dependencies

| Component | Package / source | License | Notes |
| --- | --- | --- | --- |
| Svelte 5 | `svelte` | MIT | compiled into static JS |
| Vite / TypeScript / svelte-check | dev dependencies | MIT / Apache-2.0 | build/type check only |
| Tailwind CSS | `tailwindcss`, `@tailwindcss/vite` | MIT | compiled into CSS |
| Inter | `@fontsource-variable/inter` | SIL OFL 1.1 | local WOFF2 subsets |
| JetBrains Mono | `@fontsource-variable/jetbrains-mono` | SIL OFL 1.1 | local WOFF2 subsets |
| Lucide icons | `@lucide/svelte` | ISC | tree-shaken imported icons |
| Apache ECharts | `echarts` modular core | Apache-2.0 | lazy-loaded chart chunk |
| Duck mark | original SVG in `mallard/frontend/src/components/DuckLogo.svelte` and `public/favicon.svg` | Mallard original | no upstream Crafty logo used |
| Rust tray crates | `tray/Cargo.lock` (`reqwest` rustls, `serde`, `serde_json`, `url`, `windows`) | MIT / Apache-2.0 | tray-only build; no runtime downloads |

## Disposable test instance (not part of the repository)

- Crafty/Mallard 4.11.1 running from a working-tree copy at `%TEMP%\mallard-107\crafty` with isolated venv.
- Paper **1.21.4 build 232** (`server.jar`, disposable offline-mode test server named `Survival`, port 25577, flat world). Two independent Node `minecraft-protocol` clients (`Alex`, `Steve`) supplied real player sessions and moderation/ping targets.
- Temporary users/roles created only in the disposable profile (`viewer`, `operator`, `outsider`, plus per-test temporary accounts) and removed by tests; no production credentials or real worlds were used.
- Bridge tests: protocol double on loopback (test-only script `docs/mallard/evidence/scripts/bridge_stub.py`, token `test-token`) and the real optional `MallardBridge-1.0.0.jar` plugin in the disposable Paper `plugins/` directory with a temporary loopback token. Default profile runs without bridge env and reports Basic mode honestly.
- Spark integration test started a real 30-second profiler session on the disposable Paper server and stored only the public report URL under the disposable profile; Mallard warns before uploading profiling data.
- Retention/alerts tests wrote bounded history to the disposable runtime `app/config/db/mallard_metrics.sqlite` and delivered Discord alert payloads only to a local HTTP stub webhook (never a real workspace/secret); alert config was restored to defaults.
- Plan integration was exercised against a Plan 5.9 plugin installed in the disposable profile only and removed afterwards; Mallard omits Plan session join IPs.
- World backup/rename/delete tests created/removed a probe world and backups inside the disposable profile only; world-action unit tests use `tmp_path`.
- Windows tray tests used a temporary admin API key and temporary `%APPDATA%\Mallard\tray.json`; both were deleted afterwards and tokens never appeared in outputs or repository files. `tray/target/` stays ignored; release packaging copies the built tray binary into the portable archive.
- Release verification (`scripts/verify_release.py`) runs on a fresh temporary venv/source tree and a fresh profile on port 8443 after opening the portable in a stable reusable `--runtime-dir` extraction path (default ignored `build/verify-portable`, or an existing approved folder) so Windows Firewall approval is not requested again for random paths; archives, signed update metadata and manifests are built into ignored `dist/` and frozen executables into ignored `build/`. The verifier validates the signed update manifest against the portable archive, launches `Mallard.exe --no-browser` and `cli/mallard.exe` with `PATH` limited to Windows system directories and no Python/MALLARD_* environment, checks app-update status and proves the portable runs without any installed Python.
- Signed self-update tests use generated ephemeral Ed25519 keys for unit tests and the maintainer's offline release key only for signing release metadata outside the repository. Live helper swap/rollback tests ran on a disposable portable profile under the same approved portable path; no private key or secret was written to the repository or output logs.
