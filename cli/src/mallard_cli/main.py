"""Main entry point: parser construction, discovery, dispatch and error handling."""

from __future__ import annotations

import argparse
import json
import os
import sys
from types import SimpleNamespace
from typing import Any

from . import PRODUCT, SCHEMA_VERSION, __version__
from .client import MallardClient
from .commands import build_registry
from .config import ConfigStore, RuntimeContext
from .context import Context, DryRunPlan
from .exit_codes import (
    EXIT_CODES,
    EXIT_OK,
    EXIT_USAGE,
    MallardError,
    UsageError,
)
from .output import CliResult, Writer, render_error
from .redact import Redactor
from .registry import CommandSpec, Parser, build_common_parent

HELP_EPILOG = """\
Exit codes:
  0 success
  1 generic/local error
  2 usage/validation/confirmation required
  3 authentication or permission denied (or rate limited)
  4 not found
  5 conflict, offline/unavailable target, or cancelled
  6 timeout
  7 network/internal/external/partial failure

Every command supports --json (single versioned envelope), --jsonl (records),
--format table|plain, --yes, --dry-run (mutating commands), --help.
Discovery: `mallard commands --json` and `mallard schema [command]`.
"""


def _group_help(group: str) -> str:
    labels = {
        "auth": "Authenticate and manage the stored credential",
        "config": "CLI profiles and configuration (local, secrets redacted)",
        "panel": "Panel health, version, status and OpenMetrics",
        "servers": "Server lifecycle, creation/import, config, updates and history",
        "diagnostics": "Host/performance/history/telemetry, spark, Plan, audit, logs and reports",
        "console": "Console logs, tail/follow, suggestions, validation, execution and history",
        "players": "Players, profiles, moderation, Plan analytics, whitelist and IP bans",
        "files": "Safe server file browser, editor, upload/download and diff",
        "backups": "Backup policies, archives, run/wait, download and restore",
        "schedules": "Scheduled tasks, cron/interval, run/toggle and reactions",
        "plugins": "Installed plugins, Modrinth search/versions, install/update/remove/rollback",
        "worlds": "Server worlds listing",
        "security": "Own API keys, MFA/recovery, passkeys, users and roles",
        "users": "Users, roles and permissions",
        "roles": "Roles and per-server permission masks",
        "webhooks": "Per-server webhook CRUD with write-only URLs",
        "settings": "Panel settings, integrations, support logs and alert rules",
        "alerts": "Active alerts, events, rules, retention/Discord settings",
        "playbook": "Operator/AI-agent playbooks and read-only runners",
    }
    return labels.get(group, group)


def _schema_document(registry) -> dict[str, Any]:
    commands = {spec.name: spec.to_manifest() for spec in registry.all()}
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "Mallard CLI contract",
        "product": PRODUCT,
        "cli_version": __version__,
        "schema_version": SCHEMA_VERSION,
        "envelope": {
            "type": "object",
            "required": ["schema_version", "ok", "command", "data"],
            "properties": {
                "schema_version": {"const": SCHEMA_VERSION},
                "ok": {"const": True},
                "command": {"type": "string"},
                "data": {},
                "warnings": {"type": "array", "items": {"type": "string"}},
            },
            "additionalProperties": False,
        },
        "jsonl_record": {
            "type": "object",
            "required": ["schema_version", "command", "type", "data"],
            "properties": {
                "schema_version": {"const": SCHEMA_VERSION},
                "command": {"type": "string"},
                "type": {"enum": ["item", "log", "event", "end", "error"]},
                "data": {},
            },
        },
        "error": {
            "type": "object",
            "required": ["schema_version", "ok", "command", "error"],
            "properties": {
                "schema_version": {"const": SCHEMA_VERSION},
                "ok": {"const": False},
                "command": {"type": "string"},
                "error": {
                    "type": "object",
                    "required": ["code", "message", "exit_code"],
                    "properties": {
                        "code": {"type": "string"},
                        "message": {"type": "string"},
                        "exit_code": {"type": "integer"},
                        "http_status": {"type": "integer"},
                        "hint": {"type": "string"},
                        "details": {},
                    },
                },
            },
        },
        "exit_codes": EXIT_CODES,
        "commands": commands,
    }


def _meta_commands_manifest() -> list[dict[str, Any]]:
    return [
        {
            "name": "commands",
            "path": ["commands"],
            "group": "",
            "command": "commands",
            "summary": "List all CLI commands, safety flags and schema references",
            "mutating": False,
            "destructive": False,
            "external": False,
            "requires_confirmation": False,
            "supports_dry_run": False,
            "output_schema": {"type": "array", "items": {"type": "object"}},
        },
        {
            "name": "schema",
            "path": ["schema"],
            "group": "",
            "command": "schema",
            "summary": "Print the versioned CLI contract/schema (all commands or one command)",
            "mutating": False,
            "destructive": False,
            "external": False,
            "requires_confirmation": False,
            "supports_dry_run": False,
            "output_schema": {"type": "object"},
        },
    ]


def _detect_format(argv: list[str], default: str = "plain") -> str:
    fmt = None
    i = 0
    while i < len(argv):
        tok = argv[i]
        if tok == "--json":
            fmt = "json"
        elif tok == "--jsonl":
            fmt = "jsonl"
        elif tok == "--format" and i + 1 < len(argv):
            fmt = argv[i + 1]
            i += 1
        elif tok.startswith("--format="):
            fmt = tok.split("=", 1)[1]
        i += 1
    if fmt in ("json", "jsonl", "table", "plain"):
        return fmt
    return default


def _leaf_configure_parser(
    parser: argparse.ArgumentParser, spec: CommandSpec
) -> argparse.ArgumentParser:
    description = spec.description or spec.summary
    safety = []
    if spec.mutating:
        safety.append("mutating")
    if spec.destructive:
        safety.append("destructive")
    if spec.external:
        safety.append("external")
    if spec.confirm:
        safety.append("requires confirmation or --yes" + (" (strong: exact 'yes')" if spec.strong_confirm else ""))
    if spec.mutating:
        safety.append("supports --dry-run")
    if spec.secret_output:
        safety.append("prints an intentional one-time secret view")
    if spec.server_scoped:
        safety.append("server-scoped: pass --server ID|NAME or configure a default server")
    epilog = "\n".join(
        [
            f"Command id: {spec.name}  |  Schema: mallard schema {spec.name}",
            "Safety: " + ("; ".join(safety) if safety else "read-only"),
            "",
            HELP_EPILOG,
        ]
    )
    if spec.examples:
        epilog = "Examples:\n  " + "\n  ".join(spec.examples) + "\n\n" + epilog
    parser.description = description
    parser.epilog = epilog
    parser.formatter_class = argparse.RawDescriptionHelpFormatter
    if spec.configure:
        spec.configure(parser)
    parser.set_defaults(_handler=spec.handler, _command=spec.name, _spec=spec)
    return parser


def build_parser(registry) -> Parser:
    root = Parser(
        prog="mallard",
        description=(
            "Official Mallard CLI for operators and AI agents. Talks only to the same "
            "authenticated Mallard/Crafty backend API and honors scoped permissions."
        ),
        epilog=HELP_EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        parents=[build_common_parent()],
    )
    root.add_argument("--version", action="version", version=f"{PRODUCT} {__version__} (schema {SCHEMA_VERSION})")
    root.set_defaults(
        format=None,
        json=False,
        jsonl=False,
        profile=None,
        server=None,
        timeout=None,
        insecure=False,
        tls_verify=None,
        yes=False,
        dry_run=False,
        no_input=False,
        quiet=False,
        _handler=None,
        _command="",
        _spec=None,
    )
    sub = root.add_subparsers(dest="__root_sub", metavar="GROUP")

    # Discovery meta commands
    commands_parser = sub.add_parser(
        "commands",
        parents=[build_common_parent()],
        help="List all commands and their safety/schema metadata",
        description="List all available mallard commands with stable ids and schema references.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    commands_parser.add_argument("--group", default=None, help="Filter to one command group.")
    commands_parser.set_defaults(_handler=None, _command="commands", _spec=None, _meta="commands")
    schema_parser = sub.add_parser(
        "schema",
        parents=[build_common_parent()],
        help="Print the versioned CLI schema contract (all or one command/group)",
        description=(
            "Print the versioned CLI contract (envelope, error shape, exit codes, command "
            "manifests and output schemas). Pass COMMAND (e.g. servers.list or 'servers list') "
            "or a group name for a subset."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    schema_parser.add_argument("command", nargs="*", help="Command id/path or group name.")
    schema_parser.set_defaults(_handler=None, _command="schema", _spec=None, _meta="schema")

    # Trie of registry commands
    trie: dict[str, Any] = {}
    for spec in registry.all():
        node = trie
        for part in spec.path:
            node = node.setdefault(part, {})
        node[None] = spec

    def attach(parent_sub, node: dict[str, Any], prefix: list[str]) -> None:
        for token, child in sorted(node.items(), key=lambda kv: (kv[0] is None, kv[0] or "")):
            if token is None:
                continue
            if None in child:
                spec: CommandSpec = child[None]
                leaf = parent_sub.add_parser(
                    token,
                    parents=[build_common_parent()],
                    help=spec.summary,
                    formatter_class=argparse.RawDescriptionHelpFormatter,
                    conflict_handler="resolve",
                )
                _leaf_configure_parser(leaf, spec)
                continue
            group_parser = parent_sub.add_parser(
                token,
                parents=[build_common_parent()],
                help=_group_help(token) if not prefix else f"{token} commands",
                description=_group_help(token) if not prefix else None,
                formatter_class=argparse.RawDescriptionHelpFormatter,
            )
            group_parser.set_defaults(_handler=None, _command=".".join(prefix + [token]), _spec=None)
            group_sub = group_parser.add_subparsers(dest="__sub_" + "_".join(prefix + [token]), metavar="COMMAND")
            attach(group_sub, child, prefix + [token])

    attach(sub, trie, [])
    return root


def _find_spec_via_manifest(registry) -> dict[str, Any]:
    return {spec.name: spec for spec in registry.all()}


def _candidate_command_from_argv(argv: list[str]) -> str:
    tokens = [t for t in argv if not t.startswith("-")]
    return ".".join(tokens[:3])


def main(argv: list[str] | None = None) -> int:
    for _stream in (sys.stdout, sys.stderr):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    if argv is None:
        argv = sys.argv[1:]
    registry = build_registry()
    root = build_parser(registry)
    fmt_hint = _detect_format(argv, default="plain")
    redactor = Redactor([os.environ.get("MALLARD_TOKEN")] if os.environ.get("MALLARD_TOKEN") else [])
    command_name = ""

    if not argv:
        root.print_help()
        return EXIT_OK

    try:
        try:
            args = root.parse_args(argv)
        except SystemExit as exc:
            return int(exc.code or 0)

        meta = getattr(args, "_meta", None)
        command_name = getattr(args, "_command", "") or ""

        if meta == "commands":
            manifests = [spec.to_manifest() for spec in registry.all()]
            manifests.sort(key=lambda m: m["name"])
            manifests.extend(_meta_commands_manifest())
            if getattr(args, "group", None):
                manifests = [m for m in manifests if m.get("group") == args.group]
            store = ConfigStore()
            runtime = RuntimeContext.resolve(store, args)
            fmt = runtime.output_format if runtime.output_format != "plain" or args.format or args.json or args.jsonl else fmt_hint
            writer = Writer(fmt=runtime.output_format, command="commands", redactor=redactor, quiet=runtime.quiet)
            spec = SimpleNamespace(output_style="auto", columns=["name", "summary", "mutating", "requires_confirmation"])
            writer.render_result(CliResult(manifests, jsonl_items=manifests), spec=spec)
            return EXIT_OK

        if meta == "schema":
            doc = _schema_document(registry)
            parts = getattr(args, "command", []) or []
            if parts:
                if len(parts) == 1:
                    query = parts[0]
                else:
                    query = ".".join(parts) if ".".join(parts) in doc["commands"] else ".".join(parts)
                if query in doc["commands"]:
                    doc = {
                        "product": PRODUCT,
                        "cli_version": __version__,
                        "schema_version": SCHEMA_VERSION,
                        "envelope": doc["envelope"],
                        "error": doc["error"],
                        "exit_codes": doc["exit_codes"],
                        "command": doc["commands"][query],
                    }
                else:
                    # allow group/prefix query
                    prefix = query.rstrip(".") + "."
                    subset = {k: v for k, v in doc["commands"].items() if k == query or k.startswith(prefix)}
                    if not subset:
                        raise UsageError(f"Unknown command or group {query!r}", code="UNKNOWN_COMMAND")
                    doc = {
                        "product": PRODUCT,
                        "cli_version": __version__,
                        "schema_version": SCHEMA_VERSION,
                        "envelope": doc["envelope"],
                        "error": doc["error"],
                        "exit_codes": doc["exit_codes"],
                        "commands": subset,
                    }
            sys.stdout.write(json.dumps(doc, ensure_ascii=True, indent=2) + "\n")
            return EXIT_OK

        handler = getattr(args, "_handler", None)
        spec: CommandSpec | None = getattr(args, "_spec", None)
        if handler is None:
            if command_name:
                raise UsageError(
                    f"Missing subcommand for {command_name!r}",
                    code="MISSING_COMMAND",
                    hint="Run `mallard --help` or `mallard <group> --help`.",
                )
            raise UsageError("Missing command", code="MISSING_COMMAND", hint="Run `mallard --help`.")

        if not spec:
            raise UsageError(f"Unknown command {command_name!r}", code="UNKNOWN_COMMAND")
        command_name = spec.name

        store = ConfigStore()
        runtime = RuntimeContext.resolve(store, args)

        if runtime.dry_run and not spec.mutating:
            raise UsageError(
                f"--dry-run only applies to mutating commands; {spec.name} is read-only",
                code="DRY_RUN_UNSUPPORTED",
            )

        if runtime.token:
            redactor.add_secret(runtime.token)
        client = MallardClient(
            runtime.url,
            token=runtime.token,
            tls_verify=runtime.tls_verify,
            timeout=runtime.timeout,
            redactor=redactor,
        )
        writer = Writer(
            fmt=runtime.output_format,
            command=spec.name,
            redactor=redactor,
            quiet=runtime.quiet,
        )
        ctx = Context(runtime, client, spec, writer, redactor, args)
        try:
            result = handler(ctx, args)
            if not isinstance(result, CliResult):
                result = CliResult(result)
        except DryRunPlan as plan:
            result = CliResult(plan.plan, warnings=["Dry run only: no change was sent."])

        writer.render_result(result, spec=spec)
        return EXIT_OK

    except MallardError as exc:
        # Try to include the output format from parsed runtime if available
        fmt = fmt_hint
        render_error(exc, command=command_name, fmt=fmt, redactor=redactor)
        return exc.exit_code
    except KeyboardInterrupt:
        sys.stderr.write("Interrupted.\n")
        return 130
    except BrokenPipeError:
        try:
            sys.stdout.close()
        except Exception:
            pass
        return 0
    except Exception as exc:  # pragma: no cover - last-resort structured error
        err = MallardError(
            f"Unexpected CLI error: {type(exc).__name__}: {exc}",
            code="UNEXPECTED_ERROR",
            exit_code=1,
        )
        render_error(err, command=command_name, fmt=fmt_hint, redactor=redactor)
        return 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
