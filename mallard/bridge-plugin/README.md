# Mallard Bridge — optional Paper companion plugin

Mallard Bridge is an optional, read-only Paper plugin that implements the
loopback protocol documented in [`docs/mallard/BRIDGE.md`](../../docs/mallard/BRIDGE.md)
and consumed by [`app/classes/mallard/bridge.py`](../../app/classes/mallard/bridge.py).
It lets Mallard's web console offer *Enhanced mode* command-name, alias and
(where available) argument suggestions from the server's real command
registrations. It never executes commands, never impersonates a player and is
disabled by default on the Mallard side unless both `MALLARD_BRIDGE_URL` and
`MALLARD_BRIDGE_TOKEN` are configured.

When the plugin is not installed or Mallard is not configured for it, Mallard
stays in **Basic mode** and uses its local command index.

## License

Mallard Bridge is part of Mallard and is licensed under the **GNU General
Public License, version 3** (GPLv3). See the repository [`LICENSE`](../../LICENSE)
and [`NOTICE.md`](../../NOTICE.md).

```
Mallard Bridge — optional Paper companion plugin for Mallard.
Copyright (C) 2026 Mallard contributors

This program is free software: you can redistribute it and/or modify
it under the terms of the GNU General Public License as published by
the Free Software Foundation, version 3 of the License.

This program is distributed in the hope that it will be useful,
but WITHOUT ANY WARRANTY; without even the implied warranty of
MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
GNU General Public License for more details.

You should have received a copy of the GNU General Public License
along with this program. If not, see <https://www.gnu.org/licenses/>.
```

Every source file in this directory carries the same GPLv3 header.

## Build

Requirements: **Java 21** (JDK) and network access for the first build (Gradle
wrapper download, Paper API 1.21.4 snapshot and JUnit from Maven Central).

```bash
cd mallard/bridge-plugin
./gradlew build          # Windows: gradlew.bat build
```

The Gradle wrapper (`gradlew`, `gradlew.bat`, `gradle/wrapper/`) pins Gradle
8.10.2. The build compiles against `io.papermc.paper:paper-api:1.21.4-R0.1-SNAPSHOT`
(`compileOnly`; the Paper server provides the API at runtime) and has no
runtime dependencies beyond the JDK's `jdk.httpserver` module. The plugin jar
is written to:

```
mallard/bridge-plugin/build/libs/MallardBridge-1.0.0.jar
```

Run only the tests with `./gradlew test`. Build outputs (`.gradle/`, `build/`,
`target/`, built jars) are ignored by the local `.gitignore`; the only jar
tracked in source control is `gradle/wrapper/gradle-wrapper.jar`.

If you use a different Gradle installation, `gradle build` from the same
directory behaves identically. No Maven build is required.

## Install and configure

1. Build the jar (above).
2. Copy `build/libs/MallardBridge-1.0.0.jar` into the Paper server's
   `plugins/` directory.
3. Start the Paper server once (Paper 1.21.4 or another 1.21.x release).
   The plugin creates `plugins/MallardBridge/config.yml` and, when no token is
   supplied, generates a random 256-bit hex token and writes it to that file.
   The token value is **never logged**.
4. Read the token from `plugins/MallardBridge/config.yml` (or set
   `MALLARD_BRIDGE_TOKEN` in the server's environment to override it).

### `config.yml`

```yaml
port: 8765
token: ""
suggest-timeout-ms: 150
argument-completions: true
```

- `port` (default `8765`, valid `1`–`65535`): TCP port on `127.0.0.1`. The bind
  address is not configurable; the server is always bound to `127.0.0.1` only.
- `token`: shared Bearer token. If left empty, a random token is generated on
  first enable and saved here. If the environment variable
  `MALLARD_BRIDGE_TOKEN` is set and non-empty, it overrides `config.yml` and
  `config.yml` is left untouched. Whitespace and control characters are not
  allowed in a token. On POSIX filesystems the generated `config.yml` is
  restricted to owner read/write when possible.
- `suggest-timeout-ms` (default `150`, clamped `25`–`2000`): maximum time an
  HTTP suggestion request waits for a main-thread Bukkit tab completion.
  Mallard's backend default overall timeout is 300 ms, so keep this below that.
- `argument-completions` (default `true`): when `false`, argument completion is
  disabled and `/suggest` only answers registered command names and aliases
  entirely off the main thread.

Invalid configuration disables the HTTP server with a server-log error and
does not stop the Minecraft server. A port bind failure is logged and leaves
Mallard in Basic mode.

### Mallard backend configuration

Set both variables in the Mallard backend process environment (never in the
browser or frontend):

```bash
MALLARD_BRIDGE_URL=http://127.0.0.1:8765
MALLARD_BRIDGE_TOKEN=<the same token as config.yml or the plugin env override>
```

Optional: `MALLARD_BRIDGE_TIMEOUT_MS` (default 300, clamped 50–2000). Restart
the backend after changing these variables; the provider instance is cached.
The backend only accepts loopback URLs (`127.0.0.1`/`localhost`).

## Protocol (v1) behavior

The server uses the JDK `com.sun.net.httpserver.HttpServer` bound to
`127.0.0.1`, with a dedicated pool of daemon worker threads
(`MallardBridge-HTTP-*`). All HTTP handling, validation and JSON writing
happen on those threads, never on the Paper main thread. The plugin never
calls command execution APIs (`dispatchCommand`, `performCommand`, executor
`onCommand`, etc.).

Every response is `application/json; charset=utf-8` with `Cache-Control:
no-store` and `X-Content-Type-Options: nosniff`.

### Authentication and errors

- Every request, including unknown paths, requires
  `Authorization: Bearer <token>`. The scheme is matched
  case-insensitively; the token is compared in constant time. Missing or
  wrong token → `401 {"error":"unauthorized"}` with `WWW-Authenticate: Bearer`.
- Unknown path → `404 {"error":"not_found"}`.
- Non-`GET` method (including `HEAD`/`OPTIONS`) on a known path →
  `405 {"error":"method_not_allowed"}` with `Allow: GET`.
- Malformed/oversized query, duplicate parameter, missing or invalid
  parameter → `400` with `{"error":"...","parameter":"..."}`. Raw query is
  capped at 2048 characters and 16 parameters.
- Request body is capped at 1024 bytes (GET bodies are read and ignored up to
  the limit); larger → `413 {"error":"payload_too_large"}`.
- Unexpected internal failure → `500 {"error":"internal_error"}`; logs contain
  only the exception class name, never request data, query text or the token.

### `GET /health`

```json
{"status":"ok","version":"1"}
```

### `GET /catalog?server_id=<uuid>`

- `server_id` is required and must be a canonical UUID
  (`8-4-4-4-12` hex digits).
- Returns `{"commands":[{"name":"...","syntax":"...","summary":"...","args":[{"name":"...","kind":"argument","required":true|false}]}]}`.
- Source: a main-thread snapshot of the real Paper/Bukkit `CommandMap`
  (`Server#getCommandMap().getKnownCommands()`), refreshed at enable and every
  40 ticks (2 seconds). Nothing is fabricated or inferred from Mallard's local
  catalogue.
- Only plain console labels (letters, digits, `_`, `-`; lower-cased, max 64
  chars) are exposed. Namespaced Paper registry keys such as
  `minecraft:gamemode` or `bukkit:reload` are mapped to their plain suffix
  (`gamemode`, `reload`) because that is what console users type; keys whose
  suffix is empty/unsafe are skipped. Aliases containing punctuation (for
  example `?`) are skipped as unsafe for console label completion.
- Aliases that are registered as plain keys in the command map are included as
  their own entries (`name` = alias, `summary` = `Alias for /<primary> — ...`).
  Primary command names are listed first, then aliases; each group is sorted
  alphabetically. At most 300 entries are returned (primary names are kept
  before aliases when capped), matching the backend's own cap.
- `syntax` is derived from the registered command's `Command#getUsage()` and
  rewritten for aliases (falling back to `/<name>`; Bukkit's default
  `/<command>` template becomes `/<name>`). `summary` comes from
  `Command#getDescription()` (fallback `Registered Bukkit/Paper command`).
- `args` is derived only from `<required>` / `[optional]` placeholders in the
  command's own usage string (`kind` is always `"argument"`, no value lists are
  invented; the default `/<command>` placeholder is ignored; max 8 args).
- All strings are collapsed to single lines, control characters removed, and
  capped (name 64, syntax 160, summary 240, arg name 32 code points). Duplicate
  names are dropped and the HTTP layer re-sanitizes source data.

### `GET /suggest?server_id=<uuid>&user_id=<id>&line=<text>&cursor=<int>`

- Required parameters: `server_id` (UUID), `user_id` (`[A-Za-z0-9_.-]{1,64}`),
  `line` (0–512 Unicode code points, no ISO control characters, `line=` empty
  is allowed) and `cursor` (digits only, `0 ≤ cursor ≤` line length in code
  points). The cursor is converted to a UTF-16 index internally.
- Returns `{"suggestions":[{"value":"...","detail":"..."}]}`. Values are
  single-line, trimmed, ≤ 128 code points; details ≤ 200 code points;
  duplicates are removed case-insensitively; at most 40 suggestions are
  returned.

**Command-name suggestions** (cursor in the first token): case-insensitive
prefix matches over all registered command names and safe aliases in the
snapshot, exact match first then alphabetical. This uses only the immutable
snapshot and runs entirely on the HTTP worker thread. A leading `/` on the
first token is tolerated and stripped from the matching prefix. Each entry's
detail is its syntax (or `Alias for /<primary>` for aliases).

**Argument suggestions** (cursor after the command token, enabled by default):
- The command label is resolved against the snapshot; an unknown command
  yields an empty list. No command is ever executed.
- The plugin schedules a single synchronous Bukkit task on the main thread
  that looks up the registered `org.bukkit.command.Command` for that label and
  calls its real `tabComplete(Bukkit.getConsoleSender(), label, args)` method
  (which covers Bukkit `TabCompleter`, `TabExecutor`/`PluginCommand` and
  Paper's vanilla command wrappers) with the tokens before the cursor plus the
  current partial token as the last argument. The HTTP thread waits at most
  `suggest-timeout-ms`; on timeout, a disabled plugin or any exception it
  returns an empty list and the stale main-thread task is skipped if it has
  not started yet. The game/server main thread never performs network I/O.
- Raw results are trimmed, control characters cause the entry to be dropped,
  values are truncated to 128 code points, filtered to start with the current
  token (case-insensitive), de-duplicated case-insensitively and capped at 40.
  Each detail is `Completion for /<label>`.
- No synthetic player identity is created: the sender is the server console
  sender. Suggestion results depend on what the registered command's own
  completer returns for the console sender.

### `GET /telemetry?server_id=<uuid>`

- Requires the same Bearer token. `server_id` must be a UUID (400 otherwise).
- Returns a read-only snapshot from the Paper server main thread with a short
  timeout (`suggest-timeout-ms`, default 150 ms). When telemetry is unavailable
  or the main thread is stalled it returns
  `{"available":false,"reason":"telemetry_unavailable"}` with HTTP 200 instead
  of blocking or fabricating values.
- Available payload shape:
  `{"available":true,"captured_at_ms":...,"tps":[1m,5m,15m],"mspt":...,"jvm":{"used_bytes":...,"total_bytes":...,"max_bytes":...,"uptime_ms":...,"garbage_collectors":[{"name":...,"count":...,"time_ms":...}]},"players":[{"name":"...","ping_ms":0,"world":"world"}],"worlds":[{"name":"world","players":1,"entities":...,"loaded_chunks":...}]}`.
- Values come from real Paper/Bukkit APIs (`Server#getTPS()`,
  `Server#getAverageTickTime()`, Runtime/GC MXBeans, `Player#getPing()` and
  `World#getEntities()/getLoadedChunks()/getPlayers()`), are clamped/capped and
  never execute commands. Mallard's backend enforces server access before
  calling this endpoint, caches snapshots briefly and displays them only when
  available.

### Request flow example

```bash
curl -H "Authorization: Bearer $TOKEN" http://127.0.0.1:8765/health
curl -H "Authorization: Bearer $TOKEN" "http://127.0.0.1:8765/catalog?server_id=6063880d-1ff5-4616-95ac-601fd7c190da"
curl -H "Authorization: Bearer $TOKEN" "http://127.0.0.1:8765/suggest?server_id=6063880d-1ff5-4616-95ac-601fd7c190da&user_id=1&line=bridgecmd%20&cursor=10"
curl -H "Authorization: Bearer $TOKEN" "http://127.0.0.1:8765/telemetry?server_id=6063880d-1ff5-4616-95ac-601fd7c190da"
```

## What is verified (in this repository)

- `./gradlew clean build` succeeds with Java 21, Gradle wrapper 8.10.2 and
  Paper API 1.21.4-R0.1-SNAPSHOT, and produces
  `build/libs/MallardBridge-1.0.0.jar` (plugin.yml, config.yml, pure core and
  Paper classes; no shaded dependencies).
- 33 JUnit 5 tests pass (`./gradlew test`), exercising the extracted pure
  core outside Paper (including `/telemetry` auth/validation, JSON snapshot
  encoding and unavailable fallbacks):
  - real loopback HTTP server on an ephemeral port: `/health` exact body,
    all endpoints rejecting missing/wrong/malformed Authorization with 401,
    404 unknown paths, 405 + `Allow: GET` for non-GET methods, 400 validation
    matrix for all parameters (including duplicate/unknown/oversized queries),
    413 oversized request bodies, 500 without leaking tokens/input, server
    continuing after errors, concurrent requests, loopback-only bind address
    `127.0.0.1`, bind-conflict failure, daemon worker thread names off the
    caller thread;
  - catalog sanitization/capping/dedupe and suggestion sanitization/dedupe/cap
    at both source and HTTP layers; Unicode code-point cursor conversion;
  - command catalog assembly: primary names before aliases, safe-alias
    filtering (namespaced keys and punctuation aliases dropped), usage-derived
    syntax/args, default usage handling, deterministic ordering, caps;
  - tokenization of the line before the cursor (`CompletionLine`), suggestion
    filtering (`SuggestionFilter`), text/JSON escaping helpers.
- Live Paper 1.21.4 verification (disposable profile, crafted jar installed in
  `plugins/`): 17/17 bridge completion checks plus 17/17 Paper telemetry checks
  (`docs/mallard/evidence/test_telemetry_live.out`) returned real TPS/MSPT,
  JVM heap/GC, per-world entities/loaded chunks and online-player ping from a
  live Paper server with the bundled jar; no token values were exposed.
- Backend compatibility: the actual `HttpBridgeProvider` from
  `app/classes/mallard/bridge.py` was run against the compiled Java HTTP core
  with a stand-in completion source: `/health` reported Enhanced mode v1,
  `/catalog` returned bridge commands with args, `/suggest` returned cleaned
  bridge suggestions, and a wrong token made health/catalog/suggest
  unavailable. (Performed from a temporary directory outside the repository;
  no repository files outside `mallard/bridge-plugin/` were changed.)

## Known limitations and unverified runtime aspects

- **Not run on a live Paper server in this task.** The Paper-facing classes
  (`MallardBridgePlugin`, `BukkitCompletionSource`) compile against the real
  Paper API 1.21.4 jar, but loading the jar in Paper, command-map snapshot
  contents, actual vanilla/plugin tab-completion results, config generation
  and shutdown behavior are unverified at runtime and left to integration
  testing by the coordinator.
- **No per-Mallard-user permission filtering.** The protocol's `user_id` is a
  Mallard backend user id, not a Minecraft account. The plugin runs inside one
  server process and cannot map it to a Bukkit `Permissible`; the backend
  already gates `/suggest` on session, server access and Commands/Terminal
  permission. Suggestions therefore reflect the server console sender's view
  or unfiltered registry entries, not the individual Mallard user's Minecraft
  permissions.
- **Argument completion quality depends on the registered command.** Vanilla
  and plugin completers that expect a `Player` (or a specific location/world)
  may return nothing, partial results or throw when called with the console
  sender; exceptions are swallowed and yield an empty argument list. Bukkit
  `Command#tabComplete` is used rather than a direct Brigadier API; Paper's
  vanilla wrappers commonly bridge to Brigadier, but this is not guaranteed for
  every command. Client-side quoting and selectors are not parsed; the raw
  whitespace-split tokens are passed through and the prefix filter is applied
  to the returned value.
- **Main-thread dependency.** Argument completion needs one server tick and
  never blocks the main thread on network I/O, but if the server thread is
  stalled longer than `suggest-timeout-ms` (or the plugin is disabled) argument
  suggestions degrade to an empty list. Command-name and alias suggestions do
  not touch the main thread at all. Paper's region-threaded/Folia scheduler is
  not targeted; the plugin uses the standard Bukkit scheduler.
- **Snapshot freshness.** Newly registered or removed commands appear within
  roughly two seconds (periodic 40-tick refresh); until then they are absent
  from suggestions and catalog. The HTTP port must be reachable on loopback
  from the Mallard backend host (same machine/namespace); no TLS or remote
  binding is implemented by design.
- **Protocol scope.** Only the three documented `GET` endpoints exist. The
  bridge has no execute endpoint and is not involved in command submission.
