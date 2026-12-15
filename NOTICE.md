# NOTICE

Mallard
Copyright (C) 2026 Mallard contributors

This repository is a modified derivative of **Crafty Controller 4**:

- Project: Crafty Controller 4
- Source: https://gitlab.com/crafty-controller/crafty-4
- Imported revision: tag `v4.11.1`
- Commit SHA: `c5c08effa959d570075f951a364216ebd658ca22`
- Commit date: 2026-11-18 22:40:51 +0000
- Import date: 2026-12-15
- License: GNU General Public License v3.0 (`LICENSE` preserved from upstream)

Modifications made on 2026-12-15 by Mallard:

- Added the independent Mallard Svelte 5 / TypeScript / Vite / Tailwind interface under `mallard/frontend` and compiled assets under `app/frontend/static/mallard`.
- Added the Mallard Python backend slice in `app/classes/mallard/` and `app/classes/web/mallard_handlers.py`, and registered its page, API and WebSocket routes in `app/classes/web/tornado_handler.py`.
- Added documentation, provenance, inventory, test evidence and `.gitignore` entries for Mallard build/dependency output.

Crafty Controller's original license, copyright, warranty and attribution notices are preserved. The upstream README is preserved in `docs/mallard/UPSTREAM_README.md`. Mallard's new interface does not use upstream Crafty branding; legacy Crafty files and assets remain for the preserved original administration pages.

This program is free software: you can redistribute it and/or modify it under the terms of the GNU General Public License as published by the Free Software Foundation, version 3. It is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See `LICENSE` for the full text.
