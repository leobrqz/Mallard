"""Unit tests for Mallard's signed Windows portable self-updater."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import zipfile
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from app.classes.mallard import updater
from app.classes.mallard.updater import UpdateError


def _keypair():
    key = Ed25519PrivateKey.generate()
    public = base64.b64encode(
        key.public_key().public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw
        )
    ).decode("ascii")
    return key, public


def _sign(key, payload: bytes) -> bytes:
    return base64.b64encode(key.sign(payload)) + b"\n"


def _manifest(version: str = "9.9.9", **overrides):
    payload = {
        "schema": 1,
        "product": "mallard",
        "channel": "stable",
        "version": version,
        "tag": f"v{version}-mallard",
        "platform": "windows-x64",
        "asset": f"Mallard-{version}-portable-win64.zip",
        "sha256": "a" * 64,
        "size": 1234,
        "published_at": "2026-12-16T00:00:00Z",
        "release_url": f"https://github.com/leobrqz/Mallard/releases/tag/v{version}-mallard",
    }
    payload.update(overrides)
    data = (json.dumps(payload, indent=2, sort_keys=True) + "\n").encode("utf-8")
    return payload, data


def _payload_files(version: str = "9.9.9") -> dict[str, bytes]:
    exe = b"MZ" + b"\0" * 12000
    version_json = json.dumps(
        {"major": int(version.split(".")[0]), "minor": int(version.split(".")[1]), "sub": int(version.split(".")[2])}
    ).encode("utf-8")
    return {
        "Mallard.exe": exe,
        "cli/mallard.exe": exe,
        "mallard-tray.exe": exe,
        "LICENSE": b"GPL-3.0",
        "README.md": b"# Mallard",
        "PORTABLE-README.txt": b"portable readme",
        "app/config/version.json": version_json,
        "app/config/logging.json": b'{"version": 1}',
        "app/frontend/static/mallard/index.html": b"<html><body><div id='app'></div></body></html>",
        "app/frontend/static/mallard/assets/index-new.js": b"console.log('new');",
        "app/migrations/20990101_new.py": b"# new migration\n",
        "app/translations/en_US.json": b"{}",
    }


def _build_zip(version: str = "9.9.9", *, entries=None, prefix: str = "") -> bytes:
    if entries is None:
        entries = _payload_files(version)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in entries.items():
            archive.writestr(prefix + name, content)
    return buffer.getvalue()


def _zip_entries(version: str = "9.9.9"):
    return list(_payload_files(version).items())


def _signed_candidate(version: str = "9.9.9", *, zip_bytes: bytes | None = None):
    key, public = _keypair()
    if zip_bytes is None:
        zip_bytes = _build_zip(version)
    _, manifest_data = _manifest(
        version,
        sha256=hashlib.sha256(zip_bytes).hexdigest(),
        size=len(zip_bytes),
    )
    signature = _sign(key, manifest_data)
    candidate = updater.UpdateCandidate(
        version=version,
        tag=f"v{version}-mallard",
        asset=f"Mallard-{version}-portable-win64.zip",
        sha256=hashlib.sha256(zip_bytes).hexdigest(),
        size=len(zip_bytes),
        release_url=f"https://github.com/leobrqz/Mallard/releases/tag/v{version}-mallard",
        published_at="2026-12-16T00:00:00Z",
        manifest_bytes=manifest_data,
        signature_bytes=signature,
    )
    return candidate, manifest_data, signature, public, key, zip_bytes


class FakeResponse:
    def __init__(self, status_code: int, body: bytes = b"", headers: dict | None = None):
        self.status_code = status_code
        self._body = body
        self.headers = headers or {}
        self.closed = False

    def iter_content(self, chunk_size: int = 65536):
        for index in range(0, len(self._body), chunk_size):
            yield self._body[index : index + chunk_size]

    def close(self):
        self.closed = True


class FakeSession:
    def __init__(self, routes: dict):
        self.routes = routes
        self.calls: list[str] = []

    def get(self, url: str, **kwargs):
        self.calls.append(url)
        if url not in self.routes:
            return FakeResponse(404, b"{}")
        value = self.routes[url]
        if callable(value):
            value = value(url, kwargs)
        if isinstance(value, FakeResponse):
            return value
        return FakeResponse(200, value)

    def close(self):
        pass


def _release_document(version: str, zip_bytes: bytes, manifest_data: bytes, sig_bytes: bytes):
    tag = f"v{version}-mallard"
    asset = f"Mallard-{version}-portable-win64.zip"
    base = f"https://github.com/leobrqz/Mallard/releases/download/{tag}"
    return json.dumps(
        {
            "draft": False,
            "prerelease": False,
            "tag_name": tag,
            "html_url": f"https://github.com/leobrqz/Mallard/releases/tag/{tag}",
            "url": "https://api.github.com/repos/leobrqz/Mallard/releases/1",
            "published_at": "2026-12-16T00:00:00Z",
            "assets": [
                {
                    "name": "update-manifest.json",
                    "state": "uploaded",
                    "browser_download_url": f"{base}/update-manifest.json",
                },
                {
                    "name": "update-manifest.sig",
                    "state": "uploaded",
                    "browser_download_url": f"{base}/update-manifest.sig",
                },
                {
                    "name": asset,
                    "state": "uploaded",
                    "size": len(zip_bytes),
                    "digest": "sha256:" + hashlib.sha256(zip_bytes).hexdigest(),
                    "browser_download_url": f"{base}/{asset}",
                },
            ],
        }
    ).encode("utf-8")


def _resolve_session(candidate, manifest_data, sig_bytes, zip_bytes):
    tag = candidate.tag
    base = f"https://github.com/leobrqz/Mallard/releases/download/{tag}"
    return FakeSession(
        {
            updater.LATEST_RELEASE_API: _release_document(
                candidate.version, zip_bytes, manifest_data, sig_bytes
            ),
            f"{base}/update-manifest.json": manifest_data,
            f"{base}/update-manifest.sig": sig_bytes,
            f"{base}/{candidate.asset}": zip_bytes,
        }
    )


def test_validate_manifest_accepts_valid_signature_and_rejects_tampering():
    key, public = _keypair()
    _, data = _manifest("1.2.3")
    signature = _sign(key, data)
    manifest = updater.validate_manifest(data, signature, public_key_b64=public)
    assert manifest["version"] == "1.2.3"
    assert manifest["tag"] == "v1.2.3-mallard"

    with pytest.raises(UpdateError, match="signature"):
        updater.validate_manifest(data + b" ", signature, public_key_b64=public)
    other_key, other_public = _keypair()
    with pytest.raises(UpdateError, match="signature"):
        updater.validate_manifest(data, _sign(other_key, data), public_key_b64=public)
    with pytest.raises(UpdateError, match="tag"):
        updater.validate_manifest(
            data, signature, public_key_b64=public, expected_release_tag="v9.9.9-mallard"
        )


@pytest.mark.parametrize(
    "overrides, needle",
    [
        ({"schema": 2}, "schema"),
        ({"product": "other"}, "product"),
        ({"channel": "beta"}, "product"),
        ({"platform": "linux-x64"}, "Windows x64"),
        ({"version": "1.2"}, "Unsupported version"),
        ({"tag": "v1.2.3"}, "tag"),
        ({"asset": "Mallard-1.2.3.zip"}, "package name"),
        ({"sha256": "xyz"}, "SHA-256"),
        ({"size": 0}, "size"),
        ({"release_url": "https://example.com/release"}, "release URL"),
    ],
)
def test_validate_manifest_rejects_invalid_fields(overrides, needle):
    key, public = _keypair()
    version = overrides.pop("version", "1.2.3")
    _, data = _manifest(version, **overrides)
    with pytest.raises(UpdateError, match=needle):
        updater.validate_manifest(data, _sign(key, data), public_key_b64=public)


def test_semver_comparison_and_normalization():
    assert updater.normalize_version("v4.12.0") == "4.12.0"
    assert updater.is_newer_version("4.12.0", "4.11.1")
    assert not updater.is_newer_version("4.11.1", "4.11.1")
    assert not updater.is_newer_version("4.11.0", "4.11.1")
    with pytest.raises(UpdateError):
        updater.parse_semver("4.12.0-beta")


def test_resolve_latest_update_returns_verified_newer_candidate():
    candidate, manifest_data, signature, public, _key, zip_bytes = _signed_candidate("4.12.0")
    session = _resolve_session(candidate, manifest_data, signature, zip_bytes)
    resolved = updater.resolve_latest_update(
        session, "4.11.1", public_key_b64=public
    )
    assert resolved is not None
    assert resolved.version == "4.12.0"
    assert resolved.sha256 == candidate.sha256
    assert resolved.size == len(zip_bytes)
    # Fetching the manifest uses the repository URL, not an untrusted API field.
    assert f"https://github.com/leobrqz/Mallard/releases/download/v4.12.0-mallard/update-manifest.json" in session.calls


def test_resolve_latest_update_returns_none_when_not_newer():
    candidate, manifest_data, signature, public, _key, zip_bytes = _signed_candidate("4.12.0")
    session = _resolve_session(candidate, manifest_data, signature, zip_bytes)
    assert updater.resolve_latest_update(session, "4.12.0", public_key_b64=public) is None
    assert updater.resolve_latest_update(session, "4.13.0", public_key_b64=public) is None


def test_resolve_latest_update_rejects_prerelease_foreign_repo_and_bad_asset():
    candidate, manifest_data, signature, public, _key, zip_bytes = _signed_candidate("4.12.0")
    session = _resolve_session(candidate, manifest_data, signature, zip_bytes)
    original = session.routes[updater.LATEST_RELEASE_API]

    release = json.loads(original)
    release["prerelease"] = True
    session.routes[updater.LATEST_RELEASE_API] = json.dumps(release).encode()
    with pytest.raises(UpdateError, match="stable"):
        updater.resolve_latest_update(session, "4.11.1", public_key_b64=public)

    release = json.loads(original)
    release["assets"] = [a for a in release["assets"] if a["name"] != "update-manifest.sig"]
    session.routes[updater.LATEST_RELEASE_API] = json.dumps(release).encode()
    with pytest.raises(UpdateError, match="update-manifest.sig"):
        updater.resolve_latest_update(session, "4.11.1", public_key_b64=public)

    release = json.loads(original)
    release["assets"][0]["browser_download_url"] = "https://example.com/update-manifest.json"
    session.routes[updater.LATEST_RELEASE_API] = json.dumps(release).encode()
    with pytest.raises(UpdateError, match="repository"):
        updater.resolve_latest_update(session, "4.11.1", public_key_b64=public)

    # Download redirects must stay on GitHub HTTPS hosts.
    def redirect_foreign(url, kwargs):
        return FakeResponse(302, b"", {"Location": "https://evil.example/update.zip"})

    session.routes[updater.LATEST_RELEASE_API] = redirect_foreign
    with pytest.raises(UpdateError, match="GitHub HTTPS"):
        updater.resolve_latest_update(session, "4.11.1", public_key_b64=public)


def test_download_and_stage_verifies_and_extracts(tmp_path):
    candidate, manifest_data, signature, public, _key, zip_bytes = _signed_candidate("4.12.0")
    session = _resolve_session(candidate, manifest_data, signature, zip_bytes)
    phases = []
    manifest, stage_dir = updater.download_and_stage(
        session,
        "4.11.1",
        candidate,
        tmp_path / "updates",
        public_key_b64=public,
        progress=lambda phase, pct: phases.append((phase, pct)),
    )
    assert manifest["version"] == "4.12.0"
    assert stage_dir == (tmp_path / "updates" / "4.12.0").resolve() or stage_dir.name == "4.12.0"
    assert (stage_dir / "payload" / "Mallard.exe").read_bytes().startswith(b"MZ")
    ready = json.loads((stage_dir / "ready.json").read_text(encoding="utf-8"))
    assert ready["sha256"] == candidate.sha256
    assert phases[0][0] == "downloading" and phases[-1] == ("verifying", 100)
    assert not list((tmp_path / "updates").glob("*.part"))


def test_download_and_stage_rejects_downgrade_and_wrong_digest(tmp_path):
    candidate, manifest_data, signature, public, _key, zip_bytes = _signed_candidate("4.12.0")
    session = _resolve_session(candidate, manifest_data, signature, zip_bytes)
    with pytest.raises(UpdateError, match="Downgrades"):
        updater.download_and_stage(
            session, "4.13.0", candidate, tmp_path / "updates", public_key_b64=public
        )
    # Tamper the ZIP download bytes returned by the transport.
    class CorruptSession(FakeSession):
        def get(self, url, **kwargs):
            resp = super().get(url, **kwargs)
            if url.endswith(f"{candidate.asset}"):
                body = bytearray(resp._body)
                body[-1] ^= 0xFF
                resp = FakeResponse(200, bytes(body))
            return resp

    corrupt_session = CorruptSession(session.routes)
    with pytest.raises(UpdateError, match="SHA-256"):
        updater.download_and_stage(
            corrupt_session,
            "4.11.1",
            candidate,
            tmp_path / "updates",
            public_key_b64=public,
        )


def _stage_payload(root: Path, version: str = "4.12.0") -> tuple[dict, Path, Path]:
    _, manifest_data = _manifest("4.12.0")
    zip_data = _build_zip("4.12.0")
    manifest = json.loads(manifest_data)
    manifest["sha256"] = hashlib.sha256(zip_data).hexdigest()
    manifest["size"] = len(zip_data)
    key, public = _keypair()
    manifest_data = (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode("utf-8")
    signature = _sign(key, manifest_data)
    manifest = updater.validate_manifest(
        manifest_data, signature, public_key_b64=public
    )
    archive_path = root / "staged.zip"
    archive_path.write_bytes(zip_data)
    _, stage_dir = updater.stage_verified_archive(
        archive_path,
        manifest_data,
        signature,
        root / "app" / "config" / "updates",
        public_key_b64=public,
    )
    return manifest, stage_dir, root / "app" / "config" / "update" / "apply-request.json"


def _old_install(root: Path):
    files = {
        "Mallard.exe": b"MZ" + b"\1" * 12000,
        "cli/mallard.exe": b"MZ" + b"\1" * 12000,
        "mallard-tray.exe": b"MZ" + b"\1" * 12000,
        "LICENSE": b"GPL-3.0",
        "app/frontend/static/mallard/index.html": b"old index",
        "app/frontend/static/mallard/assets/old-chunk.js": b"old chunk",
        "app/migrations/20990101_old.py": b"# old migration\n",
        "app/migrations/status/20250101_notice.json": b'{"notice": {"status": false}}',
        "app/translations/en_US.json": b'{"old": true}',
        "app/config/version.json": b'{"major": 4, "minor": 11, "sub": 1}',
        "app/config/logging.json": b'{"custom": true}',
        "app/config/config.json": b'{"runtime": "keep me"}',
        "app/config/default-creds.txt": b'{"password": "secret"}',
        "app/config/db/crafty.sqlite": b"sqlite-data",
        "servers/survival/world/level.dat": b"world-data",
        "backups/save.zip": b"backup-data",
    }
    for rel, data in files.items():
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    return files


def test_apply_update_swaps_application_files_and_preserves_profile_data(tmp_path, monkeypatch):
    root = tmp_path / "install"
    root.mkdir()
    old = _old_install(root)
    manifest, stage_dir, _ = _stage_payload(root)
    request_path = updater.request_apply(
        manifest,
        stage_dir,
        root,
        old_version="4.11.1",
        args=["--no-browser"],
        health_port=18443,
        wait_pid=0,
    )
    request = json.loads(request_path.read_text(encoding="utf-8"))

    launched: list[list[str]] = []

    class FakeProc:
        def __init__(self):
            self.pid = 4242

        def poll(self):
            return None

        def wait(self, timeout=None):
            return 0

        def kill(self):
            pass

    def fake_launch(_root, args):
        launched.append(list(args))
        return FakeProc()

    monkeypatch.setattr(updater, "_launch_app", fake_launch)
    monkeypatch.setattr(updater, "_health_ok", lambda port, version=None: version == "4.12.0")
    assert updater._apply_update(root.resolve(), request) == 0
    assert launched == [["--no-browser"]]
    # New app files.
    assert (root / "Mallard.exe").read_bytes().startswith(b"MZ")
    assert (root / "Mallard.exe").read_bytes() != old["Mallard.exe"]
    assert (root / "app/config/version.json").read_text(encoding="utf-8") == _payload_files("4.12.0")["app/config/version.json"].decode()
    assert (root / "app/frontend/static/mallard/index.html").read_bytes() == _payload_files("4.12.0")["app/frontend/static/mallard/index.html"]
    assert not (root / "app/frontend/static/mallard/assets/old-chunk.js").exists()
    assert (root / "app/translations/en_US.json").read_bytes() == _payload_files("4.12.0")["app/translations/en_US.json"]
    assert (root / "app/migrations/status/20250101_notice.json").read_bytes() == old["app/migrations/status/20250101_notice.json"]
    # User profile data and custom logging config preserved.
    for rel in (
        "app/config/config.json",
        "app/config/default-creds.txt",
        "app/config/logging.json",
        "app/config/db/crafty.sqlite",
        "servers/survival/world/level.dat",
        "backups/save.zip",
    ):
        assert (root / rel).read_bytes() == old[rel], rel
    # Update artifacts cleaned after healthy start.
    assert not stage_dir.exists()
    assert not request_path.exists()
    assert not list((root / "app/config/updates").glob("backup-*"))
    result = json.loads((root / "app/config/update/last-result.json").read_text(encoding="utf-8"))
    assert result["status"] == "success" and result["version"] == "4.12.0"


def test_apply_update_rolls_back_on_failed_start(tmp_path, monkeypatch):
    root = tmp_path / "install"
    root.mkdir()
    old = _old_install(root)
    manifest, stage_dir, _ = _stage_payload(root)
    request_path = updater.request_apply(
        manifest,
        stage_dir,
        root,
        old_version="4.11.1",
        args=["--no-browser"],
        health_port=18443,
        wait_pid=0,
    )
    request = json.loads(request_path.read_text(encoding="utf-8"))
    launches = []

    class DeadProc:
        pid = 5151

        def poll(self):
            return 1

        def wait(self, timeout=None):
            return 1

        def kill(self):
            pass

    class AliveProc:
        pid = 5252

        def poll(self):
            return None

        def wait(self, timeout=None):
            return 0

        def kill(self):
            pass

    def fake_launch(_root, args):
        launches.append(list(args))
        return DeadProc() if len(launches) == 1 else AliveProc()

    monkeypatch.setattr(updater, "_launch_app", fake_launch)
    monkeypatch.setattr(updater, "_health_ok", lambda port, version=None: version == "4.11.1")
    assert updater._apply_update(root.resolve(), request) == 1
    assert len(launches) == 2
    for rel, data in old.items():
        assert (root / rel).read_bytes() == data, rel
    error = json.loads((root / "app/config/update/last-error.json").read_text(encoding="utf-8"))
    assert "rolled back" in error["message"] and error["restored"] is True
    assert not stage_dir.exists()
    assert not list((root / "app/config/updates").glob("backup-*"))


@pytest.mark.parametrize(
    "entries, needle",
    [
        ({"../evil.txt": b"x"}, "unsafe"),
        ({"/abs.txt": b"x"}, "absolute"),
        ({"app/config/config.json": b"{}"}, "layout"),
        ({"app/classes/evil.py": b"x"}, "layout"),
        ({"app/migrations/status/evil.json": b"{}"}, "layout"),
        ({"Mallard.exe/evil": b"x"}, "layout"),
    ],
)
def test_extract_rejects_unsafe_or_unexpected_paths(tmp_path, entries, needle):
    key, public = _keypair()
    _, manifest_data = _manifest("4.12.0")
    # Fill required layout first so only the injected entry decides failure.
    full = list(_zip_entries("4.12.0"))
    full.extend(entries.items())
    zip_bytes = _build_zip("4.12.0", entries=dict(full))
    manifest = json.loads(manifest_data)
    manifest["sha256"] = hashlib.sha256(zip_bytes).hexdigest()
    manifest["size"] = len(zip_bytes)
    data = (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode("utf-8")
    sig = _sign(key, data)
    archive = tmp_path / "pkg.zip"
    archive.write_bytes(zip_bytes)
    with pytest.raises(UpdateError, match=needle):
        updater.stage_verified_archive(
            archive, data, sig, tmp_path / "updates", public_key_b64=public
        )


def test_extract_rejects_backslash_zip_entry(tmp_path):
    key, public = _keypair()
    _, manifest_data = _manifest("4.12.0")
    normal = _build_zip("4.12.0")
    marker = b"app/translations/en_US.json"
    evil = b"app\\translations\\en_US.json"
    assert len(marker) == len(evil) and marker in normal
    zip_bytes = normal.replace(marker, evil)
    manifest = json.loads(manifest_data)
    manifest["sha256"] = hashlib.sha256(zip_bytes).hexdigest()
    manifest["size"] = len(zip_bytes)
    data = (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode("utf-8")
    sig = _sign(key, data)
    archive = tmp_path / "backslash.zip"
    archive.write_bytes(zip_bytes)
    with pytest.raises(UpdateError, match="unsafe"):
        updater.stage_verified_archive(archive, data, sig, tmp_path / "u", public_key_b64=public)


def test_extract_rejects_duplicate_case_collision_and_encrypted_entry(tmp_path):
    key, public = _keypair()
    _, manifest_data = _manifest("4.12.0")
    base = list(_zip_entries("4.12.0"))
    # Case-colliding duplicate entry.
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in base:
            archive.writestr(name, content)
        archive.writestr("app/translations/EN_US.JSON", b"duplicate-case")  # collides with en_US.json
    zip_bytes = buffer.getvalue()
    manifest = json.loads(manifest_data)
    manifest["sha256"] = hashlib.sha256(zip_bytes).hexdigest()
    manifest["size"] = len(zip_bytes)
    data = (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode("utf-8")
    sig = _sign(key, data)
    archive = tmp_path / "dup.zip"
    archive.write_bytes(zip_bytes)
    with pytest.raises(UpdateError, match="duplicate"):
        updater.stage_verified_archive(archive, data, sig, tmp_path / "u1", public_key_b64=public)

    def encrypted_zip(raw: bytes) -> bytes:
        data = bytearray(raw)
        local = data.find(b"PK\x03\x04")
        central = data.find(b"PK\x01\x02")
        assert local >= 0 and central >= 0
        data[local + 6] |= 1
        data[central + 8] |= 1
        return bytes(data)

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in base:
            archive.writestr(name, content)
    zip_bytes = encrypted_zip(buffer.getvalue())
    manifest = json.loads(manifest_data)
    manifest["sha256"] = hashlib.sha256(zip_bytes).hexdigest()
    manifest["size"] = len(zip_bytes)
    data = (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode("utf-8")
    sig = _sign(key, data)
    archive = tmp_path / "enc.zip"
    archive.write_bytes(zip_bytes)
    with pytest.raises(UpdateError, match="Encrypted"):
        updater.stage_verified_archive(archive, data, sig, tmp_path / "u2", public_key_b64=public)


class ManagerSession(FakeSession):
    pass


def test_update_manager_check_and_install_validation(tmp_path):
    candidate, manifest_data, signature, public, _key, zip_bytes = _signed_candidate("4.12.0")
    session = _resolve_session(candidate, manifest_data, signature, zip_bytes)
    manager = updater.UpdateManager(
        session_factory=lambda: session,
        portable_getter=lambda: True,
        root_getter=lambda: tmp_path,
        version_getter=lambda: "4.11.1",
        public_key_b64=public,
    )
    result = manager.check()
    assert result["status"] == "available"
    assert result["update_available"] is True
    assert result["latest_version"] == "4.12.0"
    assert result["current_version"] == "4.11.1"
    assert result["portable"] is True
    assert result["last_checked"]
    assert manager._candidate is not None

    # Not portable: install is refused without changing state.
    manager_dev = updater.UpdateManager(
        session_factory=lambda: session,
        portable_getter=lambda: False,
        root_getter=lambda: None,
        version_getter=lambda: "4.11.1",
        public_key_b64=public,
    )
    with pytest.raises(UpdateError, match="Windows portable"):
        manager_dev.install_async()

    # No check yet: install refused.
    manager_fresh = updater.UpdateManager(
        session_factory=lambda: session,
        portable_getter=lambda: True,
        root_getter=lambda: tmp_path,
        version_getter=lambda: "4.11.1",
        public_key_b64=public,
    )
    with pytest.raises(UpdateError, match="Check for updates"):
        manager_fresh.install_async()


def test_update_manager_reports_check_errors_and_up_to_date(tmp_path):
    key, public = _keypair()
    manager = updater.UpdateManager(
        session_factory=lambda: FakeSession(
            {updater.LATEST_RELEASE_API: FakeResponse(500, b"{}")}
        ),
        portable_getter=lambda: False,
        root_getter=lambda: tmp_path,
        version_getter=lambda: "4.12.0",
        public_key_b64=public,
    )
    result = manager.check()
    assert result["status"] == "error"
    assert result["update_available"] is False
    assert result["error"]

    candidate, manifest_data, signature, public, _key, zip_bytes = _signed_candidate("4.12.0")
    session = _resolve_session(candidate, manifest_data, signature, zip_bytes)
    manager2 = updater.UpdateManager(
        session_factory=lambda: session,
        portable_getter=lambda: False,
        root_getter=lambda: tmp_path,
        version_getter=lambda: "4.12.0",
        public_key_b64=public,
    )
    result2 = manager2.check()
    assert result2["status"] == "up_to_date"
    assert result2["update_available"] is False
    assert result2["latest_version"] == "4.12.0"


def test_update_manager_loads_previous_rollback_error(tmp_path):
    update_dir = tmp_path / "app" / "config" / "update"
    update_dir.mkdir(parents=True)
    (update_dir / "last-error.json").write_text(
        json.dumps({"message": "Update failed and rolled back", "written_at": "2026-12-16T00:00:00Z"}),
        encoding="utf-8",
    )
    manager = updater.UpdateManager(
        portable_getter=lambda: True,
        root_getter=lambda: tmp_path,
        version_getter=lambda: "4.11.1",
    )
    status = manager.status()
    assert status["status"] == "error"
    assert "rolled back" in status["error"]
    assert not (update_dir / "last-error.json").exists()


def test_request_apply_rejects_stage_outside_updates(tmp_path):
    root = tmp_path / "install"
    root.mkdir()
    manifest = {"version": "4.12.0"}
    outside = tmp_path / "outside" / "4.12.0"
    outside.mkdir(parents=True)
    with pytest.raises(UpdateError, match="outside"):
        updater.request_apply(manifest, outside, root, old_version="4.11.1", wait_pid=0)
