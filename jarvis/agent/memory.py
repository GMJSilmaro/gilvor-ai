"""Persistent notes under jarvis/memory/ only — one dated markdown file per fact.

Writes are never silent: callers must announce what was stored aloud.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from agent.data import memory_dir
from agent.guardrails import assert_memory_path

MANILA = ZoneInfo("Asia/Manila")


def _slug(text: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "-", text.strip().lower()).strip("-")
    return (cleaned or "note")[:48]


def _extract_fact(text: str) -> str:
    note = (text or "").strip()
    if not note:
        raise ValueError("nothing to remember")
    note = re.sub(r"^(remember( that)?[:\s]+)", "", note, flags=re.I).strip()
    if not note:
        raise ValueError("nothing to remember")
    return note


def list_memories(limit: int = 20) -> list[dict[str, str]]:
    """Read-only listing — never writes."""
    root = memory_dir()
    files = sorted(
        (p for p in root.glob("*.md") if p.name != "README.md"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    out: list[dict[str, str]] = []
    for path in files[:limit]:
        try:
            body = path.read_text(encoding="utf-8")
        except OSError:
            continue
        out.append({"file": path.name, "path": str(path), "preview": body[:280]})
    return out


def remember(text: str) -> dict[str, str]:
    """Write one dated markdown fact under memory/.

    Raises ValueError on empty input. Raises PermissionError if the path
    would escape memory/. Callers must speak the saved fact aloud —
    this function itself does not speak, but returns fields for that.
    """
    note = _extract_fact(text)
    root = memory_dir().resolve()

    now_utc = datetime.now(timezone.utc)
    now_local = now_utc.astimezone(MANILA)
    stamp = now_utc.strftime("%Y%m%dT%H%M%SZ")
    date_local = now_local.strftime("%Y-%m-%d")
    time_local = now_local.strftime("%H:%M %Z")

    path = assert_memory_path(root / f"{stamp}-{_slug(note)}.md")

    body = (
        f"# Memory — {date_local}\n\n"
        f"- saved_utc: {stamp}\n"
        f"- saved_local: {date_local} {time_local}\n"
        f"- source: gilbert\n\n"
        f"## Fact\n\n"
        f"{note}\n"
    )
    path.write_text(body, encoding="utf-8")
    return {
        "file": path.name,
        "path": str(path),
        "note": note,
        "date": date_local,
        "spoken_fact": note,
    }
