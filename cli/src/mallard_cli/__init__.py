"""Official Mallard CLI for operators and AI agents.

The CLI only talks to the same authenticated backend/API used by the Mallard
web interface. It never opens the panel database, server directories or
Crafty configuration files directly.
"""

__version__ = "1.0.0"
SCHEMA_VERSION = "1.0"
PRODUCT = "mallard-cli"
