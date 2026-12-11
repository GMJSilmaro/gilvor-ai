"""Time-of-day greetings for GILVOR.

Lines are fixed. A shuffle bag per pool avoids repeats until that pool is
used up, and the last spoken id is never chosen on the next turn.
"""

from __future__ import annotations

import json
import os
import random
import threading
from pathlib import Path

from agent.data import memory_dir
from agent.guardrails import assert_memory_path

_STATE_NAME = "greeting-state.json"
_LOCK = threading.Lock()

# Spoken lines. Do not paraphrase.
_LINES: dict[str, str] = {
    "morning-1": (
        "Good morning, Sir Gilbert. I trust you've had a productive rest. "
        "Shall we get started?"
    ),
    "morning-2": (
        "Morning, sir. All systems are operational. What are we accomplishing today?"
    ),
    "morning-3": (
        "Good morning, sir Gilbert. Another day, another opportunity to make "
        "something extraordinary."
    ),
    "morning-4": (
        "Rise and shine, sir. I've been standing by and awaiting your instructions."
    ),
    "morning-5": "Good morning, sir. Your assistant is online and ready to serve.",
    "afternoon-1": (
        "Good afternoon, Sir Gilbert. I hope the day has been treating you well."
    ),
    "afternoon-2": "Welcome back, sir. Shall we continue where we left off?",
    "afternoon-3": (
        "Good afternoon, sir. All systems are ready. What's our next objective?"
    ),
    "afternoon-4": (
        "Afternoon, sir Gilbert. I trust we're not planning to waste another "
        "productive day?"
    ),
    "afternoon-5": "Good afternoon, sir. At your service. What requires our attention?",
    "evening-1": "Good evening, Sir Gilbert. What can I do for you today?",
    "evening-2": "Evening, sir. I've been standing by. What shall we work on tonight?",
    "evening-3": (
        "Welcome back, sir Gilbert. The evening is still young. What's the plan?"
    ),
    "evening-4": (
        "Good evening, sir. Shall we tackle something productive, or are we "
        "simply exploring?"
    ),
    "evening-5": "Good evening, sir. All systems operational. Awaiting your instructions.",
    "late-1": "Still awake, Sir Gilbert? I see we're not quite finished for today.",
    "late-2": "Good evening, sir. Burning the midnight oil again, I see.",
    "late-3": (
        "Welcome back, sir. The rest of the world may be asleep, but I'm always available."
    ),
    "late-4": "Sir Gilbert, working late again? I do hope there's a good reason.",
    "late-5": "At this hour, sir? Very well. Let's make this time worthwhile.",
    "personality-1": "Ah, Sir Gilbert. I was beginning to wonder when you'd need me again.",
    "personality-2": "There you are, sir. I was starting to enjoy the silence.",
    "personality-3": (
        "Welcome back, sir. Your computer and I have been getting along quite well."
    ),
    "personality-4": "At your service, sir. I assume we're doing something interesting today?",
    "personality-5": "Finally, sir. I was beginning to think you'd replaced me.",
    "personality-6": (
        "Good to see you again, sir. Shall we make some questionable decisions... "
        "strategically, of course?"
    ),
    "personality-7": (
        "Sir Gilbert. Excellent timing. Well, depending on what you're about to ask."
    ),
}

_TIME_IDS: dict[str, tuple[str, ...]] = {
    "morning": ("morning-1", "morning-2", "morning-3", "morning-4", "morning-5"),
    "afternoon": (
        "afternoon-1",
        "afternoon-2",
        "afternoon-3",
        "afternoon-4",
        "afternoon-5",
    ),
    "evening": ("evening-1", "evening-2", "evening-3", "evening-4", "evening-5"),
    "late_night": ("late-1", "late-2", "late-3", "late-4", "late-5"),
}

_PERSONALITY_IDS: tuple[str, ...] = (
    "personality-1",
    "personality-2",
    "personality-3",
    "personality-4",
    "personality-5",
    "personality-6",
    "personality-7",
)

# Welcome-back lines: afternoon 2, evening 3, late-night 3, personality 1–3.
_RESUME_IDS: tuple[str, ...] = (
    "afternoon-2",
    "evening-3",
    "late-3",
    "personality-1",
    "personality-2",
    "personality-3",
)


def bucket_for_hour(hour: int) -> str:
    """Map a local hour 0–23 to morning, afternoon, evening, or late_night."""
    if isinstance(hour, bool) or not isinstance(hour, int):
        raise ValueError("hour must be an int from 0 through 23")
    if 5 <= hour <= 11:
        return "morning"
    if 12 <= hour <= 17:
        return "afternoon"
    if 18 <= hour <= 21:
        return "evening"
    if 22 <= hour <= 23 or 0 <= hour <= 4:
        return "late_night"
    raise ValueError("hour must be an int from 0 through 23")


def select_greeting(
    hour: int,
    *,
    first_visit: bool,
    has_turns: bool,
    busy: bool,
    mode: str = "normal",
    resume: bool = False,
    wit_rate: float | None = None,
    enabled: bool | None = None,
    state_path: Path | None = None,
    rng: random.Random | None = None,
) -> dict | None:
    """Pick one greeting, or None when GILVOR should stay quiet."""
    if not _greet_enabled(enabled) or busy or has_turns:
        return None
    bucket = bucket_for_hour(hour)
    picker = rng if rng is not None else random.Random()
    path = _resolve_state_path(state_path)
    with _LOCK:
        state = _load_state(path)
        last_id = state.get("last_id")
        if first_visit or not isinstance(last_id, str) or not last_id:
            kind = "time"
            pool_key = bucket
            pool_ids = _TIME_IDS[bucket]
        elif resume:
            kind = "resume"
            pool_key = "resume"
            pool_ids = _RESUME_IDS
        elif _wants_personality(mode, _resolve_wit_rate(wit_rate), picker):
            kind = "personality"
            pool_key = "personality"
            pool_ids = _PERSONALITY_IDS
        else:
            kind = "time"
            pool_key = bucket
            pool_ids = _TIME_IDS[bucket]
        chosen = _draw(state, pool_key, pool_ids, picker)
        _save_state(path, state)
    return {
        "id": chosen,
        "text": _LINES[chosen],
        "bucket": bucket,
        "kind": kind,
    }


def _greet_enabled(enabled: bool | None) -> bool:
    if enabled is not None:
        return enabled
    return os.environ.get("GILVOR_GREET_ON_LOAD", "").strip() != "0"


def _is_serious(mode: str) -> bool:
    return mode.strip().lower() == "serious"


def _resolve_wit_rate(wit_rate: float | None) -> float:
    if wit_rate is not None:
        try:
            value = float(wit_rate)
        except (TypeError, ValueError):
            return 0.25
        if value != value:
            return 0.25
        return value
    raw = os.environ.get("GILVOR_GREETING_WIT_RATE", "").strip()
    if not raw:
        return 0.25
    try:
        value = float(raw)
    except ValueError:
        return 0.25
    if value != value:
        return 0.25
    return value


def _wants_personality(mode: str, rate: float, picker: random.Random) -> bool:
    if _is_serious(mode) or rate <= 0:
        return False
    if rate >= 1:
        return True
    return picker.random() < rate


def _resolve_state_path(state_path: Path | None) -> Path:
    if state_path is not None:
        return Path(state_path)
    return assert_memory_path(memory_dir() / _STATE_NAME)


def _empty_state() -> dict[str, object]:
    return {"last_id": None, "bags": {}}


def _load_state(path: Path) -> dict[str, object]:
    if not path.is_file():
        return _empty_state()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return _empty_state()
    if not isinstance(data, dict):
        return _empty_state()
    bags = data.get("bags")
    if not isinstance(bags, dict):
        bags = {}
    last_id = data.get("last_id")
    if not isinstance(last_id, str) or not last_id:
        last_id = None
    return {"last_id": last_id, "bags": bags}


def _save_state(path: Path, state: dict[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "last_id": state.get("last_id"),
        "bags": state.get("bags") if isinstance(state.get("bags"), dict) else {},
    }
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def _clean_bag(raw: object, pool_ids: tuple[str, ...] | list[str]) -> list[str]:
    if not isinstance(raw, list):
        return []
    allowed = set(pool_ids)
    bag: list[str] = []
    seen: set[str] = set()
    for item in raw:
        if isinstance(item, str) and item in allowed and item not in seen:
            bag.append(item)
            seen.add(item)
    return bag


def _defer_last(bag: list[str], last_id: str | None, picker: random.Random, *, refilled: bool) -> None:
    if not last_id or len(bag) < 2 or bag[0] != last_id:
        return
    if refilled:
        index = picker.randrange(1, len(bag))
        bag[0], bag[index] = bag[index], bag[0]
        return
    bag.append(bag.pop(0))


def _draw(
    state: dict[str, object],
    pool_key: str,
    pool_ids: tuple[str, ...],
    picker: random.Random,
) -> str:
    bags = state.get("bags")
    if not isinstance(bags, dict):
        bags = {}
        state["bags"] = bags
    bag = _clean_bag(bags.get(pool_key), pool_ids)
    refilled = False
    if not bag:
        bag = list(pool_ids)
        picker.shuffle(bag)
        refilled = True
    last_id = state.get("last_id")
    last = last_id if isinstance(last_id, str) and last_id else None
    if len(bag) == 1 and bag[0] == last and len(pool_ids) > 1:
        bag = list(pool_ids)
        picker.shuffle(bag)
        refilled = True
    _defer_last(bag, last, picker, refilled=refilled)
    choice = bag.pop(0)
    if choice == last and bag:
        bag.append(choice)
        choice = bag.pop(0)
    bags[pool_key] = bag
    state["last_id"] = choice
    return choice
