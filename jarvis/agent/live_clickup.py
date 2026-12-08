"""Read-only ClickUp tasks that are due today or overdue.

Stdlib only. Uses GILVOR_CLICKUP_TOKEN. Nothing is written to ClickUp.
The token and task descriptions are never printed. A missing token or an
HTTP error returns an empty list and a short error — never demo fixtures.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from typing import Any

from agent.live_day import match_client
from agent.tz import MANILA

API_ROOT = "https://api.clickup.com/api/v2"
CACHE_OK_S = 120.0
CACHE_ERR_S = 20.0
HTTP_TIMEOUT_S = 20.0
MAX_RESPONSE_BYTES = 8 * 1024 * 1024
MAX_PAGES = 5

_LOCK = threading.Lock()
_cache: dict[str, Any] = {}


class ClickUpError(Exception):
    """Safe, user-facing ClickUp failure. Never carries the token or task text."""


def clickup_token_present() -> bool:
    """True when a token is set. Does not check that ClickUp will accept it."""
    return bool(_token())


def announce_clickup_startup() -> None:
    """One console hint. No network and no token text."""
    if _token():
        print("ClickUp    read-only token set. Nothing is written.", flush=True)
        return
    print("ClickUp    GILVOR_CLICKUP_TOKEN is empty. Nothing is written.", flush=True)


def load_clickup_inbox() -> dict[str, Any]:
    """Due or overdue tasks for the token's user, or an error and no items."""
    now = time.monotonic()
    with _LOCK:
        cached = _cache_hit(now)
        if cached is not None:
            return _copy_payload(cached)
        result = _fetch_inbox()
        ttl = CACHE_ERR_S if result.get("error") else CACHE_OK_S
        _cache.clear()
        _cache.update({"stored_at": now, "ttl": ttl, "payload": result})
        return _copy_payload(result)


def map_task(task: dict[str, Any], *, now: datetime | None = None) -> dict[str, Any] | None:
    """Map one ClickUp task onto an inbox item, or None when it is not due.

    ``now`` is injectable so tests can pin Asia/Manila without a network call.
    Urgent maps to high because the inbox ranks high, normal, and low.
    """
    if not isinstance(task, dict):
        return None
    moment = now.astimezone(MANILA) if now is not None else datetime.now(MANILA)
    due = _parse_due(task.get("due_date"))
    if due is None or due.astimezone(MANILA).date() > moment.date():
        return None
    name = str(task.get("name") or "").strip() or "(untitled task)"
    list_name = _nested_name(task.get("list"))
    folder_name = _nested_name(task.get("folder"))
    space_name = _nested_name(task.get("space"))
    status = _nested_name(task.get("status"), key="status")
    due_local = due.astimezone(MANILA)
    preview_bits = [bit for bit in (status, f"due {due_local:%Y-%m-%d %H:%M}") if bit]
    client_bits = [name, list_name, folder_name, space_name, _short_text(task)]
    return {
        "id": str(task.get("id") or ""),
        "source": "ClickUp",
        "from": list_name or "ClickUp",
        "subject": name,
        "preview": " · ".join(preview_bits),
        "received": due_local.isoformat(timespec="seconds"),
        "priority": _priority(task.get("priority")),
        "client": match_client(*client_bits),
    }


def _fetch_inbox() -> dict[str, Any]:
    token = _token()
    if not token:
        return _empty("GILVOR_CLICKUP_TOKEN is empty. ClickUp tasks were not loaded.")
    try:
        user_id = _user_id(token)
        team_ids = _team_ids(token)
        tasks = _assigned_tasks(token, user_id, team_ids)
    except ClickUpError as exc:
        return _empty(str(exc))
    moment = datetime.now(MANILA)
    items = []
    seen: set[str] = set()
    for task in tasks:
        item = map_task(task, now=moment)
        if item is None:
            continue
        task_id = item["id"]
        if task_id and task_id in seen:
            continue
        if task_id:
            seen.add(task_id)
        items.append(item)
    return {"items": items, "source": "clickup"}


def _empty(error: str) -> dict[str, Any]:
    return {"items": [], "source": "clickup", "error": error}


def _copy_payload(payload: dict[str, Any]) -> dict[str, Any]:
    copied: dict[str, Any] = {
        "items": [dict(item) for item in payload.get("items") or [] if isinstance(item, dict)],
        "source": "clickup",
    }
    if payload.get("error"):
        copied["error"] = payload["error"]
    return copied


def _cache_hit(now: float) -> dict[str, Any] | None:
    payload = _cache.get("payload")
    stored = float(_cache.get("stored_at") or 0)
    ttl = float(_cache.get("ttl") or 0)
    if isinstance(payload, dict) and now - stored < ttl:
        return payload
    return None


def _token() -> str:
    return os.environ.get("GILVOR_CLICKUP_TOKEN", "").strip().strip('"').strip("'")


def _team_id_override() -> str:
    raw = os.environ.get("GILVOR_CLICKUP_TEAM_ID", "").strip().strip('"').strip("'")
    if not raw:
        return ""
    if re.fullmatch(r"\d{1,20}", raw):
        return raw
    raise ClickUpError("GILVOR_CLICKUP_TEAM_ID is not a numeric workspace id.")


def _user_id(token: str) -> str:
    payload = _get_json(f"{API_ROOT}/user", token)
    user = payload.get("user")
    if not isinstance(user, dict):
        raise ClickUpError("ClickUp did not return a user. Nothing was written.")
    user_id = str(user.get("id") or "").strip()
    if not re.fullmatch(r"\d{1,20}", user_id):
        raise ClickUpError("ClickUp did not return a user id. Nothing was written.")
    return user_id


def _team_ids(token: str) -> list[str]:
    override = _team_id_override()
    if override:
        return [override]
    payload = _get_json(f"{API_ROOT}/team", token)
    teams = payload.get("teams")
    if not isinstance(teams, list):
        raise ClickUpError("ClickUp did not return a workspace. Nothing was written.")
    ids: list[str] = []
    for team in teams:
        if not isinstance(team, dict):
            continue
        team_id = str(team.get("id") or "").strip()
        if re.fullmatch(r"\d{1,20}", team_id):
            ids.append(team_id)
    if not ids:
        raise ClickUpError(
            "ClickUp returned no workspace. Set GILVOR_CLICKUP_TEAM_ID if you have one. "
            "Nothing was written."
        )
    return ids


def _assigned_tasks(token: str, user_id: str, team_ids: list[str]) -> list[dict[str, Any]]:
    tomorrow = datetime.now(MANILA).replace(hour=0, minute=0, second=0, microsecond=0)
    tomorrow = tomorrow + timedelta(days=1)
    due_lt = str(int(tomorrow.timestamp() * 1000))
    collected: list[dict[str, Any]] = []
    for team_id in team_ids:
        for page in range(MAX_PAGES):
            query = urllib.parse.urlencode(
                [
                    ("include_closed", "false"),
                    ("subtasks", "true"),
                    ("order_by", "due_date"),
                    ("reverse", "true"),
                    ("page", str(page)),
                    ("due_date_lt", due_lt),
                    ("assignees[]", user_id),
                ]
            )
            payload = _get_json(f"{API_ROOT}/team/{team_id}/task?{query}", token)
            rows = payload.get("tasks")
            tasks = [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []
            collected.extend(tasks)
            last_page = payload.get("last_page")
            if last_page is True or str(last_page).lower() == "true" or len(tasks) < 100:
                break
    return collected


def _get_json(url: str, token: str) -> dict[str, Any]:
    req = urllib.request.Request(url, method="GET")
    req.add_header("Authorization", _auth_value(token))
    req.add_header("Accept", "application/json")
    status, payload = _read_response(req)
    if status in {401, 403}:
        raise ClickUpError("ClickUp rejected the token. Nothing was written.")
    if status == 429:
        raise ClickUpError("ClickUp is rate limiting reads. Nothing was written.")
    if status >= 400:
        raise ClickUpError("ClickUp returned an error. Demo fixtures were not used.")
    return payload


def _auth_value(token: str) -> str:
    if token.lower().startswith("bearer "):
        return token
    return token


def _read_response(req: urllib.request.Request) -> tuple[int, dict[str, Any]]:
    try:
        with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT_S) as resp:
            raw = resp.read(MAX_RESPONSE_BYTES + 1)
            status = int(getattr(resp, "status", 200))
    except urllib.error.HTTPError as exc:
        try:
            raw = exc.read(MAX_RESPONSE_BYTES + 1)
        except OSError:
            raw = b""
        status = int(exc.code)
    except urllib.error.URLError as exc:
        raise ClickUpError(
            "ClickUp could not be reached. Demo fixtures were not used. Nothing was written."
        ) from exc
    if len(raw) > MAX_RESPONSE_BYTES:
        raise ClickUpError("ClickUp response was too large. Nothing was written.")
    return status, _decode_json(raw)


def _decode_json(raw: bytes) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return {}
    if isinstance(payload, dict):
        return payload
    return {}


def _parse_due(raw: Any) -> datetime | None:
    if raw is None:
        return None
    text = str(raw).strip()
    if not text or text.lower() == "null":
        return None
    try:
        millis = int(text)
    except ValueError:
        return None
    if millis <= 0:
        return None
    return datetime.fromtimestamp(millis / 1000, tz=MANILA)


def _priority(raw: Any) -> str:
    label = ""
    if isinstance(raw, dict):
        label = str(raw.get("priority") or "").strip().lower()
    elif isinstance(raw, int):
        return {1: "high", 2: "high", 3: "normal", 4: "low"}.get(raw, "normal")
    elif isinstance(raw, str):
        label = raw.strip().lower()
    if label == "urgent":
        return "high"
    if label in {"high", "normal", "low"}:
        return label
    return "normal"


def _nested_name(node: Any, *, key: str = "name") -> str:
    if isinstance(node, dict):
        return str(node.get(key) or "").strip()
    return ""


def _short_text(task: dict[str, Any]) -> str:
    text = task.get("text_content")
    if not isinstance(text, str):
        text = task.get("description")
    if not isinstance(text, str):
        return ""
    return text.strip()[:400]
