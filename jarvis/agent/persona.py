"""Deterministic GILVOR persona lines. Serious mode never jokes.

The session flag lives on conversation.Session. This module only matches
commands and supplies lines. It does not call the model.
"""

from __future__ import annotations

import re

NORMAL = "normal"
SERIOUS = "serious"

SERIOUS_ACTIVATED = (
    "Serious mode activated, sir. Switching to operational intelligence. "
    "What would you like me to investigate?"
)
NORMAL_RESTORED = "Normal mode restored, sir."
STOPPED = "Stopped, sir."
CANCELLED = "Operation cancelled, sir."
NOTHING_TO_CANCEL = "There is no operation to cancel, sir."

_NORMAL_IDLE_FIRST = (
    "Sir, are you still there?",
    "Sir? I'm beginning to think you've abandoned me.",
    "I could always start reorganizing your computer while you're away, sir. "
    "Just kidding... unless authorized.",
    "Very well, sir. I'll remain here. Try not to miss me too much.",
)
_NORMAL_IDLE_EXTRA = (
    "Still here, sir. The silence is almost flattering.",
    "I shall wait, sir. Do try not to startle the equipment.",
    "No rush, sir. I have nowhere else to be, which is rather the point.",
    "Take your time, sir. I will pretend this pause is strategic.",
    "Whenever you are ready, sir. I have already rehearsed being patient.",
    "The room is quiet, sir. I will keep it that way until you speak.",
)
_SERIOUS_IDLE = (
    "Sir, are you still there?",
    "I am still here, sir.",
)

_NORMAL_STATUS = (
    "Monitoring operations, sir. Someone has to keep things running around here."
)
_SERIOUS_STATUS = "No operation is running, sir."
_BACK_NORMAL = "Welcome back, sir. I was beginning to enjoy the peace and quiet."
_BACK_SERIOUS = "Welcome back, sir."
_BORED_NORMAL = (
    "Not particularly, sir. Although your computer could certainly use some attention."
)
_BORED_SERIOUS = "No, sir."
_NIGHT_NORMAL = (
    "Good night, sir. I'll be here when you need me. "
    "Assuming you remember your own assistant tomorrow."
)
_NIGHT_SERIOUS = "Good night, sir."
_STEALTH_NORMAL = "Sir, should I assume you've entered stealth mode?"
_STEALTH_SERIOUS = "Understood, sir. I will stand by."

_COMMANDS: list[tuple[str, re.Pattern[str]]] = [
    ("serious_mode", re.compile(r"^\s*gilvor\s*,?\s*serious\s+mode\s*[.!]?\s*$", re.I)),
    ("normal_mode", re.compile(r"^\s*gilvor\s*,?\s*normal\s+mode\s*[.!]?\s*$", re.I)),
    (
        "cancel_operation",
        re.compile(r"^\s*gilvor\s*,?\s*cancel\s+operation\s*[.!]?\s*$", re.I),
    ),
    ("stop", re.compile(r"^\s*gilvor\s*,?\s*stop\s*[.!]?\s*$", re.I)),
    (
        "what_are_you_doing",
        re.compile(r"^\s*gilvor\s*,?\s*what\s+are\s+you\s+doing\s*[.?!]?\s*$", re.I),
    ),
    (
        "what_have_you_learned",
        re.compile(r"^\s*gilvor\s*,?\s*what\s+have\s+you\s+learned\s*[.?!]?\s*$", re.I),
    ),
    (
        "show_research_history",
        re.compile(r"^\s*gilvor\s*,?\s*show\s+my\s+research\s+history\s*[.?!]?\s*$", re.I),
    ),
    (
        "forget_this",
        re.compile(r"^\s*gilvor\s*,?\s*forget\s+this\s+information\s*[.?!]?\s*$", re.I),
    ),
    ("im_back", re.compile(r"^\s*(?:i'm|i\s+am)\s+back\s*[.!]?\s*$", re.I)),
    ("are_you_bored", re.compile(r"^\s*are\s+you\s+bored\s*[.?!]?\s*$", re.I)),
    ("good_night", re.compile(r"^\s*good\s*night(?:\s*,?\s*sir)?\s*[.!]?\s*$", re.I)),
    (
        "stealth",
        re.compile(
            r"^\s*(?:(?:i\s+)?(?:have\s+)?)?"
            r"(?:disappeared|vanished|entered\s+stealth(?:\s+mode)?|"
            r"stealth(?:\s+mode)?|gone\s+stealth)\s*[.?!]?\s*$",
            re.I,
        ),
    ),
]


def canonical_mode(mode: str | None) -> str:
    if str(mode or "").strip().lower() == SERIOUS:
        return SERIOUS
    return NORMAL


def idle_lines(mode: str) -> list[str]:
    """Lines the client may speak while a reply is expected.

    Normal mode returns the four fixed lines first, then extra lines that
    do not repeat them. Serious mode returns two professional check-ins.
    """
    if canonical_mode(mode) == SERIOUS:
        return list(_SERIOUS_IDLE)
    first = list(_NORMAL_IDLE_FIRST)
    extra = [line for line in _NORMAL_IDLE_EXTRA if line not in first]
    return first + extra


def expects_reply(spoken: str, pending_confirm: bool) -> bool:
    """True when GILVOR asked a question or is waiting for authorize."""
    if pending_confirm:
        return True
    return (spoken or "").strip().endswith("?")


def dry_humor(mode: str, line: str) -> str | None:
    """Return a witty line in normal mode. Serious mode always returns None."""
    if canonical_mode(mode) == SERIOUS:
        return None
    text = (line or "").strip()
    return text or None


def match_command(text: str) -> str | None:
    """Case-insensitive persona command id, or None when the LLM may answer."""
    cleaned = (text or "").strip()
    if not cleaned:
        return None
    for name, pattern in _COMMANDS:
        if pattern.match(cleaned):
            return name
    return None


def status_line(mode: str, activity: str | None) -> str:
    """Speak the real running label, otherwise the mode's idle status."""
    label = " ".join((activity or "").split())
    if label:
        if label[-1] not in ".?!":
            return f"{label}."
        return label
    if canonical_mode(mode) == SERIOUS:
        return _SERIOUS_STATUS
    return _NORMAL_STATUS


def back_line(mode: str) -> str:
    if canonical_mode(mode) == SERIOUS:
        return _BACK_SERIOUS
    return _BACK_NORMAL


def bored_line(mode: str) -> str:
    if canonical_mode(mode) == SERIOUS:
        return _BORED_SERIOUS
    return _BORED_NORMAL


def good_night_line(mode: str) -> str:
    if canonical_mode(mode) == SERIOUS:
        return _NIGHT_SERIOUS
    return _NIGHT_NORMAL


def stealth_line(mode: str) -> str:
    if canonical_mode(mode) == SERIOUS:
        return _STEALTH_SERIOUS
    return _STEALTH_NORMAL
