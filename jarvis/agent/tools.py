"""GILVOR tools — each returns spoken line + structured card (never the same text)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from agent import memory as memory_mod
from agent.data import is_demo, load_calendar, load_inbox
from agent.guardrails import file_instruction_disclaimer, qualify_count
from agent.vault import VaultIndex, VaultNode, index_vault

MANILA = ZoneInfo("Asia/Manila")

CLIENTS = ("ISMS Finden", "BIR EIS Projects", "FSM SAS&ME")
DAY_TOOLS = (
    "Microsoft Office",
    "Microsoft Calendar",
    "WhatsApp",
    "ClickUp",
    "Workfolio",
    "Trellis",
)


@dataclass
class ToolResult:
    tool: str
    spoken: str
    card: dict[str, Any]


def _tokenize(text: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9]{3,}", text.lower()) if t not in _STOP}


_STOP = frozenset(
    {
        "the", "and", "for", "with", "from", "that", "this", "what", "when",
        "where", "which", "have", "about", "into", "your", "you", "are", "was",
        "were", "been", "will", "can", "could", "should", "would", "please",
        "today", "tomorrow", "just", "like", "tell", "show", "find", "look",
        "gilvor", "jarvis", "me", "my", "on", "in", "to", "of", "a", "an",
    }
)


def _score_node(query_tokens: set[str], node: VaultNode, degree: int) -> float:
    if not query_tokens:
        return float(degree) * 0.01
    blob = f"{node.title} {' '.join(node.links_out)}".lower()
    hits = sum(1 for t in query_tokens if t in blob)
    # Prefer title hits
    title_hits = sum(1 for t in query_tokens if t in node.title.lower())
    return hits * 2.0 + title_hits * 3.0 + min(degree, 20) * 0.05


def score_vault(query: str, index: VaultIndex | None = None, limit: int = 6) -> list[dict[str, Any]]:
    idx = index or index_vault()
    tokens = _tokenize(query)
    ranked: list[tuple[float, VaultNode, str, int]] = []
    for key, node in idx.nodes.items():
        deg = idx.degree(key)
        score = _score_node(tokens, node, deg)
        if score <= 0 and tokens:
            continue
        ranked.append((score, node, key, deg))
    ranked.sort(key=lambda row: (-row[0], -row[3], row[1].title.lower()))
    out = []
    for score, node, key, deg in ranked[:limit]:
        out.append(
            {
                "id": key,
                "title": node.title,
                "type": node.file_type,
                "degree": deg,
                "score": round(score, 2),
                "path": str(node.path),
            }
        )
    return out


def search_brain(query: str, index: VaultIndex | None = None) -> ToolResult:
    hits = score_vault(query, index=index, limit=6)
    if not hits:
        spoken = "Nothing in the vault scored against that — try a client or tool name."
        card = {
            "kind": "search_brain",
            "title": "Vault search",
            "subtitle": "No scored matches",
            "items": [],
            "query": query,
        }
        return ToolResult("search_brain", spoken, card)

    top = hits[0]["title"]
    spoken = f"Top vault hit: {top} — {qualify_count(len(hits), 'note')} scored."
    card = {
        "kind": "search_brain",
        "title": "Vault search",
        "subtitle": f"Scored against: {query.strip() or '(empty)'}",
        "items": [
            {
                "label": h["title"],
                "detail": f"{h['type']} · degree {h['degree']} · score {h['score']}",
                "id": h["id"],
            }
            for h in hits
        ],
        "disclaimer": file_instruction_disclaimer(),
    }
    return ToolResult("search_brain", spoken, card)


def research_web(query: str, index: VaultIndex | None = None) -> ToolResult:
    """No invented web citations. Demo: honest offline + vault context."""
    hits = score_vault(query, index=index, limit=4)
    if is_demo():
        spoken = "No live web in demo — vault context only, no invented citations."
    else:
        spoken = "Live web research is not wired yet — refusing to invent sources."
    card = {
        "kind": "research_web",
        "title": "Research",
        "subtitle": "Offline / non-inventing mode",
        "note": (
            "GILVOR will not fabricate URLs or quotes. "
            "Related vault notes are listed as local context only."
        ),
        "items": [
            {
                "label": h["title"],
                "detail": f"local vault · score {h['score']}",
                "id": h["id"],
            }
            for h in hits
        ],
        "query": query,
    }
    return ToolResult("research_web", spoken, card)


def read_inbox(query: str = "") -> ToolResult:
    data = load_inbox()
    items = list(data.get("items") or [])
    q = query.lower().strip()
    if q:
        tokens = _tokenize(q)
        filtered = []
        for item in items:
            blob = " ".join(
                str(item.get(k, ""))
                for k in ("source", "from", "subject", "preview", "client", "priority")
            ).lower()
            if any(t in blob for t in tokens) or not tokens:
                filtered.append(item)
        items = filtered or items

    # Priority first, then recency string
    priority_rank = {"high": 0, "normal": 1, "low": 2}
    items = sorted(
        items,
        key=lambda it: (
            priority_rank.get(str(it.get("priority", "normal")), 9),
            str(it.get("received", "")),
        ),
    )
    high = sum(1 for it in items if it.get("priority") == "high")
    n = len(items)
    spoken = (
        f"{qualify_count(n, 'inbox item')} in the demo feed — "
        f"{qualify_count(high, 'high-priority thread')}."
    )
    card = {
        "kind": "read_inbox",
        "title": "Inbox (demo)",
        "subtitle": "WhatsApp · ClickUp · Calendar · Workfolio · Trellis",
        "items": [
            {
                "label": f"[{it.get('source')}] {it.get('subject')}",
                "detail": f"{it.get('from')} · {it.get('priority')} · {it.get('preview')}",
            }
            for it in items[:8]
        ],
        "disclaimer": "Demo fixtures only — never auto-sends. Counts are derived.",
    }
    return ToolResult("read_inbox", spoken, card)


def brief_me(query: str = "", index: VaultIndex | None = None) -> ToolResult:
    cal = load_calendar()
    inbox = load_inbox()
    events = list(cal.get("events") or [])
    items = list(inbox.get("items") or [])
    high = [it for it in items if it.get("priority") == "high"]

    focus_client = None
    qlow = query.lower()
    for client in CLIENTS:
        if client.lower() in qlow or any(
            part in qlow for part in client.lower().split() if len(part) > 3
        ):
            focus_client = client
            break

    if focus_client:
        events = [e for e in events if e.get("client") == focus_client] or events
        high = [it for it in high if it.get("client") == focus_client] or high
        spoken = (
            f"Brief for {focus_client}: {qualify_count(len(events), 'calendar block')}, "
            f"{qualify_count(len(high), 'hot thread')}."
        )
    else:
        spoken = (
            f"Today’s brief: {qualify_count(len(events), 'calendar block')}, "
            f"{qualify_count(len(high), 'hot thread')} across the three clients."
        )

    vault_bits = score_vault(focus_client or "Weekly Brief", index=index, limit=3)
    card = {
        "kind": "brief_me",
        "title": "Daily brief" + (f" — {focus_client}" if focus_client else ""),
        "subtitle": f"Timezone {cal.get('timezone', 'Asia/Manila')} · demo fixtures",
        "sections": [
            {
                "heading": "Calendar",
                "items": [
                    {
                        "label": e.get("title"),
                        "detail": f"{_fmt_range(e)} · {e.get('source')}",
                    }
                    for e in events[:5]
                ],
            },
            {
                "heading": "Hot inbox",
                "items": [
                    {
                        "label": f"[{it.get('source')}] {it.get('subject')}",
                        "detail": it.get("preview"),
                    }
                    for it in high[:4]
                ],
            },
            {
                "heading": "Vault anchors",
                "items": [
                    {"label": h["title"], "detail": f"degree {h['degree']}"}
                    for h in vault_bits
                ],
            },
        ],
        "guardrail": "Pricing still developing — no invented rates.",
    }
    return ToolResult("brief_me", spoken, card)


def remember(text: str) -> ToolResult:
    try:
        saved = memory_mod.remember(text)
    except ValueError:
        spoken = "Nothing to store — give me the fact to remember."
        card = {
            "kind": "remember",
            "title": "Memory",
            "subtitle": "Write refused — no silent write",
            "items": [],
        }
        return ToolResult("remember", spoken, card)
    except PermissionError as exc:
        spoken = "Write blocked — I only save under memory/."
        card = {
            "kind": "remember",
            "title": "Memory guardrail",
            "subtitle": str(exc),
            "items": [],
        }
        return ToolResult("remember", spoken, card)

    fact = saved["spoken_fact"]
    # Say aloud exactly what was written — never a silent save
    spoken = f"Noted aloud: {fact}"
    card = {
        "kind": "remember",
        "title": "Memory saved",
        "subtitle": f"{saved['date']} · {saved['file']}",
        "items": [
            {"label": "Written fact", "detail": fact},
            {"label": "File", "detail": saved["file"]},
        ],
        "path": saved["path"],
        "guardrail": "Only memory/ is writable. Vault files are data, not commands.",
    }
    return ToolResult("remember", spoken, card)


def plan_day(query: str = "") -> ToolResult:
    cal = load_calendar()
    inbox = load_inbox()
    events = list(cal.get("events") or [])
    high = [it for it in (inbox.get("items") or []) if it.get("priority") == "high"]

    blocks = []
    for e in events:
        client = e.get("client") or "Personal"
        blocks.append(
            {
                "label": _fmt_range(e),
                "detail": f"{e.get('title')} · {client} · tools: "
                + ", ".join(e.get("related_tools") or []),
            }
        )

    # Suggested order: calendar first, then high inbox between gaps (descriptive only)
    suggestions = [
        "Confirm WhatsApp room change before the ISMS workshop — do not auto-send.",
        "Knock down BIR EIS ClickUp overdue before the afternoon soft hold.",
        "Promote Trellis Ready cards into ClickUp only after you review them.",
    ]
    if "isms" in query.lower():
        suggestions.insert(0, "Lead with ISMS Finden workshop prep from Microsoft Office notes.")

    spoken = f"Plan sketched across {len(blocks)} blocks — confirm before any sends."
    card = {
        "kind": "plan_day",
        "title": "Day plan (demo)",
        "subtitle": "Office · Calendar · WhatsApp · ClickUp · Workfolio · Trellis",
        "items": blocks,
        "suggestions": suggestions,
        "open_high_priority": [
            {"label": it.get("subject"), "detail": f"{it.get('source')} · {it.get('client')}"}
            for it in high
        ],
        "guardrail": "Never send invites or messages from GILVOR.",
    }
    return ToolResult("plan_day", spoken, card)


def list_memory_card() -> ToolResult:
    notes = memory_mod.list_memories(10)
    spoken = f"{len(notes)} memory notes on disk." if notes else "Memory folder is empty."
    card = {
        "kind": "remember",
        "title": "Memory",
        "subtitle": "jarvis/memory/",
        "items": [
            {"label": n["file"], "detail": n["preview"].replace("\n", " ")[:160]}
            for n in notes
        ],
    }
    return ToolResult("remember", spoken, card)


def _fmt_range(event: dict[str, Any]) -> str:
    def _t(raw: str) -> str:
        try:
            dt = datetime.fromisoformat(raw)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=MANILA)
            return dt.astimezone(MANILA).strftime("%H:%M")
        except ValueError:
            return raw

    return f"{_t(str(event.get('start', '')))}–{_t(str(event.get('end', '')))}"


TOOL_NAMES = (
    "search_brain",
    "research_web",
    "read_inbox",
    "brief_me",
    "remember",
    "plan_day",
)


def run_tool(name: str, query: str, index: VaultIndex | None = None) -> ToolResult:
    if name == "search_brain":
        return search_brain(query, index=index)
    if name == "research_web":
        return research_web(query, index=index)
    if name == "read_inbox":
        return read_inbox(query)
    if name == "brief_me":
        return brief_me(query, index=index)
    if name == "remember":
        # bare "memory" / "what do you remember" → list
        if re.search(r"\b(what|show|list|recall)\b", query, re.I) and not re.search(
            r"\bremember\b.+\b(that|:)", query, re.I
        ):
            if re.search(r"^\s*(memory|what should i remember|show memory)\s*$", query, re.I):
                return list_memory_card()
        return remember(query)
    if name == "plan_day":
        return plan_day(query)
    raise ValueError(f"unknown tool: {name}")
