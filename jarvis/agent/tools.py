"""GILVOR tools — each returns spoken line + structured card (never the same text)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from agent import memory as memory_mod
from agent.data import is_demo, load_calendar, load_inbox
from agent.guardrails import file_instruction_disclaimer, qualify_count
from agent.tz import MANILA
from agent.vault import VaultIndex, VaultNode, index_vault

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


_SOURCE_ORDER = (
    ("outlook", "Outlook"),
    ("clickup", "ClickUp"),
    ("whatsapp", "WhatsApp"),
)
_SOURCE_TOKENS = frozenset(word for word, _label in _SOURCE_ORDER)
_PRIORITY_RANK = {"high": 0, "normal": 1, "low": 2}


def _named_sources(query: str) -> list[tuple[str, str]]:
    """Sources explicitly named in the ask, in Outlook, ClickUp, WhatsApp order."""
    low = query.lower()
    return [
        (key, label)
        for key, label in _SOURCE_ORDER
        if re.search(rf"\b{key}\b", low)
    ]


def _focus_client(query: str) -> str | None:
    qlow = query.lower()
    for client in CLIENTS:
        if client.lower() in qlow or any(
            part in qlow for part in client.lower().split() if len(part) > 3
        ):
            return client
    return None


def _prefer_client(items: list[dict[str, Any]], client: str | None) -> list[dict[str, Any]]:
    if not client:
        return items
    matched = [item for item in items if item.get("client") == client]
    return matched or items


def _bucket_for(data: dict[str, Any], key: str, label: str) -> tuple[list[dict[str, Any]], str]:
    sources = data.get("sources")
    if isinstance(sources, dict) and isinstance(sources.get(key), dict):
        bucket = sources[key]
        items = [item for item in bucket.get("items") or [] if isinstance(item, dict)]
        return items, str(bucket.get("error") or "").strip()
    items = [
        item
        for item in data.get("items") or []
        if isinstance(item, dict) and str(item.get("source") or "") == label
    ]
    return items, ""


def _source_notices(data: dict[str, Any]) -> list[str]:
    sources = data.get("sources")
    if isinstance(sources, dict):
        notes: list[str] = []
        for key, _label in _SOURCE_ORDER:
            _items, notice = _bucket_for(data, key, _label)
            if notice and notice not in notes:
                notes.append(notice)
        return notes
    err = str(data.get("error") or "").strip()
    return [err] if err else []


def _items_for_query(data: dict[str, Any], query: str) -> tuple[list[dict[str, Any]], list[str]]:
    named = _named_sources(query)
    if not named:
        items = [item for item in data.get("items") or [] if isinstance(item, dict)]
        return items, _source_notices(data)
    items: list[dict[str, Any]] = []
    notes: list[str] = []
    for key, label in named:
        bucket_items, notice = _bucket_for(data, key, label)
        items.extend(bucket_items)
        if notice and notice not in notes:
            notes.append(notice)
    return items, notes


def _ordered_items(items: list[dict[str, Any]], label: str) -> list[dict[str, Any]]:
    if label == "WhatsApp":
        return sorted(items, key=lambda item: str(item.get("received") or ""), reverse=True)
    return sorted(
        items,
        key=lambda item: (
            _PRIORITY_RANK.get(str(item.get("priority") or "normal"), 9),
            str(item.get("received") or ""),
        ),
    )


def _message_section(
    heading: str,
    items: list[dict[str, Any]],
    notice: str,
    *,
    limit: int = 4,
) -> dict[str, Any]:
    if notice and not items:
        status = "Waiting" if notice.lower().startswith("waiting") else "Unavailable"
        return {"heading": heading, "items": [{"label": status, "detail": notice}]}
    rows = [
        {
            "label": f"[{item.get('source')}] {item.get('subject')}",
            "detail": item.get("preview") or "",
        }
        for item in items[:limit]
    ]
    if notice:
        rows.append({"label": "Unavailable", "detail": notice})
    return {"heading": heading, "items": rows}


def _join_unique(notes: list[str]) -> str:
    seen: list[str] = []
    for note in notes:
        text = note.strip()
        if text and text not in seen:
            seen.append(text)
    return " ".join(seen)


def read_inbox(query: str = "") -> ToolResult:
    data = load_inbox()
    named = _named_sources(query)
    items, notices = _items_for_query(data, query)
    notice = _join_unique(notices)
    if notice and not items:
        spoken = notice
        if named:
            subtitle = " · ".join(label for _key, label in named)
        elif is_demo():
            subtitle = "Demo fixtures"
        else:
            subtitle = "Outlook · ClickUp · WhatsApp"
        card = {
            "kind": "read_inbox",
            "title": "Inbox" if not is_demo() else "Inbox (demo)",
            "subtitle": subtitle,
            "items": [{"label": "Status", "detail": notice}],
            "error": notice,
            "disclaimer": (
                "Nothing was sent. Demo fixtures were not used."
                if not is_demo()
                else "Demo fixtures only — never auto-sends. Counts are derived."
            ),
        }
        return ToolResult("read_inbox", spoken, card)

    q = query.lower().strip()
    if q:
        tokens = _tokenize(q) - _SOURCE_TOKENS
        if tokens:
            filtered = []
            for item in items:
                blob = " ".join(
                    str(item.get(k, ""))
                    for k in ("source", "from", "subject", "preview", "client", "priority")
                ).lower()
                if any(token in blob for token in tokens):
                    filtered.append(item)
            items = filtered or items

    if len(named) == 1 and named[0][1] == "WhatsApp":
        items = _ordered_items(items, "WhatsApp")
    else:
        items = _ordered_items(items, "Inbox")
    high = sum(1 for item in items if item.get("priority") == "high")
    n = len(items)
    if is_demo():
        spoken = (
            f"{qualify_count(n, 'inbox item')} in the demo feed — "
            f"{qualify_count(high, 'high-priority thread')}."
        )
        title = "Inbox (demo)"
        subtitle = "WhatsApp · ClickUp · Calendar · Workfolio · Trellis"
        disclaimer = "Demo fixtures only — never auto-sends. Counts are derived."
    else:
        where = (
            " · ".join(label for _key, label in named)
            if named
            else "Outlook, ClickUp, and WhatsApp"
        )
        spoken = (
            f"{qualify_count(n, 'inbox item')} from {where} — "
            f"{qualify_count(high, 'high-priority thread')}."
        )
        if notice:
            spoken = f"{spoken} {notice}"
        title = "Inbox"
        subtitle = f"{where} · read-only"
        disclaimer = "Read-only. Nothing is sent. Counts are derived."
    card = {
        "kind": "read_inbox",
        "title": title,
        "subtitle": subtitle,
        "items": [
            {
                "label": f"[{item.get('source')}] {item.get('subject')}",
                "detail": f"{item.get('from')} · {item.get('priority')} · {item.get('preview')}",
            }
            for item in items[:8]
        ],
        "disclaimer": disclaimer,
    }
    if notice:
        card["error"] = notice
    return ToolResult("read_inbox", spoken, card)


def brief_me(query: str = "", index: VaultIndex | None = None) -> ToolResult:
    cal = load_calendar()
    inbox = load_inbox()
    events = [event for event in cal.get("events") or [] if isinstance(event, dict)]
    focus = _focus_client(query)
    events = _prefer_client(events, focus)
    named = _named_sources(query)
    wanted = {label for _key, label in named} or {"Outlook", "ClickUp", "WhatsApp"}
    loaded: dict[str, list[dict[str, Any]]] = {}
    source_notes: dict[str, str] = {}
    notices: list[str] = []
    cal_err = str(cal.get("error") or "").strip()
    if cal_err:
        notices.append(cal_err)
    for key, label in _SOURCE_ORDER:
        bucket_items, note = _bucket_for(inbox, key, label)
        if label not in wanted:
            continue
        loaded[label] = _ordered_items(_prefer_client(bucket_items, focus), label)
        source_notes[label] = note
        if note:
            notices.append(note)
    notice = _join_unique(notices)
    any_items = bool(events) or any(loaded.values())
    vault_bits = score_vault(focus or query or "Weekly Brief", index=index, limit=3)

    if focus and any_items:
        shown = sum(len(rows) for rows in loaded.values())
        spoken = (
            f"Brief for {focus}: {qualify_count(len(events), 'calendar block')}, "
            f"{qualify_count(shown, 'inbox item')}."
        )
    elif is_demo():
        shown = sum(len(rows) for rows in loaded.values())
        spoken = (
            f"Today’s brief: {qualify_count(len(events), 'calendar block')}, "
            f"{qualify_count(shown, 'inbox item')} across the three clients."
        )
    elif not any_items and notice:
        spoken = notice
    else:
        parts = [qualify_count(len(events), "calendar block")]
        if "Outlook" in wanted:
            parts.append(qualify_count(len(loaded.get("Outlook") or []), "Outlook message"))
        if "ClickUp" in wanted:
            parts.append(qualify_count(len(loaded.get("ClickUp") or []), "ClickUp task"))
        if "WhatsApp" in wanted:
            parts.append(qualify_count(len(loaded.get("WhatsApp") or []), "WhatsApp text"))
        spoken = f"Today’s brief: {', '.join(parts)}. Nothing was sent."
    if notice and any_items and not is_demo():
        spoken = f"{spoken} {notice}"

    if is_demo():
        subtitle = f"Timezone {cal.get('timezone', 'Asia/Manila')} · demo fixtures"
    else:
        subtitle = (
            f"Timezone {cal.get('timezone', 'Asia/Manila')} · "
            "Outlook, ClickUp, and WhatsApp"
        )
    if events:
        calendar_section = {
            "heading": "Calendar",
            "items": [
                {
                    "label": event.get("title"),
                    "detail": f"{_fmt_range(event)} · {event.get('source')}",
                }
                for event in events[:5]
            ],
        }
    else:
        calendar_section = _message_section("Calendar", [], cal_err)
    sections: list[dict[str, Any]] = [calendar_section]
    for _key, label in _SOURCE_ORDER:
        if label not in wanted:
            continue
        rows = loaded.get(label) or []
        section_notice = "" if rows else source_notes.get(label, "")
        sections.append(_message_section(label, rows, section_notice))
    sections.append(
        {
            "heading": "Vault anchors",
            "items": [
                {"label": hit["title"], "detail": f"degree {hit['degree']}"}
                for hit in vault_bits
            ],
        }
    )
    card = {
        "kind": "brief_me",
        "title": "Daily brief" + (f" — {focus}" if focus else ""),
        "subtitle": subtitle,
        "sections": sections,
        "guardrail": "Pricing still developing — no invented rates. Nothing is sent.",
    }
    if notice:
        card["error"] = notice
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
        "guardrail": "Facts stay under memory/. The WhatsApp spool is a separate file outside this repo.",
    }
    return ToolResult("remember", spoken, card)


def live_plan_suggestions(
    events: list[dict[str, Any]],
    items: list[dict[str, Any]],
) -> list[str]:
    """Restate loaded events, high-priority mail, due tasks, and recent texts.

    These lines name what is already loaded. They never tell GILVOR to reply or send.
    """
    suggestions: list[str] = []
    for event in events:
        title = str(event.get("title") or "Untitled").strip() or "Untitled"
        when = _fmt_range(event)
        location = str(event.get("location") or "").strip()
        where = f" at {location}" if location else ""
        suggestions.append(f"{when} {title}{where}".strip())
    for item in items:
        if str(item.get("source") or "") != "Outlook":
            continue
        if str(item.get("priority") or "") != "high":
            continue
        subject = str(item.get("subject") or "Untitled").strip() or "Untitled"
        sender = str(item.get("from") or "Outlook").strip() or "Outlook"
        suggestions.append(f"High priority from {sender}: {subject}")
    for item in items:
        if str(item.get("source") or "") != "ClickUp":
            continue
        subject = str(item.get("subject") or "Untitled").strip() or "Untitled"
        suggestions.append(f"ClickUp due: {subject}")
    whatsapp = [item for item in items if str(item.get("source") or "") == "WhatsApp"]
    whatsapp.sort(key=lambda item: str(item.get("received") or ""), reverse=True)
    for item in whatsapp[:5]:
        subject = str(item.get("subject") or "Message").strip() or "Message"
        sender = str(item.get("from") or "WhatsApp").strip() or "WhatsApp"
        suggestions.append(f"WhatsApp from {sender}: {subject}")
    return suggestions


def plan_day(query: str = "") -> ToolResult:
    cal = load_calendar()
    inbox = load_inbox()
    events = [event for event in cal.get("events") or [] if isinstance(event, dict)]
    items, notices = _items_for_query(inbox, query)
    cal_err = str(cal.get("error") or "").strip()
    if cal_err:
        notices.insert(0, cal_err)
    notice = _join_unique(notices)
    high = [
        item
        for item in items
        if item.get("priority") == "high" and item.get("source") in {"Outlook", "ClickUp"}
    ]

    if notice and not events and not items and not is_demo():
        card = {
            "kind": "plan_day",
            "title": "Day plan",
            "subtitle": "A source needs attention",
            "items": [{"label": "Status", "detail": notice}],
            "suggestions": [],
            "open_high_priority": [],
            "error": notice,
            "guardrail": "Never send invites or messages from GILVOR.",
        }
        return ToolResult("plan_day", notice, card)

    blocks = []
    if notice and not is_demo():
        blocks.append({"label": "Status", "detail": notice})
    for event in events:
        client = event.get("client") or ("Personal" if is_demo() else "Unassigned")
        blocks.append(
            {
                "label": _fmt_range(event),
                "detail": f"{event.get('title')} · {client} · tools: "
                + ", ".join(event.get("related_tools") or []),
            }
        )

    if is_demo():
        suggestions = [
            "Confirm WhatsApp room change before the ISMS workshop — do not auto-send.",
            "Knock down BIR EIS ClickUp overdue before the afternoon soft hold.",
            "Promote Trellis Ready cards into ClickUp only after you review them.",
        ]
        if "isms" in query.lower():
            suggestions.insert(0, "Lead with ISMS Finden workshop prep from Microsoft Office notes.")
        spoken = f"Plan sketched across {len(blocks)} blocks — confirm before any sends."
        title = "Day plan (demo)"
        subtitle = "Office · Calendar · WhatsApp · ClickUp · Workfolio · Trellis"
    else:
        suggestions = live_plan_suggestions(events, items)
        high_mail = [
            item
            for item in items
            if item.get("source") == "Outlook" and item.get("priority") == "high"
        ]
        tasks = [item for item in items if item.get("source") == "ClickUp"]
        texts = [item for item in items if item.get("source") == "WhatsApp"]
        spoken = (
            f"Plan from {qualify_count(len(events), 'calendar block')}, "
            f"{qualify_count(len(high_mail), 'high-priority message')}, "
            f"{qualify_count(len(tasks), 'due task')}, and "
            f"{qualify_count(min(len(texts), 5), 'recent WhatsApp text')}. "
            "Nothing will be sent."
        )
        if notice:
            spoken = f"{spoken} {notice}"
        title = "Day plan"
        subtitle = "Calendar, Outlook, ClickUp, and WhatsApp. Nothing is sent."

    card = {
        "kind": "plan_day",
        "title": title,
        "subtitle": subtitle,
        "items": blocks,
        "suggestions": suggestions,
        "open_high_priority": [
            {"label": item.get("subject"), "detail": f"{item.get('source')} · {item.get('client')}"}
            for item in high
        ],
        "guardrail": "Never send invites or messages from GILVOR.",
    }
    if notice and not is_demo():
        card["error"] = notice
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
