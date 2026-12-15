"""Server file manager commands: list/read/save/create/rename/delete/upload/download/diff."""

from __future__ import annotations

import base64
import difflib
import hashlib
import posixpath
import sys
import urllib.parse
from pathlib import Path
from typing import Any

from ..exit_codes import NotFoundError, UsageError
from ..output import CliResult
from ..registry import CommandSpec, Registry, list_schema, object_schema

MAX_TEXT_BYTES = 512 * 1024
MAX_UPLOAD_BYTES = 25 * 1024 * 1024


def _normalize_rel(path: str, *, allow_root: bool = False) -> str:
    text = str(path or "").replace("\\", "/").strip()
    if text.startswith("/") or (len(text) >= 2 and text[1] == ":"):
        raise UsageError("Paths must be relative to the server directory", code="INVALID_PATH")
    parts = [p for p in text.split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts):
        raise UsageError("Path traversal ('..') is not allowed", code="INVALID_PATH")
    normalized = "/".join(parts)
    if not normalized and not allow_root:
        raise UsageError("Path cannot be empty")
    return normalized


def _split_parent(path: str) -> tuple[str, str]:
    normalized = _normalize_rel(path)
    parent, _, name = normalized.rpartition("/")
    if not name:
        raise UsageError("A file or folder name is required")
    return parent, name


def cmd_files_list(ctx, args):
    sid = ctx.resolve_server()
    rel_arg = getattr(args, "path_option", None)
    if rel_arg is None:
        rel_arg = args.path
    rel = _normalize_rel(rel_arg or "", allow_root=True)
    data = ctx.get(f"/api/v3/mallard/servers/{sid}/files/", params={"path": rel})
    entries = (data or {}).get("entries") if isinstance(data, dict) else []
    return CliResult(data, jsonl_items=entries)


def cmd_files_read(ctx, args):
    sid = ctx.resolve_server()
    rel = _normalize_rel(args.path)
    data = ctx.get(f"/api/v3/mallard/servers/{sid}/files/content/", params={"path": rel})
    return CliResult(data)


def _read_contents_arg(ctx, args) -> str:
    sources = sum(
        1
        for flag in (
            args.contents is not None,
            args.contents_file is not None,
            args.contents_stdin,
        )
        if flag
    )
    if sources > 1:
        raise UsageError("Use only one of --contents, --contents-file or --contents-stdin")
    if args.contents_file is not None:
        try:
            return Path(args.contents_file).expanduser().read_text(encoding="utf-8")
        except OSError as exc:
            raise NotFoundError(f"Could not read local file {args.contents_file}: {exc}", code="LOCAL_FILE_NOT_FOUND") from exc
        except UnicodeDecodeError as exc:
            raise UsageError(f"Local file is not valid UTF-8 text: {exc}") from exc
    if args.contents_stdin:
        if sys.stdin.isatty() and ctx.runtime.no_input:
            raise UsageError("No contents provided on stdin")
        return sys.stdin.buffer.read().decode("utf-8")
    if args.contents is not None:
        return args.contents
    raise UsageError(
        "Provide file contents with --contents, --contents-file, or --contents-stdin",
        code="CONTENTS_REQUIRED",
    )


def cmd_files_save(ctx, args):
    sid = ctx.resolve_server()
    rel = _normalize_rel(args.path)
    contents = _read_contents_arg(ctx, args)
    raw = contents.encode("utf-8")
    if len(raw) > MAX_TEXT_BYTES:
        raise UsageError(f"Text files are limited to {MAX_TEXT_BYTES // 1024} KB", code="FILE_TOO_LARGE")
    if "\x00" in contents:
        raise UsageError("Binary/null bytes cannot be saved as text", code="BINARY_FILE")
    summary = f"Overwrite/create text file {rel} on server {ctx.server_label(sid)} ({len(raw)} bytes)"
    body = {"path": rel, "contents": contents}
    if ctx.runtime.dry_run:
        ctx.dry_run_plan(
            {
                "method": "POST",
                "path": f"/api/v3/mallard/servers/{sid}/files/save/",
                "body": {"path": rel, "contents": f"<{len(raw)} bytes, sha256 {hashlib.sha256(raw).hexdigest()}>"},
                "summary": summary,
                "mutating": True,
                "destructive": True,
                "requires_confirmation": True,
                "server_id": sid,
            }
        )
    data = ctx.mutate(
        "POST",
        f"/api/v3/mallard/servers/{sid}/files/save/",
        json_body=body,
        summary=summary,
        confirm=True,
        destructive=True,
        server_id=sid,
    )
    return CliResult(data)


def cmd_files_create(ctx, args):
    sid = ctx.resolve_server()
    parent, name = _split_parent(args.path)
    body = {"parent": parent, "name": name, "directory": bool(args.directory)}
    summary = f"Create {'folder' if args.directory else 'file'} {(parent + '/' if parent else '') + name} on server {ctx.server_label(sid)}"
    data = ctx.mutate(
        "POST",
        f"/api/v3/mallard/servers/{sid}/files/create/",
        json_body=body,
        summary=summary,
        confirm=False,
        server_id=sid,
    )
    return CliResult(data)


def cmd_files_rename(ctx, args):
    sid = ctx.resolve_server()
    rel = _normalize_rel(args.path)
    new_name = args.new_name.strip()
    if not new_name or "/" in new_name or "\\" in new_name or new_name in (".", ".."):
        raise UsageError("New name must be a simple file or folder name", code="INVALID_NAME")
    summary = f"Rename {rel} to {new_name} on server {ctx.server_label(sid)}"
    data = ctx.mutate(
        "POST",
        f"/api/v3/mallard/servers/{sid}/files/rename/",
        json_body={"path": rel, "new_name": new_name},
        summary=summary,
        server_id=sid,
    )
    return CliResult(data)


def cmd_files_delete(ctx, args):
    sid = ctx.resolve_server()
    paths = [_normalize_rel(p) for p in args.paths]
    if not paths:
        raise UsageError("Provide at least one path to delete")
    summary = f"DELETE {len(paths)} path(s) on server {ctx.server_label(sid)}: {', '.join(paths[:10])}"
    data = ctx.mutate(
        "POST",
        f"/api/v3/mallard/servers/{sid}/files/delete/",
        json_body={"paths": paths},
        summary=summary,
        confirm=True,
        destructive=True,
        strong=True,
        server_id=sid,
    )
    return CliResult(data)


def cmd_files_upload(ctx, args):
    sid = ctx.resolve_server()
    local = Path(args.local).expanduser()
    if not local.is_file():
        raise NotFoundError(f"Local file not found: {local}", code="LOCAL_FILE_NOT_FOUND")
    size = local.stat().st_size
    if size > MAX_UPLOAD_BYTES:
        raise UsageError(
            f"Uploads through the Mallard file API are limited to {MAX_UPLOAD_BYTES // (1024 * 1024)} MB",
            code="FILE_TOO_LARGE",
        )
    parent = _normalize_rel(args.parent or "", allow_root=True)
    name = args.name or local.name
    if "/" in name or "\\" in name or name in (".", ".."):
        raise UsageError("Remote file name must be a simple name", code="INVALID_NAME")
    rel = f"{parent}/{name}" if parent else name
    summary = f"Upload {local.name} ({size} bytes) to {rel} on server {ctx.server_label(sid)}"
    if ctx.runtime.dry_run:
        ctx.dry_run_plan(
            {
                "method": "POST",
                "path": f"/api/v3/mallard/servers/{sid}/files/upload/",
                "body": {"parent": parent, "name": name, "data_base64": f"<{size} bytes base64>"},
                "summary": summary,
                "mutating": True,
                "destructive": False,
                "requires_confirmation": False,
                "server_id": sid,
            }
        )
    raw = local.read_bytes()
    body = {"parent": parent, "name": name, "data_base64": base64.b64encode(raw).decode("ascii")}
    data = ctx.mutate(
        "POST",
        f"/api/v3/mallard/servers/{sid}/files/upload/",
        json_body=body,
        summary=summary,
        confirm=False,
        server_id=sid,
    )
    out = dict(data) if isinstance(data, dict) else {"result": data}
    out["sha256"] = hashlib.sha256(raw).hexdigest()
    return CliResult(out)


def _download_url_path(server_id: str, rel: str) -> str:
    encoded = "/".join(urllib.parse.quote(part, safe="") for part in rel.split("/"))
    return f"/api/v2/servers/{server_id}/files/{encoded}/download/"


def cmd_files_download(ctx, args):
    sid = ctx.resolve_server()
    rel = _normalize_rel(args.path)
    is_raw_stdout = args.output == "-"
    fmt = ctx.runtime.output_format
    if is_raw_stdout and (fmt in ("json", "jsonl") or ctx.runtime.quiet):
        raise UsageError("--output - cannot be combined with --json/--jsonl/--quiet", code="OUTPUT_STREAM_CONFLICT")
    output = args.output
    if not output:
        base = posixpath.basename(rel) or "download"
        output = base
    url_path = _download_url_path(sid, rel)
    if is_raw_stdout:
        meta = ctx.client.download("GET", url_path, stdout_stream=sys.stdout.buffer)
        result = {"server_id": sid, "path": rel, **meta, "output": "-"}
        return CliResult(result, streamed_plain=True)
    meta = ctx.client.download("GET", url_path, dest=output)
    return CliResult({"server_id": sid, "path": rel, **meta})


def cmd_files_diff(ctx, args):
    sid = ctx.resolve_server()
    rel = _normalize_rel(args.path)
    local_path = Path(args.local).expanduser()
    try:
        local_text = local_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise NotFoundError(f"Could not read local file {local_path}: {exc}", code="LOCAL_FILE_NOT_FOUND") from exc
    except UnicodeDecodeError as exc:
        raise UsageError(f"Local file is not valid UTF-8: {exc}") from exc
    remote = ctx.get(f"/api/v3/mallard/servers/{sid}/files/content/", params={"path": rel})
    remote_text = str((remote or {}).get("contents") or "")
    diff = "".join(
        difflib.unified_diff(
            remote_text.splitlines(keepends=True),
            local_text.splitlines(keepends=True),
            fromfile=f"remote:{rel}",
            tofile=f"local:{local_path}",
        )
    )
    return CliResult(
        {
            "server_id": sid,
            "path": rel,
            "local": str(local_path),
            "changed": remote_text != local_text,
            "diff": diff,
            "remote_size_bytes": len(remote_text.encode("utf-8")),
            "local_size_bytes": len(local_text.encode("utf-8")),
        }
    )


def register(registry: Registry) -> None:
    registry.add(CommandSpec(
        name="files.list",
        summary="List a server directory with sizes, timestamps and editability hints (Files permission)",
        handler=cmd_files_list,
        server_scoped=True,
        configure=lambda p: (
            p.add_argument("path", nargs="?", default="", help="Relative folder path (default: server root)."),
            p.add_argument("--path", dest="path_option", default=None, help="Relative folder path (alternative to positional)."),
        ),
        output_schema=object_schema({"path": {"type": "string"}, "entries": {"type": "array"}}),
        columns=["path", "type", "size_bytes", "modified_at", "editable_hint"],
    ))
    registry.add(CommandSpec(
        name="files.read",
        summary="Read a UTF-8 text file (up to 512 KB; binary files rejected)",
        handler=cmd_files_read,
        server_scoped=True,
        configure=lambda p: p.add_argument("path", help="Relative file path."),
        output_style="contents",
        output_schema=object_schema({"path": {"type": "string"}, "contents": {"type": "string"}, "size_bytes": {"type": "integer"}}),
    ))
    registry.add(CommandSpec(
        name="files.diff",
        summary="Show a unified diff between a local file and a remote server text file",
        handler=cmd_files_diff,
        server_scoped=True,
        configure=lambda p: (
            p.add_argument("path", help="Relative remote file path."),
            p.add_argument("--local", required=True, help="Local file to compare."),
        ),
        output_style="diff",
        output_schema=object_schema({"changed": {"type": "boolean"}, "diff": {"type": "string"}}),
    ))
    registry.add(CommandSpec(
        name="files.save",
        summary="Save/overwrite a text file (requires confirmation; bounded to 512 KB UTF-8)",
        handler=cmd_files_save,
        server_scoped=True,
        configure=lambda p: (
            p.add_argument("path", help="Relative file path."),
            p.add_argument("--contents", default=None, help="New file text."),
            p.add_argument("--contents-file", default=None, metavar="FILE", help="Read new contents from a local file."),
            p.add_argument("--contents-stdin", action="store_true", help="Read new contents from stdin."),
        ),
        mutating=True,
        destructive=True,
        confirm=True,
        strong_confirm=False,
        output_schema=object_schema({"path": {"type": "string"}, "size_bytes": {"type": "integer"}}),
        notes="Saving overwrites the whole file atomically. Use files diff to preview changes.",
    ))
    registry.add(CommandSpec(
        name="files.create",
        summary="Create an empty file or a folder",
        handler=cmd_files_create,
        server_scoped=True,
        configure=lambda p: (
            p.add_argument("path", help="Relative path of the new file/folder."),
            p.add_argument("--directory", "-d", action="store_true", help="Create a folder instead of a file."),
        ),
        mutating=True,
        output_schema=object_schema({"path": {"type": "string"}, "type": {"type": "string"}}),
    ))
    registry.add(CommandSpec(
        name="files.rename",
        summary="Rename a file or folder (refuses to overwrite existing paths)",
        handler=cmd_files_rename,
        server_scoped=True,
        configure=lambda p: (
            p.add_argument("path", help="Relative path to rename."),
            p.add_argument("new_name", metavar="NEW_NAME", help="New simple name."),
        ),
        mutating=True,
        output_schema=object_schema({"path": {"type": "string"}, "old_path": {"type": "string"}}),
    ))
    registry.add(CommandSpec(
        name="files.delete",
        summary="Delete one or more files/folders recursively (strong confirmation)",
        handler=cmd_files_delete,
        server_scoped=True,
        configure=lambda p: p.add_argument("paths", nargs="+", metavar="PATH", help="Relative path(s) to delete."),
        mutating=True,
        destructive=True,
        confirm=True,
        strong_confirm=True,
        output_schema=object_schema({"deleted": {"type": "array"}}),
    ))
    registry.add(CommandSpec(
        name="files.upload",
        summary="Upload a local file (up to 25 MB) into a server folder",
        handler=cmd_files_upload,
        server_scoped=True,
        configure=lambda p: (
            p.add_argument("local", metavar="LOCAL_FILE", help="Local file to upload."),
            p.add_argument("--parent", default="", help="Remote folder (default: server root)."),
            p.add_argument("--name", default=None, help="Remote filename (default: local basename)."),
        ),
        mutating=True,
        output_schema=object_schema({"path": {"type": "string"}, "size_bytes": {"type": "integer"}, "sha256": {"type": "string"}}),
    ))
    registry.add(CommandSpec(
        name="files.download",
        summary="Download a server file or folder (folders are zipped by Crafty)",
        handler=cmd_files_download,
        server_scoped=True,
        configure=lambda p: (
            p.add_argument("path", help="Relative file/folder path."),
            p.add_argument("-o", "--output", default=None, metavar="FILE|-",
                           help="Destination file (default: basename in current directory) or '-' for raw stdout."),
        ),
        output_schema=object_schema({"output": {"type": "string"}, "bytes_written": {"type": "integer"}, "sha256": {"type": "string"}}),
    ))
