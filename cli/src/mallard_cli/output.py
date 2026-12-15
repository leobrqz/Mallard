"""Output contracts and renderers for the Mallard CLI."""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass, field
from typing import Any, Optional

from . import SCHEMA_VERSION
from .exit_codes import MallardError
from .redact import Redactor


@dataclass
class CliResult:
    data: Any
    # Optional explicit JSONL items; defaults to data when data is a list.
    jsonl_items: Optional[list[Any]] = None
    allow_secret_keys: tuple[str, ...] = ()
    warnings: list[str] = field(default_factory=list)
    # Streaming handlers write directly to stdout and set this to avoid
    # re-printing data lines in JSONL mode.
    streamed_jsonl_count: Optional[int] = None
    streamed_plain: bool = False


class Writer:
    def __init__(
        self,
        *,
        fmt: str,
        command: str,
        redactor: Redactor,
        quiet: bool = False,
    ):
        self.fmt = fmt
        self.command = command
        self.redactor = redactor
        self.quiet = quiet
        self._plain_streamed = False

    def emit_jsonl_record(self, record_type: str, data: Any, *, allow_keys: tuple[str, ...] = ()) -> None:
        payload = {
            "schema_version": SCHEMA_VERSION,
            "command": self.command,
            "type": record_type,
            "data": self.redactor.redact_obj(data, allow_keys=allow_keys),
        }
        sys.stdout.write(json.dumps(payload, ensure_ascii=True) + "\n")
        sys.stdout.flush()

    def emit_stream_line(self, line: str, *, meta: Optional[dict[str, Any]] = None) -> None:
        if self.quiet:
            return
        if self.fmt == "jsonl":
            self.emit_jsonl_record("log", {"line": line, "line_number": meta.get("line_number") if meta else None})
        else:
            safe_line = self.redactor.redact_text(str(line))
            sys.stdout.write(safe_line + "\n")
            sys.stdout.flush()
            self._plain_streamed = True

    def emit_jsonl_end(self, count: int) -> None:
        self.emit_jsonl_record("end", {"count": count})

    @staticmethod
    def _scalar(value: Any) -> str:
        if value is None:
            return "null"
        if isinstance(value, bool):
            return "true" if value else "false"
        if isinstance(value, (int, float)):
            return str(value)
        if isinstance(value, (dict, list)):
            return json.dumps(value, ensure_ascii=True, separators=(",", ":"))
        return str(value)

    def _write_plain(self, data: Any, *, columns: Optional[list[str]] = None) -> None:
        if isinstance(data, list):
            if not data:
                return
            keys = columns
            if not keys:
                keys = []
                for item in data:
                    if isinstance(item, dict):
                        for key in item.keys():
                            if key not in keys:
                                keys.append(key)
                keys = keys[:12]
            if not keys:
                for item in data:
                    sys.stdout.write(self._scalar(item) + "\n")
                return
            sys.stdout.write("\t".join(keys) + "\n")
            for item in data:
                if isinstance(item, dict):
                    row = [self._scalar(item.get(k)) for k in keys]
                else:
                    row = [self._scalar(item)] + [""] * (len(keys) - 1)
                sys.stdout.write("\t".join(c.replace("\t", " ") for c in row) + "\n")
            return
        if isinstance(data, dict):
            for key, value in data.items():
                sys.stdout.write(f"{key}\t{self._scalar(value)}\n")
            return
        sys.stdout.write(self._scalar(data) + "\n")

    def _write_table(self, data: Any, *, columns: Optional[list[str]] = None) -> None:
        if isinstance(data, list):
            if not data:
                sys.stdout.write("(no items)\n")
                return
            keys = columns
            if not keys:
                keys = []
                for item in data:
                    if isinstance(item, dict):
                        for key in item.keys():
                            if key not in keys:
                                keys.append(key)
                keys = keys[:8]
            rows: list[list[str]] = []
            if keys:
                for item in data:
                    if isinstance(item, dict):
                        rows.append([self._scalar(item.get(k)) for k in keys])
                    else:
                        rows.append([self._scalar(item)])
            else:
                keys = ["value"]
                rows = [[self._scalar(item)] for item in data]
            # truncate long cells for human table output
            clipped: list[list[str]] = []
            for row in rows:
                clipped.append([(cell if len(cell) <= 70 else cell[:67] + "...") for cell in row])
            widths = [
                max(len(str(keys[i])), *(len(r[i]) for r in clipped))
                for i in range(len(keys))
            ]
            header = "  ".join(str(keys[i]).ljust(widths[i]) for i in range(len(keys)))
            sys.stdout.write(header.rstrip() + "\n")
            sys.stdout.write("  ".join("-" * widths[i] for i in range(len(keys))) + "\n")
            for row in clipped:
                sys.stdout.write(
                    "  ".join(row[i].ljust(widths[i]) for i in range(len(keys))).rstrip() + "\n"
                )
            return
        if isinstance(data, dict):
            if not data:
                sys.stdout.write("(empty)\n")
                return
            widest = max(len(str(k)) for k in data.keys())
            for key, value in data.items():
                rendered = self._scalar(value)
                if len(rendered) > 110:
                    rendered = rendered[:107] + "..."
                sys.stdout.write(f"{str(key).ljust(widest)}  {rendered}\n")
            return
        sys.stdout.write(self._scalar(data) + "\n")

    def render_result(self, result: CliResult, *, spec: Any) -> None:
        data = result.data
        allow = set(result.allow_secret_keys)
        redacted_data = self.redactor.redact_obj(data, allow_keys=allow)
        warnings = [
            self.redactor.redact_text(w) for w in result.warnings
        ]
        if self.fmt == "json":
            if self.quiet:
                return
            envelope: dict[str, Any] = {
                "schema_version": SCHEMA_VERSION,
                "ok": True,
                "command": self.command,
                "data": redacted_data,
            }
            if warnings:
                envelope["warnings"] = warnings
            sys.stdout.write(json.dumps(envelope, ensure_ascii=True, indent=2) + "\n")
            return
        if self.fmt == "jsonl":
            if result.streamed_jsonl_count is not None:
                self.emit_jsonl_end(result.streamed_jsonl_count)
                return
            items = result.jsonl_items
            if items is None:
                items = data if isinstance(data, list) else [data]
            count = 0
            for item in items:
                self.emit_jsonl_record("item", item, allow_keys=tuple(allow))
                count += 1
            self.emit_jsonl_end(count)
            return
        if self.quiet:
            return
        for warning in warnings:
            sys.stderr.write(f"Warning: {warning}\n")
        if result.streamed_plain:
            return
        style = getattr(spec, "output_style", "auto")
        if style == "text" and isinstance(redacted_data, dict) and "content" in redacted_data:
            sys.stdout.write(str(redacted_data.get("content") or ""))
            if not str(redacted_data.get("content") or "").endswith("\n"):
                sys.stdout.write("\n")
            return
        if style == "contents" and isinstance(redacted_data, dict) and "contents" in redacted_data:
            contents = str(redacted_data.get("contents") or "")
            sys.stdout.write(contents)
            if contents and not contents.endswith("\n"):
                sys.stdout.write("\n")
            return
        if style == "diff" and isinstance(redacted_data, dict):
            sys.stdout.write(str(redacted_data.get("diff") or ""))
            if redacted_data.get("diff") and not str(redacted_data.get("diff")).endswith("\n"):
                sys.stdout.write("\n")
            return
        if style == "lines":
            lines = redacted_data.get("lines", []) if isinstance(redacted_data, dict) else redacted_data
            if isinstance(lines, list):
                for line in lines:
                    sys.stdout.write(str(line) + "\n")
                return
        columns = getattr(spec, "columns", None)
        if self.fmt == "table":
            self._write_table(redacted_data, columns=columns)
        else:
            self._write_plain(redacted_data, columns=columns)


def render_error(
    error: MallardError,
    *,
    command: str,
    fmt: str,
    redactor: Redactor,
) -> None:
    msg = redactor.redact_text(error.message)
    hint = redactor.redact_text(error.hint) if error.hint else None
    details = redactor.redact_obj(error.details) if error.details is not None else None
    if fmt in ("json", "jsonl"):
        payload = {
            "schema_version": SCHEMA_VERSION,
            "ok": False,
            "command": command,
            "error": {
                "code": error.code,
                "message": msg,
                "exit_code": error.exit_code,
                **({"http_status": error.http_status} if error.http_status is not None else {}),
                **({"hint": hint} if hint else {}),
                **({"details": details} if details is not None else {}),
            },
        }
        sys.stderr.write(json.dumps(payload, ensure_ascii=True) + "\n")
        return
    sys.stderr.write(f"Error [{error.code}] (exit {error.exit_code}): {msg}\n")
    if hint:
        sys.stderr.write(f"Hint: {hint}\n")
