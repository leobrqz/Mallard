"""CLI profiles and configuration.

Credentials are stored in a per-user config file with restrictive permissions
or supplied through environment variables / a credential helper. They are never
accepted as general command arguments or printed.
"""

from __future__ import annotations

import copy
import json
import os
import shlex
import stat
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from .exit_codes import ConfigError, UsageError

CONFIG_VERSION = 1
DEFAULT_PROFILE = "default"
DEFAULT_TIMEOUT = 30.0


def config_path() -> Path:
    override = os.environ.get("MALLARD_CONFIG")
    if override:
        return Path(override).expanduser()
    if os.name == "nt":
        appdata = os.environ.get("APPDATA")
        if appdata:
            return Path(appdata) / "Mallard" / "cli.json"
        return Path.home() / "AppData" / "Roaming" / "Mallard" / "cli.json"
    xdg = os.environ.get("XDG_CONFIG_HOME")
    if xdg:
        return Path(xdg) / "mallard" / "cli.json"
    return Path.home() / ".config" / "mallard" / "cli.json"


def default_config() -> dict[str, Any]:
    return {
        "version": CONFIG_VERSION,
        "active_profile": DEFAULT_PROFILE,
        "profiles": {
            DEFAULT_PROFILE: {
                "url": None,
                "tls_verify": True,
                "timeout": DEFAULT_TIMEOUT,
                "token": None,
                "credential_helper": None,
                "server_id": None,
            }
        },
    }


def normalize_url(url: str) -> str:
    text = str(url or "").strip().rstrip("/")
    if not text:
        raise UsageError("Panel URL cannot be empty")
    if "://" not in text:
        raise UsageError(
            "Panel URL must start with https:// or http://",
            hint=f"Example: https://127.0.0.1:8443 (got {text!r})",
        )
    scheme = text.split("://", 1)[0].lower()
    if scheme not in ("http", "https"):
        raise UsageError("Panel URL must use https:// or http://")
    return text


def _new_profile() -> dict[str, Any]:
    return {
        "url": None,
        "tls_verify": True,
        "timeout": DEFAULT_TIMEOUT,
        "token": None,
        "credential_helper": None,
        "server_id": None,
    }


def _normalize_profile(raw: Any) -> dict[str, Any]:
    profile = _new_profile()
    if isinstance(raw, dict):
        if raw.get("url"):
            profile["url"] = str(raw["url"]).strip().rstrip("/")
        if "tls_verify" in raw and isinstance(raw["tls_verify"], bool):
            profile["tls_verify"] = raw["tls_verify"]
        try:
            timeout = float(raw.get("timeout", DEFAULT_TIMEOUT))
            if timeout > 0:
                profile["timeout"] = timeout
        except (TypeError, ValueError):
            pass
        if raw.get("token"):
            profile["token"] = str(raw["token"])
        if raw.get("credential_helper"):
            profile["credential_helper"] = str(raw["credential_helper"])
        if raw.get("server_id"):
            profile["server_id"] = str(raw["server_id"])
    return profile


class ConfigStore:
    def __init__(self, path: Optional[Path] = None):
        self.path = Path(path) if path else config_path()
        self.data: dict[str, Any] = self._load()

    def _load(self) -> dict[str, Any]:
        if not self.path.exists():
            return default_config()
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ConfigError(
                f"Could not read CLI config at {self.path}: {exc}",
                hint="Fix or remove the file, or point MALLARD_CONFIG at another path.",
            ) from exc
        if not isinstance(raw, dict):
            raise ConfigError(f"CLI config at {self.path} must be a JSON object")
        data = default_config()
        if isinstance(raw.get("version"), int):
            data["version"] = raw["version"]
        if isinstance(raw.get("active_profile"), str) and raw["active_profile"]:
            data["active_profile"] = raw["active_profile"]
        profiles = raw.get("profiles")
        if isinstance(profiles, dict) and profiles:
            data["profiles"] = {
                str(name): _normalize_profile(value) for name, value in profiles.items()
            }
        if data["active_profile"] not in data["profiles"]:
            data["active_profile"] = next(iter(data["profiles"]))
        return data

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".tmp")
        payload = json.dumps(self.data, indent=2, sort_keys=True)
        ensure_private = True
        if self.path.exists():
            try:
                ensure_private = bool(self.path.stat().st_mode & (stat.S_IRWXG | stat.S_IRWXO)) is False
            except OSError:
                ensure_private = True
        tmp.write_text(payload, encoding="utf-8")
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, self.path)
        if ensure_private:
            try:
                os.chmod(self.path, 0o600)
            except OSError:
                pass
        try:
            os.chmod(self.path.parent, 0o700)
        except OSError:
            pass

    def profile_names(self) -> list[str]:
        return sorted(self.data["profiles"].keys())

    def has_profile(self, name: str) -> bool:
        return name in self.data["profiles"]

    def create_profile(self, name: str, *, url: Optional[str] = None, **kwargs: Any) -> dict[str, Any]:
        if not name or any(ch.isspace() for ch in name) or "/" in name or "\\" in name:
            raise UsageError("Profile names must be non-empty without spaces or path separators")
        if name in self.data["profiles"]:
            raise ConfigError(
                f"Profile {name!r} already exists",
                hint="Use `mallard config profile set` to update it.",
            )
        profile = _new_profile()
        if url:
            profile["url"] = normalize_url(url)
        self._apply_fields(profile, kwargs)
        self.data["profiles"][name] = profile
        return profile

    def update_profile(self, name: str, *, url: Optional[str] = None, **kwargs: Any) -> dict[str, Any]:
        if name not in self.data["profiles"]:
            raise ConfigError(
                f"Profile {name!r} does not exist",
                hint=f"Available profiles: {', '.join(self.profile_names())}",
            )
        profile = self.data["profiles"][name]
        if url is not None:
            profile["url"] = normalize_url(url)
        self._apply_fields(profile, kwargs)
        return profile

    @staticmethod
    def _apply_fields(profile: dict[str, Any], fields: dict[str, Any]) -> None:
        for key, value in fields.items():
            if value is None:
                continue
            if key == "tls_verify":
                profile["tls_verify"] = bool(value)
            elif key == "timeout":
                try:
                    parsed = float(value)
                except (TypeError, ValueError) as exc:
                    raise UsageError("Timeout must be a positive number of seconds") from exc
                if parsed <= 0:
                    raise UsageError("Timeout must be a positive number of seconds")
                profile["timeout"] = parsed
            elif key == "token":
                profile["token"] = str(value).strip() or None
            elif key == "clear_token" and value:
                profile["token"] = None
            elif key == "credential_helper":
                profile["credential_helper"] = str(value).strip() or None
            elif key == "clear_credential_helper" and value:
                profile["credential_helper"] = None
            elif key == "server_id":
                profile["server_id"] = str(value).strip() or None
            elif key == "clear_server_id" and value:
                profile["server_id"] = None

    def delete_profile(self, name: str) -> None:
        if name not in self.data["profiles"]:
            raise ConfigError(f"Profile {name!r} does not exist")
        if len(self.data["profiles"]) <= 1:
            raise ConfigError("Cannot delete the last CLI profile")
        if name == self.data["active_profile"]:
            raise ConfigError(
                f"Profile {name!r} is active; switch to another profile before deleting it",
                hint="Use `mallard config profile use <name>` first.",
            )
        del self.data["profiles"][name]

    def set_active(self, name: str) -> None:
        if name not in self.data["profiles"]:
            raise ConfigError(
                f"Profile {name!r} does not exist",
                hint=f"Available profiles: {', '.join(self.profile_names())}",
            )
        self.data["active_profile"] = name


@dataclass
class RuntimeContext:
    """Resolved connection settings for one CLI invocation."""

    profile_name: str
    url: Optional[str]
    tls_verify: bool
    timeout: float
    token: Optional[str]
    token_source: Optional[str]
    credential_helper: Optional[str]
    server_id: Optional[str]
    store: ConfigStore
    config_file: Path
    # CLI flags
    output_format: str = "plain"
    json_mode: bool = False
    jsonl_mode: bool = False
    quiet: bool = False
    yes: bool = False
    dry_run: bool = False
    no_input: bool = False
    explicit_server: Optional[str] = None

    @staticmethod
    def resolve(store: ConfigStore, flags: Any) -> "RuntimeContext":
        explicit_profile = getattr(flags, "profile", None)
        env_profile = os.environ.get("MALLARD_PROFILE")
        profile_name = explicit_profile or env_profile or store.data.get("active_profile") or DEFAULT_PROFILE
        if profile_name not in store.data["profiles"]:
            raise ConfigError(
                f"CLI profile {profile_name!r} does not exist",
                hint=f"Available profiles: {', '.join(store.profile_names())}",
            )
        profile = store.data["profiles"][profile_name]

        url = os.environ.get("MALLARD_URL") or profile.get("url")
        if url:
            url = normalize_url(url)

        tls_verify = profile.get("tls_verify", True)
        env_tls = os.environ.get("MALLARD_TLS_VERIFY")
        if env_tls is not None:
            tls_verify = env_tls.strip().lower() not in ("0", "false", "no", "off")
        if getattr(flags, "insecure", False):
            tls_verify = False
        if getattr(flags, "tls_verify", None) is not None:
            tls_verify = bool(flags.tls_verify)

        timeout = float(profile.get("timeout", DEFAULT_TIMEOUT))
        env_timeout = os.environ.get("MALLARD_TIMEOUT")
        if env_timeout:
            try:
                timeout = float(env_timeout)
            except ValueError:
                pass
        if getattr(flags, "timeout", None) is not None:
            timeout = float(flags.timeout)
        if timeout <= 0:
            raise UsageError("Timeout must be a positive number of seconds")

        token = os.environ.get("MALLARD_TOKEN")
        token_source = "env:MALLARD_TOKEN" if token else None
        helper = profile.get("credential_helper")
        if not token and helper:
            try:
                token = run_credential_helper(helper, timeout=min(timeout, 15.0))
                token_source = "credential_helper"
            except ConfigError:
                raise
        if not token and profile.get("token"):
            token = str(profile["token"])
            token_source = "profile"
        if token:
            token = token.strip()

        server_id = (
            getattr(flags, "server", None)
            or os.environ.get("MALLARD_SERVER")
            or profile.get("server_id")
        )

        # Output format resolution
        json_flag = bool(getattr(flags, "json", False))
        jsonl_flag = bool(getattr(flags, "jsonl", False))
        fmt = getattr(flags, "format", None)
        if fmt:
            fmt = str(fmt).lower()
            if fmt not in ("json", "jsonl", "table", "plain"):
                raise UsageError("--format must be one of: json, jsonl, table, plain")
        if json_flag and jsonl_flag:
            raise UsageError("--json and --jsonl cannot be used together")
        if fmt in ("json", "jsonl") and (json_flag or jsonl_flag):
            if (fmt == "json" and jsonl_flag) or (fmt == "jsonl" and json_flag):
                raise UsageError("Conflicting output format flags")
        if jsonl_flag or fmt == "jsonl":
            output_format = "jsonl"
        elif json_flag or fmt == "json":
            output_format = "json"
        elif fmt:
            output_format = fmt
        else:
            output_format = "table" if sys.stdout.isatty() else "plain"

        return RuntimeContext(
            profile_name=profile_name,
            url=url,
            tls_verify=tls_verify,
            timeout=timeout,
            token=token,
            token_source=token_source,
            credential_helper=helper,
            server_id=profile.get("server_id"),
            store=store,
            config_file=store.path,
            output_format=output_format,
            json_mode=output_format == "json",
            jsonl_mode=output_format == "jsonl",
            quiet=bool(getattr(flags, "quiet", False)),
            yes=bool(getattr(flags, "yes", False)),
            dry_run=bool(getattr(flags, "dry_run", False)),
            no_input=bool(getattr(flags, "no_input", False)),
            explicit_server=getattr(flags, "server", None) or os.environ.get("MALLARD_SERVER"),
        )


def run_credential_helper(command: str, timeout: float = 15.0) -> str:
    """Run an operator-configured credential helper and capture the token."""
    if not command or not command.strip():
        raise ConfigError("Credential helper command is empty")
    try:
        args = shlex.split(command, posix=os.name != "nt")
        if os.name == "nt":
            # shlex posix=False keeps surrounding quotes; strip them cleanly.
            args = [a.strip('"').strip("'") for a in args]
        proc = subprocess.run(
            args,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise ConfigError(
            f"Credential helper timed out after {timeout:g}s",
            code="CREDENTIAL_HELPER_TIMEOUT",
        ) from exc
    except OSError as exc:
        raise ConfigError(
            f"Could not run credential helper: {exc}",
            code="CREDENTIAL_HELPER_FAILED",
        ) from exc
    if proc.returncode != 0:
        raise ConfigError(
            f"Credential helper exited with status {proc.returncode}",
            code="CREDENTIAL_HELPER_FAILED",
            hint="The helper's stdout/stderr is intentionally not printed to avoid leaking secrets.",
        )
    token = proc.stdout.strip().splitlines()[0].strip() if proc.stdout.strip() else ""
    if not token:
        raise ConfigError(
            "Credential helper returned no token",
            code="CREDENTIAL_HELPER_EMPTY",
        )
    return token


def public_profile_view(name: str, profile: dict[str, Any]) -> dict[str, Any]:
    view = copy.deepcopy(profile)
    configured = bool(view.get("token"))
    view["token"] = "[REDACTED]" if configured else None
    view["token_configured"] = configured
    if view.get("credential_helper"):
        view["credential_helper_configured"] = True
    return view


def public_config_view(store: ConfigStore) -> dict[str, Any]:
    return {
        "config_path": str(store.path),
        "version": store.data.get("version", CONFIG_VERSION),
        "active_profile": store.data.get("active_profile"),
        "profiles": {
            name: public_profile_view(name, profile)
            for name, profile in sorted(store.data["profiles"].items())
        },
        "environment": {
            "MALLARD_PROFILE": bool(os.environ.get("MALLARD_PROFILE")),
            "MALLARD_URL": bool(os.environ.get("MALLARD_URL")),
            "MALLARD_TOKEN": bool(os.environ.get("MALLARD_TOKEN")),
            "MALLARD_SERVER": bool(os.environ.get("MALLARD_SERVER")),
        },
    }
