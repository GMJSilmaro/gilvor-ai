"""Read-only Microsoft Graph for inbox and today's calendar.

Stdlib only. Device-code sign-in uses delegated User.Read, Mail.Read,
Calendars.Read, and offline_access. Mail.Send and Calendars.ReadWrite
are never requested. A client secret is never sent.

Tokens and message bodies are never printed. The refresh token is stored
only at GILVOR_GRAPH_TOKEN_PATH, which must sit outside this git repo.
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
from pathlib import Path
from typing import Any

from agent.tz import MANILA

SCOPES = (
    "https://graph.microsoft.com/User.Read "
    "https://graph.microsoft.com/Mail.Read "
    "https://graph.microsoft.com/Calendars.Read "
    "offline_access"
)
KNOWN_CLIENTS = ("ISMS Finden", "BIR EIS Projects", "FSM SAS&ME")
GRAPH_ROOT = "https://graph.microsoft.com/v1.0"
LOGIN_ROOT = "https://login.microsoftonline.com"
CACHE_OK_S = 120.0
CACHE_ERR_S = 20.0
POLL_BUDGET_S = 3.0
HTTP_TIMEOUT_S = 20.0

_LOCK = threading.Lock()
_cache: dict[str, Any] = {}
_access: dict[str, Any] = {}
_flow: dict[str, Any] = {}


class GraphError(Exception):
    """Safe, user-facing Graph failure. Never carries tokens or mail bodies."""

    def __init__(self, message: str, code: str = "") -> None:
        super().__init__(message)
        self.code = code


_AADSTS_HINTS = {
    "AADSTS70016": "Device sign-in is still pending. Open microsoft.com/devicelogin and enter the code from the GILVOR console.",
    "AADSTS50076": "Multi-factor authentication is required. Complete MFA in the browser, then return here.",
    "AADSTS50079": "Multi-factor authentication must be enrolled for this account before Outlook can sign in.",
    "AADSTS50105": "This account is not assigned to the GILVOR Azure app.",
    "AADSTS65001": "Consent is still required for Mail.Read and Calendars.Read.",
    "AADSTS70011": "The requested Graph scopes are invalid. Keep Mail.Read, Calendars.Read, User.Read, and offline_access only.",
    "AADSTS700003": "The device code expired. Restart the existing GILVOR process to get a new code.",
    "AADSTS7000218": "Public client flows must be enabled on the Azure app (no client secret).",
}


def outlook_signin_state() -> str:
    """Cheap local check. No network.

    Returns missing_client, needs_signin, or token_present.
    """
    if not _client_id():
        return "missing_client"
    try:
        if _read_refresh():
            return "token_present"
    except GraphError:
        return "needs_signin"
    return "needs_signin"


def outlook_detail() -> dict[str, str]:
    """Honest, non-secret Outlook status for /api/health and the console."""
    state = outlook_signin_state()
    if state == "missing_client":
        detail = (
            "GILVOR_GRAPH_CLIENT_ID is empty. Paste the Azure public client id, "
            "then restart this GILVOR process. Device sign-in cannot start until then. "
            "Nothing is sent."
        )
    elif state == "needs_signin":
        pending = _pending_message()
        detail = (
            pending
            + " If Azure shows an AADSTS code: 70016 means wait and retry; "
            "50076/50079 means MFA; 65001 means consent; 70011 means scopes are wrong. "
            "Nothing is sent."
        )
    else:
        detail = (
            "Read-only Graph token is stored. Delegated Mail.Read and Calendars.Read only. "
            "Nothing is sent."
        )
    return {"state": state, "detail": detail}


def announce_outlook_startup() -> None:
    """One console hint. Starts device sign-in when a client id exists and no token does."""
    with _LOCK:
        if not _client_id():
            print(
                "Outlook    unsigned - set GILVOR_GRAPH_CLIENT_ID "
                "(read-only; nothing is sent)",
                flush=True,
            )
            return
        try:
            if _read_refresh():
                print(
                    "Outlook    read-only Graph token stored. Nothing is sent.",
                    flush=True,
                )
                return
            _ensure_device_flow()
        except GraphError as exc:
            print(f"Outlook    {exc}", flush=True)


def load_graph_day() -> dict[str, Any]:
    """Inbox items and today's events, or an error and empty lists. Never fixtures."""
    now = time.monotonic()
    with _LOCK:
        cached = _cache_hit(now)
        if cached is not None:
            return _copy_day(cached)
        result = _fetch_day()
        ttl = CACHE_ERR_S if result.get("error") else CACHE_OK_S
        _cache.clear()
        _cache.update({"stored_at": now, "ttl": ttl, "payload": result})
        return _copy_day(result)


def load_graph_inbox() -> dict[str, Any]:
    day = load_graph_day()
    payload: dict[str, Any] = {"items": list(day.get("items") or []), "source": "graph"}
    if day.get("error"):
        payload["error"] = day["error"]
    return payload


def load_graph_calendar() -> dict[str, Any]:
    day = load_graph_day()
    payload: dict[str, Any] = {
        "events": list(day.get("events") or []),
        "timezone": "Asia/Manila",
        "source": "graph",
    }
    if day.get("error"):
        payload["error"] = day["error"]
    return payload


def map_message(message: dict[str, Any]) -> dict[str, Any]:
    subject = str(message.get("subject") or "(no subject)").strip() or "(no subject)"
    sender = _sender_label(message.get("from"))
    return {
        "id": str(message.get("id") or ""),
        "source": "Outlook",
        "from": sender,
        "subject": subject,
        "preview": str(message.get("bodyPreview") or "").strip(),
        "received": str(message.get("receivedDateTime") or ""),
        "priority": _priority(str(message.get("importance") or "")),
        "client": match_client(subject, sender),
    }


def map_event(event: dict[str, Any]) -> dict[str, Any]:
    title = str(event.get("subject") or "(no title)").strip() or "(no title)"
    location = _location_name(event.get("location"))
    start_node = event.get("start") if isinstance(event.get("start"), dict) else {}
    end_node = event.get("end") if isinstance(event.get("end"), dict) else {}
    return {
        "id": str(event.get("id") or ""),
        "title": title,
        "source": "Microsoft Calendar",
        "start": _normalize_graph_datetime(str(start_node.get("dateTime") or "")),
        "end": _normalize_graph_datetime(str(end_node.get("dateTime") or "")),
        "client": match_client(title, location),
        "location": location,
        "related_tools": ["Microsoft Calendar"],
    }


def match_client(*parts: str) -> str | None:
    """Derived label only when a full known client name appears in the text."""
    blob = " ".join(part for part in parts if part).lower()
    if not blob.strip():
        return None
    for name in KNOWN_CLIENTS:
        if name.lower() in blob:
            return name
    return None


def _fetch_day() -> dict[str, Any]:
    if not _client_id():
        return _empty(
            "GILVOR_GRAPH_CLIENT_ID is empty. Outlook is not signed in. Nothing was sent."
        )
    try:
        token = _access_token(POLL_BUDGET_S)
        if not token:
            return _empty(_pending_message())
        return _pull(token, allow_retry=True)
    except GraphError as exc:
        return _empty(str(exc))


def _pull(token: str, *, allow_retry: bool) -> dict[str, Any]:
    try:
        messages = _graph_values(_messages_url(), token, prefer_tz=False)
        events = _graph_values(_calendar_url(), token, prefer_tz=True)
    except GraphError as exc:
        if exc.code == "bad_request":
            messages = _graph_values(_messages_url(order=False), token, prefer_tz=False)
            events = _graph_values(_calendar_url(order=False), token, prefer_tz=True)
        elif exc.code == "unauthorized" and allow_retry:
            recovered = _recover_unauthorized()
            if not recovered:
                raise GraphError(_pending_message()) from exc
            return _pull(recovered, allow_retry=False)
        else:
            raise
    return {
        "items": [map_message(row) for row in messages],
        "events": [map_event(row) for row in events],
        "timezone": "Asia/Manila",
    }


def _pending_message() -> str:
    code = str(_flow.get("user_code") or "").strip()
    if code:
        return (
            f"Sign in at microsoft.com/devicelogin with code {code}. Nothing was sent."
        )
    return "Sign in at microsoft.com/devicelogin. Nothing was sent."


def _empty(error: str) -> dict[str, Any]:
    return {
        "items": [],
        "events": [],
        "timezone": "Asia/Manila",
        "error": error,
    }


def _copy_day(payload: dict[str, Any]) -> dict[str, Any]:
    return {
        "items": [dict(item) for item in payload.get("items") or [] if isinstance(item, dict)],
        "events": [dict(event) for event in payload.get("events") or [] if isinstance(event, dict)],
        "timezone": payload.get("timezone") or "Asia/Manila",
        **({"error": payload["error"]} if payload.get("error") else {}),
    }


def _cache_hit(now: float) -> dict[str, Any] | None:
    payload = _cache.get("payload")
    stored = float(_cache.get("stored_at") or 0)
    ttl = float(_cache.get("ttl") or 0)
    if isinstance(payload, dict) and now - stored < ttl:
        return payload
    return None


def _client_id() -> str:
    return os.environ.get("GILVOR_GRAPH_CLIENT_ID", "").strip().strip('"').strip("'")


def _tenant() -> str:
    tenant = os.environ.get("GILVOR_GRAPH_TENANT", "").strip() or "organizations"
    if not re.fullmatch(r"[A-Za-z0-9.\-]+", tenant):
        return "organizations"
    return tenant


def _device_url() -> str:
    return f"{LOGIN_ROOT}/{_tenant()}/oauth2/v2.0/devicecode"


def _token_url() -> str:
    return f"{LOGIN_ROOT}/{_tenant()}/oauth2/v2.0/token"


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _token_path() -> Path:
    raw = os.environ.get("GILVOR_GRAPH_TOKEN_PATH", "").strip().strip('"').strip("'")
    if not raw:
        raise GraphError(
            "GILVOR_GRAPH_TOKEN_PATH is unset. "
            "Refusing to store a Graph token inside the repo. Nothing was sent."
        )
    path = Path(raw).expanduser().resolve()
    if _is_inside(path, _repo_root()):
        raise GraphError(
            "Refusing to store the Graph token inside the git repo. Nothing was sent."
        )
    return path


def _is_inside(child: Path, parent: Path) -> bool:
    try:
        child.resolve().relative_to(parent.resolve())
    except ValueError:
        return False
    return True


def _read_refresh() -> str | None:
    path = _token_path()
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    token = data.get("refresh_token")
    if isinstance(token, str) and token:
        return token
    return None


def _save_refresh(refresh_token: str) -> None:
    path = _token_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(
            json.dumps({"refresh_token": refresh_token}),
            encoding="utf-8",
        )
        os.replace(tmp, path)
    except OSError as exc:
        raise GraphError(
            "Could not store the Graph token outside the repo. Nothing was sent."
        ) from exc


def _clear_refresh_file() -> None:
    try:
        path = _token_path()
    except GraphError:
        return
    try:
        path.unlink(missing_ok=True)
    except OSError:
        return


def _cached_access() -> str | None:
    token = _access.get("token")
    expires = float(_access.get("expires_at") or 0)
    if isinstance(token, str) and token and expires > time.time():
        return token
    return None


def _access_token(wait_s: float) -> str | None:
    current = _cached_access()
    if current:
        return current
    refresh = _read_refresh()
    if refresh:
        try:
            return _exchange_refresh(refresh)
        except GraphError as exc:
            if exc.code not in {"invalid_grant", "interaction_required", "expired_token"}:
                raise
    _ensure_device_flow()
    return _poll_device(time.monotonic() + wait_s)


def _recover_unauthorized() -> str | None:
    _access.clear()
    refresh = _read_refresh()
    if refresh:
        try:
            return _exchange_refresh(refresh)
        except GraphError as exc:
            if exc.code not in {"invalid_grant", "interaction_required", "expired_token"}:
                raise
    _ensure_device_flow()
    return _poll_device(time.monotonic() + POLL_BUDGET_S)


def _ensure_device_flow() -> str:
    now = time.time()
    user_code = str(_flow.get("user_code") or "")
    expires = float(_flow.get("expires_at") or 0)
    if user_code and expires > now + 15:
        return user_code
    status, payload = _post_form(
        _device_url(),
        {"client_id": _client_id(), "scope": SCOPES},
    )
    if status != 200:
        raise GraphError(_oauth_message(payload), code=_oauth_code(payload))
    user_code = _safe_user_code(str(payload.get("user_code") or ""))
    device = payload.get("device_code")
    if not user_code or not isinstance(device, str) or not device:
        raise GraphError("Microsoft did not start device sign-in. Nothing was sent.")
    try:
        interval = max(1, int(payload.get("interval") or 5))
    except (TypeError, ValueError):
        interval = 5
    try:
        expires_in = int(payload.get("expires_in") or 900)
    except (TypeError, ValueError):
        expires_in = 900
    _flow.clear()
    _flow.update(
        {
            "device_code": device,
            "user_code": user_code,
            "interval": interval,
            "expires_at": time.time() + max(30, expires_in),
            "last_poll": 0.0,
        }
    )
    print(
        f"Outlook    sign in at https://microsoft.com/devicelogin with code {user_code}",
        flush=True,
    )
    return user_code


def _poll_device(deadline: float) -> str | None:
    device = _flow.get("device_code")
    if not isinstance(device, str) or not device:
        return None
    interval = float(_flow.get("interval") or 5)
    while True:
        now = time.monotonic()
        if now >= deadline:
            return None
        last = float(_flow.get("last_poll") or 0)
        wait = interval - (now - last) if last else 0.0
        if wait > 0:
            if now + wait >= deadline:
                return None
            time.sleep(wait)
        _flow["last_poll"] = time.monotonic()
        status, payload = _post_form(
            _token_url(),
            {
                "client_id": _client_id(),
                "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                "device_code": device,
            },
        )
        if status == 200 and isinstance(payload.get("access_token"), str):
            _flow.clear()
            return _apply_token_response(payload)
        code = _oauth_code(payload)
        if code == "slow_down":
            interval += 5
            _flow["interval"] = interval
            continue
        if code == "authorization_pending":
            continue
        _flow.clear()
        raise GraphError(_oauth_message(payload), code=code)


def _exchange_refresh(refresh_token: str) -> str:
    status, payload = _post_form(
        _token_url(),
        {
            "client_id": _client_id(),
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
            "scope": SCOPES,
        },
    )
    if status == 200 and isinstance(payload.get("access_token"), str):
        return _apply_token_response(payload)
    code = _oauth_code(payload)
    if code in {"invalid_grant", "interaction_required", "expired_token"}:
        _clear_refresh_file()
        _access.clear()
    raise GraphError(_oauth_message(payload), code=code)


def _apply_token_response(payload: dict[str, Any]) -> str:
    access = payload.get("access_token")
    if not isinstance(access, str) or not access:
        raise GraphError("Microsoft did not return an access token. Nothing was sent.")
    try:
        expires_in = int(payload.get("expires_in") or 3600)
    except (TypeError, ValueError):
        expires_in = 3600
    _access["token"] = access
    _access["expires_at"] = time.time() + max(120, expires_in) - 60
    refresh = payload.get("refresh_token")
    if isinstance(refresh, str) and refresh:
        _save_refresh(refresh)
    elif not _read_refresh():
        raise GraphError("Microsoft did not return a refresh token. Nothing was sent.")
    return access


def _messages_url(*, order: bool = True) -> str:
    fields = {
        "$top": "15",
        "$select": "id,subject,from,bodyPreview,receivedDateTime,importance",
    }
    if order:
        fields["$orderby"] = "receivedDateTime desc"
    return f"{GRAPH_ROOT}/me/messages?{urllib.parse.urlencode(fields)}"


def _calendar_url(*, order: bool = True) -> str:
    start, end = _today_window()
    fields = {
        "startDateTime": start,
        "endDateTime": end,
        "$select": "id,subject,start,end,location",
        "$top": "50",
    }
    if order:
        fields["$orderby"] = "start/dateTime"
    return f"{GRAPH_ROOT}/me/calendarView?{urllib.parse.urlencode(fields)}"


def _today_window() -> tuple[str, str]:
    now = datetime.now(MANILA)
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    end = start + timedelta(days=1)
    fmt = "%Y-%m-%dT%H:%M:%S"
    return start.strftime(fmt), end.strftime(fmt)


def _graph_values(url: str, token: str, *, prefer_tz: bool) -> list[dict[str, Any]]:
    payload = _get_json(url, token, prefer_tz=prefer_tz)
    rows = payload.get("value")
    if not isinstance(rows, list):
        return []
    return [row for row in rows if isinstance(row, dict)]


def _get_json(url: str, token: str, *, prefer_tz: bool) -> dict[str, Any]:
    req = urllib.request.Request(url, method="GET")
    req.add_header("Authorization", f"Bearer {token}")
    req.add_header("Accept", "application/json")
    if prefer_tz:
        req.add_header("Prefer", 'outlook.timezone="Asia/Manila"')
    status, payload = _read_response(req)
    if status == 401:
        raise GraphError("Outlook rejected the sign-in token. Nothing was sent.", code="unauthorized")
    if status == 403:
        raise GraphError(
            "Outlook refused the read. Mail.Read and Calendars.Read are required. Nothing was sent.",
            code="forbidden",
        )
    if status == 400:
        raise GraphError(
            "Outlook rejected the read request. Demo fixtures were not used. Nothing was sent.",
            code="bad_request",
        )
    if status >= 400:
        raise GraphError(
            "Outlook returned an error. Demo fixtures were not used. Nothing was sent.",
            code="graph_error",
        )
    return payload


def _post_form(url: str, fields: dict[str, str]) -> tuple[int, dict[str, Any]]:
    data = urllib.parse.urlencode(fields).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST")
    req.add_header("Content-Type", "application/x-www-form-urlencoded")
    req.add_header("Accept", "application/json")
    return _read_response(req)


def _read_response(req: urllib.request.Request) -> tuple[int, dict[str, Any]]:
    try:
        with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT_S) as resp:
            raw = resp.read()
            status = int(getattr(resp, "status", 200))
    except urllib.error.HTTPError as exc:
        try:
            raw = exc.read()
        except OSError:
            raw = b""
        status = int(exc.code)
    except urllib.error.URLError as exc:
        raise GraphError(
            "Outlook could not be reached. Demo fixtures were not used. Nothing was sent."
        ) from exc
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


def _oauth_code(payload: dict[str, Any]) -> str:
    err = payload.get("error")
    if isinstance(err, dict):
        err = err.get("code") or err.get("error")
    if isinstance(err, str) and re.fullmatch(r"[A-Za-z0-9_\-]{1,80}", err):
        return err
    return "oauth_error"


def _aadsts_hint(payload: dict[str, Any]) -> str:
    blob = " ".join(
        [
            str(payload.get("error_description") or ""),
            str(payload.get("error") or ""),
            str(payload.get("error_codes") or ""),
        ]
    ).upper()
    for code, hint in _AADSTS_HINTS.items():
        if code.upper() in blob or code[6:] in blob:
            return f"{hint} ({code}). Nothing was sent."
    return ""


def _oauth_message(payload: dict[str, Any]) -> str:
    aad = _aadsts_hint(payload)
    if aad:
        return aad
    code = _oauth_code(payload)
    if code == "invalid_client":
        return (
            "GILVOR_GRAPH_CLIENT_ID was rejected. "
            "Check the Azure public client. Nothing was sent."
        )
    if code in {"invalid_grant", "interaction_required", "expired_token"}:
        return (
            "Outlook sign-in expired. "
            "Sign in at microsoft.com/devicelogin again. Nothing was sent."
        )
    if code == "authorization_declined":
        return "Outlook sign-in was declined. Nothing was sent."
    if code in {"authorization_pending", "slow_down"}:
        return _pending_message()
    return "Outlook sign-in failed. Demo fixtures were not used. Nothing was sent."


def _safe_user_code(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9\-]", "", value or "")
    if 4 <= len(cleaned) <= 32:
        return cleaned
    return ""


def _sender_label(sender: Any) -> str:
    if not isinstance(sender, dict):
        return "Unknown"
    email = sender.get("emailAddress")
    if not isinstance(email, dict):
        return "Unknown"
    name = str(email.get("name") or "").strip()
    address = str(email.get("address") or "").strip()
    if name and address and name.lower() != address.lower():
        return f"{name} <{address}>"
    return name or address or "Unknown"


def _location_name(location: Any) -> str:
    if isinstance(location, dict):
        return str(location.get("displayName") or "").strip()
    return ""


def _priority(importance: str) -> str:
    value = importance.strip().lower()
    if value in {"high", "normal", "low"}:
        return value
    return "normal"


def _normalize_graph_datetime(raw: str) -> str:
    text = raw.strip()
    if "." not in text:
        return text
    head, frac = text.split(".", 1)
    digits: list[str] = []
    suffix = ""
    for index, char in enumerate(frac):
        if char.isdigit() and not suffix:
            digits.append(char)
            continue
        suffix = frac[index:]
        break
    trimmed = "".join(digits)[:6]
    if trimmed:
        return f"{head}.{trimmed}{suffix}"
    return head + suffix
