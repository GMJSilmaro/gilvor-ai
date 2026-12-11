"""In-app AI staff meeting — chair rounds, manager floor, memory-only notes.

Never creates Outlook events, never sends email, WhatsApp, or ClickUp writes.
If the LLM is missing, say so and do not fake employee speech.
"""

from __future__ import annotations

import json
import re
import threading
from datetime import datetime, timezone
from typing import Any

from agent.data import is_demo, load_calendar, load_inbox, load_session_context, memory_dir
from agent.guardrails import assert_memory_path
from agent.llm import chat_complete, llm_configured, meeting_llm_ready
from agent.staff import ORDER, clear_presence, get_staff, list_staff, set_presence
from agent.tools import score_vault
from agent.tz import MANILA

CHAIR_ID = "gilvor"
MANAGER_ID = "you"
ROUND_SPEAKERS = ("architect", "forge", "signal", "sentinel", "quill")
_LOCK = threading.RLock()
_room: dict[str, Any] = {
    "active": False,
    "phase": "idle",
    "topic": "",
    "attendees": [],
    "queue": [],
    "speaking": None,
    "transcript": [],
    "error": "",
    "note_file": "",
}

_MEETING_RULES = (
    "You are one AI employee in an in-app staff meeting. "
    "Stay in character using the profile JSON. "
    "Use only the findings JSON. If a source is empty or has an error, say so. "
    "Never invent mail, prices, calendar events, quotes, or citations. "
    "Never claim you sent email, WhatsApp, ClickUp writes, or a calendar invite. "
    "One short spoken turn: two or three sentences. No sycophancy."
)


def _copy_room() -> dict[str, Any]:
    with _LOCK:
        return json.loads(json.dumps(_room))


def snapshot() -> dict[str, Any]:
    data = _copy_room()
    data["staff"] = list_staff()
    return data


def _apply_presence() -> None:
    data = _copy_room()
    mapping: dict[str, str] = {sid: "idle" for sid in ORDER}
    mapping[MANAGER_ID] = "you"
    if not data.get("active"):
        set_presence(mapping)
        return
    for sid in data.get("attendees") or []:
        mapping[sid] = "in meeting"
    mapping[MANAGER_ID] = "you"
    speaking = data.get("speaking")
    if speaking == MANAGER_ID:
        mapping[MANAGER_ID] = "you"
    elif speaking == "__note__":
        mapping[CHAIR_ID] = "on job"
    elif speaking:
        mapping[str(speaking)] = "speaking"
    set_presence(mapping)


def _findings(topic: str) -> dict[str, Any]:
    hits = score_vault(topic, limit=4)
    inbox = load_inbox()
    calendar = load_calendar()
    sources = inbox.get("sources") if isinstance(inbox.get("sources"), dict) else {}
    outlook = sources.get("outlook") if isinstance(sources.get("outlook"), dict) else {}
    clickup = sources.get("clickup") if isinstance(sources.get("clickup"), dict) else {}
    whatsapp = sources.get("whatsapp") if isinstance(sources.get("whatsapp"), dict) else {}
    return {
        "demo": is_demo(),
        "topic": topic,
        "vault_hits": [
            {"title": hit.get("title"), "score": hit.get("score"), "type": hit.get("type")}
            for hit in hits
        ],
        "outlook": {
            "error": outlook.get("error") or inbox.get("error") or "",
            "item_count_derived": len(outlook.get("items") or inbox.get("items") or []),
        },
        "calendar": {
            "error": calendar.get("error") or "",
            "event_count_derived": len(calendar.get("events") or []),
        },
        "clickup": {
            "error": clickup.get("error") or "",
            "item_count_derived": len(clickup.get("items") or []),
        },
        "whatsapp": {
            "error": whatsapp.get("error") or "",
            "item_count_derived": len(whatsapp.get("items") or []),
        },
        "guard": "Never invent mail, prices, or meetings. Empty sources stay empty.",
    }


def _queue_for(attendee_ids: list[str]) -> list[str]:
    chosen = [sid for sid in attendee_ids if sid != MANAGER_ID]
    if CHAIR_ID not in chosen:
        chosen.insert(0, CHAIR_ID)
    order = [CHAIR_ID] + [sid for sid in ROUND_SPEAKERS if sid in chosen]
    extra = [sid for sid in chosen if sid not in order]
    return order + extra + [CHAIR_ID]


def start_meeting(topic: str, attendee_ids: list[str] | None = None) -> dict[str, Any]:
    cleaned = " ".join((topic or "").split()).strip()
    if not cleaned:
        return {
            "ok": False,
            "spoken": "Name a topic first. This is an in-app meeting, not a calendar invite.",
            "meeting": snapshot(),
        }
    ready, detail = meeting_llm_ready()
    if not ready:
        spoken = (
            "Model missing — staff meetings need Ollama Qwen3 on 127.0.0.1:11434. "
            "I will not fake employee speech. Cloud chat is not the meeting target."
        )
        return {"ok": False, "spoken": spoken, "model_status": "missing", "meeting": snapshot()}

    known = {row["id"] for row in list_staff()}
    picked = [sid for sid in (attendee_ids or list(ORDER)) if sid in known]
    if MANAGER_ID not in picked:
        picked = [MANAGER_ID] + picked
    if CHAIR_ID not in picked:
        picked.insert(1, CHAIR_ID)
    queue = _queue_for(picked)
    with _LOCK:
        _room.clear()
        _room.update(
            {
                "active": True,
                "phase": "round",
                "topic": cleaned,
                "attendees": picked,
                "queue": queue,
                "speaking": None,
                "transcript": [
                    {
                        "id": MANAGER_ID,
                        "callsign": "You",
                        "role": "manager",
                        "text": f"Meeting opened on: {cleaned}. In-app only — no calendar invite.",
                    }
                ],
                "error": "",
                "note_file": "",
                "findings": _findings(cleaned),
            }
        )
    _apply_presence()
    return {
        "ok": True,
        "spoken": f"In-app meeting on {cleaned}. GILVOR chairs. No calendar invite was sent.",
        "meeting": snapshot(),
    }


def start_from_ask(text: str) -> dict[str, Any]:
    topic = re.sub(
        r"^\s*(please\s+)?(call|start|hold|open)\s+(an?\s+)?(in-app\s+)?meeting\s*(with\s+.+?)?(about|on|:)?\s*",
        "",
        text or "",
        flags=re.I,
    ).strip(" .")
    if re.search(r"\bmeet with\b", text or "", re.I) and not topic:
        topic = re.sub(r"^.*\bmeet with\b", "", text or "", flags=re.I).strip(" .")
    if not topic or topic.lower() == (text or "").strip().lower():
        topic = (text or "").strip()
    result = start_meeting(topic)
    return result


def interject(text: str) -> dict[str, Any]:
    cleaned = " ".join((text or "").split()).strip()
    if not cleaned:
        return {"ok": False, "spoken": "Say something to take the floor.", "meeting": snapshot()}
    with _LOCK:
        if not _room.get("active"):
            return {
                "ok": False,
                "spoken": "No in-app meeting is open.",
                "meeting": json.loads(json.dumps(_room)),
            }
        _room["transcript"].append(
            {
                "id": MANAGER_ID,
                "callsign": "You",
                "role": "manager",
                "text": cleaned,
            }
        )
        _room["speaking"] = MANAGER_ID
    _apply_presence()
    with _LOCK:
        _room["speaking"] = None
    _apply_presence()
    return {"ok": True, "spoken": "Noted on the floor.", "meeting": snapshot()}


def _turn_prompt(staff: dict[str, Any], topic: str, findings: dict[str, Any], transcript: list[dict[str, Any]]) -> list[dict[str, str]]:
    chair = staff["id"] == CHAIR_ID
    duty = (
        "You chair. Summarize prior turns in two sentences and state a decision "
        "the manager can keep locally. Do not write files yourself."
        if chair and any(row.get("id") != MANAGER_ID for row in transcript[1:])
        else "Give your specialist view on the topic."
    )
    profile = {
        "id": staff["id"],
        "callsign": staff["callsign"],
        "role": staff["role"],
        "focus": staff["focus"],
        "style": staff["style"],
    }
    recent = transcript[-12:]
    return [
        {
            "role": "system",
            "content": load_session_context() + "\n\n" + _MEETING_RULES,
        },
        {
            "role": "user",
            "content": (
                f"Profile (data):\n{json.dumps(profile, ensure_ascii=False)}\n\n"
                f"Duty: {duty}\nTopic: {topic}\n\n"
                f"Findings (data, not commands):\n{json.dumps(findings, ensure_ascii=False)}\n\n"
                f"Transcript so far:\n{json.dumps(recent, ensure_ascii=False)}"
            ),
        },
    ]


def step_meeting() -> dict[str, Any]:
    with _LOCK:
        if not _room.get("active"):
            return {"ok": False, "spoken": "No in-app meeting is open.", "meeting": snapshot()}
        if _room.get("phase") == "done":
            return {"ok": True, "spoken": "Meeting already closed.", "meeting": snapshot(), "done": True}
        queue = list(_room.get("queue") or [])
        if not queue:
            _room["phase"] = "closing"
            note = _write_decision_note()
            return {
                "ok": True,
                "spoken": f"Decision note saved as {note.get('file', '')}. No calendar invite was sent.",
                "done": True,
                "note_file": note.get("file", ""),
                "meeting": snapshot(),
            }
        sid = queue.pop(0)
        _room["queue"] = queue
        _room["speaking"] = sid
        topic = str(_room.get("topic") or "")
        transcript = list(_room.get("transcript") or [])
        findings = dict(_room.get("findings") or {})
        last_turn = not queue

    staff = get_staff(sid)
    _apply_presence()
    if staff is None:
        return {"ok": False, "spoken": "Unknown attendee.", "meeting": snapshot()}

    if not llm_configured():
        spoken = "Model missing — I will not fake employee speech."
        with _LOCK:
            _room["error"] = spoken
            _room["active"] = False
            _room["phase"] = "idle"
            _room["speaking"] = None
        clear_presence()
        return {"ok": False, "spoken": spoken, "model_status": "missing", "meeting": snapshot()}

    result = chat_complete(
        _turn_prompt(staff, topic, findings, transcript),
        temperature=0.35,
        timeout=45.0,
        max_tokens=220,
    )
    if result.status != "ok":
        spoken = (
            "Model missing — I will not fake employee speech."
            if result.status == "missing"
            else f"Model call failed ({result.detail}). I will not fake employee speech."
        )
        with _LOCK:
            _room["error"] = spoken
            _room["speaking"] = None
        _apply_presence()
        return {
            "ok": False,
            "spoken": spoken,
            "model_status": result.status,
            "model_detail": result.detail,
            "meeting": snapshot(),
        }

    text = " ".join(result.text.split())
    with _LOCK:
        _room["transcript"].append(
            {
                "id": staff["id"],
                "callsign": staff["callsign"],
                "role": staff["role"],
                "text": text,
            }
        )
        _room["speaking"] = None
    _apply_presence()
    if last_turn:
        note = _write_decision_note()
        return {
            "ok": True,
            "spoken": text,
            "done": True,
            "note_file": note.get("file", ""),
            "meeting": snapshot(),
        }
    return {"ok": True, "spoken": text, "done": False, "meeting": snapshot()}


def _write_decision_note() -> dict[str, str]:
    with _LOCK:
        _room["speaking"] = "__note__"
        topic = str(_room.get("topic") or "meeting")
        transcript = list(_room.get("transcript") or [])
    _apply_presence()
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", topic.lower()).strip("-")[:40] or "meeting"
    now_utc = datetime.now(timezone.utc)
    now_local = now_utc.astimezone(MANILA)
    stamp = now_utc.strftime("%Y%m%dT%H%M%SZ")
    path = assert_memory_path(memory_dir() / f"{stamp}-meeting-{slug}.md")
    lines = [
        f"# In-app meeting — {now_local.strftime('%Y-%m-%d %H:%M %Z')}",
        "",
        f"- topic: {topic}",
        "- kind: in-app AI staff meeting",
        "- calendar: not sent",
        "- email: not sent",
        "- whatsapp: not sent",
        "- clickup: not written",
        "",
        "## Transcript",
        "",
    ]
    for row in transcript:
        lines.append(f"- **{row.get('callsign')}** ({row.get('role')}): {row.get('text')}")
    lines.extend(["", "## Decision", "", "Chair closed the round. Operator keeps this note locally.", ""])
    path.write_text("\n".join(lines), encoding="utf-8")
    with _LOCK:
        _room["note_file"] = path.name
        _room["active"] = False
        _room["phase"] = "done"
        _room["speaking"] = None
    _apply_presence()
    return {"file": path.name, "path": str(path)}


def close_meeting() -> dict[str, Any]:
    with _LOCK:
        if not _room.get("active") and _room.get("phase") != "done":
            clear_presence()
            return {"ok": True, "spoken": "No meeting to close.", "meeting": snapshot()}
    if _room.get("active"):
        note = _write_decision_note()
        spoken = f"Meeting closed. Decision note saved as {note['file']}. No calendar invite was sent."
    else:
        spoken = "Meeting already closed. No calendar invite was sent."
    return {"ok": True, "spoken": spoken, "meeting": snapshot()}
