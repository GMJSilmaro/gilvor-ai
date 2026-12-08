"""Persistent notes under jarvis/memory/ only."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path

from agent.data import memory_dir


def _slug(text: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "-", text.strip().lower()).strip("-")
    return (cleaned or "note")[:48]


def list_memories(limit: int = 20) -> list[dict[str, str]]:
    root = memory_dir()
    files = sorted(root.glob("*.md"), key=lambda p: p.stat().st_mtime, reverse=True)
    out: list[dict[str, str]] = []
    for path in files[:limit]:
        try:
            body = path.read_text(encoding="utf-8")
        except OSError:
            continue
        out.append({"file": path.name, "path": str(path), "preview": body[:280]})
    return out


def remember(text: str) -> dict[str, str]:
    """Write a memory note. Refuses empty content. Never writes outside memory/."""
    note = (text or "").strip()
    if not note:
        raise ValueError("nothing to remember")

    # Strip leading "remember:" if present
    note = re.sub(r"^(remember( that)?[:\s]+)", "", note, flags=re.I).strip()
    if not note:
        raise ValueError("nothing to remember")

    root = memory_dir().resolve()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    path = (root / f"{stamp}-{_slug(note)}.md").resolve()
    try:
        path.relative_to(root)
    except ValueError as exc:
        raise PermissionError("refusing write outside memory/") from exc

    body = (
        f"# Memory\n\n"
        f"- saved: {stamp}\n\n"
        f"{note}\n"
    )
    path.write_text(body, encoding="utf-8")
    return {"file": path.name, "path": str(path), "note": note}
