"""Single choke point for vault data paths (demo vs real).

JARVIS_DEMO defaults to "1". Set JARVIS_DEMO=0 and provide env roots to
index real folders later. Never hardcode home paths here.
"""

from __future__ import annotations

import os
from pathlib import Path

# jarvis/ root (parent of agent/)
JARVIS_ROOT = Path(__file__).resolve().parent.parent
DEMO_FIXTURES = JARVIS_ROOT / "data" / "fixtures"

# Env placeholders for real vault roots (used when JARVIS_DEMO=0)
ENV_VAULT_CLIENTS = "GILVOR_VAULT_CLIENTS"
ENV_VAULT_NOTES = "GILVOR_VAULT_NOTES"
ENV_VAULT_EXTRA = "GILVOR_VAULT_EXTRA"


def is_demo() -> bool:
    """True unless JARVIS_DEMO is explicitly set to \"0\"."""
    return os.environ.get("JARVIS_DEMO", "1") != "0"


def vault_roots() -> list[Path]:
    """Return existing vault root directories to index.

    Demo mode indexes fixtures under jarvis/data/fixtures/.
    Real mode reads GILVOR_VAULT_CLIENTS, GILVOR_VAULT_NOTES, and
    optional GILVOR_VAULT_EXTRA from the environment.
    """
    if is_demo():
        candidates = (
            DEMO_FIXTURES / "Clients",
            DEMO_FIXTURES / "Notes",
            DEMO_FIXTURES / "Tools",
        )
        return [path for path in candidates if path.is_dir()]

    roots: list[Path] = []
    for key in (ENV_VAULT_CLIENTS, ENV_VAULT_NOTES, ENV_VAULT_EXTRA):
        raw = os.environ.get(key, "").strip()
        if not raw:
            continue
        path = Path(raw).expanduser()
        if path.is_dir():
            roots.append(path)
    return roots
