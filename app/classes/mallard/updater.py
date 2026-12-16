"""Signed, verified self-updates for the Mallard Windows portable app.

The app checks the latest stable release of ``leobrqz/Mallard`` on GitHub in
the background and exposes update status/actions through the authenticated
superuser API. Installing an update never happens silently: the user must
press **Update to vX.Y.Z and restart** in Settings -> Updates.

Security model
--------------
* Only non-draft, non-prerelease stable releases tagged ``vX.Y.Z-mallard``
  from this repository are accepted. Download URLs are constructed from the
  repository/tag/asset names and every redirect must stay on HTTPS GitHub
  hosts.
* ``update-manifest.json`` (schema 1) is authenticated by a detached base64
  Ed25519 signature in ``update-manifest.sig``. The public key is embedded
  below; the private release key is kept offline outside the repository.
* The ZIP's byte size and SHA-256 digest must match the signed manifest before
  extraction. Extraction rejects encrypted entries, symlinks, absolute paths,
  backslashes, ``..``, case-colliding/duplicate names, oversized archives and
  anything outside the known portable application layout. Runtime profile
  data (``app/config/config.json``, databases, certificates, generated
  credentials) is never included in or replaced by the update package.
* Downgrades and same-version reinstalls are refused. The running backend
  launches a copied update helper (same frozen executable in
  ``--apply-update`` mode), exits, and the helper swaps only application files
  with a rollback backup, relaunches Mallard and verifies the new version via
  ``/api/v2/``. If the new version fails to start, the helper restores the
  previous files and relaunches it.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import http.client
import json
import os
import re
import shutil
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urljoin, urlsplit

PRODUCT = "mallard"
REPO = "leobrqz/Mallard"
PLATFORM = "windows-x64"
CHANNEL = "stable"
GITHUB_API_URL = "https://api.github.com"
LATEST_RELEASE_API = f"{GITHUB_API_URL}/repos/{REPO}/releases/latest"
RELEASES_URL = f"https://github.com/{REPO}/releases"
LATEST_RELEASE_URL = f"{RELEASES_URL}/latest"
MANIFEST_ASSET = "update-manifest.json"
SIGNATURE_ASSET = "update-manifest.sig"
MANIFEST_SCHEMA = 1
DEFAULT_APP_VERSION = "4.12.0"

# Ed25519 public key (raw 32 bytes, base64) paired with the offline release key
# stored outside this repository (~/.config/mallard/release-signing-key.pem).
PUBLIC_KEY_B64 = "dL62egQps3UsWs2s6CgcM9M9T5lmTKfQqTSFKqU0KOg="

ALLOWED_HOSTS = frozenset(
    {
        "api.github.com",
        "github.com",
        "objects.githubusercontent.com",
        "release-assets.githubusercontent.com",
        "github-releases.githubusercontent.com",
    }
)
MAX_MANIFEST_BYTES = 64 * 1024
MAX_SIGNATURE_BYTES = 2 * 1024
MAX_API_BYTES = 1024 * 1024
MAX_ARCHIVE_BYTES = 200_000_000
MAX_SINGLE_ENTRY_BYTES = 120_000_000
MAX_EXTRACTED_BYTES = 300_000_000
MAX_ENTRIES = 5000
CHECK_INTERVAL_SECONDS = 6 * 3600
REDIRECT_STATUSES = {301, 302, 303, 307, 308}
SEMVER_RE = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")
TAG_RE = re.compile(r"^v((?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*))-mallard$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")

SAFE_CONFIG_FILES = frozenset(
    {
        "default.json.example",
        "logging.json",
        "motd_format.json",
        "version.json",
    }
)
ALLOWED_ROOT_FILES = frozenset(
    {
        "Mallard.exe",
        "cli/mallard.exe",
        "mallard-tray.exe",
        "LICENSE",
        "NOTICE.md",
        "README.md",
        "CHANGELOG.md",
        "MALLARD.md",
        "PORTABLE-README.txt",
        "RELEASE-MANIFEST.json",
        "docs/mallard/PROVENANCE.md",
        "docs/mallard/THIRD-PARTY-NOTICES.md",
        "docs/mallard/UPSTREAM_README.md",
    }
)
SWAP_DIRS = (
    "app/frontend/static/mallard",
    "app/migrations",
    "app/translations",
)
REQUIRED_FILES = (
    "Mallard.exe",
    "cli/mallard.exe",
    "mallard-tray.exe",
    "LICENSE",
    "app/config/version.json",
    "app/frontend/static/mallard/index.html",
)
REQUIRED_EXECUTABLES = ("Mallard.exe", "cli/mallard.exe", "mallard-tray.exe")


class UpdateError(Exception):
    """A user-presentable update failure."""


@dataclass
class UpdateCandidate:
    version: str
    tag: str
    asset: str
    sha256: str
    size: int
    release_url: str
    published_at: str
    manifest_bytes: bytes
    signature_bytes: bytes


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def normalize_version(value: Any) -> str:
    text = str(value or "").strip()
    return text[1:] if text[:1] in {"v", "V"} else text


def parse_semver(value: Any) -> tuple[int, int, int]:
    normalized = normalize_version(value)
    if not SEMVER_RE.fullmatch(normalized):
        raise UpdateError(
            f"Unsupported version '{value}'. Stable versions use MAJOR.MINOR.PATCH."
        )
    major, minor, patch = (int(part) for part in normalized.split("."))
    return major, minor, patch


def is_newer_version(candidate: str, current: str) -> bool:
    return parse_semver(candidate) > parse_semver(current)


def expected_tag(version: str) -> str:
    return f"v{normalize_version(version)}-mallard"


def expected_asset(version: str) -> str:
    return f"Mallard-{normalize_version(version)}-portable-win64.zip"


def portable_install_root() -> Path | None:
    """Return the install folder for the frozen Windows portable exe."""
    if sys.platform != "win32" or not getattr(sys, "frozen", False):
        return None
    return Path(sys.executable).resolve().parent


def portable_mode() -> bool:
    return portable_install_root() is not None


def version_file_path() -> Path:
    root = portable_install_root()
    if root is not None:
        return root / "app" / "config" / "version.json"
    return Path(__file__).resolve().parents[3] / "app" / "config" / "version.json"


def read_version_file(path: Path) -> str:
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
        if isinstance(payload, dict):
            major = int(payload["major"])
            minor = int(payload["minor"])
            sub = int(payload["sub"])
            return f"{major}.{minor}.{sub}"
    except (OSError, ValueError, TypeError, KeyError):
        pass
    return ""


def get_current_version() -> str:
    version = read_version_file(version_file_path())
    return normalize_version(version) if version else DEFAULT_APP_VERSION


def verify_manifest_signature(
    manifest_bytes: bytes,
    signature_bytes: bytes,
    public_key_b64: str = PUBLIC_KEY_B64,
) -> None:
    if not manifest_bytes or len(manifest_bytes) > MAX_MANIFEST_BYTES:
        raise UpdateError("The update manifest has an invalid size.")
    if not signature_bytes or len(signature_bytes) > MAX_SIGNATURE_BYTES:
        raise UpdateError("The update manifest signature has an invalid size.")
    # Lazy import: cryptography's native extension is only loaded when update
    # metadata is actually checked or installed.
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    try:
        key = Ed25519PublicKey.from_public_bytes(
            base64.b64decode(public_key_b64, validate=True)
        )
        signature = base64.b64decode(signature_bytes.strip(), validate=True)
        key.verify(signature, manifest_bytes)
    except (ValueError, binascii.Error, InvalidSignature) as error:
        raise UpdateError("The update manifest signature is invalid.") from error


def validate_manifest(
    manifest_bytes: bytes,
    signature_bytes: bytes,
    *,
    public_key_b64: str = PUBLIC_KEY_B64,
    expected_release_tag: str | None = None,
) -> dict[str, Any]:
    verify_manifest_signature(manifest_bytes, signature_bytes, public_key_b64)
    try:
        manifest = json.loads(manifest_bytes.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as error:
        raise UpdateError("The update manifest is not valid JSON.") from error
    if not isinstance(manifest, dict):
        raise UpdateError("The update manifest must be a JSON object.")
    if manifest.get("schema") != MANIFEST_SCHEMA:
        raise UpdateError("Unsupported update manifest schema.")
    if manifest.get("product") != PRODUCT or manifest.get("channel") != CHANNEL:
        raise UpdateError("The update manifest is for a different product or channel.")
    if manifest.get("platform") != PLATFORM:
        raise UpdateError("The update package is not for Windows x64.")
    version_text = normalize_version(manifest.get("version"))
    parse_semver(version_text)
    tag = manifest.get("tag")
    if tag != expected_tag(version_text):
        raise UpdateError("The update manifest version and tag do not match.")
    if expected_release_tag is not None and tag != expected_release_tag:
        raise UpdateError(
            "The update manifest does not match the published release tag."
        )
    asset = manifest.get("asset")
    if asset != expected_asset(version_text):
        raise UpdateError("The update package name does not match this version.")
    sha256 = manifest.get("sha256")
    if not isinstance(sha256, str) or not SHA256_RE.fullmatch(sha256):
        raise UpdateError("The update manifest has an invalid SHA-256 digest.")
    size = manifest.get("size")
    if (
        not isinstance(size, int)
        or isinstance(size, bool)
        or size <= 0
        or size > MAX_ARCHIVE_BYTES
    ):
        raise UpdateError("The update manifest has an invalid package size.")
    release_url = manifest.get("release_url")
    if release_url != f"{RELEASES_URL}/tag/{tag}":
        raise UpdateError("The update manifest points to an unexpected release URL.")
    published_at = manifest.get("published_at", "")
    if not isinstance(published_at, str) or len(published_at) > 64:
        raise UpdateError("The update manifest has an invalid publication date.")
    return {
        "schema": MANIFEST_SCHEMA,
        "product": PRODUCT,
        "channel": CHANNEL,
        "version": version_text,
        "tag": tag,
        "platform": PLATFORM,
        "asset": asset,
        "sha256": sha256,
        "size": size,
        "release_url": release_url,
        "published_at": published_at,
    }


def _validate_https_url(url: str) -> None:
    try:
        parsed = urlsplit(url)
        port = parsed.port
    except ValueError as error:
        raise UpdateError("The update server returned an invalid URL.") from error
    host = (parsed.hostname or "").lower()
    if (
        parsed.scheme.lower() != "https"
        or host not in ALLOWED_HOSTS
        or parsed.username is not None
        or parsed.password is not None
        or port not in (None, 443)
        or not parsed.path.startswith("/")
    ):
        raise UpdateError("Refusing update traffic outside GitHub HTTPS hosts.")


def _github_asset_url(tag: str, asset: str) -> str:
    if not re.fullmatch(r"v[0-9A-Za-z.-]+", tag) or not re.fullmatch(
        r"[A-Za-z0-9][A-Za-z0-9._-]{0,180}", asset
    ):
        raise UpdateError("Invalid release asset name.")
    return f"https://github.com/{REPO}/releases/download/{tag}/{asset}"


def _header(response: Any, name: str) -> str:
    headers = getattr(response, "headers", {}) or {}
    for key, value in headers.items():
        if str(key).lower() == name.lower():
            return str(value)
    return ""


def _close_response(response: Any) -> None:
    closer = getattr(response, "close", None)
    if callable(closer):
        try:
            closer()
        except Exception:
            pass


def _read_response_limited(response: Any, max_bytes: int) -> bytes:
    content = bytearray()
    iterator = getattr(response, "iter_content", None)
    if callable(iterator):
        for chunk in iterator(chunk_size=65536):
            if not chunk:
                continue
            content.extend(chunk)
            if len(content) > max_bytes:
                raise UpdateError("The update response was larger than expected.")
        return bytes(content)
    raw = getattr(response, "content", b"") or b""
    if len(raw) > max_bytes:
        raise UpdateError("The update response was larger than expected.")
    return bytes(raw)


def _request_small(
    session: Any,
    url: str,
    *,
    max_bytes: int,
    headers: dict[str, str],
) -> bytes:
    current = url
    for _ in range(6):
        _validate_https_url(current)
        try:
            response = session.get(
                current,
                headers=headers,
                timeout=(10, 20),
                allow_redirects=False,
                stream=True,
            )
        except UpdateError:
            raise
        except Exception as error:
            raise UpdateError(
                "Could not reach GitHub. Check your internet connection and try again."
            ) from error
        try:
            status = int(getattr(response, "status_code", 0))
            if status in REDIRECT_STATUSES:
                location = _header(response, "location")
                if not location:
                    raise UpdateError("The update server returned an invalid redirect.")
                current = urljoin(current, location)
                continue
            if status == 404:
                raise UpdateError("No stable update is available yet.")
            if status in (403, 429):
                raise UpdateError(
                    "GitHub limited update checks right now. Try again later."
                )
            if status != 200:
                raise UpdateError(
                    f"GitHub returned HTTP {status} while checking for updates."
                )
            return _read_response_limited(response, max_bytes)
        finally:
            _close_response(response)
    raise UpdateError("Too many redirects while contacting GitHub.")


def _find_asset(release: dict[str, Any], name: str) -> dict[str, Any]:
    assets = release.get("assets")
    if not isinstance(assets, list):
        raise UpdateError("The GitHub release has no assets.")
    matches = [
        item
        for item in assets
        if isinstance(item, dict) and item.get("name") == name
    ]
    if len(matches) != 1:
        raise UpdateError(f"The GitHub release is missing the {name} asset.")
    asset = matches[0]
    if asset.get("state") not in {"uploaded", "open"}:
        raise UpdateError(f"The {name} asset is not ready for download.")
    return asset


def resolve_latest_update(
    session: Any,
    current_version: str,
    *,
    public_key_b64: str = PUBLIC_KEY_B64,
    api_url: str = LATEST_RELEASE_API,
) -> UpdateCandidate | None:
    """Return a verified candidate newer than ``current_version`` or ``None``."""
    api_headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": f"Mallard-Updater/{normalize_version(current_version)}",
    }
    try:
        raw_release = _request_small(
            session, api_url, max_bytes=MAX_API_BYTES, headers=api_headers
        )
    except UpdateError as error:
        if str(error) == "No stable update is available yet.":
            return None
        raise
    try:
        release = json.loads(raw_release.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as error:
        raise UpdateError("GitHub returned an unreadable release description.") from error
    if not isinstance(release, dict):
        raise UpdateError("GitHub returned an unexpected release description.")
    if release.get("draft") is not False or release.get("prerelease") is not False:
        raise UpdateError("Only stable releases can be installed.")
    tag = release.get("tag_name")
    if not isinstance(tag, str):
        raise UpdateError("The latest release is not a stable version.")
    tag_match = TAG_RE.fullmatch(tag)
    if not tag_match:
        raise UpdateError("The latest release is not a stable Mallard version.")
    version = tag_match.group(1)
    expected_release_url = f"{RELEASES_URL}/tag/{tag}"
    if release.get("html_url") != expected_release_url:
        raise UpdateError("The GitHub release points to an unexpected URL.")
    api_release_url = release.get("url")
    if api_release_url is not None:
        if not isinstance(api_release_url, str) or not api_release_url.startswith(
            f"{GITHUB_API_URL}/repos/{REPO}/releases/"
        ):
            raise UpdateError("The GitHub release belongs to an unexpected repository.")

    asset_name = expected_asset(version)
    manifest_asset = _find_asset(release, MANIFEST_ASSET)
    signature_asset = _find_asset(release, SIGNATURE_ASSET)
    payload_asset = _find_asset(release, asset_name)
    for item, name in (
        (manifest_asset, MANIFEST_ASSET),
        (signature_asset, SIGNATURE_ASSET),
        (payload_asset, asset_name),
    ):
        if item.get("browser_download_url") != _github_asset_url(tag, name):
            raise UpdateError("The GitHub release asset URLs are not from this repository.")

    download_headers = {
        "User-Agent": api_headers["User-Agent"],
        "Accept": "application/octet-stream",
    }
    manifest_bytes = _request_small(
        session,
        _github_asset_url(tag, MANIFEST_ASSET),
        max_bytes=MAX_MANIFEST_BYTES,
        headers=download_headers,
    )
    signature_bytes = _request_small(
        session,
        _github_asset_url(tag, SIGNATURE_ASSET),
        max_bytes=MAX_SIGNATURE_BYTES,
        headers=download_headers,
    )
    manifest = validate_manifest(
        manifest_bytes,
        signature_bytes,
        public_key_b64=public_key_b64,
        expected_release_tag=tag,
    )
    reported_size = payload_asset.get("size")
    if (
        isinstance(reported_size, int)
        and not isinstance(reported_size, bool)
        and reported_size != manifest["size"]
    ):
        raise UpdateError("The release package size does not match the signed manifest.")
    digest = payload_asset.get("digest")
    if isinstance(digest, str) and digest.startswith("sha256:"):
        if not hmac.compare_digest(digest[7:].lower(), manifest["sha256"]):
            raise UpdateError("The release package digest does not match the signed manifest.")
    candidate = UpdateCandidate(
        version=manifest["version"],
        tag=manifest["tag"],
        asset=manifest["asset"],
        sha256=manifest["sha256"],
        size=manifest["size"],
        release_url=manifest["release_url"],
        published_at=manifest["published_at"] or str(release.get("published_at") or ""),
        manifest_bytes=manifest_bytes,
        signature_bytes=signature_bytes,
    )
    if not is_newer_version(candidate.version, current_version):
        return None
    return candidate


def check_summary(current_version: str, candidate: UpdateCandidate | None) -> dict[str, Any]:
    if candidate is None:
        return {
            "current_version": normalize_version(current_version),
            "latest_version": normalize_version(current_version),
            "update_available": False,
            "release_url": LATEST_RELEASE_URL,
            "tag": None,
            "asset": None,
            "sha256": None,
            "size": None,
            "published_at": None,
        }
    return {
        "current_version": normalize_version(current_version),
        "latest_version": candidate.version,
        "update_available": True,
        "release_url": candidate.release_url,
        "tag": candidate.tag,
        "asset": candidate.asset,
        "sha256": candidate.sha256,
        "size": candidate.size,
        "published_at": candidate.published_at or None,
    }


def _download_package(
    session: Any,
    url: str,
    destination: Path,
    *,
    expected_size: int,
    expected_sha256: str,
    progress: Callable[[int, int], None] | None = None,
) -> None:
    current = url
    headers = {"User-Agent": "Mallard-Updater", "Accept": "application/octet-stream"}
    for _ in range(6):
        _validate_https_url(current)
        try:
            response = session.get(
                current,
                headers=headers,
                timeout=(10, 30),
                allow_redirects=False,
                stream=True,
            )
        except UpdateError:
            raise
        except Exception as error:
            raise UpdateError(
                "The update download was interrupted. Check your connection and try again."
            ) from error
        try:
            status = int(getattr(response, "status_code", 0))
            if status in REDIRECT_STATUSES:
                location = _header(response, "location")
                if not location:
                    raise UpdateError("The download server returned an invalid redirect.")
                current = urljoin(current, location)
                continue
            if status != 200:
                raise UpdateError(f"The update download failed (HTTP {status}).")
            total = 0
            digest = hashlib.sha256()
            with destination.open("wb") as handle:
                iterator = getattr(response, "iter_content", None)
                if not callable(iterator):
                    raise UpdateError("The download server returned an unreadable response.")
                for chunk in iterator(chunk_size=1024 * 1024):
                    if not chunk:
                        continue
                    total += len(chunk)
                    if total > expected_size or total > MAX_ARCHIVE_BYTES:
                        raise UpdateError(
                            "The downloaded update is larger than the signed manifest declares."
                        )
                    handle.write(chunk)
                    digest.update(chunk)
                    if progress is not None:
                        progress(total, expected_size)
            if total != expected_size:
                raise UpdateError(
                    "The downloaded update size does not match the signed manifest."
                )
            if not hmac.compare_digest(digest.hexdigest(), expected_sha256):
                raise UpdateError(
                    "The downloaded update failed integrity verification (SHA-256 mismatch)."
                )
            return
        finally:
            _close_response(response)
    raise UpdateError("Too many redirects while downloading the update.")


def _is_allowed_archive_path(rel: str) -> bool:
    if rel in ALLOWED_ROOT_FILES:
        return True
    parts = rel.split("/")
    if len(parts) == 3 and parts[0] == "app" and parts[1] == "config":
        return parts[2] in SAFE_CONFIG_FILES
    if rel.startswith("app/frontend/static/mallard/"):
        return len(rel) > len("app/frontend/static/mallard/")
    if rel.startswith("app/translations/"):
        return (
            parts[0] == "app"
            and len(parts) >= 3
            and parts[-1].lower().endswith(".json")
        )
    if rel.startswith("app/migrations/"):
        return (
            len(parts) >= 3
            and rel.endswith(".py")
            and "status" not in parts
            and "__pycache__" not in parts
        )
    return False


def _validate_and_extract_archive(
    archive_path: Path, destination: Path, manifest: dict[str, Any]
) -> None:
    try:
        archive = zipfile.ZipFile(archive_path)
    except (OSError, zipfile.BadZipFile) as error:
        raise UpdateError("The update package is not a valid ZIP archive.") from error
    with archive:
        infos = archive.infolist()
        if not infos:
            raise UpdateError("The update package is empty.")
        if len(infos) > MAX_ENTRIES:
            raise UpdateError("The update package contains too many files.")
        seen: set[str] = set()
        planned: list[tuple[zipfile.ZipInfo, str]] = []
        declared_total = 0
        for info in infos:
            # zipfile normalizes separators in .filename on some platforms;
            # validate the raw name stored in the ZIP header instead.
            name = getattr(info, "orig_filename", None) or info.filename
            if not name or "\x00" in name or "\\" in name:
                raise UpdateError("The update package contains an unsafe path.")
            if name.startswith("/") or re.match(r"^[A-Za-z]:", name):
                raise UpdateError("The update package contains an absolute path.")
            if info.flag_bits & 0x1:
                raise UpdateError("Encrypted update entries are not allowed.")
            mode = (info.external_attr >> 16) & 0o170000
            if mode == 0o120000:
                raise UpdateError("Symbolic links are not allowed in update packages.")
            if name.endswith("/") or info.is_dir():
                raise UpdateError("The update package must contain only file entries.")
            parts = name.split("/")
            if any(part in {"", ".", ".."} for part in parts):
                raise UpdateError("The update package contains an unsafe path.")
            if not _is_allowed_archive_path(name):
                raise UpdateError("The update package has an unexpected layout.")
            folded = name.casefold()
            if folded in seen:
                raise UpdateError("The update package contains duplicate entries.")
            seen.add(folded)
            if info.file_size < 0 or info.file_size > MAX_SINGLE_ENTRY_BYTES:
                raise UpdateError("The update package contains an oversized file.")
            declared_total += info.file_size
            if declared_total > MAX_EXTRACTED_BYTES:
                raise UpdateError("The update package expands beyond the allowed size.")
            planned.append((info, name))

        destination.mkdir(parents=True, exist_ok=False)
        extracted_total = 0
        root_resolved = destination.resolve()
        try:
            for info, relative in planned:
                target = (destination / relative).resolve()
                if target != root_resolved and root_resolved not in target.parents:
                    raise UpdateError("The update package contains an unsafe path.")
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(info, "r") as source, target.open("wb") as output:
                    while True:
                        chunk = source.read(1024 * 1024)
                        if not chunk:
                            break
                        extracted_total += len(chunk)
                        if extracted_total > MAX_EXTRACTED_BYTES or extracted_total > declared_total:
                            raise UpdateError("The update package expands beyond the allowed size.")
                        output.write(chunk)
        except UpdateError:
            shutil.rmtree(destination, ignore_errors=True)
            raise
        except (OSError, zipfile.BadZipFile, RuntimeError) as error:
            shutil.rmtree(destination, ignore_errors=True)
            raise UpdateError("The update package could not be extracted safely.") from error
    _validate_extracted_layout(destination, manifest)


def _validate_extracted_layout(payload: Path, manifest: dict[str, Any]) -> None:
    for rel in REQUIRED_FILES:
        required = payload / rel
        if not required.is_file():
            raise UpdateError(f"The update package is missing the required file {rel}.")
    for rel in REQUIRED_EXECUTABLES:
        executable = payload / rel
        if executable.stat().st_size < 10_000:
            raise UpdateError("The update package contains an invalid executable.")
        with executable.open("rb") as handle:
            if handle.read(2) != b"MZ":
                raise UpdateError("The update package contains an invalid Windows executable.")
    if not (payload / "app" / "frontend" / "static" / "mallard" / "assets").is_dir():
        raise UpdateError("The update package is missing the compiled web interface.")
    migrations = payload / "app" / "migrations"
    if not migrations.is_dir() or not any(migrations.rglob("*.py")):
        raise UpdateError("The update package is missing database migrations.")
    translations = payload / "app" / "translations"
    if not translations.is_dir() or not any(translations.glob("*.json")):
        raise UpdateError("The update package is missing translations.")
    version_file = payload / "app" / "config" / "version.json"
    try:
        version_payload = json.loads(version_file.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise UpdateError("The update package has no valid version metadata.") from error
    if not isinstance(version_payload, dict):
        raise UpdateError("The update package has invalid version metadata.")
    try:
        version = f"{int(version_payload.get('major'))}.{int(version_payload.get('minor'))}.{int(version_payload.get('sub'))}"
    except (TypeError, ValueError) as error:
        raise UpdateError("The update package has invalid version metadata.") from error
    if version != manifest["version"]:
        raise UpdateError("The update package version does not match the signed manifest.")


def stage_verified_archive(
    archive_path: Path,
    manifest_bytes: bytes,
    signature_bytes: bytes,
    updates_dir: Path,
    *,
    public_key_b64: str = PUBLIC_KEY_B64,
    progress: Callable[[str, int], None] | None = None,
) -> tuple[dict[str, Any], Path]:
    """Verify a local archive against the signed manifest and stage its payload."""
    manifest = validate_manifest(
        manifest_bytes, signature_bytes, public_key_b64=public_key_b64
    )
    try:
        archive_size = archive_path.stat().st_size
    except OSError as error:
        raise UpdateError("The downloaded update file is missing.") from error
    if archive_size != manifest["size"]:
        raise UpdateError("The update package size does not match the signed manifest.")
    digest = hashlib.sha256()
    with archive_path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    if not hmac.compare_digest(digest.hexdigest(), manifest["sha256"]):
        raise UpdateError("The update package failed integrity verification (SHA-256 mismatch).")
    return _stage_manifest_archive(archive_path, manifest, updates_dir, progress=progress)


def _stage_manifest_archive(
    archive_path: Path,
    manifest: dict[str, Any],
    updates_dir: Path,
    *,
    progress: Callable[[str, int], None] | None = None,
) -> tuple[dict[str, Any], Path]:
    updates_dir = Path(updates_dir)
    updates_dir.mkdir(parents=True, exist_ok=True)
    version = manifest["version"]
    temporary = Path(tempfile.mkdtemp(prefix=f".stage-{version}-", dir=updates_dir))
    try:
        payload = temporary / "payload"
        _validate_and_extract_archive(archive_path, payload, manifest)
        if progress is not None:
            progress("verifying", 100)
        ready = {
            "version": version,
            "tag": manifest["tag"],
            "asset": manifest["asset"],
            "sha256": manifest["sha256"],
            "size": manifest["size"],
            "staged_at": utc_now(),
        }
        (temporary / "ready.json").write_text(
            json.dumps(ready, indent=2), encoding="utf-8"
        )
        final_stage = updates_dir / version
        if final_stage.exists():
            shutil.rmtree(final_stage)
        os.replace(temporary, final_stage)
        return manifest, final_stage
    except Exception:
        shutil.rmtree(temporary, ignore_errors=True)
        raise


def download_and_stage(
    session: Any,
    current_version: str,
    candidate: UpdateCandidate,
    updates_dir: Path,
    *,
    public_key_b64: str = PUBLIC_KEY_B64,
    progress: Callable[[str, int], None] | None = None,
) -> tuple[dict[str, Any], Path]:
    if not is_newer_version(candidate.version, current_version):
        raise UpdateError(
            "This update would not upgrade the installed version. Downgrades are blocked."
        )
    manifest = validate_manifest(
        candidate.manifest_bytes,
        candidate.signature_bytes,
        public_key_b64=public_key_b64,
        expected_release_tag=candidate.tag,
    )
    if (
        manifest["version"] != candidate.version
        or manifest["sha256"] != candidate.sha256
        or manifest["size"] != candidate.size
    ):
        raise UpdateError(
            "The update metadata changed after verification. Check for updates again."
        )
    updates_dir = Path(updates_dir)
    updates_dir.mkdir(parents=True, exist_ok=True)
    temp_zip = updates_dir / f".download-{candidate.version}-{os.getpid()}.zip.part"
    try:
        if progress is not None:
            progress("downloading", 0)
        _download_package(
            session,
            _github_asset_url(candidate.tag, candidate.asset),
            temp_zip,
            expected_size=candidate.size,
            expected_sha256=candidate.sha256,
            progress=(
                lambda done, total: progress(
                    "downloading", int(done * 55 / max(total, 1))
                )
                if progress is not None
                else None
            ),
        )
        if progress is not None:
            progress("verifying", 55)
        return _stage_manifest_archive(
            temp_zip,
            manifest,
            updates_dir,
            progress=(
                lambda phase, pct: progress(
                    "verifying", 55 + int(pct * 45 / 100)
                )
                if progress is not None
                else None
            ),
        )
    finally:
        try:
            temp_zip.unlink()
        except OSError:
            pass


def _update_dirs(install_root: Path) -> tuple[Path, Path]:
    root = Path(install_root).resolve()
    return root / "app" / "config" / "updates", root / "app" / "config" / "update"


def request_apply(
    manifest: dict[str, Any],
    stage_dir: Path,
    install_root: Path,
    *,
    old_version: str,
    args: list[str] | None = None,
    health_port: int = 8443,
    wait_pid: int | None = None,
) -> Path:
    root = Path(install_root).resolve()
    updates_root = (_update_dirs(root)[0]).resolve()
    stage = Path(stage_dir).resolve()
    if stage.parent != updates_root or stage.name != manifest["version"]:
        raise UpdateError("The staged update is outside the updates folder.")
    if not stage.is_dir():
        raise UpdateError("The staged update is missing.")
    update_dir = _update_dirs(root)[1]
    update_dir.mkdir(parents=True, exist_ok=True)
    request = {
        "schema": 1,
        "version": manifest["version"],
        "tag": manifest["tag"],
        "asset": manifest["asset"],
        "sha256": manifest["sha256"],
        "size": manifest["size"],
        "stage": stage.relative_to(root).as_posix(),
        "old_version": normalize_version(old_version),
        "args": [str(arg) for arg in (args or [])],
        "health_port": int(health_port),
        "wait_pid": int(os.getpid() if wait_pid is None else wait_pid),
        "requested_at": utc_now(),
    }
    destination = update_dir / "apply-request.json"
    temporary = update_dir / f".apply-request-{os.getpid()}.tmp"
    temporary.write_text(json.dumps(request, indent=2), encoding="utf-8")
    os.replace(temporary, destination)
    return destination


def launch_apply_helper(install_root: Path, request_path: Path) -> Path:
    if sys.platform != "win32":
        raise UpdateError("Automatic updates can only be applied on Windows.")
    source = Path(sys.executable).resolve()
    if not getattr(sys, "frozen", False) or not source.is_file():
        raise UpdateError("The update helper is unavailable in this build.")
    root = Path(install_root).resolve()
    update_dir = _update_dirs(root)[1]
    update_dir.mkdir(parents=True, exist_ok=True)
    helper_path = update_dir / f"mallard-update-helper-{int(time.time())}-{os.getpid()}.exe"
    try:
        shutil.copy2(source, helper_path)
    except OSError as error:
        raise UpdateError("Could not prepare the update helper.") from error
    log_path = update_dir / "helper.log"
    log_handle = None
    try:
        log_handle = open(log_path, "ab")
        # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW
        creationflags = 0x00000008 | 0x00000200 | 0x08000000
        subprocess.Popen(
            [str(helper_path), "--apply-update", str(Path(request_path).resolve())],
            cwd=str(root),
            stdin=subprocess.DEVNULL,
            stdout=log_handle,
            stderr=subprocess.STDOUT,
            close_fds=True,
            creationflags=creationflags,
        )
    except OSError as error:
        try:
            helper_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise UpdateError("Could not start the update helper.") from error
    finally:
        if log_handle is not None:
            try:
                log_handle.close()
            except OSError:
                pass
    return helper_path


def _write_helper_file(root: Path, name: str, payload: dict[str, Any]) -> None:
    update_dir = _update_dirs(root)[1]
    update_dir.mkdir(parents=True, exist_ok=True)
    target = update_dir / name
    temporary = update_dir / f".{name}.{os.getpid()}.tmp"
    try:
        temporary.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        os.replace(temporary, target)
    except OSError:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass


def _helper_log(root: Path, message: str) -> None:
    try:
        update_dir = _update_dirs(root)[1]
        update_dir.mkdir(parents=True, exist_ok=True)
        with open(update_dir / "helper-events.log", "a", encoding="utf-8") as handle:
            handle.write(f"[{utc_now()}] {message}\n")
    except OSError:
        pass


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if sys.platform == "win32":
        try:
            import ctypes

            kernel32 = ctypes.windll.kernel32
            handle = kernel32.OpenProcess(0x1000, False, int(pid))
            if not handle:
                return False
            try:
                code = ctypes.c_ulong()
                if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                    return False
                return code.value == 259  # STILL_ACTIVE
            finally:
                kernel32.CloseHandle(handle)
        except Exception:
            return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _retry_move(source: Path, destination: Path, *, attempts: int = 40) -> None:
    last_error: Exception | None = None
    for _ in range(attempts):
        try:
            destination.parent.mkdir(parents=True, exist_ok=True)
            os.replace(source, destination)
            return
        except OSError as error:
            last_error = error
            time.sleep(0.25)
    raise UpdateError(f"Could not replace {destination.name}: {last_error}")


def _health_ok(port: int, expected_version: str | None = None) -> bool:
    context = ssl._create_unverified_context()
    connection = http.client.HTTPSConnection(
        "127.0.0.1", int(port), context=context, timeout=1.5
    )
    try:
        connection.request("GET", "/api/v2/", headers={"Accept": "application/json"})
        response = connection.getresponse()
        body = response.read()
        if response.status != 200:
            return False
        if expected_version is None:
            return True
        payload = json.loads(body.decode("utf-8"))
        version = normalize_version(((payload.get("data") or {}).get("version")) or "")
        return version == normalize_version(expected_version)
    except Exception:
        return False
    finally:
        try:
            connection.close()
        except Exception:
            pass


def _launch_flags(args: list[str]) -> tuple[int, dict[str, Any]]:
    if sys.platform != "win32":
        return 0, {}
    hidden = any(arg in {"--no-browser", "-d", "--daemon"} for arg in args)
    create_new_process_group = 0x00000200
    create_new_console = 0x00000010
    create_no_window = 0x08000000
    if hidden:
        return create_new_process_group | create_no_window, {
            "stdin": subprocess.DEVNULL,
            "stdout": subprocess.DEVNULL,
            "stderr": subprocess.DEVNULL,
        }
    return create_new_process_group | create_new_console, {}


def _launch_app(install_root: Path, args: list[str]) -> subprocess.Popen:
    executable = Path(install_root) / "Mallard.exe"
    if not executable.is_file():
        raise UpdateError("Mallard.exe is missing after the update swap.")
    flags, stdio = _launch_flags(args)
    return subprocess.Popen(
        [str(executable), *args],
        cwd=str(install_root),
        close_fds=True,
        creationflags=flags,
        **stdio,
    )


def _kill_process_tree(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    if sys.platform == "win32":
        try:
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                capture_output=True,
                timeout=30,
            )
        except Exception:
            pass
    else:
        try:
            proc.terminate()
        except Exception:
            pass
    try:
        proc.wait(timeout=15)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


def _validate_payload_tree(payload: Path, manifest: dict[str, Any]) -> None:
    if not payload.is_dir():
        return
    for path in payload.rglob("*"):
        if path.is_symlink():
            raise UpdateError("Symbolic links are not allowed in update payloads.")
        if path.is_file():
            rel = path.relative_to(payload).as_posix()
            if not _is_allowed_archive_path(rel):
                raise UpdateError("The update payload has an unexpected file.")
    _validate_extracted_layout(payload, manifest)


def _apply_update(root: Path, request: dict[str, Any]) -> int:
    def required_str(key: str) -> str:
        value = request.get(key)
        if not isinstance(value, str) or not value:
            raise UpdateError(f"The update request is missing {key}.")
        return value

    version = normalize_version(required_str("version"))
    parse_semver(version)
    expected_request_tag = expected_tag(version)
    if required_str("tag") != expected_request_tag:
        raise UpdateError("The update request tag does not match its version.")
    asset_name = expected_asset(version)
    if required_str("asset") != asset_name:
        raise UpdateError("The update request asset does not match its version.")
    sha256 = required_str("sha256")
    if not SHA256_RE.fullmatch(sha256):
        raise UpdateError("The update request has an invalid SHA-256 digest.")
    size = request.get("size")
    if not isinstance(size, int) or isinstance(size, bool) or size <= 0:
        raise UpdateError("The update request has an invalid package size.")
    old_version = normalize_version(required_str("old_version"))
    if not is_newer_version(version, old_version):
        raise UpdateError("Update rejected: downgrades and same-version reinstalls are blocked.")
    health_port = request.get("health_port")
    if not isinstance(health_port, int) or isinstance(health_port, bool) or not (1 <= health_port <= 65535):
        raise UpdateError("The update request has an invalid health port.")
    wait_pid = request.get("wait_pid", 0)
    if not isinstance(wait_pid, int) or isinstance(wait_pid, bool) or wait_pid < 0:
        raise UpdateError("The update request has an invalid process id.")
    raw_args = request.get("args", [])
    if not isinstance(raw_args, list) or len(raw_args) > 16 or any(
        not isinstance(arg, str) or "\x00" in arg or len(arg) > 512 for arg in raw_args
    ):
        raise UpdateError("The update request has invalid relaunch arguments.")

    stage_rel = required_str("stage").replace("\\", "/")
    stage_parts = stage_rel.split("/")
    if stage_rel.startswith("/") or any(part in {"", ".", ".."} for part in stage_parts):
        raise UpdateError("The update stage path is invalid.")
    stage_dir = (root / Path(*stage_parts)).resolve()
    updates_root = (_update_dirs(root)[0]).resolve()
    if stage_dir.parent != updates_root or stage_dir.name != version:
        raise UpdateError("The update stage is outside the updates folder.")
    if not stage_dir.is_dir():
        raise UpdateError("The staged update is missing.")
    manifest = {
        "version": version,
        "tag": expected_request_tag,
        "asset": asset_name,
        "sha256": sha256,
        "size": size,
    }
    ready_path = stage_dir / "ready.json"
    try:
        ready = json.loads(ready_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise UpdateError("The staged update metadata is missing or unreadable.") from error
    if not isinstance(ready, dict):
        raise UpdateError("The staged update metadata is invalid.")
    for key, expected in (
        ("version", version),
        ("tag", expected_request_tag),
        ("asset", asset_name),
        ("sha256", sha256),
        ("size", size),
    ):
        if ready.get(key) != expected:
            raise UpdateError("The staged update metadata does not match the request.")
    payload = stage_dir / "payload"
    _validate_payload_tree(payload, manifest)

    if wait_pid:
        deadline = time.time() + 90
        while time.time() < deadline:
            if not _pid_alive(wait_pid):
                break
            time.sleep(0.25)
        else:
            raise UpdateError("The previous Mallard process did not exit.")

    updates_dir, _ = _update_dirs(root)
    backup = updates_dir / f"backup-{old_version}-{int(time.time())}-{os.getpid()}"
    backup.mkdir(parents=True, exist_ok=False)
    backed_up: list[str] = []
    applied: list[str] = []
    saved_status = backup / ".saved-migrations-status"
    old_status = root / "app" / "migrations" / "status"
    if old_status.is_dir():
        try:
            shutil.copytree(old_status, saved_status)
        except OSError:
            pass

    def move_old(rel: str) -> None:
        source = root / rel
        if source.exists() or source.is_symlink():
            destination = backup / rel
            destination.parent.mkdir(parents=True, exist_ok=True)
            _retry_move(source, destination)
            backed_up.append(rel)

    def place_new(source: Path, rel: str) -> None:
        destination = root / rel
        destination.parent.mkdir(parents=True, exist_ok=True)
        _retry_move(source, destination)
        applied.append(rel)

    def rollback() -> bool:
        ok = True
        for rel in reversed(applied):
            target = root / rel
            try:
                if target.is_dir():
                    shutil.rmtree(target)
                elif target.exists() or target.is_symlink():
                    target.unlink()
            except OSError:
                ok = False
        for rel in reversed(backed_up):
            source = backup / rel
            target = root / rel
            if not source.exists():
                ok = False
                continue
            try:
                if target.exists():
                    if target.is_dir():
                        shutil.rmtree(target)
                    else:
                        target.unlink()
                _retry_move(source, target)
            except (OSError, UpdateError):
                ok = False
        return ok

    def swap_files() -> None:
        for rel in SWAP_DIRS:
            directory = payload / rel
            if not directory.is_dir():
                raise UpdateError(f"The update payload is missing {rel}.")
            move_old(rel)
            place_new(directory, rel)
        config_files = []
        for path in sorted(payload.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(payload).as_posix()
            if any(rel == directory or rel.startswith(directory + "/") for directory in SWAP_DIRS):
                continue
            if rel.startswith("app/config/"):
                config_files.append((rel, path))
                continue
            move_old(rel)
            place_new(path, rel)
        for rel, path in config_files:
            if rel == "app/config/version.json":
                move_old(rel)
                place_new(path, rel)
            else:
                target = root / rel
                if not target.exists():
                    place_new(path, rel)
        if saved_status.is_dir():
            new_status = root / "app" / "migrations" / "status"
            if new_status.exists():
                shutil.rmtree(new_status)
            shutil.copytree(saved_status, new_status)

    _helper_log(root, f"Applying Mallard {old_version} -> {version} from {stage_dir}")
    try:
        swap_files()
    except Exception as error:
        _helper_log(root, f"Swap failed: {error}")
        restored = rollback()
        _write_helper_file(
            root,
            "last-error.json",
            {
                "version": version,
                "message": f"The update could not be applied. Version {old_version} was kept and your data is safe.",
                "detail": str(error),
                "restored": restored,
                "written_at": utc_now(),
            },
        )
        _helper_log(root, f"Rollback {'succeeded' if restored else 'failed'}")
        return 1

    _helper_log(root, "Files swapped; relaunching new version")
    new_proc: subprocess.Popen | None = None
    try:
        new_proc = _launch_app(root, raw_args)
        deadline = time.time() + 90
        healthy = False
        while time.time() < deadline:
            if new_proc.poll() is not None:
                break
            if _health_ok(health_port, version):
                healthy = True
                break
            time.sleep(0.4)
        if not healthy:
            raise UpdateError(
                "The new version did not start successfully within 90 seconds."
            )
    except Exception as error:
        _helper_log(root, f"New version failed: {error}")
        if new_proc is not None:
            _kill_process_tree(new_proc)
        restored = rollback()
        if restored:
            try:
                _launch_app(root, raw_args)
            except Exception as relaunch_error:
                _helper_log(root, f"Previous version relaunch failed: {relaunch_error}")
            deadline = time.time() + 60
            while time.time() < deadline and not _health_ok(health_port, old_version):
                time.sleep(0.5)
        _write_helper_file(
            root,
            "last-error.json",
            {
                "version": version,
                "message": (
                    f"Update to v{version} failed to start. Mallard rolled back to v{old_version} and your data is safe."
                    if restored
                    else f"Update to v{version} failed and automatic rollback could not be completed. Backup kept at {backup.name}."
                ),
                "detail": str(error),
                "restored": restored,
                "written_at": utc_now(),
            },
        )
        if restored:
            try:
                shutil.rmtree(backup, ignore_errors=True)
                shutil.rmtree(stage_dir, ignore_errors=True)
            except OSError:
                pass
        _helper_log(root, f"Update failed; rollback {'succeeded' if restored else 'failed'}")
        return 1

    _helper_log(root, f"Mallard v{version} started successfully; cleaning update files")
    for stale in (
        stage_dir,
        backup,
        _update_dirs(root)[1] / "apply-request.json",
        _update_dirs(root)[1] / "last-error.json",
    ):
        try:
            if stale.is_dir():
                shutil.rmtree(stale, ignore_errors=True)
            elif stale.exists():
                stale.unlink()
        except OSError:
            pass
    _write_helper_file(
        root,
        "last-result.json",
        {
            "version": version,
            "previous_version": old_version,
            "status": "success",
            "written_at": utc_now(),
        },
    )
    return 0


def apply_update_helper_main(request_path: str) -> int:
    """Entry point for ``Mallard.exe --apply-update <request.json>``."""
    path = Path(request_path).resolve()
    root = path.parents[3] if len(path.parents) > 3 else path.parent
    try:
        if path.name != "apply-request.json":
            raise UpdateError("Invalid update request path.")
        if path.parent.name != "update" or path.parent.parent.name != "config" or path.parent.parent.parent.name != "app":
            raise UpdateError("Invalid update request location.")
        if not root.is_dir():
            raise UpdateError("The Mallard install folder was not found.")
        try:
            request = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise UpdateError("The update request is missing or unreadable.") from error
        if not isinstance(request, dict):
            raise UpdateError("The update request is invalid.")
        return _apply_update(root, request)
    except Exception as error:
        try:
            _helper_log(root, f"Update helper error: {error}")
            _write_helper_file(
                root,
                "last-error.json",
                {
                    "message": f"The update could not be applied: {error}",
                    "detail": str(error),
                    "written_at": utc_now(),
                },
            )
        except Exception:
            pass
        return 1


class UpdateManager:
    """Thread-safe update state shared by the API and background checker."""

    def __init__(
        self,
        *,
        session_factory: Callable[[], Any] | None = None,
        portable_getter: Callable[[], bool] | None = None,
        root_getter: Callable[[], Path | None] | None = None,
        version_getter: Callable[[], str] | None = None,
        public_key_b64: str = PUBLIC_KEY_B64,
    ) -> None:
        self._lock = threading.RLock()
        self._check_lock = threading.Lock()
        self._worker: threading.Thread | None = None
        self._candidate: UpdateCandidate | None = None
        self._stop = threading.Event()
        self._started = False
        self._session: Any | None = None
        self._session_factory = session_factory
        self._portable_getter = portable_getter or portable_mode
        self._root_getter = root_getter or portable_install_root
        self._version_getter = version_getter or get_current_version
        self._public_key_b64 = public_key_b64
        self._state: dict[str, Any] = {
            "status": "idle",
            "message": "",
            "error": None,
            "latest_version": None,
            "update_available": False,
            "release_url": LATEST_RELEASE_URL,
            "tag": None,
            "asset": None,
            "sha256": None,
            "size": None,
            "published_at": None,
            "progress": 0,
            "last_checked": None,
            "checking": False,
            "installing": False,
        }
        self._load_previous_error()

    def _load_previous_error(self) -> None:
        root = self._root_getter()
        if root is None:
            return
        error_file = _update_dirs(root)[1] / "last-error.json"
        if not error_file.is_file():
            return
        try:
            payload = json.loads(error_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            payload = {}
        message = str(payload.get("message") or "The previous update failed and was rolled back.") if isinstance(payload, dict) else "The previous update failed and was rolled back."
        with self._lock:
            self._state.update(
                {
                    "status": "error",
                    "error": message,
                    "message": message,
                    "last_checked": payload.get("written_at") if isinstance(payload, dict) else None,
                }
            )
        try:
            error_file.unlink()
        except OSError:
            pass

    def _get_session(self) -> Any:
        if self._session is None:
            if self._session_factory is not None:
                self._session = self._session_factory()
            else:
                import requests

                self._session = requests.Session()
        return self._session

    def _current_version(self) -> str:
        return normalize_version(self._version_getter())

    def status(self) -> dict[str, Any]:
        with self._lock:
            payload = dict(self._state)
            payload["current_version"] = self._current_version()
            payload["portable"] = bool(self._portable_getter())
            payload["releases_url"] = RELEASES_URL
            payload["manual_update_url"] = LATEST_RELEASE_URL
            payload["platform"] = PLATFORM
            return payload

    def _set(self, **changes: Any) -> None:
        with self._lock:
            self._state.update(changes)

    def start_background(self) -> None:
        if self._started:
            return
        self._started = True
        root = self._root_getter()
        if root is not None:
            threading.Thread(
                target=self._cleanup_helper_files,
                args=(root,),
                name="mallard-update-cleanup",
                daemon=True,
            ).start()
        if os.environ.get("MALLARD_DISABLE_UPDATE_CHECK", "").strip() == "1":
            return
        threading.Thread(
            target=self._auto_loop, name="mallard-update-check", daemon=True
        ).start()

    def _cleanup_helper_files(self, root: Path) -> None:
        update_dir = _update_dirs(root)[1]
        for _ in range(40):
            try:
                if not update_dir.is_dir():
                    return
                helpers = list(update_dir.glob("mallard-update-helper-*.exe"))
                if not helpers:
                    return
                remaining = False
                for helper in helpers:
                    try:
                        helper.unlink()
                    except OSError:
                        remaining = True
                if not remaining:
                    return
            except OSError:
                pass
            if self._stop.wait(2.0):
                return

    def _auto_loop(self) -> None:
        if self._stop.wait(2.0):
            return
        while not self._stop.is_set():
            try:
                self.check()
            except Exception:
                pass
            if self._stop.wait(CHECK_INTERVAL_SECONDS):
                return

    def check(self) -> dict[str, Any]:
        if not self._check_lock.acquire(blocking=False):
            return self.status()
        try:
            with self._lock:
                if self._state.get("installing"):
                    return dict(self._state) | {
                        "current_version": self._current_version(),
                        "portable": bool(self._portable_getter()),
                        "releases_url": RELEASES_URL,
                        "manual_update_url": LATEST_RELEASE_URL,
                        "platform": PLATFORM,
                    }
            current = self._current_version()
            self._set(
                status="checking",
                message="Checking GitHub for updates…",
                error=None,
                checking=True,
                installing=False,
                progress=0,
            )
            try:
                candidate = resolve_latest_update(
                    self._get_session(),
                    current,
                    public_key_b64=self._public_key_b64,
                )
                summary = check_summary(current, candidate)
                with self._lock:
                    self._candidate = candidate
                    self._state.update(summary)
                    self._state.update(
                        {
                            "checking": False,
                            "installing": False,
                            "error": None,
                            "progress": 0,
                            "last_checked": utc_now(),
                            "status": "available" if candidate is not None else "up_to_date",
                            "message": (
                                f"Version {candidate.version} is available."
                                if candidate is not None
                                else "You're using the latest version."
                            ),
                        }
                    )
            except UpdateError as error:
                with self._lock:
                    self._candidate = None
                    self._state.update(
                        {
                            "status": "error",
                            "checking": False,
                            "installing": False,
                            "error": str(error),
                            "message": str(error),
                            "last_checked": utc_now(),
                        }
                    )
            except Exception:
                with self._lock:
                    self._candidate = None
                    self._state.update(
                        {
                            "status": "error",
                            "checking": False,
                            "installing": False,
                            "error": "Could not check for updates right now.",
                            "message": "Could not check for updates right now.",
                            "last_checked": utc_now(),
                        }
                    )
            return self.status()
        finally:
            self._check_lock.release()

    def install_async(self, *, health_port: int = 8443) -> dict[str, Any]:
        if not self._portable_getter():
            raise UpdateError(
                "Automatic updates are available only in the Windows portable build."
            )
        with self._lock:
            if self._worker is not None and self._worker.is_alive():
                raise UpdateError("An update is already in progress.")
            if self._candidate is None or not self._state.get("update_available"):
                raise UpdateError("Check for updates before installing.")
            if self._state.get("status") in {"downloading", "verifying", "restarting"}:
                raise UpdateError("An update is already in progress.")
            candidate = self._candidate
            current = self._current_version()
            if not is_newer_version(candidate.version, current):
                raise UpdateError(
                    "This update would not upgrade the installed version. Downgrades are blocked."
                )
            self._state.update(
                {
                    "status": "downloading",
                    "installing": True,
                    "checking": False,
                    "error": None,
                    "progress": 0,
                    "message": f"Downloading version {candidate.version}…",
                }
            )
            self._worker = threading.Thread(
                target=self._install_worker,
                args=(candidate, current, int(health_port)),
                name="mallard-update-install",
                daemon=True,
            )
            self._worker.start()
            return self.status()

    def _install_worker(
        self, candidate: UpdateCandidate, current: str, health_port: int
    ) -> None:
        root = self._root_getter()
        if root is None:
            self._set(
                status="error",
                installing=False,
                error="The portable install folder is unavailable.",
                message="The portable install folder is unavailable.",
            )
            return

        def progress(phase: str, percent: int) -> None:
            if phase == "downloading":
                self._set(
                    status="downloading",
                    progress=max(0, min(55, percent)),
                    message=f"Downloading version {candidate.version}…",
                )
            elif phase == "verifying":
                self._set(
                    status="verifying",
                    progress=max(55, min(99, percent)),
                    message=f"Verifying and preparing version {candidate.version}…",
                )

        try:
            updates_dir = _update_dirs(root)[0]
            manifest, stage_dir = download_and_stage(
                self._get_session(),
                current,
                candidate,
                updates_dir,
                public_key_b64=self._public_key_b64,
                progress=progress,
            )
            request_path = request_apply(
                manifest,
                stage_dir,
                root,
                old_version=current,
                args=list(sys.argv[1:]),
                health_port=health_port,
            )
            launch_apply_helper(root, request_path)
            self._set(
                status="restarting",
                installing=False,
                progress=100,
                message=f"Version {candidate.version} is ready. Restarting Mallard…",
                error=None,
            )

            def _exit_soon() -> None:
                time.sleep(1.5)
                os._exit(0)

            threading.Thread(target=_exit_soon, name="mallard-update-exit", daemon=True).start()
        except UpdateError as error:
            self._set(
                status="error",
                installing=False,
                error=str(error),
                message=str(error),
            )
        except Exception:
            self._set(
                status="error",
                installing=False,
                error="The update could not be installed. Your current version and data are unchanged.",
                message="The update could not be installed. Your current version and data are unchanged.",
            )

    def shutdown(self) -> None:
        self._stop.set()
        if self._session is not None:
            try:
                self._session.close()
            except Exception:
                pass


_UPDATE_MANAGER: UpdateManager | None = None
_UPDATE_MANAGER_LOCK = threading.Lock()


def get_update_manager() -> UpdateManager:
    global _UPDATE_MANAGER
    if _UPDATE_MANAGER is None:
        with _UPDATE_MANAGER_LOCK:
            if _UPDATE_MANAGER is None:
                _UPDATE_MANAGER = UpdateManager()
    return _UPDATE_MANAGER


def reset_update_manager_for_tests() -> None:
    global _UPDATE_MANAGER
    with _UPDATE_MANAGER_LOCK:
        if _UPDATE_MANAGER is not None:
            _UPDATE_MANAGER.shutdown()
        _UPDATE_MANAGER = None
