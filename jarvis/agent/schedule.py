"""Opt-in scheduled briefings. Importing this module does not enable them.

State lives in memory/schedule.json. check() runs at most one due job and
writes a report dated with the day the check ran.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from agent.data import memory_dir
from agent.guardrails import assert_memory_path
from agent.tz import MANILA

JOB_ORDER = (
    "daily_technology",
    "daily_ai",
    "weekly_software",
    "cybersecurity",
    "refresh_topic",
)


def load_state(path: Path | None = None) -> dict[str, Any]:
    """Read the schedule. Missing files stay disabled and are not created."""
    target = _state_path(path)
    if target is None or not target.is_file():
        return {"enabled": False, "jobs": _default_jobs()}
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"enabled": False, "jobs": _default_jobs()}
    if not isinstance(data, dict):
        return {"enabled": False, "jobs": _default_jobs()}
    jobs = data.get("jobs") if isinstance(data.get("jobs"), dict) else {}
    merged = _default_jobs()
    for name, job in jobs.items():
        if name in merged and isinstance(job, dict):
            merged[name].update(job)
    return {"enabled": bool(data.get("enabled")), "jobs": merged}


def enable(path: Path | None = None) -> dict[str, Any]:
    state = load_state(path)
    state["enabled"] = True
    _write_state(path, state)
    return state


def disable(path: Path | None = None) -> dict[str, Any]:
    state = load_state(path)
    state["enabled"] = False
    _write_state(path, state)
    return state


def set_topic(topic: str, path: Path | None = None) -> dict[str, Any]:
    """Store a refresh topic without turning the schedule on."""
    state = load_state(path)
    state["jobs"]["refresh_topic"]["topic"] = (topic or "").strip()
    _write_state(path, state)
    return state


def check(
    path: Path | None = None,
    *,
    root: Path | None = None,
    now: datetime | None = None,
    writer: Callable[[dict[str, Any], datetime, Path], Path] | None = None,
) -> dict[str, Any] | None:
    """Run at most one due job when the schedule is enabled."""
    state = load_state(path)
    if not state.get("enabled"):
        return None
    current = _as_manila(now)
    job_id = _first_due(state["jobs"], current)
    if job_id is None:
        return None
    job = dict(state["jobs"][job_id])
    job["id"] = job_id
    report_root = root if root is not None else memory_dir()
    report = (writer or _write_briefing)(job, current, report_root)
    state["jobs"][job_id]["last_run"] = current.date().isoformat()
    _write_state(path, state)
    return {
        "job": job_id,
        "path": str(report),
        "run_date": current.date().isoformat(),
        "title": str(job.get("title") or job_id),
    }


def _default_jobs() -> dict[str, dict[str, Any]]:
    return {
        "daily_technology": {
            "cadence": "daily",
            "hour": 7,
            "title": "Daily technology",
            "last_run": None,
        },
        "daily_ai": {
            "cadence": "daily",
            "hour": 7,
            "title": "Daily AI",
            "last_run": None,
        },
        "weekly_software": {
            "cadence": "weekly",
            "weekday": 0,
            "hour": 7,
            "title": "Weekly software",
            "last_run": None,
        },
        "cybersecurity": {
            "cadence": "daily",
            "hour": 7,
            "title": "Cybersecurity",
            "last_run": None,
        },
        "refresh_topic": {
            "cadence": "weekly",
            "weekday": 0,
            "hour": 7,
            "title": "Saved topic refresh",
            "topic": "",
            "last_run": None,
        },
    }


def _first_due(jobs: dict[str, dict[str, Any]], now: datetime) -> str | None:
    for name in JOB_ORDER:
        job = jobs.get(name)
        if isinstance(job, dict) and _is_due(job, now):
            return name
    return None


def _is_due(job: dict[str, Any], now: datetime) -> bool:
    hour = int(job.get("hour") or 0)
    if now.hour < hour:
        return False
    last = str(job.get("last_run") or "")[:10]
    cadence = str(job.get("cadence") or "daily")
    if cadence == "weekly":
        if now.weekday() != int(job.get("weekday") or 0):
            return False
        if last:
            try:
                last_day = datetime.fromisoformat(last).date()
            except ValueError:
                last_day = None
            if last_day is not None and (now.date() - last_day).days < 7:
                return False
        return True
    return last != now.date().isoformat()


def _write_briefing(job: dict[str, Any], now: datetime, root: Path) -> Path:
    day = now.astimezone(MANILA).date().isoformat()
    folder = Path(root) / "briefings"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{day}-{job['id']}.md"
    if root.resolve() == memory_dir().resolve():
        path = assert_memory_path(path)
    topic = str(job.get("topic") or "").strip()
    topic_line = topic if topic else "No saved topic is configured."
    body = (
        f"# {job.get('title') or job['id']}\n\n"
        f"- run_date: {day}\n"
        f"- job: {job['id']}\n"
        f"- timezone: Asia/Manila\n\n"
        f"## Scope\n\n"
        f"Scheduled {str(job.get('title') or job['id']).lower()} for {day}.\n\n"
        f"## Topic\n\n"
        f"{topic_line}\n\n"
        f"## Notes\n\n"
        f"This copy is dated {day}, the day the check ran. "
        f"Older notes stay dated on their own day.\n"
    )
    path.write_text(body, encoding="utf-8")
    return path


def _state_path(path: Path | None) -> Path | None:
    if path is not None:
        return Path(path)
    return memory_dir() / "schedule.json"


def _write_state(path: Path | None, state: dict[str, Any]) -> None:
    target = _state_path(path)
    if target is None:
        return
    if path is None:
        target = assert_memory_path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {"enabled": bool(state.get("enabled")), "jobs": state.get("jobs") or _default_jobs()}
    target.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def _as_manila(now: datetime | None) -> datetime:
    current = now or datetime.now(MANILA)
    if current.tzinfo is None:
        return current.replace(tzinfo=MANILA)
    return current.astimezone(MANILA)
