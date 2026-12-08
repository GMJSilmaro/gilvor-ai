"""WhatsApp Business Cloud API — inbound texts only.

Stdlib only. GILVOR never calls the send endpoint. Tokens and message
bodies are never printed. Texts are stored only at GILVOR_WHATSAPP_SPOOL_PATH,
outside this git repo, and that file is never read back into logs.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import threading
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any

from agent.live_day import match_client
from agent.tz import MANILA

GRAPH_ROOT = "https://graph.facebook.com/v27.0"
DEFAULT_SPOOL = "D:/Pixelcare Consulting/GILVOR/.secrets/whatsapp-inbox.json"
HTTP_TIMEOUT_S = 20.0
MAX_RESPONSE_BYTES = 65_536
MAX_ROWS = 200
MAX_BODY_CHARS = 2000
MAX_NAME_CHARS = 120

_LOCK = threading.Lock()


class WhatsAppError(Exception):
    """Safe, user-facing WhatsApp failure. Never carries tokens or message text."""


def whatsapp_config_present() -> bool:
    """True when the four webhook settings are non-empty. No network."""
    return bool(_token() and _phone_id() and _verify_token() and _app_secret())


def announce_whatsapp_startup() -> None:
    """One read of the phone-number id when a token and id are set.

    Logs configured or not. Does not log the token, the id, or any message.
    """
    if not _token() or not _phone_id():
        print(
            "WhatsApp   not configured — set GILVOR_WHATSAPP_TOKEN and "
            "GILVOR_WHATSAPP_PHONE_NUMBER_ID. Nothing is sent.",
            flush=True,
        )
        return
    try:
        _check_phone()
    except WhatsAppError as exc:
        print(f"WhatsApp   {exc}", flush=True)
        return
    if not _verify_token() or not _app_secret():
        print(
            "WhatsApp   phone id answered. Verify token or app secret is still empty. "
            "Nothing is sent.",
            flush=True,
        )
        return
    print("WhatsApp   configured. Inbound texts only. Nothing is sent.", flush=True)


def spool_count() -> int:
    """How many text rows are stored. Zero when the spool is missing or unreadable."""
    try:
        return len(_read_rows())
    except WhatsAppError:
        return 0


def load_whatsapp_inbox() -> dict[str, Any]:
    """Spooled texts as inbox items. Empty until the first valid webhook."""
    try:
        rows = _read_rows()
    except WhatsAppError as exc:
        return {"items": [], "source": "whatsapp", "error": str(exc)}
    items = [map_spool_row(row) for row in rows]
    if items:
        return {"items": items, "source": "whatsapp"}
    if not whatsapp_config_present():
        return {
            "items": [],
            "source": "whatsapp",
            "error": "WhatsApp is not configured. Nothing was sent.",
        }
    return {
        "items": [],
        "source": "whatsapp",
        "error": "Waiting for the first WhatsApp webhook. Nothing was sent.",
    }


def map_spool_row(row: dict[str, Any]) -> dict[str, Any]:
    """Map one stored text row onto the inbox item shape."""
    body = str(row.get("body") or "").strip() or "[message]"
    subject = body if len(body) <= 80 else body[:77].rstrip() + "..."
    sender = str(row.get("from") or "").strip() or "Unknown"
    return {
        "id": str(row.get("id") or ""),
        "source": "WhatsApp",
        "from": sender,
        "subject": subject,
        "preview": body,
        "received": str(row.get("time") or ""),
        "priority": "normal",
        "client": match_client(body, sender),
    }


def extract_messages(payload: dict[str, Any]) -> list[dict[str, str]]:
    """Pull text rows from a messages or history webhook. No media download."""
    if not isinstance(payload, dict):
        return []
    entries = payload.get("entry")
    if not isinstance(entries, list):
        return []
    rows: list[dict[str, str]] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        changes = entry.get("changes")
        if not isinstance(changes, list):
            continue
        for change in changes:
            if not isinstance(change, dict):
                continue
            value = change.get("value")
            if not isinstance(value, dict):
                continue
            field = str(change.get("field") or "")
            if field == "history":
                rows.extend(_from_history(value))
            elif field == "messages":
                rows.extend(_from_messages(value))
    return rows


def signature_ok(body: bytes, header: str, secret: str) -> bool:
    """True when X-Hub-Signature-256 matches the raw body and app secret."""
    if not isinstance(body, (bytes, bytearray)) or not secret or not header:
        return False
    presented = header.strip()
    prefix = "sha256="
    if not presented.startswith(prefix):
        return False
    digest = hmac.new(secret.encode("utf-8"), bytes(body), hashlib.sha256).hexdigest()
    return _same_secret(presented, prefix + digest)


def handle_webhook_get(query: dict[str, Any]) -> tuple[int, str, str]:
    """Answer Meta's hub.challenge when the verify token matches."""
    mode = _query_one(query, "hub.mode")
    token = _query_one(query, "hub.verify_token")
    challenge = _query_one(query, "hub.challenge")
    expected = _verify_token()
    if (
        mode == "subscribe"
        and expected
        and _same_secret(token, expected)
        and _safe_challenge(challenge)
    ):
        return 200, challenge, "text/plain; charset=utf-8"
    return 403, "forbidden", "text/plain; charset=utf-8"


def handle_webhook_post(body: bytes, signature: str) -> tuple[int, dict[str, Any]]:
    """Reject a bad signature, then store text rows. Never sends a message."""
    if not signature_ok(body, signature or "", _app_secret()):
        return 403, {"error": "invalid signature"}
    try:
        payload = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return 400, {"error": "bad json"}
    if not isinstance(payload, dict):
        return 400, {"error": "bad json"}
    rows = extract_messages(payload)
    try:
        append_messages(rows)
    except WhatsAppError as exc:
        return 500, {"error": str(exc)}
    return 200, {"ok": True, "stored": len(rows)}


def append_messages(rows: list[dict[str, str]]) -> None:
    """Merge rows into the spool, deduped by id, keeping the latest 200."""
    with _LOCK:
        path = _spool_path()
        existing = _read_rows_unlocked(path)
        if not rows and not existing:
            return
        merged = _merge_rows(existing, rows)
        _write_rows(path, merged)


def _check_phone() -> None:
    phone_id = _phone_id()
    if not re.fullmatch(r"\d{5,30}", phone_id):
        raise WhatsAppError("WhatsApp phone number id is not valid. Nothing was sent.")
    url = f"{GRAPH_ROOT}/{phone_id}?fields=id"
    req = urllib.request.Request(url, method="GET")
    req.add_header("Authorization", _bearer(_token()))
    req.add_header("Accept", "application/json")
    status, payload = _read_response(req)
    if status in {401, 403}:
        raise WhatsAppError("WhatsApp rejected the token. Nothing was sent.")
    if status >= 400 or not str(payload.get("id") or "").strip():
        raise WhatsAppError(
            "WhatsApp did not confirm the phone number id. Nothing was sent."
        )


def _from_messages(value: dict[str, Any]) -> list[dict[str, str]]:
    messages = value.get("messages")
    if not isinstance(messages, list):
        return []
    return _map_messages(messages, _names(value))


def _from_history(value: dict[str, Any]) -> list[dict[str, str]]:
    names = _names(value)
    history = value.get("history")
    if not isinstance(history, list):
        return []
    rows: list[dict[str, str]] = []
    for chunk in history:
        if not isinstance(chunk, dict):
            continue
        threads = chunk.get("threads")
        if not isinstance(threads, list):
            continue
        for thread in threads:
            if not isinstance(thread, dict):
                continue
            messages = thread.get("messages")
            if isinstance(messages, list):
                rows.extend(_map_messages(messages, names))
    return rows


def _map_messages(
    messages: list[Any],
    names: dict[str, str],
) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for message in messages:
        mapped = _map_message(message, names)
        if mapped is not None:
            rows.append(mapped)
    return rows


def _map_message(message: Any, names: dict[str, str]) -> dict[str, str] | None:
    if not isinstance(message, dict):
        return None
    message_id = _safe_id(message.get("id"))
    if not message_id:
        return None
    sender_id = str(message.get("from") or "").strip()
    sender = names.get(sender_id) or sender_id or "Unknown"
    return {
        "id": message_id,
        "from": _clip(sender, MAX_NAME_CHARS),
        "body": _message_body(message),
        "time": _timestamp_iso(message.get("timestamp")),
    }


def _message_body(message: dict[str, Any]) -> str:
    kind = str(message.get("type") or "message").strip().lower()
    if kind == "text":
        node = message.get("text")
        if isinstance(node, dict):
            body = str(node.get("body") or "").strip()
            if body:
                return _clip(body, MAX_BODY_CHARS)
        return "[text]"
    if not re.fullmatch(r"[a-z0-9_]{1,32}", kind):
        kind = "message"
    return f"[{kind}]"


def _names(value: dict[str, Any]) -> dict[str, str]:
    contacts = value.get("contacts")
    if not isinstance(contacts, list):
        return {}
    names: dict[str, str] = {}
    for contact in contacts:
        if not isinstance(contact, dict):
            continue
        wa_id = str(contact.get("wa_id") or "").strip()
        profile = contact.get("profile")
        name = ""
        if isinstance(profile, dict):
            name = str(profile.get("name") or "").strip()
        if wa_id and name:
            names[wa_id] = _clip(name, MAX_NAME_CHARS)
    return names


def _timestamp_iso(raw: Any) -> str:
    text = str(raw or "").strip()
    if not re.fullmatch(r"\d{1,16}", text):
        return ""
    try:
        moment = datetime.fromtimestamp(int(text), tz=MANILA)
    except (OverflowError, OSError, ValueError):
        return ""
    return moment.isoformat(timespec="seconds")


def _safe_id(raw: Any) -> str:
    text = str(raw or "").strip()
    if not text or len(text) > 200:
        return ""
    if any(ord(char) < 32 or char.isspace() for char in text):
        return ""
    return text


def _clip(text: str, limit: int) -> str:
    cleaned = " ".join(text.split())
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: limit - 3].rstrip() + "..."


def _merge_rows(
    existing: list[dict[str, str]],
    incoming: list[dict[str, str]],
) -> list[dict[str, str]]:
    by_id: dict[str, dict[str, str]] = {}
    for row in existing + incoming:
        message_id = str(row.get("id") or "")
        if message_id:
            by_id[message_id] = {
                "id": message_id,
                "from": str(row.get("from") or "Unknown"),
                "body": str(row.get("body") or "[message]"),
                "time": str(row.get("time") or ""),
            }
    rows = list(by_id.values())
    rows.sort(key=lambda row: (str(row.get("time") or ""), str(row.get("id") or "")))
    return rows[-MAX_ROWS:]


def _read_rows() -> list[dict[str, str]]:
    with _LOCK:
        return _read_rows_unlocked(_spool_path())


def _read_rows_unlocked(path: Path) -> list[dict[str, str]]:
    if not path.is_file():
        return []
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise WhatsAppError("WhatsApp spool could not be read.") from exc
    if not isinstance(payload, dict):
        raise WhatsAppError("WhatsApp spool could not be read.")
    raw_rows = payload.get("messages")
    if not isinstance(raw_rows, list):
        return []
    rows: list[dict[str, str]] = []
    for row in raw_rows:
        if not isinstance(row, dict):
            continue
        message_id = _safe_id(row.get("id"))
        if not message_id:
            continue
        rows.append(
            {
                "id": message_id,
                "from": _clip(str(row.get("from") or "Unknown"), MAX_NAME_CHARS) or "Unknown",
                "body": _clip(str(row.get("body") or "[message]"), MAX_BODY_CHARS) or "[message]",
                "time": str(row.get("time") or ""),
            }
        )
    return rows


def _write_rows(path: Path, rows: list[dict[str, str]]) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(
            json.dumps({"messages": rows}, ensure_ascii=False, separators=(",", ":")),
            encoding="utf-8",
        )
        os.replace(tmp, path)
    except OSError as exc:
        raise WhatsAppError(
            "Could not store WhatsApp texts outside the repo. Nothing was sent."
        ) from exc


def _spool_path() -> Path:
    raw = os.environ.get("GILVOR_WHATSAPP_SPOOL_PATH", "").strip().strip('"').strip("'")
    if not raw:
        raw = DEFAULT_SPOOL
    path = Path(raw).expanduser().resolve()
    repo = Path(__file__).resolve().parents[2]
    try:
        path.relative_to(repo)
    except ValueError:
        return path
    raise WhatsAppError("Refusing to store WhatsApp texts inside the git repo.")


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
        raise WhatsAppError("WhatsApp could not be reached. Nothing was sent.") from exc
    if len(raw) > MAX_RESPONSE_BYTES:
        raise WhatsAppError("WhatsApp response was too large. Nothing was sent.")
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


def _token() -> str:
    return _env("GILVOR_WHATSAPP_TOKEN")


def _phone_id() -> str:
    return _env("GILVOR_WHATSAPP_PHONE_NUMBER_ID")


def _verify_token() -> str:
    return _env("GILVOR_WHATSAPP_VERIFY_TOKEN")


def _app_secret() -> str:
    return _env("GILVOR_WHATSAPP_APP_SECRET")


def _env(key: str) -> str:
    return os.environ.get(key, "").strip().strip('"').strip("'")


def _bearer(token: str) -> str:
    if token.lower().startswith("bearer "):
        return token
    return f"Bearer {token}"


def _query_one(query: dict[str, Any], key: str) -> str:
    values = query.get(key)
    if isinstance(values, list) and values:
        return str(values[0] or "")
    if isinstance(values, str):
        return values
    return ""


def _same_secret(got: str, expected: str) -> bool:
    if not got or not expected or len(got) != len(expected):
        return False
    return hmac.compare_digest(got.encode("utf-8"), expected.encode("utf-8"))


def _safe_challenge(value: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z0-9_\-]{1,256}", value or ""))
