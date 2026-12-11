"""AI staff roster — factory profiles plus display overlays in memory/.

Ids are stable. Overrides never leave memory/staff-overrides.json.
These cards are fictional AI roles, not real people.
"""

from __future__ import annotations

import json
import re
import threading
from pathlib import Path
from typing import Any

from agent.data import JARVIS_ROOT, memory_dir
from agent.guardrails import assert_memory_path

STAFF_DIR = JARVIS_ROOT / "data" / "staff"
OVERRIDE_NAME = "staff-overrides.json"
ORDER = (
    "you",
    "gilvor",
    "architect",
    "forge",
    "signal",
    "sentinel",
    "quill",
)
_ID_RE = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
_LOCK = threading.RLock()
# Live presence: id -> idle | in meeting | speaking | on job | you
_presence: dict[str, str] = {}


class StaffError(Exception):
    def __init__(self, message: str, code: str = "staff_error") -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _overrides_path() -> Path:
    return assert_memory_path(memory_dir() / OVERRIDE_NAME)


def _load_overrides() -> dict[str, dict[str, str]]:
    path = memory_dir() / OVERRIDE_NAME
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(data, dict):
        return {}
    out: dict[str, dict[str, str]] = {}
    for key, value in data.items():
        if not isinstance(key, str) or not _ID_RE.fullmatch(key):
            continue
        if not isinstance(value, dict):
            continue
        row: dict[str, str] = {}
        for field in ("callsign", "role"):
            raw = value.get(field)
            if isinstance(raw, str) and raw.strip():
                row[field] = raw.strip()[:80]
        if row:
            out[key] = row
    return out


def _save_overrides(data: dict[str, dict[str, str]]) -> None:
    path = _overrides_path()
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _defaults() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    if not STAFF_DIR.is_dir():
        return rows
    by_id: dict[str, dict[str, Any]] = {}
    for path in STAFF_DIR.glob("*.json"):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(payload, dict):
            continue
        sid = str(payload.get("id") or "").strip()
        if not _ID_RE.fullmatch(sid):
            continue
        by_id[sid] = payload
    for sid in ORDER:
        if sid in by_id:
            rows.append(by_id.pop(sid))
    for sid in sorted(by_id):
        rows.append(by_id[sid])
    return rows


def initials_for(callsign: str) -> str:
    words = [part for part in re.split(r"\s+", (callsign or "").strip()) if part]
    if not words:
        return "?"
    if len(words) == 1:
        token = words[0]
        return (token[:2] if len(token) > 1 else token[:1]).upper()
    return "".join(word[0] for word in words[:2]).upper()


def set_presence(mapping: dict[str, str]) -> None:
    """Replace live presence chips. Unknown ids are ignored."""
    allowed = {
        "idle",
        "in meeting",
        "speaking",
        "on job",
        "you",
    }
    with _LOCK:
        _presence.clear()
        for sid, status in mapping.items():
            if sid in ORDER and status in allowed:
                _presence[sid] = status


def clear_presence() -> None:
    with _LOCK:
        _presence.clear()


def _status_for(sid: str, renameable: bool) -> str:
    with _LOCK:
        live = _presence.get(sid)
    if live:
        return live
    if sid == "you" or not renameable:
        return "you" if sid == "you" else "idle"
    return "idle"


def list_staff() -> list[dict[str, Any]]:
    overlays = _load_overrides()
    out: list[dict[str, Any]] = []
    for raw in _defaults():
        sid = str(raw.get("id") or "")
        renameable = bool(raw.get("renameable", sid != "you"))
        overlay = overlays.get(sid) or {}
        callsign = overlay.get("callsign") or str(raw.get("callsign") or sid)
        role = overlay.get("role") or str(raw.get("role") or "")
        out.append(
            {
                "id": sid,
                "callsign": callsign,
                "role": role,
                "department": str(raw.get("department") or ""),
                "reports_to": raw.get("reports_to"),
                "focus": str(raw.get("focus") or ""),
                "style": str(raw.get("style") or ""),
                "renameable": renameable and sid != "you",
                "overridden": bool(overlay),
                "initials": initials_for(callsign),
                "status": _status_for(sid, renameable and sid != "you"),
                "ai": sid != "you",
            }
        )
    return out


def get_staff(staff_id: str) -> dict[str, Any] | None:
    for row in list_staff():
        if row["id"] == staff_id:
            return row
    return None


def patch_staff(staff_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    row = get_staff(staff_id)
    if row is None:
        raise StaffError("Unknown staff id.", code="not_found")
    if not row["renameable"]:
        raise StaffError("The manager card is not renameable.", code="not_renameable")
    if payload.get("reset"):
        overlays = _load_overrides()
        overlays.pop(staff_id, None)
        _save_overrides(overlays)
        updated = get_staff(staff_id)
        assert updated is not None
        return updated

    overlays = _load_overrides()
    current = dict(overlays.get(staff_id) or {})
    if "callsign" in payload:
        name = str(payload.get("callsign") or "").strip()
        if not name:
            raise StaffError("Display name cannot be empty.", code="bad_name")
        current["callsign"] = name[:40]
    if "role" in payload:
        role = str(payload.get("role") or "").strip()
        if not role:
            raise StaffError("Role cannot be empty.", code="bad_role")
        current["role"] = role[:80]
    if not current:
        raise StaffError("Nothing to update.", code="empty")
    overlays[staff_id] = current
    _save_overrides(overlays)
    updated = get_staff(staff_id)
    assert updated is not None
    return updated
