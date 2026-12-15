# Mallard Bridge — optional Paper companion contract (enhanced console completion)

Mallard's console works in **Basic mode** with no plugin. Basic mode uses the local version-aware catalogue (`app/classes/mallard/catalog.py`) and the latest real Crafty ping sample; no command is ever executed to discover suggestions.

**Enhanced mode** is optional and only activates when the backend has both `MALLARD_BRIDGE_URL` (loopback only: `http://127.0.0.1:<port>` or `http://localhost:<port>`) and `MALLARD_BRIDGE_TOKEN` in its environment. Credentials stay in the backend and are never sent to the browser. With no configuration the provider is `NullBridgeProvider` and the UI reports `Basic mode · Paper bridge not installed`.

## Server-side behavior (implemented in `app/classes/mallard/bridge.py` and `mallard_handlers.py`)

- `GET /api/v3/mallard/me` and `GET /api/v3/mallard/servers/{id}/console/context` report bridge status. Context merges bridge commands (source `bridge`) into the catalogue when the health check succeeds.
- `GET /api/v3/mallard/servers/{id}/console/suggest?line=...&cursor=...` requires a valid session, server access, and at least one of `Commands` or `Terminal` permission. It returns `{source: "bridge", suggestions: [{value, detail, source}]}`, `503 BRIDGE_UNAVAILABLE` when not configured/unreachable, or `504 BRIDGE_TIMEOUT` when the bridge misses the deadline.
- Requests time out after `MALLARD_BRIDGE_TIMEOUT_MS` (default 300 ms, clamped 50–2000 ms). The browser debounces 80 ms and discards late responses by sequence number; failed or slow bridge calls are non-blocking and leave the local index active. Suggestions are capped, de-duplicated, single-line values.
- Health probes are cached briefly in the backend provider instance; provider instances are cached per environment config.
- **Execution never goes through the bridge.** Submitting a command still uses `POST /api/v3/mallard/servers/{id}/console/execute`, which checks `Commands` permission, validates one line/512 chars, refuses offline servers (409) and sends through Crafty's normal `ServerInstance.send_command` path with audit logging.

## Loopback protocol (v1) implemented by the optional Paper plugin

All endpoints answer `application/json` and require `Authorization: Bearer <MALLARD_BRIDGE_TOKEN>`; wrong/missing token must return 401. Bind to `127.0.0.1` only.

| Request | Response | Notes |
| --- | --- | --- |
| `GET /health` | `200 {"status":"ok","version":"1"}` | Used by status checks |
| `GET /catalog?server_id=<uuid>` | `200 {"commands":[CommandDef, ...]}` | Optional metadata; `CommandDef` matches Mallard's local catalogue shape (`name`, `syntax`, `summary`, optional `args`). Values are sanitized and capped server-side. |
| `GET /suggest?server_id=<uuid>&user_id=<id>&line=<text>&cursor=<int>` | `200 {"suggestions":[{"value":"...","detail":"..."}]}` | Read-only command-name/alias suggestions and registered `TabCompleter` argument completions (with a Brigadier fallback), capped and sanitized. Scheduled on the server thread with a short timeout; never executes a command and never blocks the HTTP thread on game work. The current plugin does not filter suggestions by Mallard user (the backend enforces session/server/command permissions before calling it). Late responses are discarded by Mallard. |
| `GET /telemetry?server_id=<uuid>` | `200 {"available":true,"captured_at_ms":...,"tps":[...],"mspt":...,"jvm":{...},"players":[{"name":"...","ping_ms":...,"world":"..."}],"worlds":[{"name":"...","players":...,"entities":...,"loaded_chunks":...}]}` or `{"available":false,"reason":"..."}` | Read-only Paper telemetry sampled on the main thread with a short timeout. Used for Performance/Overview TPS/MSPT/JVM/GC/entities/chunks and Players ping; without the optional plugin Mallard shows honest Not reported/Not collected states. Backend validates/bounds every field and caches briefly. |

## What is and is not shipped

- Shipped and tested in the backend/frontend: HTTP client, async timeout/non-blocking fallback, permission checks, sequencing/debounce in the Svelte console, catalogue merge, UI labels and source badges. Verified 14/14 against a local test double implementing the protocol above (`evidence/scripts/test_bridge.py`, `evidence/test_bridge.out`), including timeout fallback, 403 for Logs-only/unauthenticated users and 200 for Commands/Terminal roles.
- Shipped as source in `mallard/bridge-plugin/`: the real optional Paper 1.21.4 plugin (Gradle wrapper, Java 21). Build with `./gradlew build` (Windows: `gradlew.bat build`) to produce `build/libs/MallardBridge-1.0.0.jar` (ignored by Git). Install into Paper `plugins/`, configure `plugins/MallardBridge/config.yml` token (or `MALLARD_BRIDGE_TOKEN` in the server env) and start Crafty with the same token in `MALLARD_BRIDGE_TOKEN` plus the loopback URL in `MALLARD_BRIDGE_URL`. Plugin build: **33/33 JUnit tests**; live Paper 1.21.4 integration: **17/17** completion (`evidence/scripts/test_bridge_live.py`, `evidence/test_bridge_live.out`, 98 real command labels from 199 registry entries and real argument completions) and **17/17** live telemetry (`evidence/scripts/test_telemetry_live.py`, `evidence/test_telemetry_live.out`: real TPS/MSPT, JVM heap/GC, world entities/chunks and player ping). The plugin jar is built to an ignored directory and is not installed automatically; operators see Basic mode unless they install the plugin and configure a real bridge endpoint + token.
- Known plugin limits: no per-Mallard-user filtering inside the plugin (backend permissions still gate every suggestion call and commands never execute through the bridge); completers needing player context may return nothing; command registry refresh is periodic (~2 s); Folia is not targeted.
