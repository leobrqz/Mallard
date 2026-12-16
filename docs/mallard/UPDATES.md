# Mallard updates

Mallard's Windows portable build checks the project's stable GitHub releases
in the background and offers an in-app update action. Nothing is downloaded or
installed automatically: a superuser must open **Settings → Updates** and
choose **Update to vX.Y.Z and restart**.

## User experience

- The backend checks `https://api.github.com/repos/leobrqz/Mallard/releases/latest`
  about two seconds after boot, then every six hours. Manual checks are
  available from the Updates card or `POST /api/v3/mallard/app-update/check`.
- The Updates card shows the running version, last check time, current state
  and, when a newer stable release exists, its version, download size, release
  notes link and an **Update to vX.Y.Z and restart** button. Downloads are
  never started without that click.
- While downloading and verifying, the card shows progress. After the package
  is staged, Mallard restarts automatically; the page reconnects and reloads
  once the new version answers.
- Only stable tags of the form `vX.Y.Z-mallard` from `leobrqz/Mallard` are
  accepted; drafts, prereleases, downgrades and same-version reinstalls are
  rejected. The source/Linux development build can check GitHub and open the
  release page, but automatic install is limited to the frozen Windows
  portable executable (`Mallard.exe`).
- Runtime profile data in `app\config` (configuration, SQLite databases,
  worlds, backups, generated credentials and certificates) is never part of an
  update package or replaced by one. Seed files such as `version.json` are
  updated; an existing custom `logging.json`/`motd_format.json` is preserved.

## Verification and rollback

1. `update-manifest.json` is authenticated with the detached base64 Ed25519
   signature in `update-manifest.sig`. The public key is embedded in
   `app/classes/mallard/updater.py`; the private key is kept outside the
   repository (default `~/.config/mallard/release-signing-key.pem`, override
   with `MALLARD_SIGNING_KEY` or `--signing-key`).
2. The manifest pins schema, product (`mallard`), channel (`stable`), platform
   (`windows-x64`), version, tag, asset name, byte size, SHA-256 and release
   URL. Download URLs are constructed from repository/tag/asset names and every
   HTTP redirect must stay on HTTPS GitHub hosts.
3. The downloaded ZIP must match the signed size/SHA-256. Extraction rejects
   encrypted entries, symlinks, absolute paths, backslashes, `..`, duplicate
   or case-colliding names, oversized packages and any path outside the known
   portable application layout (`Mallard.exe`, `cli/mallard.exe`,
   `mallard-tray.exe`, docs, compiled SPA, migrations, translations and seed
   config only).
4. On install, the running backend stages the verified payload, writes
   `app/config/update/apply-request.json`, copies itself to
   `app/config/update/mallard-update-helper-*.exe`, launches that helper in
   `--apply-update` mode and exits. The helper checks the request again, waits
   for the old process to exit, moves application files to a rollback backup,
   swaps in the new files, restores `app/migrations/status`, relaunches
   `Mallard.exe` with the original arguments and polls `/api/v2/` until it
   reports the expected new version.
5. On success the staged/backup files are removed and the next startup cleans
   up the helper executable. If the new version exits or fails to answer
   within 90 seconds, the helper terminates it, restores the previous files,
   relaunches the previous version and records `update/last-error.json`; the
   Updates card shows the rollback message on the next status request.
6. API access requires a superuser session (`GET status`, `POST check`);
   starting an install additionally requires an interactive session, not an
   API key. The existing same-origin CSRF check also applies to POST requests.

## Maintainer release process

1. Bump the version in sync:
   - `app/config/version.json` (`major`, `minor`, `sub`)
   - `scripts/package_release.py` `DEFAULT_VERSION`
   - `scripts/verify_release.py` `version`
2. Build the frozen executables on Windows:
   ```powershell
   python scripts/build_windows_exe.py
   ```
3. Build and sign the archives:
   ```powershell
   python scripts/package_release.py
   ```
   Keep the Ed25519 private key outside the repository. The script refuses to
   sign with a key inside the repository or one whose public key does not
   match `PUBLIC_KEY_B64` in `app/classes/mallard/updater.py`. Use
   `--skip-update-manifest` only for unsigned local test builds.
4. Verify on a clean profile (port 8443 free). Pass `--runtime-dir` pointing at
   an already-approved portable folder if you want to reuse the same Windows
   Firewall rule instead of a new path:
   ```powershell
   python scripts/verify_release.py --runtime-dir <stable-extracted-folder>
   ```
5. Commit/push the source and publish a **stable, latest** GitHub release on
   the exact pushed commit with all five assets:
   - `Mallard-<version>-portable-win64.zip`
   - `Mallard-<version>-source.zip`
   - `update-manifest.json`
   - `update-manifest.sig`
   - `SHA256SUMS.txt`

   Never mark an update release prerelease or draft; the updater rejects both.
   If an asset must change after publishing, bump the version and sign a new
   manifest — the signature covers the manifest bytes, size and SHA-256.
6. After publishing, test the live check from an older disposable portable copy
   (patch its `app/config/version.json` to a lower version), confirm the
   Updates card shows the new stable version, then verify download, helper
   swap, `/api/v2/` version change and preserved profile data. Keep the test
   folder in a writable path and delete it afterwards.
