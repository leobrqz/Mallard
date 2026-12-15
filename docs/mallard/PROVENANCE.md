# Mallard — source provenance and license review (Item 107)

## Upstream baseline

| Field | Value |
| --- | --- |
| Upstream project | Crafty Controller 4 — https://gitlab.com/crafty-controller/crafty-4 |
| Reviewed stable tag | `v4.11.1` (latest stable tag visible at import time) |
| Commit SHA / tag target | `c5c08effa959d570075f951a364216ebd658ca22` |
| Commit date | `2026-11-18 22:40:51 +0000` (Iain Powrie, "Merge branch 'dev' into 'master'") |
| Import date | 2026-12-15 (local machine, Windows) |
| Upstream Git remote | `upstream` → `https://gitlab.com/crafty-controller/crafty-4.git` |
| Preserved destination remote | `origin` → `https://github.com/leobrqz/Mallard.git` (unchanged) |
| Preserved branch | `main` (unchanged) |
| History | Full reachable upstream history fetched with the tag; `git rev-list --count v4.11.1` = 6489 commits |
| Baseline mechanism | `git merge --no-commit --allow-unrelated-histories --no-ff v4.11.1` — upstream tree staged on `main` without creating a commit; `MALLARD.md` (untracked) and local changes preserved |

No commit, push, publish, deploy or remote change was made. The baseline remains uncommitted in the working tree/index for review, with `git merge --no-commit` state indicating the imported upstream baseline.

## What was imported and what was added

- Imported unchanged: the Crafty 4.11.1 backend (`main.py`, `app/classes/**`, `app/migrations/**`, `app/frontend/templates/**`, original static assets, translations, `tests/**`, requirements, upstream docs and legacy Docker files as source only). Docker was not used and is not part of Mallard's deployment path.
- New Mallard files (not upstream): `app/classes/mallard/` (catalogue, optional bridge client, spark log detection/report reference helpers, bounded SQLite monitoring/alerts module including player session log tracking/profiles, plugin/world inspection + Modrinth/backup helpers, Plan local API adapter), `app/classes/web/mallard_handlers.py`, `mallard/frontend/` (Overview, Console, Players, Performance, Host, Backups, Files, Worlds & plugins, Schedules, Config, Update center, Webhooks, Settings & integrations, Retention & alerts, Security, Users & roles, Audit log, command palette, login, shell), `mallard/bridge-plugin/` (original optional Paper 1.21.4 Mallard Bridge plugin source, Gradle wrapper, JUnit tests and README; GPLv3, no upstream Crafty code), `tray/` (original Rust Windows tray crate: Win32 notification icon/menu/dialogs/mutex, config/API/health/alert/exit logic, unit tests, `Cargo.lock` and README; GPL-3.0-only, no upstream tray code or assets; `target/` ignored), `docs/mallard/` (including `BRIDGE.md` protocol and evidence), `NOTICE.md`, this README and `.gitignore` additions. On 2026-12-15 the product specification (`MALLARD.md`) was amended at the owner's request to record the complete `mallard` CLI for operators and AI agents as an essential product feature; the CLI was then implemented in `cli/` (dependency-free stdlib Python package installing the `mallard` executable) with contract tests, live Windows E2E, live Linux-client E2E and Linux live smoke evidence recorded in `docs/mallard/TEST-REPORT.md` and `docs/mallard/INVENTORY.md`.
- Added later on 2026-12-15 after operator authorization to commit/push milestones: Files manager, Host metrics, Settings/integrations, Schedules CRUD, lazy-loaded ECharts chunks, repository history and milestone commits on `origin/main` (docs and evidence updated alongside).
- Modified upstream files: `app/classes/web/tornado_handler.py` (imports and registers `mallard_handlers(handler_args)` before the catch-all PublicHandler; no routes removed), `app/classes/web/mallard_handlers.py` (Mallard API/page handlers including additive CLI support endpoint and backup `in_progress` metadata), and `app/classes/shared/server.py` (`agree_eula` persisted-path fallback for newly created servers). The official CLI package added at `cli/` is original Mallard work (stdlib-only Python, GPL-3.0-or-later, no upstream CLI code).
- Added after the first slice on the same date (2026-12-15): Players moderation page/API, Performance page, Backups run/download/restore page/API, live on-demand stats cache, and the optional loopback Mallard Bridge HTTP client + `/console/suggest` endpoint with debounced non-blocking fallback. No new third-party runtime dependencies were added; the bridge protocol was exercised against a temporary local test double (`evidence/scripts/bridge_stub.py`) that is **not** shipped in the product and is never used as a production fallback. The original Java Paper plugin source was added under `mallard/bridge-plugin/` and verified live against the disposable Paper 1.21.4 server (30 JUnit tests + 17/17 integration checks; jar built to ignored `build/libs/`, not committed). OpenMetrics routes were verified unchanged.
- Generated/build output and dependencies are kept out of versionable paths by `.gitignore`: `mallard/frontend/node_modules/`, `mallard/frontend/.vite/`, `app/frontend/static/mallard/`. The compiled frontend is present locally for running; `npm run build` recreates it. Runtime profile data (SQLite DB, logs, server jar/world, certs, generated password) was kept in a throwaway directory under `%TEMP%`, not in the repository.

## License and notices review of the exact revision

- `LICENSE` in v4.11.1 is GNU GPLv3 (text preserved at repository root). The combined derivative is distributed under GPLv3; `NOTICE.md` and the README prominently identify modifications and dates; the upstream README is preserved at `docs/mallard/UPSTREAM_README.md`; in-app About & licenses repeats the attribution and license.
- No separate NOTICE/third-party license bundle was found in the reviewed upstream tree beyond `LICENSE`, README credits and source headers. Upstream's existing frontend vendors (`app/frontend/static/assets/vendors`: ACE, Flag Icons, Material Design Icons, Moment, Phosphor, Typicons, vanilla-datetimerange-picker, etc.) and bundled upstream fonts/images remain in place for legacy pages and were not rebranded or redistributed as Mallard assets. Mallard's new UI loads none of them.
- Upstream tests: 207 tests passed in the imported working tree (`docs/mallard/evidence/pytest_upstream.out`).

## Mallard frontend dependencies and assets

All are bundled at build time; no CDN or Google Fonts request is made at runtime.

| Component | Package / source | License | Notes |
| --- | --- | --- | --- |
| Svelte 5 | `svelte` | MIT | runtime compiled into static JS |
| Vite / TypeScript / svelte-check | dev dependencies | MIT / Apache-2.0 | build and type check only |
| Tailwind CSS | `tailwindcss`, `@tailwindcss/vite` | MIT | compiled into CSS |
| Inter | `@fontsource-variable/inter` | SIL Open Font License 1.1 | local WOFF2 subsets |
| JetBrains Mono | `@fontsource-variable/jetbrains-mono` | SIL Open Font License 1.1 | local WOFF2 subsets |
| Lucide icons | `@lucide/svelte` | ISC | only imported icons are tree-shaken into the bundle |
| Apache ECharts | `echarts` (modular core + LineChart, Grid/Tooltip/Legend, CanvasRenderer) | Apache-2.0 | loaded by Overview timeline |
| Duck mark | Original SVG in `mallard/frontend/src/components/DuckLogo.svelte` and `public/favicon.svg` | Mallard original | no upstream Crafty logo/branding used |
| Rust tray crates | `tray/Cargo.lock` (`reqwest` rustls, `serde`, `serde_json`, `url`, `windows` 0.58, transitive crates) | MIT / Apache-2.0 (per crate metadata in `Cargo.lock`) | tray-only build; Windows API bindings target-gated; no runtime download |

## Disposable test instance (not part of the repository)

- Crafty 4.11.1 running from a copy of this working tree in `%TEMP%\mallard-107\crafty` with isolated venv.
- Paper **1.21.4 build 232** jar, SHA-256 `5ee4f542f628a14c644410b08c94ea42e772ef4d29fe92973636b6813d4eaffc` (from Paper's fill API), run as a disposable offline-mode test server named `Survival`, port 25577, flat world. EULA was set to `true` only by the operator for this throwaway server; no EULA bypass was added to Mallard or Crafty.
- Test users/roles created only in the disposable profile: `Mallard Viewer` (Logs only), `Mallard Operator` (Commands+Terminal+Logs), plus `outsider` with no roles. Two independent Node `minecraft-protocol` test clients connected as `Alex` and `Steve` to provide real ping samples and moderation targets. No production credentials or real worlds were used.
- The Mallard Bridge protocol tests ran the backend with temporary environment variables `MALLARD_BRIDGE_URL=http://127.0.0.1:8765` and `MALLARD_BRIDGE_TOKEN` pointing at the local test double; the live integration tests installed the built `MallardBridge-1.0.0.jar` (ignored by Git) in the disposable Paper `plugins/` folder with a temporary test token and started Crafty with matching env vars. The default profile runs without them and reports Basic mode.
- The spark integration test ran a real 30-second profiler session on the disposable Paper server; spark uploaded that disposable profile to its external `spark.lucko.me` service (the UI warns before starting). Mallard stored only the public report link reference under the disposable profile's `app/config/db/servers/<id>/mallard_spark_reports.json`.
- The retention/alerts test ran the collector against the disposable profile, wrote bounded history to the runtime `app/config/db/mallard_metrics.sqlite`, and delivered alert payloads to a temporary local Python HTTP stub webhook (no real Discord workspace or secret webhook was used). Alert configuration lives in runtime `app/config/mallard_alerts.json` and was reset to defaults after the run.
- The Plan integration test installed the third-party Plan 5.9 build 3904 plugin from Modrinth into the disposable Paper profile only (not committed/bundled) so its real local API and session data could be verified; Plan was removed from the disposable profile after verification. Mallard sends only loopback requests configured by Plan's local files or `MALLARD_PLAN_URL` and deliberately omits Plan session join IP addresses from responses.
- The support-log archive test downloaded a real archive from the disposable profile into temporary browser storage during the test; no support archive is committed to the repository. It verified admin credentials and bridge token were absent from the zip entries/text.
- The live telemetry-alert test enabled `slow_ticks` temporarily with a 1 mspt threshold against the disposable Paper profile, verified a real firing/resolved cycle and TPS/MSPT history samples, then restored default alert settings. No alert webhook is called in this test.
- The live telemetry test installed the rebuilt ignored `MallardBridge-1.0.0.jar` in the disposable Paper profile's `plugins/` folder and started Crafty with temporary loopback bridge env vars (`MALLARD_BRIDGE_URL`/`MALLARD_BRIDGE_TOKEN`); the backend queried only the loopback plugin endpoint and never exposed the token to the browser. Without those env vars the default profile shows honest Not reported/Not collected states.
- The Players profiles test spawned the existing local Node `minecraft-protocol` test clients Alex and Steve against the disposable Paper server, then terminated them to produce real join/leave log lines; sessions were stored in the disposable profile's metrics SQLite file. Player skin thumbnails are requested directly by the browser from the external `mc-heads.net` avatar service (initials fallback when offline/blocked); no player data is sent to Mallard or any analytics service.
- The Worlds & plugins test queried the real Modrinth API and downloaded LuckPerms v5.5.95 (Bukkit) from Modrinth's official CDN into the disposable Paper profile only; the jar was then removed by rollback, is not committed to this repository, and the temporary jar backup store lives only inside the disposable profile.
- The Windows tray live `--print-status` check used a temporary admin API key (`mallard-tray-test`) and a temporary `%APPDATA%` profile; both were deleted immediately after the check, the token never appeared in archived output or repository files, and `tray/target/` is ignored.
