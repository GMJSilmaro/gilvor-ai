"""Minimal .env loader (stdlib only). Never prints secret values."""

from __future__ import annotations

import os
import stat
from pathlib import Path

from agent.data import JARVIS_ROOT

ENV_PATH = JARVIS_ROOT / ".env"


def load_dotenv(path: Path | None = None) -> Path | None:
    """Load KEY=VALUE pairs into os.environ if not already set."""
    env_path = path or ENV_PATH
    if not env_path.is_file():
        return None
    try:
        text = env_path.read_text(encoding="utf-8")
    except OSError:
        return None
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip("'").strip('"')
        if not key:
            continue
        os.environ.setdefault(key, value)
    return env_path


def env_permission_warning(path: Path | None = None) -> str | None:
    """Return a warning if .env is group/world readable (prefer chmod 600)."""
    env_path = path or ENV_PATH
    if not env_path.is_file():
        return None
    try:
        mode = env_path.stat().st_mode
    except OSError:
        return None
    if mode & (stat.S_IRGRP | stat.S_IWGRP | stat.S_IROTH | stat.S_IWOTH):
        return f"{env_path} is readable by group/others — run: chmod 600 {env_path}"
    return None
