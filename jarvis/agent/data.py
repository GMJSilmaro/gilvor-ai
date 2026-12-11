"""Single choke point for vault data paths (demo vs real).

JARVIS_DEMO defaults to "1". Set JARVIS_DEMO=0 and provide vault roots
to index real folders. Live inbox is read-only Outlook mail, ClickUp
tasks due today or overdue, and spooled WhatsApp texts. Today's calendar
stays on Microsoft Graph. GILVOR_DAY_SOURCE=json is used only when both
JSON paths are set. Real mode never falls back to data/fixtures/Day.
One live source failing does not blank the others.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from agent.live_clickup import clickup_token_present, load_clickup_inbox
from agent.live_day import load_graph_calendar, load_graph_inbox, outlook_signin_state
from agent.live_whatsapp import load_whatsapp_inbox, whatsapp_config_present
from agent.llm import llm_kind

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
ENV_DAY_SOURCE = "GILVOR_DAY_SOURCE"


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
    """CLAUDE.md + prompt.md plus whether this process is demo or live."""
    # Inline import: guardrails imports data at module level.
    from agent.guardrails import session_system_prompt

    return session_system_prompt(load_claude(), load_prompt()) + "\n\n" + _runtime_mode_line()


def _runtime_mode_line() -> str:
    """Honest mode line for the model. No network, no secrets."""
    if is_demo():
        return "Runtime: demo fixtures are on. Do not pretend they are a live mailbox."
    state = outlook_signin_state()
    if state == "token_present":
        outlook = "Outlook mail and today's calendar are read-only."
    elif state == "missing_client":
        outlook = "Outlook is not signed in because the Graph client id is empty."
    else:
        outlook = "Outlook sign-in is still needed."
    if clickup_token_present():
        clickup = "ClickUp tasks are read-only."
    else:
        clickup = "ClickUp token is empty."
    if whatsapp_config_present():
        whatsapp = "WhatsApp texts appear only after a verified webhook."
    else:
        whatsapp = "WhatsApp is not configured."
    return (
        "Runtime: demo is off. The vault is local. "
        f"{outlook} {clickup} {whatsapp} "
        "Nothing is sent: no mail, no WhatsApp messages, no ClickUp writes. "
        "If a tool result has an error, say that error and do not invent items. "
        "Do not fall back to demo fixtures."
    )


def _load_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def day_source() -> str:
    """Where inbox and calendar load from: demo, json, or graph.

    JSON is used only when demo is off, GILVOR_DAY_SOURCE=json, and both
    JSON paths are set. Otherwise real mode is Graph, never demo fixtures.
    """
    if is_demo():
        return "demo"
    explicit = os.environ.get(ENV_DAY_SOURCE, "").strip().lower()
    inbox = os.environ.get(ENV_INBOX, "").strip()
    calendar = os.environ.get(ENV_CALENDAR, "").strip()
    if explicit == "json" and inbox and calendar:
        return "json"
    return "graph"


def inbox_path() -> Path | None:
    if is_demo():
        return DEMO_FIXTURES / "Day" / "inbox.json"
    raw = os.environ.get(ENV_INBOX, "").strip()
    return Path(raw).expanduser() if raw else None


def calendar_path() -> Path | None:
    if is_demo():
        return DEMO_FIXTURES / "Day" / "calendar.json"
    raw = os.environ.get(ENV_CALENDAR, "").strip()
    return Path(raw).expanduser() if raw else None


def load_inbox() -> dict[str, Any]:
    source = day_source()
    if source == "demo":
        return _load_json(DEMO_FIXTURES / "Day" / "inbox.json")
    if source == "json":
        return _load_explicit_json(os.environ.get(ENV_INBOX, ""), kind="inbox")
    return _load_live_inbox()


def _load_live_inbox() -> dict[str, Any]:
    """Outlook, ClickUp, and WhatsApp. A failed source stays on its own bucket."""
    buckets = {
        "outlook": _source_bucket(load_graph_inbox()),
        "clickup": _source_bucket(load_clickup_inbox()),
        "whatsapp": _source_bucket(load_whatsapp_inbox()),
    }
    items: list[dict[str, Any]] = []
    for key in ("outlook", "clickup", "whatsapp"):
        items.extend(buckets[key]["items"])
    return {"items": items, "source": "live", "sources": buckets}


def _source_bucket(payload: dict[str, Any]) -> dict[str, Any]:
    items = [dict(item) for item in payload.get("items") or [] if isinstance(item, dict)]
    bucket: dict[str, Any] = {"items": items}
    error = str(payload.get("error") or "").strip()
    if error:
        bucket["error"] = error
    return bucket


def load_calendar() -> dict[str, Any]:
    source = day_source()
    if source == "demo":
        return _load_json(DEMO_FIXTURES / "Day" / "calendar.json")
    if source == "json":
        return _load_explicit_json(os.environ.get(ENV_CALENDAR, ""), kind="calendar")
    return load_graph_calendar()


def _load_explicit_json(raw: str, *, kind: str) -> dict[str, Any]:
    """Load a caller-supplied JSON file. Missing files are not demo fixtures."""
    text = raw.strip()
    key = "items" if kind == "inbox" else "events"
    if not text:
        return {
            key: [],
            "error": f"{kind.capitalize()} JSON path is unset. Demo fixtures were not used.",
        }
    path = Path(text).expanduser()
    if not path.is_file():
        return {
            key: [],
            "error": f"{kind.capitalize()} JSON file is missing. Demo fixtures were not used.",
        }
    data = _load_json(path)
    data.setdefault(key, [])
    if kind == "calendar":
        data.setdefault("timezone", "Asia/Manila")
    return data


def llm_env_hint() -> str:
    """Non-secret hint for UI/health — never returns key material."""
    base = os.environ.get("GILVOR_LLM_BASE_URL", "").strip()
    model = os.environ.get("GILVOR_LLM_MODEL", "").strip() or "qwen3:8b"
    kind = llm_kind()
    if kind == "missing":
        return (
            "Prefer Ollama Qwen3 on http://127.0.0.1:11434/v1 "
            "(GILVOR_LLM_BASE_URL + dummy GILVOR_LLM_API_KEY, GILVOR_LLM_MODEL=qwen3:8b)"
        )
    if kind == "ollama":
        return f"Ollama loopback · model={model}"
    if kind == "loopback":
        return f"Loopback OpenAI-compatible · model={model}"
    return f"Cloud OpenAI-compatible fallback · model={model} · meetings prefer Ollama on 11434"
