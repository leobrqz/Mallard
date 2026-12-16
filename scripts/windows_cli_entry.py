"""PyInstaller entry point for the frozen Windows ``mallard.exe`` CLI.

The package uses relative imports, so the frozen executable needs a top-level
launcher that imports ``mallard_cli.main`` as a package module instead of
running ``main.py`` directly as ``__main__``.
"""

from mallard_cli.main import main

if __name__ == "__main__":
    raise SystemExit(main())
