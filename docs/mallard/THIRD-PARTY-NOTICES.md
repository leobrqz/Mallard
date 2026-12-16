# Third-party notices

Mallard itself is licensed under GNU GPLv3 (`LICENSE`), as a derivative of
Crafty Controller 4 v4.11.1 (GPLv3; see `NOTICE.md` and `PROVENANCE.md`).

The Windows portable bundle and release archives include the components below.
Versions reflect the Mallard 4.12.0 build; exact Python and npm resolution is
pinned by `requirements.txt`, `cli/pyproject.toml`, `mallard/frontend/package-lock.json`
and `tray/Cargo.lock` in the complete corresponding source archive.

## Frozen Windows executables

The portable bundle contains three native Windows x64 executables:

- `Mallard.exe` — the Mallard backend, Tornado web server and bundled CPython
  runtime, frozen with PyInstaller `--onefile`.
- `cli/mallard.exe` — the official `mallard` CLI, frozen with PyInstaller
  `--onefile` (standard library only).
- `mallard-tray.exe` — the original Mallard Windows notification-area tray
  written in Rust.

End users do not install Python, pip, Node.js or Rust.

### CPython runtime

Each frozen executable embeds a Python 3.14.5 runtime (64-bit Windows,
CPython, © Python Software Foundation) under the Python Software Foundation
License Version 2 (PSF-2.0), https://docs.python.org/3/license.html. The
runtime includes CPython's standard extension libraries distributed under
their own permissive licenses, including OpenSSL 3.0.20 (Apache-2.0), SQLite
3.50.4 (public domain), zlib (zlib License), bzip2 (bzip2-1.0.6), libffi
(MIT), XZ Utils/liblzma (0BSD/public domain), Expat (MIT), mpdecimal
(BSD-2-Clause) and Unicode data (Unicode License).

### PyInstaller bootloader

The frozen executables are produced with PyInstaller 6.22.3 and embed the
PyInstaller bootloader. PyInstaller is licensed under GPL-2.0-or-later with a
special exception permitting bundled applications to be distributed under any
license, including GPLv3; see https://pyinstaller.org/en/stable/license.html.
The bootloader is build tooling and does not change Mallard's GPLv3 license.

### Python runtime dependencies bundled in `Mallard.exe`

The frozen backend bundles the installed runtime packages used by Mallard
(including their compiled extensions and data files) together with their
license metadata (`*.dist-info`):

| Package | Bundled version | License |
| --- | --- | --- |
| `aiofiles` | 24.1.0 | Apache-2.0 |
| `anyio` | 4.9.0 | MIT |
| `APScheduler` | 3.10.4 | MIT |
| `argon2-cffi` / `argon2-cffi-bindings` | 23.1.0 / 26.2.0 | MIT |
| `asn1crypto` | 1.5.1 | MIT |
| `attrs` | 26.1.0 | MIT |
| `cbor2` | 6.3.0 | MIT |
| `certifi` | 2026.11.20 | MPL-2.0 |
| `cffi` / `pycparser` | 2.1.1 / 3.12 | MIT-0 / BSD-3-Clause |
| `charset-normalizer` | 3.5.3 | MIT |
| `colorama` | 0.4.6 | BSD-3-Clause |
| `croniter` | 1.4.1 | MIT |
| `cryptography` | 48.0.0 | Apache-2.0 OR BSD-3-Clause |
| `h11` | 0.16.0 | MIT |
| `httpcore` / `httpx` | 1.0.9 / 0.28.1 | BSD-3-Clause |
| `idna` | 3.22 | BSD-3-Clause |
| `Jinja2` / `MarkupSafe` | 3.1.6 / 3.0.4 | BSD-3-Clause |
| `jsonschema` / `jsonschema-specifications` | 4.19.1 / 2025.9.1 | MIT |
| `libgravatar` | 1.0.4 | GPL-3.0 |
| `nh3` | 0.2.14 | MIT |
| `orjson` | 3.11.4 | Apache-2.0 OR MIT |
| `packaging` | 24.2 | Apache-2.0 OR BSD-2-Clause |
| `peewee` | 3.13.0 | MIT |
| `pillow` | 12.2.0 | MIT-CMU (HPND) |
| `prometheus-client` | 0.17.1 | Apache-2.0 |
| `psutil` | 5.9.5 | BSD-3-Clause |
| `Pygments` | 2.21.0 | BSD-2-Clause |
| `pyOpenSSL` | 26.2.0 | Apache-2.0 |
| `PyJWT` | 2.8.0 | MIT |
| `pyotp` | 2.9.0 | MIT |
| `python-dateutil` / `six` | 4.0.0 / 1.17.0 | BSD-3-Clause / MIT |
| `pytz` / `tzdata` | 2026.6 / 2026.6 | MIT / Apache-2.0 |
| `referencing` / `rpds-py` | 0.37.0 / 2026.9.1 | MIT |
| `requests` / `urllib3` | 2.32.4 / 2.8.1 | Apache-2.0 / MIT |
| `sniffio` | 1.3.1 | MIT OR Apache-2.0 |
| `termcolor` | 1.1.0 | MIT |
| `tornado` | 6.5.4 | Apache-2.0 |
| `tzlocal` | 5.1 | MIT |
| `webauthn` | 2.0.0 | BSD-3-Clause |

`libgravatar` is GPLv3, compatible with Mallard's GPLv3 distribution. Full
license texts for these packages are available from their published
distributions and PyPI project pages; builds do not modify their code.

### Rust tray crates (`mallard-tray.exe`)

`mallard-tray.exe` statically links the dependencies pinned in
`tray/Cargo.lock` (139 transitive crates; direct dependencies `reqwest` with
rustls, `serde`, `serde_json`, `url` and `windows`). Their licenses are
permissive and GPLv3-compatible: predominantly MIT, Apache-2.0, BSD-3-Clause,
ISC, Zlib, Unicode-3.0, Unlicense/MIT and CDLA-Permissive-2.0, with `r-efi`
offering MIT/Apache-2.0 alternatives to LGPL-2.1-or-later. Crate sources and
license texts are published on crates.io under the versions in `Cargo.lock`.

## Compiled web interface (`app/frontend/static/mallard/`)

The compiled Mallard SPA in the portable bundle includes:

| Component | Version | License | Use |
| --- | --- | --- | --- |
| Svelte | 5.61.1 | MIT | compiled UI runtime |
| `@lucide/svelte` | 1.92.0 | ISC | tree-shaken icon components |
| Apache ECharts / zrender / tslib | 5.6.0 / 5.6.1 / 2.3.0 | Apache-2.0 / BSD-3-Clause / 0BSD | lazy-loaded charts |
| Inter (`@fontsource-variable/inter`) | 5.3.2 | SIL OFL 1.1 | bundled WOFF2 font subsets |
| JetBrains Mono (`@fontsource-variable/jetbrains-mono`) | 5.3.1 | SIL OFL 1.1 | bundled WOFF2 font subsets |
| Tailwind CSS | 4.x | MIT | compiled utility CSS |

Vite, TypeScript, svelte-check and Tailwind's Vite plugin are build-time
dependencies only and are not shipped as separate runtime components. The
Mallard name, duck mark (`favicon.svg`, `favicon.ico`, `DuckLogo.svelte`) and
interface design are original Mallard work under GPLv3. No upstream Crafty web
templates, fonts or legacy assets are included.

## Optional Paper bridge plugin

`mallard/bridge-plugin/` is original Mallard source (GPLv3) compiled against
the Paper API (GPLv3) for Minecraft 1.21.4. Its compiled JAR is optional, is
not part of the portable archive, and is built separately by the operator; see
`mallard/bridge-plugin/README.md`.

## Repository and license texts

- Mallard license: `LICENSE` (GNU GPLv3).
- Upstream Crafty attribution/provenance: `NOTICE.md`, `docs/mallard/PROVENANCE.md`,
  `docs/mallard/UPSTREAM_README.md`.
- Exact Python pins: `requirements.txt`; CLI stdlib-only (`cli/pyproject.toml`).
- Exact frontend pins: `mallard/frontend/package-lock.json`.
- Exact tray pins: `tray/Cargo.lock`.

This notice summarizes bundled third-party software for convenience; it does
not replace the full license texts published by each project.
