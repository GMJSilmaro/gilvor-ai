#!/usr/bin/env python3
"""Generate seeded GILVOR demo vault fixtures.

Fixed RANDOM_SEED so the graph is identical every run.
Shapes notes around Gilbert's clients and day-tool stack.
"""

from __future__ import annotations

import random
import shutil
from pathlib import Path

# Deterministic seed — do not change without intending a new graph shape
RANDOM_SEED = 42

ROOT = Path(__file__).resolve().parent
FIXTURES = ROOT / "fixtures"

CLIENTS = (
    "ISMS Finden",
    "BIR EIS Projects",
    "FSM SAS&ME",
)

DAY_TOOLS = (
    "Microsoft Office",
    "Microsoft Calendar",
    "WhatsApp",
    "ClickUp",
    "Workfolio",
    "Trellis",
)


def _write(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body.strip() + "\n", encoding="utf-8")


def _minimal_pdf(title: str) -> bytes:
    """Build a tiny valid PDF (stdlib only) with a title string."""
    # Very small PDF 1.4 with one page and the title in a text object.
    content = f"BT /F1 12 Tf 72 720 Td ({title}) Tj ET"
    stream = content.encode("latin-1", errors="replace")
    objects = []

    def obj(n: int, body: bytes) -> bytes:
        return f"{n} 0 obj\n".encode("ascii") + body + b"\nendobj\n"

    objects.append(obj(1, b"<< /Type /Catalog /Pages 2 0 R >>"))
    objects.append(obj(2, b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>"))
    objects.append(
        obj(
            3,
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        )
    )
    objects.append(
        obj(
            4,
            f"<< /Length {len(stream)} >>\nstream\n".encode("ascii")
            + stream
            + b"\nendstream",
        )
    )
    objects.append(
        obj(5, b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    )

    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for chunk in objects:
        offsets.append(len(out))
        out.extend(chunk)
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(offsets)}\n".encode("ascii"))
    out.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    out.extend(
        f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\n"
        f"startxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    return bytes(out)


def _client_slug(name: str) -> str:
    return name


def build_fixtures(rng: random.Random) -> None:
    if FIXTURES.exists():
        shutil.rmtree(FIXTURES)
    FIXTURES.mkdir(parents=True)

    clients_root = FIXTURES / "Clients"
    notes_root = FIXTURES / "Notes"
    tools_root = FIXTURES / "Tools"

    # --- Tools (hubs for day stack) ---
    tool_blurbs = {
        "Microsoft Office": (
            "Docs and decks for client deliverables. "
            "Links to [[Weekly Brief]] and [[Engagement Playbook]]."
        ),
        "Microsoft Calendar": (
            "Scheduling source of truth. Feeds [[Weekly Brief]] and "
            "[[Plan Day]]. Cross-check [[WhatsApp]] for soft holds."
        ),
        "WhatsApp": (
            "Fast client pings. Escalate durable asks into [[ClickUp]]. "
            "Never auto-send from GILVOR."
        ),
        "ClickUp": (
            "Task board for active engagements. See [[ISMS Finden]], "
            "[[BIR EIS Projects]], and [[FSM SAS&ME]]."
        ),
        "Workfolio": (
            "Portfolio and case notes. Sync highlights into [[Engagement Playbook]]."
        ),
        "Trellis": (
            "Lightweight boards for discovery. Pairs with [[ClickUp]] for delivery."
        ),
    }
    for tool in DAY_TOOLS:
        _write(
            tools_root / f"{tool}.md",
            f"""# {tool}

{tool_blurbs[tool]}

Related: [[Day Tools Index]]
""",
        )

    _write(
        tools_root / "Day Tools Index.md",
        """# Day Tools Index

Gilbert's consulting day stack.

## Stack
- [[Microsoft Office]]
- [[Microsoft Calendar]]
- [[WhatsApp]]
- [[ClickUp]]
- [[Workfolio]]
- [[Trellis]]

Daily flow: [[Weekly Brief]] → [[Plan Day]] → inbox triage.
""",
    )

    # --- Shared notes ---
    _write(
        notes_root / "Weekly Brief.md",
        """# Weekly Brief

Roll-up for Gilbert Silmaro — Software Engineer / Technical Lead Consultant.

## Clients
- [[ISMS Finden]]
- [[BIR EIS Projects]]
- [[FSM SAS&ME]]

## Tools
- [[Microsoft Calendar]]
- [[ClickUp]]
- [[WhatsApp]]

See also [[Plan Day]] and [[Engagement Playbook]].
""",
    )
    _write(
        notes_root / "Plan Day.md",
        """# Plan Day

Morning planning scaffold.

1. Check [[Microsoft Calendar]]
2. Scan [[WhatsApp]] and [[ClickUp]]
3. Prioritize [[ISMS Finden]], [[BIR EIS Projects]], [[FSM SAS&ME]]
4. Capture outcomes in [[Weekly Brief]]
""",
    )
    _write(
        notes_root / "Engagement Playbook.md",
        """# Engagement Playbook

How GILVOR frames consulting work for Gilbert.

## Pattern
Discovery on [[Trellis]] → delivery on [[ClickUp]] → artifacts in [[Microsoft Office]].

## Clients
- [[ISMS Finden]] — ISMS advisory
- [[BIR EIS Projects]] — EIS delivery
- [[FSM SAS&ME]] — SAS&ME support

Pricing still developing — never invent rates.
""",
    )
    _write(
        notes_root / "Inbox Triage.md",
        """# Inbox Triage

Demo inbox mirror (no live APIs).

Sources: [[WhatsApp]], [[Microsoft Calendar]], [[ClickUp]].

Escalate durable items; never send messages from GILVOR.
""",
    )

    # --- Per-client trees ---
    client_topics = {
        "ISMS Finden": [
            ("Scope Overview", "ISMS scope, controls mapping, and gaps."),
            ("Risk Register", "Open risks tracked alongside [[ClickUp]]."),
            ("Stakeholder Map", "Contacts and cadence via [[WhatsApp]]."),
            ("Workshop Notes", "Facilitation notes for control owners."),
            ("Deliverable Outline", "Artifacts drafted in [[Microsoft Office]]."),
        ],
        "BIR EIS Projects": [
            ("Program Charter", "EIS program goals and constraints."),
            ("Integration Spikes", "Technical spikes and decision log."),
            ("Release Checklist", "Go-live gates mirrored in [[ClickUp]]."),
            ("Ops Handoff", "Handoff checklist for ops partners."),
            ("Architecture Notes", "Component sketch and interfaces."),
        ],
        "FSM SAS&ME": [
            ("Support Cadence", "SAS&ME support rhythm and SLAs."),
            ("Backlog Grooming", "Grooming notes with [[Trellis]] boards."),
            ("Incident Patterns", "Recurring incident themes."),
            ("Capacity Plan", "Capacity assumptions — pricing TBD."),
            ("Client Digest", "Digest for stakeholders via [[Weekly Brief]]."),
        ],
    }

    for client in CLIENTS:
        folder = clients_root / _client_slug(client)
        topics = client_topics[client]
        topic_links = "\n".join(f"- [[{title}]]" for title, _ in topics)
        other_clients = [c for c in CLIENTS if c != client]
        cross = ", ".join(f"[[{c}]]" for c in other_clients)

        _write(
            folder / f"{client}.md",
            f"""# {client}

Active engagement for Gilbert Silmaro.

## Topics
{topic_links}

## Day tools
- [[ClickUp]]
- [[Microsoft Calendar]]
- [[WhatsApp]]

## Context
See [[Engagement Playbook]] and [[Weekly Brief]].
Related clients: {cross}.
""",
        )

        for title, blurb in topics:
            # Seeded optional extra link for graph texture
            extras = []
            if rng.random() < 0.55:
                extras.append(f"[[{client}]]")
            if rng.random() < 0.45:
                extras.append(f"[[{rng.choice(DAY_TOOLS)}]]")
            if rng.random() < 0.35:
                extras.append("[[Weekly Brief]]")
            extra_line = (
                "Also: " + ", ".join(extras) + "." if extras else "Also: [[Engagement Playbook]]."
            )
            _write(
                folder / f"{title}.md",
                f"""# {title}

{blurb}

Parent: [[{client}]]
{extra_line}
""",
            )

        # One txt note per client
        _write(
            folder / f"{client} Scratch.txt",
            f"""{client} scratch pad

Quick bullets for [[Weekly Brief]].
Park ideas before promoting to [[ClickUp]].
""",
        )

        # One tiny PDF per client (filename becomes the node title)
        pdf_title = f"{client} One-Pager"
        pdf_path = folder / f"{pdf_title}.pdf"
        pdf_path.write_bytes(_minimal_pdf(pdf_title))

    # Decoy dirs that must be skipped by the indexer
    decoy_git = FIXTURES / "Clients" / "ISMS Finden" / ".git"
    decoy_git.mkdir(parents=True)
    (decoy_git / "config").write_text("decoy\n", encoding="utf-8")
    decoy_nm = FIXTURES / "Notes" / "node_modules" / "fake-pkg"
    decoy_nm.mkdir(parents=True)
    (decoy_nm / "readme.md").write_text("# should be skipped\n", encoding="utf-8")

    # Oversize file (>2MB) that must be skipped
    oversized = FIXTURES / "Notes" / "oversized-dump.md"
    oversized.write_bytes(b"# oversized\n" + (b"x" * (2 * 1024 * 1024 + 100)))


def main() -> int:
    rng = random.Random(RANDOM_SEED)
    build_fixtures(rng)
    print(f"Wrote fixtures under {FIXTURES} (seed={RANDOM_SEED})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
