"""Console log reading, tailing, completion, validation, execution and history."""

from __future__ import annotations

import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..context import Context
from ..exit_codes import ApiError, MallardError, PartialError, UsageError
from ..output import CliResult
from ..registry import CommandSpec, Registry, list_schema, object_schema

SENSITIVE_COMMAND_RE = re.compile(
    r"(?i)\b(login|logout|register|password|passwd|auth|token|secret|totp|2fa|recovery|email)\b"
)
SEVERITY_ERROR_RE = re.compile(r"(?i)\b(ERROR|SEVERE|FATAL)\b")
SEVERITY_WARN_RE = re.compile(r"(?i)\b(WARN|WARNING)\b")
HISTORY_LIMIT = 500


def _history_path(ctx: Context) -> Path:
    return ctx.runtime.config_file.with_name("console_history.json")


def _load_history(ctx: Context) -> list[dict[str, Any]]:
    path = _history_path(ctx)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return []
    if not isinstance(raw, list):
        return []
    return [e for e in raw if isinstance(e, dict)][:HISTORY_LIMIT]


def _save_history(ctx: Context, entries: list[dict[str, Any]]) -> None:
    path = _history_path(ctx)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(entries[:HISTORY_LIMIT], indent=2), encoding="utf-8")
        tmp.replace(path)
    except OSError:
        pass


def _record_history(ctx: Context, server_id: str, command: str) -> None:
    if SENSITIVE_COMMAND_RE.search(command):
        return
    entries = _load_history(ctx)
    entries.insert(
        0,
        {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "profile": ctx.runtime.profile_name,
            "server_id": server_id,
            "command": ctx.redactor.redact_text(command),
        },
    )
    _save_history(ctx, entries)


def _severity_of(line: str) -> str:
    if SEVERITY_ERROR_RE.search(line):
        return "error"
    if SEVERITY_WARN_RE.search(line):
        return "warn"
    return "info"


def _filter_lines(
    lines: list[str],
    *,
    search: str | None = None,
    regex: bool = False,
    severity: str = "all",
) -> list[str]:
    out = []
    pattern = None
    if search:
        if regex:
            try:
                pattern = re.compile(search)
            except re.error as exc:
                raise UsageError(f"Invalid search regular expression: {exc}") from exc
        else:
            needle = search.lower()
    for line in lines:
        text = str(line)
        if severity and severity != "all" and _severity_of(text) != severity:
            continue
        if search:
            if pattern is not None:
                if not pattern.search(text):
                    continue
            elif needle not in text.lower():
                continue
        out.append(text)
    return out


def _fetch_logs(ctx: Context, server_id: str, limit: int = 200) -> dict[str, Any]:
    data = ctx.get(
        f"/api/v3/mallard/servers/{server_id}/console/logs/",
        params={"limit": max(1, min(int(limit), 500))},
    )
    if not isinstance(data, dict):
        data = {"lines": data if isinstance(data, list) else [], "source": None, "truncated": False, "permission": True}
    data.setdefault("lines", [])
    return data


def cmd_console_logs(ctx, args):
    sid = ctx.resolve_server()
    limit = max(1, min(int(args.lines), 500))
    data = _fetch_logs(ctx, sid, limit)
    raw_lines = [str(x) for x in (data.get("lines") or [])]
    lines = _filter_lines(raw_lines, search=args.search, regex=args.regex, severity=args.severity)
    return CliResult(
        {
            "server_id": sid,
            "lines": lines,
            "count": len(lines),
            "total_lines": len(raw_lines),
            "source": data.get("source"),
            "truncated": bool(data.get("truncated")),
            "permission": bool(data.get("permission", True)),
            "filters": {
                "search": args.search,
                "regex": bool(args.regex),
                "severity": args.severity,
            },
        },
        jsonl_items=[{"line": line, "source": data.get("source")} for line in lines],
    )


def cmd_console_search(ctx, args):
    sid = ctx.resolve_server()
    limit = max(1, min(int(args.lines), 500))
    data = _fetch_logs(ctx, sid, limit)
    raw_lines = [str(x) for x in (data.get("lines") or [])]
    query = args.query
    if not query and not args.regex:
        raise UsageError("Provide a search query")
    matches = []
    pattern = None
    if args.regex:
        try:
            pattern = re.compile(query or "")
        except re.error as exc:
            raise UsageError(f"Invalid search regular expression: {exc}") from exc
    for idx, line in enumerate(raw_lines):
        if args.severity != "all" and _severity_of(line) != args.severity:
            continue
        if pattern is not None:
            matched = bool(pattern.search(line))
        else:
            matched = query.lower() in line.lower()
        if matched:
            matches.append({"line": line, "index": idx, "severity": _severity_of(line)})
    if getattr(args, "jsonl", False) or ctx.runtime.output_format == "jsonl":
        return CliResult(matches, jsonl_items=[m["line"] for m in matches])
    return CliResult(
        {
            "server_id": sid,
            "query": query,
            "regex": bool(args.regex),
            "severity": args.severity,
            "matches": matches,
            "count": len(matches),
            "source": data.get("source"),
            "truncated": bool(data.get("truncated")),
            "permission": bool(data.get("permission", True)),
        }
    )


def _overlap_new_lines(prev: list[str], current: list[str]) -> list[str]:
    if not prev:
        return current
    if current == prev:
        return []
    max_k = min(len(prev), len(current))
    for k in range(max_k, 0, -1):
        if prev[-k:] == current[:k]:
            return current[k:]
    # Buffer slid without a line overlap: if current is contained in prev tail, no new lines.
    if len(current) < len(prev) and current == prev[-len(current):]:
        return []
    return current


def cmd_console_tail(ctx, args):
    sid = ctx.resolve_server()
    fetch_limit = 500
    follow = bool(args.follow)
    interval = max(0.2, float(args.interval))
    duration = args.duration
    max_lines = args.max_lines
    if max_lines is not None and max_lines <= 0:
        raise UsageError("--max-lines must be positive")
    if duration is not None and duration <= 0:
        raise UsageError("--duration must be positive")
    fmt = ctx.runtime.output_format
    if follow and fmt == "json" and duration is None and max_lines is None:
        raise UsageError(
            "--json cannot stream an unbounded follow; use --jsonl, or bound with --duration/--max-lines",
            code="STREAM_FORMAT",
        )

    data = _fetch_logs(ctx, sid, fetch_limit)
    raw = [str(x) for x in (data.get("lines") or [])]
    tail_count = max(1, min(int(args.lines), 500))
    # Initial output is the requested tail, then filtered.
    initial_raw = raw[-tail_count:]
    emitted: list[str] = []

    def emit(lines: list[str]) -> None:
        nonlocal emitted
        for line in lines:
            if max_lines is not None and len(emitted) >= max_lines:
                return
            emitted.append(line)
            if follow and fmt not in ("json",):
                ctx.writer.emit_stream_line(line)
            elif follow and fmt == "json":
                pass

    initial_filtered = _filter_lines(initial_raw, search=args.search, regex=args.regex, severity=args.severity)
    if follow:
        if fmt == "json":
            emitted.extend(initial_filtered[:max_lines] if max_lines is not None else initial_filtered)
        else:
            emit(initial_filtered)
    else:
        emitted = initial_filtered
        return CliResult(
            {
                "server_id": sid,
                "lines": emitted,
                "count": len(emitted),
                "source": data.get("source"),
                "truncated": bool(data.get("truncated")),
                "permission": bool(data.get("permission", True)),
            },
            jsonl_items=[{"line": line, "source": data.get("source")} for line in emitted],
        )

    prev_raw = raw
    deadline = time.monotonic() + float(duration) if duration is not None else None
    interrupted = False
    try:
        while True:
            if max_lines is not None and len(emitted) >= max_lines:
                break
            now = time.monotonic()
            if deadline is not None and now >= deadline:
                break
            sleep_for = interval
            if deadline is not None:
                sleep_for = min(sleep_for, max(0.0, deadline - now))
            if sleep_for > 0:
                time.sleep(sleep_for)
            poll = _fetch_logs(ctx, sid, fetch_limit)
            current = [str(x) for x in (poll.get("lines") or [])]
            new_raw = _overlap_new_lines(prev_raw, current)
            prev_raw = current
            filtered = _filter_lines(new_raw, search=args.search, regex=args.regex, severity=args.severity)
            if fmt == "json":
                for line in filtered:
                    if max_lines is not None and len(emitted) >= max_lines:
                        break
                    emitted.append(line)
            else:
                emit(filtered)
            if poll.get("source"):
                data["source"] = poll.get("source")
    except KeyboardInterrupt:
        interrupted = True

    if follow and fmt in ("plain", "table"):
        ctx.writer._plain_streamed = True
    result = {
        "server_id": sid,
        "lines": emitted if fmt == "json" else None,
        "count": len(emitted),
        "source": data.get("source"),
        "permission": bool(data.get("permission", True)),
        "follow": True,
        "interrupted": interrupted,
    }
    if fmt == "jsonl":
        return CliResult(result, streamed_jsonl_count=len(emitted))
    if fmt in ("plain", "table"):
        return CliResult(result, streamed_plain=True)
    return CliResult(result)


def _tokenize(line: str) -> list[dict[str, Any]]:
    tokens = []
    i = 0
    n = len(line)
    while i < n:
        while i < n and line[i].isspace():
            i += 1
        if i >= n:
            break
        raw_start = i
        quote = None
        value = ""
        value_start = i
        value_end = i
        if line[i] in "\"'":
            quote = line[i]
            i += 1
            value_start = i
            while i < n and line[i] != quote:
                value += line[i]
                i += 1
            value_end = i
            if i < n and line[i] == quote:
                i += 1
            while i < n and not line[i].isspace():
                value += line[i]
                i += 1
        else:
            value_start = i
            while i < n and not line[i].isspace():
                if line[i] in "\"'":
                    q = line[i]
                    i += 1
                    while i < n and line[i] != q:
                        value += line[i]
                        i += 1
                    if i < n and line[i] == q:
                        i += 1
                else:
                    value += line[i]
                    i += 1
            value_end = i
        tokens.append(
            {
                "raw": line[raw_start:i],
                "value": value,
                "raw_start": raw_start,
                "raw_end": i,
                "value_start": value_start,
                "value_end": value_end if quote else i,
                "quote": quote,
            }
        )
    return tokens


def _fuzzy_score(candidate: str, query: str):
    c = candidate.lower()
    q = query.lower()
    if not q:
        return 3.0
    if c == q:
        return 0.0
    if c.startswith(q):
        return 1.0
    idx = c.find(q)
    if idx > 0:
        return 2.5
    pos = 0
    gaps = 0
    last = -1
    for ch in q:
        found = c.find(ch, pos)
        if found == -1:
            return None
        if last != -1 and found != last + 1:
            gaps += 1
        last = found
        pos = found + 1
    return 3.0 + gaps * 0.1 + (0.2 if last > 8 else 0.0)


def _condition_matches(spec: dict[str, Any], prior_values: list[str]) -> bool:
    when = spec.get("when")
    if not when:
        return True
    key, _, allowed = when.partition(":")
    if not allowed:
        return True
    allowed_set = [a.strip().lower() for a in allowed.split(",") if a.strip()]
    if key.startswith("action"):
        for val in prior_values:
            if val.lower() in allowed_set:
                return True
        return False
    actual = prior_values[-1].lower() if prior_values else ""
    return actual in allowed_set


def _local_completion(line: str, cursor: int, catalog: dict[str, Any], players: list[dict[str, Any]]) -> dict[str, Any]:
    tokens = _tokenize(line)
    cursor = max(0, min(cursor, len(line)))
    token = None
    token_index = len(tokens)
    for idx, t in enumerate(tokens):
        if t["raw_start"] <= cursor <= t["raw_end"]:
            token = t
            token_index = idx
            break
    replace_start = token["value_start"] if token else cursor
    replace_end = token["value_end"] if token else cursor
    quoted = bool(token["quote"]) if token else False
    value_cursor = cursor
    if token:
        if cursor < token["value_start"]:
            value_cursor = token["value_start"]
        elif cursor > token["value_end"]:
            value_cursor = token["value_end"]
    prefix = token["value"][: max(0, value_cursor - token["value_start"])] if token else ""
    prior_tokens = tokens[:token_index]
    prior_values = [t["value"] for t in prior_tokens]
    command_name = prior_values[0].lower().replace("minecraft:", "") if prior_values else ""
    commands = catalog.get("commands") or []
    hints = []
    suggestions = []
    active_arg = None
    command = None
    validation = None

    if token_index == 0:
        if line.strip():
            query = prefix.lower()
            for cmd in commands:
                score = _fuzzy_score(str(cmd.get("name", "")), query)
                if score is None:
                    continue
                hints.append((score, cmd))
            hints.sort(key=lambda x: (x[0], str(x[1].get("name", ""))))
            for score, cmd in hints[:12]:
                suggestions.append(
                    {
                        "value": cmd.get("name"),
                        "label": cmd.get("name"),
                        "detail": cmd.get("syntax", ""),
                        "source": cmd.get("source", "local"),
                        "kind": "command",
                        "summary": cmd.get("summary", ""),
                        "rank": score,
                    }
                )
    else:
        command = next((c for c in commands if str(c.get("name", "")).lower() == command_name), None)
        if command is None:
            validation = {
                "level": "info",
                "text": f"{prior_values[0]!r} is not in the local {catalog.get('edition', 'java')} index; it will still be sent as typed.",
            }
        else:
            argspecs = command.get("args") or []
            arg_index = token_index - 1
            prior_arg_values = prior_values[1:]
            active_arg = argspecs[arg_index] if arg_index < len(argspecs) else None
            if active_arg and _condition_matches(active_arg, prior_arg_values):
                kind = active_arg.get("kind")
                candidates: list[dict[str, Any]] = []
                if kind in ("literal", "enum", "gamerule", "number"):
                    for value in active_arg.get("values") or []:
                        candidates.append(
                            {
                                "value": value,
                                "detail": active_arg.get("hint") or active_arg.get("name", ""),
                                "source": "local-index",
                            }
                        )
                elif kind == "players":
                    for player in players:
                        if isinstance(player, dict) and player.get("name"):
                            candidates.append(
                                {
                                    "value": player["name"],
                                    "detail": "Online player · ping sample",
                                    "source": "local-index",
                                }
                            )
                    for value, detail in (
                        ("@a", "Selector · All players"),
                        ("@p", "Selector · Nearest player"),
                        ("@r", "Selector · Random player"),
                        ("@s", "Selector · Server / executing entity"),
                    ):
                        candidates.append({"value": value, "detail": detail, "source": "selector"})
                query = prefix.lower()
                scored = []
                for cand in candidates:
                    score = _fuzzy_score(str(cand["value"]), query)
                    if score is not None:
                        scored.append((score, cand))
                scored.sort(key=lambda x: (x[0], str(x[1]["value"]).lower()))
                for score, cand in scored[:12]:
                    suggestions.append(
                        {
                            "value": cand["value"],
                            "label": cand["value"],
                            "detail": cand["detail"],
                            "source": cand["source"],
                            "kind": "value",
                            "summary": f"{active_arg.get('name', 'argument')}{' · required' if active_arg.get('required') else ''}",
                            "rank": score,
                        }
                    )
            completed = len(prior_arg_values)
            required = [a for a in argspecs if a.get("required")]
            if completed < len(required):
                missing = required[completed]
                validation = {"level": "info", "text": f"Needs <{missing.get('name', 'argument')}> · {command.get('syntax', '')}"}

    return {
        "suggestions": suggestions,
        "active_arg": active_arg,
        "command": command,
        "replace_start": replace_start,
        "replace_end": replace_end,
        "token_index": token_index,
        "quoted": quoted,
        "prefix": prefix,
        "hint": (f"{command.get('name')} · bridge mode" if command else ""),
        "validation": validation,
    }


def cmd_console_suggest(ctx, args):
    sid = ctx.resolve_server()
    # Preserve trailing spaces: they indicate the cursor is on the next token.
    line = " ".join(str(part) for part in args.line) if isinstance(args.line, list) else str(args.line or "")
    if not line.strip():
        raise UsageError("Provide a command line to complete")
    cursor = args.cursor if args.cursor is not None else len(line)
    if cursor < 0 or cursor > len(line):
        raise UsageError("--cursor must be between 0 and line length")
    context = ctx.get(f"/api/v3/mallard/servers/{sid}/console/context/")
    catalog = context.get("catalog") or {}
    players = context.get("players") or (context.get("stats") or {}).get("players") or []
    bridge = context.get("bridge") or {}
    bridge_error = None
    if bridge.get("available"):
        try:
            raw = ctx.client.api(
                "GET",
                f"/api/v3/mallard/servers/{sid}/console/suggest/",
                params={"line": line, "cursor": cursor},
            )
            return CliResult(
                {
                    "server_id": sid,
                    "source": "bridge",
                    "line": line,
                    "cursor": cursor,
                    "suggestions": (raw or {}).get("suggestions", []) if isinstance(raw, dict) else [],
                    "bridge": bridge,
                }
            )
        except MallardError as exc:
            bridge_error = {"code": exc.code, "message": exc.message}
    local = _local_completion(line, cursor, catalog, players)
    local["source"] = "local-index"
    local["server_id"] = sid
    local["line"] = line
    local["cursor"] = cursor
    local["bridge"] = bridge
    if bridge_error:
        local["bridge_error"] = bridge_error
        local["hint"] = "local index (bridge unavailable: fallback)"
    return CliResult(local)


def cmd_console_validate(ctx, args):
    sid = ctx.resolve_server()
    line = " ".join(args.line).strip()
    if not line:
        raise UsageError("Provide a command to validate")
    context = ctx.get(f"/api/v3/mallard/servers/{sid}/console/context/")
    catalog = context.get("catalog") or {}
    commands = catalog.get("commands") or []
    normalized = line[1:].lstrip() if line.startswith("/") else line
    tokens = _tokenize(normalized)
    name = tokens[0]["value"].lower().replace("minecraft:", "") if tokens else ""
    command = next((c for c in commands if str(c.get("name", "")).lower() == name), None)
    issues = []
    warnings = []
    if len(normalized) > 512:
        issues.append("Command exceeds 512 characters")
    if any(ch in normalized for ch in ("\n", "\r", "\x00")):
        issues.append("Commands must be a single line")
    if not name:
        issues.append("Command is empty")
    known = command is not None
    required = []
    if command:
        required = [a for a in command.get("args") or [] if a.get("required")]
        provided = max(0, len(tokens) - 1)
        if provided < len(required):
            missing = ", ".join(str(a.get("name")) for a in required[provided:])
            issues.append(f"Missing required argument(s): {missing}")
        elif provided > len(command.get("args") or []):
            warnings.append("Extra arguments supplied; the server will validate the syntax")
    else:
        warnings.append("Command is not in the local catalogue; it will be sent as typed if executed")
    offline = not bool(
        (context.get("stats") or {}).get("running")
    )
    if offline:
        warnings.append("Server is offline; execution would fail until it is running")
    return CliResult(
        {
            "server_id": sid,
            "command": normalized,
            "known": known,
            "valid_syntax": not issues,
            "issues": issues,
            "warnings": warnings,
            "command_info": command,
            "required_args": [a.get("name") for a in required],
            "executes_command": False,
            "source": "local catalogue + live server context (no command was executed)",
        }
    )


def cmd_console_execute(ctx, args):
    sid = ctx.resolve_server()
    command = " ".join(args.command).strip()
    if not command:
        raise UsageError("Provide a command to execute")
    summary = f"Execute console command on server {ctx.server_label(sid)}: {command!r}"
    body = {"command": command}
    data = ctx.mutate(
        "POST",
        f"/api/v3/mallard/servers/{sid}/console/execute/",
        json_body=body,
        summary=summary,
        confirm=True,
        destructive=True,
        server_id=sid,
    )
    if not ctx.runtime.dry_run:
        _record_history(ctx, sid, command)
    out = dict(data) if isinstance(data, dict) else {"result": data}
    out.update({"server_id": sid, "command": command})
    return CliResult(out)


def cmd_console_history(ctx, args):
    entries = _load_history(ctx)
    if args.clear:
        _save_history(ctx, [])
        return CliResult({"cleared": True, "count": 0})
    if args.server_only is not None:
        sid = ctx.resolve_server()
        entries = [e for e in entries if str(e.get("server_id")) == sid]
    limit = max(1, min(int(args.limit), HISTORY_LIMIT))
    entries = entries[:limit]
    entries = [
        {**e, "command": ctx.redactor.redact_text(str(e.get("command", "")))}
        for e in entries
    ]
    return CliResult(entries)


def register(registry: Registry) -> None:
    logs_args = lambda p: (
        p.add_argument("-n", "--lines", type=int, default=200, help="Number of recent lines to fetch (1-500)."),
        p.add_argument("--search", default=None, help="Case-insensitive substring filter."),
        p.add_argument("--regex", action="store_true", help="Treat --search as a regular expression."),
        p.add_argument("--severity", choices=["all", "info", "warn", "error"], default="all", help="Severity filter."),
    )
    registry.add(CommandSpec(
        name="console.logs",
        summary="Read recent console lines with search/severity filters",
        handler=cmd_console_logs,
        server_scoped=True,
        configure=logs_args,
        output_style="lines",
        output_schema=object_schema({"lines": {"type": "array", "items": {"type": "string"}}, "source": {"type": ["string", "null"]}}),
        notes="Reading logs requires Logs or Terminal permission.",
    ))
    registry.add(CommandSpec(
        name="console.tail",
        summary="Tail console logs, optionally following and streaming new lines (--jsonl)",
        handler=cmd_console_tail,
        server_scoped=True,
        configure=lambda p: (
            logs_args(p),
            p.add_argument("-f", "--follow", action="store_true", help="Poll for new lines until interrupted or bounded."),
            p.add_argument("--interval", type=float, default=1.0, help="Poll interval seconds when following."),
            p.add_argument("--max-lines", type=int, default=None, help="Stop after emitting this many lines."),
            p.add_argument("--duration", type=float, default=None, metavar="SECONDS", help="Stop after this many seconds."),
        ),
        output_style="lines",
        output_schema=object_schema({"lines": {"type": ["array", "null"], "items": {"type": "string"}}, "count": {"type": "integer"}}),
        examples=["mallard console tail --follow --jsonl --max-lines 5",
                  "mallard console tail -n 50 --severity error --json"],
    ))
    registry.add(CommandSpec(
        name="console.search",
        summary="Search recent console lines",
        handler=cmd_console_search,
        server_scoped=True,
        configure=lambda p: (
            p.add_argument("query", nargs="?", default="", help="Text or regular expression to search for."),
            p.add_argument("-n", "--lines", type=int, default=200, help="Number of recent lines to search (1-500)."),
            p.add_argument("--regex", action="store_true", help="Treat query as a regular expression."),
            p.add_argument("--severity", choices=["all", "info", "warn", "error"], default="all"),
        ),
        output_schema=object_schema({"matches": {"type": "array"}, "count": {"type": "integer"}}),
    ))
    registry.add(CommandSpec(
        name="console.suggest",
        summary="Get read-only command suggestions (bridge enhanced mode, local catalogue fallback)",
        description=(
            "Never executes a command. Uses the optional Paper bridge suggestion endpoint when "
            "available and falls back to the same local version-aware catalogue as the web console."
        ),
        handler=cmd_console_suggest,
        server_scoped=True,
        configure=lambda p: (
            p.add_argument("line", nargs="+", help="Command line prefix to complete (quote it to preserve trailing spaces)."),
            p.add_argument("--cursor", type=int, default=None, help="Cursor position (default: end of line)."),
        ),
        output_schema=object_schema({"source": {"type": "string"}, "suggestions": {"type": "array"}}),
        examples=["mallard console suggest 'gamemode '", "mallard console suggest 'whitelist add Al' --json"],
    ))
    registry.add(CommandSpec(
        name="console.validate",
        summary="Validate command syntax against the local catalogue without executing it",
        handler=cmd_console_validate,
        server_scoped=True,
        configure=lambda p: p.add_argument("line", nargs="+", help="Command to validate."),
        output_schema=object_schema({"valid_syntax": {"type": "boolean"}, "issues": {"type": "array"}}),
    ))
    registry.add(CommandSpec(
        name="console.execute",
        summary="Execute a console command through Crafty's audited authorized path (requires confirmation)",
        handler=cmd_console_execute,
        server_scoped=True,
        configure=lambda p: p.add_argument("command", nargs="+", help="Command to execute (do not include the leading slash)."),
        mutating=True,
        destructive=True,
        confirm=True,
        output_schema=object_schema({"accepted": {"type": "boolean"}, "command": {"type": "string"}}),
        notes="Requires Commands permission and a running server. Audited by the backend; sensitive command names are excluded from local history.",
    ))
    registry.add(CommandSpec(
        name="console.history",
        summary="Show locally recorded console commands (sensitive command names are not stored)",
        handler=cmd_console_history,
        server_scoped=True,
        configure=lambda p: (
            p.add_argument("--limit", type=int, default=50, help="Maximum entries."),
            p.add_argument("--clear", action="store_true", help="Clear local CLI console history."),
            p.add_argument("--for-server", dest="server_only", action="store_true", default=None,
                           help="Only show entries for the selected server."),
        ),
        output_schema=list_schema(object_schema({"timestamp": {"type": "string"}, "command": {"type": "string"}})),
    ))
