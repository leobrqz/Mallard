"""Declarative command registry used for parsing, help, schema and discovery."""

from __future__ import annotations

import argparse
from dataclasses import dataclass, field
from typing import Any, Callable, Optional


class Parser(argparse.ArgumentParser):
    """ArgumentParser that raises structured usage errors instead of exiting."""

    def error(self, message: str):  # noqa: D401
        from .exit_codes import UsageError

        raise UsageError(message)


def build_common_parent() -> argparse.ArgumentParser:
    parent = argparse.ArgumentParser(add_help=False)
    common = parent.add_argument_group("global options")
    common.add_argument("--json", action="store_true", default=argparse.SUPPRESS,
                        help="Emit a single versioned JSON envelope on stdout.")
    common.add_argument("--jsonl", action="store_true", default=argparse.SUPPRESS,
                        help="Emit newline-delimited JSON records (items, logs, end).")
    common.add_argument("--format", choices=["json", "jsonl", "table", "plain"], default=argparse.SUPPRESS,
                        help="Output format (default: table on TTY, plain otherwise).")
    common.add_argument("--profile", metavar="NAME", default=argparse.SUPPRESS,
                        help="CLI profile to use (default: active profile or MALLARD_PROFILE).")
    common.add_argument("-s", "--server", metavar="ID|NAME", default=argparse.SUPPRESS,
                        help="Target server ID or name (or MALLARD_SERVER / profile default).")
    common.add_argument("--timeout", type=float, metavar="SECONDS", default=argparse.SUPPRESS,
                        help="Request timeout in seconds.")
    common.add_argument("--insecure", action="store_true", default=argparse.SUPPRESS,
                        help="Do not verify the panel TLS certificate (explicit opt-in).")
    common.add_argument("--tls-verify", dest="tls_verify", action="store_true", default=argparse.SUPPRESS,
                        help="Verify the panel TLS certificate (default).")
    common.add_argument("--no-tls-verify", dest="tls_verify", action="store_false", default=argparse.SUPPRESS,
                        help="Do not verify the panel TLS certificate.")
    common.add_argument("-y", "--yes", action="store_true", default=argparse.SUPPRESS,
                        help="Confirm destructive/external actions non-interactively.")
    common.add_argument("--dry-run", action="store_true", default=argparse.SUPPRESS,
                        help="Validate and print the planned request without changing anything.")
    common.add_argument("--no-input", action="store_true", default=argparse.SUPPRESS,
                        help="Never prompt; fail if confirmation or input is required.")
    common.add_argument("--quiet", action="store_true", default=argparse.SUPPRESS,
                        help="Suppress successful stdout output (exit code still indicates result).")
    return parent


@dataclass
class CommandSpec:
    name: str  # stable dotted id, e.g. servers.list
    summary: str
    handler: Callable
    configure: Optional[Callable[[argparse.ArgumentParser], None]] = None
    description: str = ""
    aliases: tuple[str, ...] = ()
    mutating: bool = False
    destructive: bool = False
    external: bool = False
    confirm: bool = False
    strong_confirm: bool = False
    secret_output: bool = False
    server_scoped: bool = False
    output_schema: dict[str, Any] = field(default_factory=lambda: {"type": "object"})
    output_style: str = "auto"  # auto | text | lines
    columns: Optional[list[str]] = None
    examples: list[str] = field(default_factory=list)
    notes: str = ""
    # parser / group wiring populated during build
    group: str = ""
    leaf: str = ""
    path: list[str] = field(default_factory=list)

    def to_manifest(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "group": self.group,
            "command": self.leaf,
            "path": list(self.path),
            "summary": self.summary,
            "description": self.description or self.summary,
            "aliases": list(self.aliases),
            "server_scoped": self.server_scoped,
            "mutating": self.mutating,
            "destructive": self.destructive,
            "external": self.external,
            "requires_confirmation": self.confirm,
            "strong_confirmation": self.strong_confirm,
            "supports_dry_run": self.mutating,
            "secret_output": self.secret_output,
            "output_style": self.output_style,
            "columns": self.columns,
            "output_schema": self.output_schema,
            "examples": self.examples,
            "notes": self.notes,
            "schema_ref": f"mallard schema {self.name}",
        }


class Registry:
    def __init__(self):
        self.commands: dict[str, CommandSpec] = {}
        self.groups: dict[str, list[CommandSpec]] = {}

    def add(self, spec: CommandSpec) -> CommandSpec:
        if spec.name in self.commands:
            raise ValueError(f"Duplicate command name: {spec.name}")
        parts = spec.name.split(".")
        if len(parts) < 2 or any(not p for p in parts):
            raise ValueError(f"Command name must be dotted path: {spec.name}")
        spec.group = parts[0]
        spec.path = parts
        spec.leaf = " ".join(parts[1:])
        self.commands[spec.name] = spec
        self.groups.setdefault(spec.group, []).append(spec)
        return spec

    def command(self, name: str) -> Optional[CommandSpec]:
        return self.commands.get(name)

    def all(self) -> list[CommandSpec]:
        return list(self.commands.values())


def simplified_schema(properties: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "additionalProperties": True,
    }


def list_schema(item_schema: dict[str, Any] | None = None) -> dict[str, Any]:
    if item_schema is None:
        return {"type": "array", "items": {"type": ["object", "string", "number", "boolean", "null"]}}
    return {"type": "array", "items": item_schema}


def object_schema(properties: dict[str, Any] | None = None) -> dict[str, Any]:
    schema: dict[str, Any] = {"type": "object"}
    if properties:
        schema["properties"] = properties
    schema["additionalProperties"] = True
    return schema
