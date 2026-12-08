"""Text conversation router — person-first, last ~10 turns, tool + LLM fallback."""

from __future__ import annotations

import re
import threading
from dataclasses import dataclass, field
from typing import Any

from agent.data import is_demo, load_session_context
from agent.guardrails import check_user_request
from agent.llm import LlmResult, chat_complete, llm_configured
from agent.tools import ToolResult, run_tool, score_vault
from agent.vault import index_vault

MAX_TURNS = 10

GREETING_RE = re.compile(
    r"^\s*(hi|hello|hey|good\s+(morning|afternoon|evening)|howdy|yo)\b[\s!.]*$",
    re.I,
)
THANKS_RE = re.compile(r"^\s*(thanks|thank you|thx|cheers)\b", re.I)

# Explicit tool intents (order matters — more specific first)
INTENT_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("remember", re.compile(r"\bremember\b|\bsave (this|that)\b|\bnote that\b", re.I)),
    ("plan_day", re.compile(r"\bplan (my |the )?day\b|\bschedule\b|\bday plan\b", re.I)),
    ("brief_me", re.compile(r"\bbrief\b|\bcatch me up\b|\bsummary (of )?today\b", re.I)),
    ("read_inbox", re.compile(r"\binbox\b|\bmessages?\b|\bunread\b|\bwhatsapp\b", re.I)),
    ("research_web", re.compile(r"\bresearch\b|\blook up\b|\bweb\b|\bonline\b", re.I)),
    ("search_brain", re.compile(
        r"\b(find|search|vault|notes?|hubs?|graph|where is|linking)\b",
        re.I,
    )),
]


@dataclass
class Turn:
    role: str  # user | assistant
    text: str
    tool: str | None = None
    card: dict[str, Any] | None = None
    model_status: str | None = None


@dataclass
class Session:
    turns: list[Turn] = field(default_factory=list)
    last_tool: str | None = None
    last_card: dict[str, Any] | None = None
    last_hits: list[dict[str, Any]] = field(default_factory=list)


_sessions: dict[str, Session] = {}
_lock = threading.Lock()


def get_session(session_id: str) -> Session:
    with _lock:
        if session_id not in _sessions:
            _sessions[session_id] = Session()
        return _sessions[session_id]


def _trim(session: Session) -> None:
    if len(session.turns) > MAX_TURNS * 2:
        session.turns = session.turns[-(MAX_TURNS * 2) :]


def _followup_tool(text: str, session: Session) -> str | None:
    """Resolve short follow-ups from prior tool context."""
    low = text.lower().strip()
    if not session.last_tool:
        return None
    if re.search(r"\b(first|second|third|that one|the top|more|another|else)\b", low):
        return session.last_tool
    if low in {"yes", "yep", "ok", "okay", "do it", "go ahead"} and session.last_tool:
        return session.last_tool
    if re.search(r"\b(what about|and)\b", low) and len(low.split()) <= 8:
        return session.last_tool
    return None


def route_intent(text: str, session: Session) -> str:
    """Return tool name or 'converse'."""
    if GREETING_RE.match(text) or THANKS_RE.match(text):
        return "converse"

    follow = _followup_tool(text, session)
    # Follow-ups that look like new intents still win
    for name, pattern in INTENT_PATTERNS:
        if pattern.search(text):
            return name
    if follow:
        return follow

    # Memory list shortcuts
    if re.search(r"^\s*(memory|show memory|what (do you|should i) remember)\s*$", text, re.I):
        return "remember"

    # Score-based: if vault tokens hit hard, search; else converse
    hits = score_vault(text, limit=3)
    if hits and hits[0]["score"] >= 4.0:
        return "search_brain"
    return "converse"


def _spoken_differs(spoken: str, card: dict[str, Any]) -> None:
    """Light guard: ensure card title is not identical to spoken."""
    title = str(card.get("title") or "")
    if title.strip() == spoken.strip():
        card["title"] = f"{title} · details"


def _fallback_converse(text: str, session: Session, model: LlmResult) -> ToolResult:
    if GREETING_RE.match(text):
        spoken = "Gilbert. GILVOR online — vault and demo day stack ready."
        card = {
            "kind": "converse",
            "title": "Standing by",
            "subtitle": "Person-first · no vault search on greetings",
            "items": [
                {"label": "Try", "detail": "Brief me · Plan my day · Read inbox · Remember …"},
                {"label": "Clients", "detail": "ISMS Finden · BIR EIS Projects · FSM SAS&ME"},
            ],
        }
    elif THANKS_RE.match(text):
        spoken = "Anytime."
        card = {
            "kind": "converse",
            "title": "Acknowledged",
            "items": [{"label": "Next", "detail": "Brief, plan, inbox, or a vault search."}],
        }
    else:
        hits = score_vault(text, limit=4)
        spoken = (
            "Model missing — scored the vault instead of inventing an answer."
            if model.status != "ok"
            else "Here is a concise take from local context."
        )
        card = {
            "kind": "converse",
            "title": "Conversation",
            "subtitle": "Keyword / score fallback" if model.status != "ok" else "Local context",
            "items": [
                {
                    "label": h["title"],
                    "detail": f"score {h['score']} · {h['type']}",
                    "id": h["id"],
                }
                for h in hits
            ]
            or [{"label": "No strong vault hits", "detail": "Name a client, tool, or ask for a brief."}],
            "user": text,
        }
    return ToolResult("converse", spoken, card)


def _llm_converse(text: str, session: Session) -> tuple[ToolResult, LlmResult]:
    # CLAUDE.md + prompt.md loaded every session
    messages = [{"role": "system", "content": load_session_context()}]
    for turn in session.turns[-(MAX_TURNS * 2) :]:
        messages.append({"role": turn.role, "content": turn.text})
    messages.append({"role": "user", "content": text})

    result = chat_complete(messages)
    if result.status != "ok":
        return _fallback_converse(text, session, result), result

    # Spoken = first sentence-ish; card gets the rest (must differ)
    parts = re.split(r"(?<=[.!?])\s+", result.text.strip(), maxsplit=1)
    spoken = parts[0].strip()
    detail = parts[1].strip() if len(parts) > 1 else "See structured notes below."
    if detail == spoken:
        detail = "Additional detail withheld to keep spoken line distinct."
    card = {
        "kind": "converse",
        "title": "Reply",
        "subtitle": "Model",
        "items": [{"label": "Detail", "detail": detail}],
    }
    return ToolResult("converse", spoken, card), result


def handle_ask(text: str, session_id: str = "default") -> dict[str, Any]:
    cleaned = (text or "").strip()
    session = get_session(session_id)
    if not cleaned:
        return {
            "error": "empty",
            "spoken": "Say something first.",
            "card": {"kind": "error", "title": "Empty ask", "items": []},
            "model_status": "missing" if not llm_configured() else "ok",
            "model_badge": not llm_configured(),
            "turns": _export_turns(session),
        }

    guard = check_user_request(cleaned)
    if not guard.allowed:
        tool_result = ToolResult(
            "guardrail",
            guard.spoken,
            {
                "kind": "guardrail",
                "title": "Blocked by guardrail",
                "subtitle": guard.code,
                "items": [{"label": "Policy", "detail": guard.detail}],
            },
        )
        model_status = "missing" if not llm_configured() else "ok"
        model_detail = guard.code
        _spoken_differs(tool_result.spoken, tool_result.card)
        session.turns.append(Turn(role="user", text=cleaned))
        session.turns.append(
            Turn(
                role="assistant",
                text=tool_result.spoken,
                tool=tool_result.tool,
                card=tool_result.card,
                model_status=model_status,
            )
        )
        _trim(session)
        return {
            "spoken": tool_result.spoken,
            "card": tool_result.card,
            "tool": tool_result.tool,
            "model_status": model_status,
            "model_detail": model_detail,
            "model_badge": model_status != "ok",
            "intent": "guardrail",
            "turns": _export_turns(session),
            "demo": is_demo(),
        }

    intent = route_intent(cleaned, session)
    index = index_vault()
    model_status = "missing" if not llm_configured() else "ok"
    model_detail = ""
    tool_result: ToolResult

    if intent == "converse":
        tool_result, llm_res = _llm_converse(cleaned, session)
        model_status = llm_res.status
        model_detail = llm_res.detail
    else:
        tool_result = run_tool(intent, cleaned, index=index)
        # Tools stay deterministic; badge reflects config only (no fake model prose)
        if llm_configured():
            model_status = "ok"
            model_detail = "configured (tools do not invent via model)"
        else:
            model_status = "missing"
            model_detail = "GILVOR_LLM_BASE_URL/API_KEY unset"

    _spoken_differs(tool_result.spoken, tool_result.card)

    session.turns.append(Turn(role="user", text=cleaned))
    session.turns.append(
        Turn(
            role="assistant",
            text=tool_result.spoken,
            tool=tool_result.tool,
            card=tool_result.card,
            model_status=model_status,
        )
    )
    session.last_tool = tool_result.tool
    session.last_card = tool_result.card
    if tool_result.tool == "search_brain":
        session.last_hits = list(tool_result.card.get("items") or [])
    _trim(session)

    return {
        "spoken": tool_result.spoken,
        "card": tool_result.card,
        "tool": tool_result.tool,
        "model_status": model_status,
        "model_detail": model_detail,
        "model_badge": model_status != "ok",
        "intent": intent,
        "turns": _export_turns(session),
        "demo": is_demo(),
    }


def _export_turns(session: Session) -> list[dict[str, Any]]:
    # Last ~10 user/assistant pairs → up to 20 messages; expose last 10 entries of each role capped
    recent = session.turns[-(MAX_TURNS * 2) :]
    out = []
    for t in recent:
        out.append(
            {
                "role": t.role,
                "text": t.text,
                "tool": t.tool,
                "card": t.card,
                "model_status": t.model_status,
            }
        )
    return out
