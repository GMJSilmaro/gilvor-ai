"""Single choke point for vault data paths (demo vs real).

JARVIS_DEMO defaults to "1". Set JARVIS_DEMO=0 and provide env roots to
index real folders later. Never hardcode home paths here.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

# jarvis/ root (parent of agent/)
JARVIS_ROOT = Path(__file__).resolve().parent.parent
DEMO_FIXTURES = JARVIS_ROOT / "data" / "fixtures"
MEMORY_DIR = JARVIS_ROOT / "memory"
PROMPT_PATH = JARVIS_ROOT / "prompt.md"
CLAUDE_PATH = JARVIS_ROOT / "CLAUDE.md"

# Env placeholders for real vault roots (used when JARVIS_DEMO=0)
ENV_VAULT_CLIENTS = "GILVOR_VAULT_CLIENTS"
ENV_VAULT_NOTES = "GILVOR_VAULT_NOTES"
ENV_VAULT_EXTRA = "GILVOR_VAULT_EXTRA"
ENV_INBOX = "GILVOR_INBOX_PATH"
ENV_CALENDAR = "GILVOR_CALENDAR_PATH"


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


def memory_dir() -> Path:
    """Only writable data location for remember()."""
    MEMORY_DIR.mkdir(parents=True, exist_ok=True)
    return MEMORY_DIR


def load_prompt() -> str:
    if PROMPT_PATH.is_file():
        return PROMPT_PATH.read_text(encoding="utf-8")
    return "You are GILVOR. Be calm, concise, and factual."


def load_claude() -> str:
    """Session identity — loaded every ask/LLM turn."""
    if CLAUDE_PATH.is_file():
        return CLAUDE_PATH.read_text(encoding="utf-8")
    return (
        "User: Gilbert Silmaro — Software Engineer / Technical Lead Consultant. "
        "Clients: ISMS Finden, BIR EIS Projects, FSM SAS&ME. Pricing developing."
    )


def load_session_context() -> str:
    """CLAUDE.md + prompt.md for every session."""
    from agent.guardrails import session_system_prompt

    return session_system_prompt(load_claude(), load_prompt())


def _load_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def inbox_path() -> Path:
    if is_demo():
        return DEMO_FIXTURES / "Day" / "inbox.json"
    raw = os.environ.get(ENV_INBOX, "").strip()
    return Path(raw).expanduser() if raw else DEMO_FIXTURES / "Day" / "inbox.json"


def calendar_path() -> Path:
    if is_demo():
        return DEMO_FIXTURES / "Day" / "calendar.json"
    raw = os.environ.get(ENV_CALENDAR, "").strip()
    return Path(raw).expanduser() if raw else DEMO_FIXTURES / "Day" / "calendar.json"


def load_inbox() -> dict[str, Any]:
    return _load_json(inbox_path())


def load_calendar() -> dict[str, Any]:
    return _load_json(calendar_path())


def llm_env_hint() -> str:
    """Non-secret hint for UI/health — never returns key material."""
    base = os.environ.get("GILVOR_LLM_BASE_URL", "").strip()
    model = os.environ.get("GILVOR_LLM_MODEL", "").strip() or "gpt-4o-mini"
    if not base:
        return "Set GILVOR_LLM_BASE_URL + GILVOR_LLM_API_KEY (+ optional GILVOR_LLM_MODEL)"
    return f"OpenAI-compatible · model={model}"
