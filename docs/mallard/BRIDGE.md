# Mallard Bridge — optional Paper companion contract (enhanced console completion)

Mallard's console works in **Basic mode** with no plugin. Basic mode uses the local version-aware catalogue (`app/classes/mallard/catalog.py`) and the latest real Crafty ping sample; no command is ever executed to discover suggestions.

**Enhanced mode** is optional and only activates when the backend has both `MALLARD_BRIDGE_URL` (loopback only: `http://127.0.0.1:<port>` or `http://localhost:<port>`) and `MALLARD_BRIDGE_TOKEN` in its environment. Credentials stay in the backend and are never sent to the browser. With no configuration the provider is `NullBridgeProvider` and the UI reports `Basic mode · Paper bridge not installed`.

## Server-side behavior (implemented in `app/classes/mallard/bridge.py` and `mallard_handlers.py`)

- `GET /api/v3/mallard/me` and `GET /api/v3/mallard/servers/{id}/console/context` report bridge status. Context merges bridge commands (source `bridge`) into the catalogue when the health check succeeds.
- `GET /api/v3/mallard/servers/{id}/console/suggest?line=...&cursor=...` requires a valid session, server access, and at least one of `Commands` or `Terminal` permission. It returns `{source: "bridge", suggestions: [{value, detail, source}]}`, `503 BRIDGE_UNAVAILABLE` when not configured/unreachable, or `504 BRIDGE_TIMEOUT` when the bridge misses the deadline.
- Requests time out after `MALLARD_BRIDGE_TIMEOUT_MS` (default 300 ms, clamped 50–2000 ms). The browser debounces 80 ms and discards late responses by sequence number; failed or slow bridge calls are non-blocking and leave the local index active. Suggestions are capped, de-duplicated, single-line values.
- Health probes are cached briefly in the backend provider instance; provider instances are cached per environment config.
- **Execution never goes through the bridge.** Submitting a command still uses `POST /api/v3/mallard/servers/{id}/console/execute`, which checks `Commands` permission, validates one line/512 chars, refuses offline servers (409) and sends through Crafty's normal `ServerInstance.send_command` path with audit logging.

## Loopback protocol (v1) expected from a future Paper plugin

All endpoints answer `application/json` and require `Authorization: Bearer <MALLARD_BRIDGE_TOKEN>`; wrong/missing token must return 401. Bind to `127.0.0.1` only.

| Request | Response | Notes |
| --- | --- | --- |
| `GET /health` | `200 {"status":"ok","version":"1"}` | Used by status checks |
| `GET /catalog?server_id=<uuid>` | `200 {"commands":[CommandDef, ...]}` | Optional metadata; `CommandDef` matches Mallard's local catalogue shape (`name`, `syntax`, `summary`, optional `args`). Values are sanitized and capped server-side. |
| `GET /suggest?server_id=<uuid>&user_id=<id>&line=<text>&cursor=<int>` | `200 {"suggestions":[{"value":"...","detail":"..."}]}` | Read-only Brigadier/Bukkit/plugin/alias suggestions. Must never execute a command, must not block the game thread on network I/O, and must filter by user permission/server context. Late responses are discarded by Mallard. |

## What is and is not shipped

- Shipped and tested: backend HTTP client, async timeout/non-blocking fallback, permission checks, sequencing/debounce in the Svelte console, catalogue merge, UI labels and source badges. Verified 14/14 against a local test double implementing the protocol above (`evidence/scripts/test_bridge.py`, `evidence/test_bridge.out`), including timeout fallback, 403 for Logs-only/unauthenticated users and 200 for Commands/Terminal roles.
- Not shipped in this stage: the Java Paper plugin artifact itself. No plugin jar is built, bundled or pretended to exist; operators see Basic mode unless they configure a real bridge endpoint + token. The protocol above is the boundary the future plugin must implement.
