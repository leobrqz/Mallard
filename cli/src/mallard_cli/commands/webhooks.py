"""Per-server webhook CRUD with write-only URL handling and masked output."""

from __future__ import annotations

from typing import Any

from ..exit_codes import NotFoundError, UsageError
from ..output import CliResult
from ..registry import CommandSpec, Registry, object_schema


def _webhooks_data(ctx, sid: str) -> dict[str, Any]:
    data = ctx.get(f"/api/v3/mallard/servers/{sid}/webhooks/")
    return data if isinstance(data, dict) else {"webhooks": [], "providers": [], "events": []}


def _find_webhook(ctx, sid: str, webhook_id: str) -> dict[str, Any]:
    for item in _webhooks_data(ctx, sid).get("webhooks") or []:
        if str(item.get("id")) == str(webhook_id):
            return item
    raise NotFoundError(
        f"Webhook {webhook_id!r} was not found for this server",
        code="WEBHOOK_NOT_FOUND",
        http_status=None,
    )


def cmd_webhooks_list(ctx, args):
    sid = ctx.resolve_server()
    data = _webhooks_data(ctx, sid)
    items = data.get("webhooks") or []
    return CliResult({**data, "server_id": sid}, jsonl_items=items)


def cmd_webhooks_get(ctx, args):
    sid = ctx.resolve_server()
    return CliResult({"server_id": sid, "webhook": _find_webhook(ctx, sid, args.id)})


def _webhook_url(ctx, args) -> str:
    env_var = getattr(args, "url_env", None)
    url = ctx.read_secret_stdin(prompt="Webhook URL: ", env_var=env_var)
    if not (url.startswith("http://") or url.startswith("https://")):
        raise UsageError("Webhook URL must start with http:// or https://")
    return url


def cmd_webhooks_create(ctx, args):
    sid = ctx.resolve_server()
    triggers = list(args.trigger or [])
    if not triggers:
        raise UsageError("Provide at least one --trigger event (see `mallard webhooks list --json` for event IDs)")
    url = _webhook_url(ctx, args)
    body = {
        "name": args.name,
        "webhook_type": args.type,
        "url": url,
        "bot_name": args.bot_name,
        "triggers": triggers,
        "body": args.body or "",
        "color": args.color,
        "enabled": not args.disabled,
    }
    summary = f"Create {args.type} webhook {args.name!r} on server {ctx.server_label(sid)} (URL stored write-only)"
    data = ctx.mutate(
        "POST",
        f"/api/v3/mallard/servers/{sid}/webhooks/",
        json_body=body,
        summary=summary,
        server_id=sid,
        dry_run_redact_urls=True,
    )
    out = dict(data) if isinstance(data, dict) else {"result": data}
    out.update({"server_id": sid, "url_configured": True})
    return CliResult(out)


def cmd_webhooks_update(ctx, args):
    sid = ctx.resolve_server()
    current = _find_webhook(ctx, sid, args.id)
    body: dict[str, Any] = {}
    if args.name is not None:
        body["name"] = args.name
    if args.type is not None:
        body["webhook_type"] = args.type
    if args.bot_name is not None:
        body["bot_name"] = args.bot_name
    if args.trigger is not None:
        body["triggers"] = list(args.trigger)
    if args.body is not None:
        body["body"] = args.body
    if args.color is not None:
        body["color"] = args.color
    if args.enabled is not None:
        body["enabled"] = bool(args.enabled)
    if args.url_stdin or args.url_env is not None:
        body["url"] = _webhook_url(ctx, args)
    if not body:
        raise UsageError("No webhook fields supplied to update")
    summary = f"Update webhook {args.id} ({current.get('name')!r}) on server {ctx.server_label(sid)}: {', '.join(sorted(body.keys()))}"
    data = ctx.mutate(
        "PATCH",
        f"/api/v3/mallard/servers/{sid}/webhooks/{args.id}/",
        json_body=body,
        summary=summary,
        server_id=sid,
        dry_run_redact_urls=True,
    )
    return CliResult(dict(data) if isinstance(data, dict) else {"result": data})


def cmd_webhooks_delete(ctx, args):
    sid = ctx.resolve_server()
    current = _find_webhook(ctx, sid, args.id)
    summary = (
        f"DELETE webhook {args.id} ({current.get('name')!r}, {current.get('webhook_type')}, "
        f"{current.get('url_masked')}) on server {ctx.server_label(sid)}"
    )
    data = ctx.mutate(
        "DELETE",
        f"/api/v3/mallard/servers/{sid}/webhooks/{args.id}/",
        summary=summary,
        confirm=True,
        destructive=True,
        strong=True,
        server_id=sid,
    )
    return CliResult(dict(data) if isinstance(data, dict) else {"result": data})


def cmd_webhooks_toggle(ctx, args):
    sid = ctx.resolve_server()
    current = _find_webhook(ctx, sid, args.id)
    enabled = bool(args.enabled) if args.enabled is not None else not bool(current.get("enabled"))
    summary = f"{'Enable' if enabled else 'Disable'} webhook {args.id} ({current.get('name')!r}) on server {ctx.server_label(sid)}"
    data = ctx.mutate(
        "PATCH",
        f"/api/v3/mallard/servers/{sid}/webhooks/{args.id}/",
        json_body={"enabled": enabled},
        summary=summary,
        server_id=sid,
    )
    return CliResult({"id": int(args.id), "enabled": enabled, "result": data})


def register(registry: Registry) -> None:
    registry.add(CommandSpec(
        name="webhooks.list",
        summary="List server webhooks with masked URLs and available providers/events (Config permission)",
        handler=cmd_webhooks_list,
        server_scoped=True,
        output_schema=object_schema({
            "webhooks": {"type": "array"}, "providers": {"type": "array"}, "events": {"type": "array"},
        }),
        columns=["id", "name", "webhook_type", "url_masked", "enabled"],
    ))
    registry.add(CommandSpec(
        name="webhooks.get",
        summary="Show one webhook with its URL masked",
        handler=cmd_webhooks_get,
        server_scoped=True,
        configure=lambda p: p.add_argument("id", metavar="WEBHOOK_ID", help="Webhook id."),
        output_schema=object_schema({"webhook": {"type": "object"}}),
    ))
    def url_args(p):
        p.add_argument("--url-stdin", action="store_true", help="Read the webhook URL from stdin (preferred).")
        p.add_argument("--url-env", metavar="VAR", default=None, help="Read the webhook URL from an environment variable.")

    registry.add(CommandSpec(
        name="webhooks.create",
        summary="Create a webhook (URL read from stdin/env/prompt; never printed or accepted in argv)",
        handler=cmd_webhooks_create,
        server_scoped=True,
        configure=lambda p: (
            p.add_argument("--name", required=True, help="Webhook name."),
            p.add_argument("--type", default="Discord", help="Provider (Discord, Slack, Mattermost, Teams, ...)."),
            url_args(p),
            p.add_argument("--trigger", action="append", required=True, metavar="EVENT",
                           help="Trigger event id (repeatable), e.g. start_server, backup_server."),
            p.add_argument("--bot-name", default="Mallard", help="Bot display name."),
            p.add_argument("--color", default="#005cd1", help="Hex color like #10b981."),
            p.add_argument("--body", default="", help="Optional body template."),
            p.add_argument("--disabled", action="store_true", help="Create disabled."),
        ),
        mutating=True,
        output_schema=object_schema({"id": {"type": "integer"}, "url_configured": {"type": "boolean"}}),
        notes="The webhook URL is write-only and is redacted from dry-run plans, output, and errors.",
    ))
    registry.add(CommandSpec(
        name="webhooks.update",
        summary="Update webhook fields (optionally replace the write-only URL from stdin/env)",
        handler=cmd_webhooks_update,
        server_scoped=True,
        configure=lambda p: (
            p.add_argument("id", metavar="WEBHOOK_ID", help="Webhook id."),
            p.add_argument("--name", default=None),
            p.add_argument("--type", default=None),
            url_args(p),
            p.add_argument("--trigger", action="append", default=None, metavar="EVENT", help="Replacement trigger list (repeatable)."),
            p.add_argument("--bot-name", default=None),
            p.add_argument("--color", default=None),
            p.add_argument("--body", default=None),
            p.add_argument("--enabled", dest="enabled", action="store_true", default=None),
            p.add_argument("--disabled", dest="enabled", action="store_false", default=None),
        ),
        mutating=True,
        output_schema=object_schema({"id": {"type": "integer"}}),
    ))
    registry.add(CommandSpec(
        name="webhooks.delete",
        summary="Delete a server webhook (strong confirmation; names target and masked URL)",
        handler=cmd_webhooks_delete,
        server_scoped=True,
        configure=lambda p: p.add_argument("id", metavar="WEBHOOK_ID", help="Webhook id."),
        mutating=True,
        destructive=True,
        confirm=True,
        strong_confirm=True,
        output_schema=object_schema({"deleted": {"type": "integer"}}),
    ))
    registry.add(CommandSpec(
        name="webhooks.toggle",
        summary="Toggle a webhook enabled state",
        handler=cmd_webhooks_toggle,
        server_scoped=True,
        configure=lambda p: (
            p.add_argument("id", metavar="WEBHOOK_ID", help="Webhook id."),
            p.add_argument("--on", dest="enabled", action="store_true", default=None, help="Enable."),
            p.add_argument("--off", dest="enabled", action="store_false", default=None, help="Disable."),
        ),
        mutating=True,
        output_schema=object_schema({"id": {"type": "integer"}, "enabled": {"type": "boolean"}}),
    ))
