"""GILVOR local HTTP server — UI, vault, ask, and loopback VoiceStudio (stdlib only)."""

from __future__ import annotations

import importlib
import importlib.util
import inspect
import json
import mimetypes
import os
import re
import sys
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from agent.conversation import get_session, handle_ask
from agent.data import JARVIS_ROOT, MEMORY_DIR, day_source, is_demo, llm_env_hint
from agent.envfile import load_dotenv
from agent.live_clickup import announce_clickup_startup, clickup_token_present
from agent.live_day import announce_outlook_startup, outlook_detail
from agent.live_whatsapp import (
    announce_whatsapp_startup,
    handle_webhook_get,
    handle_webhook_post,
    spool_count,
    whatsapp_config_present,
)
from agent.llm import llm_configured, llm_kind
from agent.meeting import close_meeting, interject, snapshot as meeting_snapshot
from agent.meeting import start_meeting, step_meeting
from agent.staff import StaffError, list_staff, patch_staff
from agent.vault import index_to_graph, index_vault
from agent.greeting import select_greeting
from agent.voice import VoiceError, last_tts_cache_status, listen as voice_listen
from agent.voice import speak as voice_speak
from agent.voice import voice_configured, voice_status

mimetypes.add_type("image/svg+xml", ".svg")

UI_ROOT = JARVIS_ROOT / "ui"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8765
MAX_JSON_BYTES = 256_000
MAX_AUDIO_BYTES = 12 * 1024 * 1024
# History chunks are larger than an ask. Kept separate from MAX_JSON_BYTES.
MAX_WEBHOOK_BYTES = 8 * 1024 * 1024
_KNOWLEDGE_ID = re.compile(r"^[A-Za-z0-9_.:-]{1,160}$")
_STAMP_RE = re.compile(r"^(\d{4})(\d{2})(\d{2})")
_SECRET_KEYS = frozenset(
    {"token", "secret", "password", "api_key", "refresh_token", "authorization"}
)
_IDLE_DEFAULT = [15, 15, 20, 30]


def _optional_module(name: str):
    """Import a sibling module when that agent has written it."""
    try:
        return importlib.import_module(name)
    except ModuleNotFoundError:
        return None


def _query_first(query: dict[str, list[str]], name: str) -> str:
    values = query.get(name) or []
    if not values:
        return ""
    return str(values[0]).strip()


def _query_flag(query: dict[str, list[str]], name: str) -> bool:
    return _query_first(query, name).lower() in {"1", "true", "yes", "on"}


def _query_hour(query: dict[str, list[str]]) -> int:
    raw = _query_first(query, "hour")
    if not raw:
        return datetime.now().hour
    try:
        hour = int(raw)
    except ValueError as exc:
        raise ValueError("hour must be an int from 0 through 23") from exc
    if hour < 0 or hour > 23:
        raise ValueError("hour must be an int from 0 through 23")
    return hour


def _greet_on_load() -> bool:
    return os.environ.get("GILVOR_GREET_ON_LOAD", "").strip() != "0"


def _idle_steps() -> list[int]:
    raw = os.environ.get("GILVOR_IDLE_STEPS", "15,15,20,30")
    steps: list[int] = []
    for part in raw.split(","):
        piece = part.strip()
        if not piece:
            continue
        try:
            value = int(piece)
        except ValueError:
            continue
        if value > 0:
            steps.append(value)
    return steps or list(_IDLE_DEFAULT)


def _desktop_packages_present() -> bool:
    return (
        importlib.util.find_spec("pyautogui") is not None
        and importlib.util.find_spec("pygetwindow") is not None
    )


def _public_step(value: object) -> str | None:
    if value is None or value is False:
        return None
    if isinstance(value, str):
        text = value.strip()
        if not text or text.lower() in {"idle", "none", "off", "ready"}:
            return None
        return text[:180]
    if isinstance(value, dict):
        for key in ("step", "status", "label", "summary", "phase"):
            text = str(value.get(key) or "").strip()
            if text and text.lower() not in {"idle", "none", "off", "ready"}:
                return text[:180]
    return None


def _public_pending(value: object) -> dict | None:
    if not value:
        return None
    if isinstance(value, str):
        text = value.strip()
        return {"summary": text[:500]} if text else None
    if not isinstance(value, dict):
        return None
    summary = str(
        value.get("summary")
        or value.get("prompt")
        or value.get("text")
        or value.get("detail")
        or ""
    ).strip()
    action = str(value.get("action") or value.get("kind") or "").strip()
    out: dict[str, str] = {}
    if summary:
        out["summary"] = summary[:500]
    if action:
        out["action"] = action[:120]
    return out or None


def _title_date_from_report(row: dict) -> tuple[str, str]:
    title = str(row.get("title") or row.get("objective") or "").strip()
    date = str(row.get("date") or row.get("when") or row.get("created") or "").strip()
    filename = str(row.get("file") or Path(str(row.get("path") or "")).name)
    preview = str(row.get("preview") or "")
    if not title:
        for line in preview.splitlines():
            stripped = line.strip()
            if stripped.startswith("# "):
                title = stripped[2:].strip()
                break
    match = _STAMP_RE.match(filename)
    if not date and match:
        date = f"{match.group(1)}-{match.group(2)}-{match.group(3)}"
    if not title and filename:
        stem = Path(filename).stem
        parts = stem.split("-", 1)
        if len(parts) == 2 and _STAMP_RE.match(parts[0]):
            title = parts[1].replace("-", " ").strip()
        else:
            title = stem.replace("-", " ").strip()
    return title[:180], date[:40]


def _public_research_rows(rows: object) -> list[dict[str, str]]:
    if isinstance(rows, dict):
        rows = rows.get("reports") or rows.get("items") or []
    if not isinstance(rows, list):
        return []
    out: list[dict[str, str]] = []
    for row in rows:
        if isinstance(row, str):
            title = row.strip()
            if title:
                out.append({"title": title[:180], "date": ""})
            continue
        if not isinstance(row, dict):
            continue
        title, date = _title_date_from_report(row)
        if title or date:
            out.append({"title": title, "date": date})
    return out[:12]


def _report_title_date(path: Path) -> tuple[str, str]:
    stem = path.stem
    match = _STAMP_RE.match(stem)
    title = stem.replace("-", " ").strip() or "Report"
    date = ""
    if match:
        date = f"{match.group(1)}-{match.group(2)}-{match.group(3)}"
        parts = stem.split("-", 1)
        if len(parts) == 2 and _STAMP_RE.match(parts[0]):
            slug = parts[1].replace("-", " ").strip()
            if slug:
                title = slug
    try:
        with path.open("r", encoding="utf-8", errors="replace") as handle:
            for _ in range(30):
                line = handle.readline()
                if not line:
                    break
                stripped = line.strip()
                if stripped.startswith("# "):
                    heading = stripped[2:].strip()
                    if heading:
                        title = heading
                    break
    except OSError:
        pass
    if not date:
        try:
            date = datetime.fromtimestamp(path.stat().st_mtime).date().isoformat()
        except OSError:
            date = ""
    return title[:180], date[:40]


def _reports_from_disk(limit: int = 8) -> list[dict[str, str]]:
    root = (MEMORY_DIR / "research").resolve()
    if not root.is_dir():
        return []
    files: list[Path] = []
    try:
        candidates = list(root.glob("*.md"))
    except OSError:
        return []
    for path in candidates:
        try:
            resolved = path.resolve()
            resolved.relative_to(root)
        except (OSError, ValueError):
            continue
        if resolved.is_file():
            files.append(resolved)
    files.sort(key=lambda item: item.stat().st_mtime, reverse=True)
    return [
        {"title": title, "date": date}
        for title, date in (_report_title_date(path) for path in files[:limit])
    ]


def _assistant_mode(session: object | None = None) -> str:
    if session is not None:
        mode = str(getattr(session, "mode", "") or "").strip().lower()
        if mode:
            return mode
    module = _optional_module("agent.persona")
    if module is None:
        return "normal"
    for name in ("current_mode", "get_mode"):
        fn = getattr(module, name, None)
        if not callable(fn):
            continue
        value = str(fn() or "normal").strip().lower() or "normal"
        return value
    return "normal"


def _computer_available() -> bool:
    module = _optional_module("agent.computer")
    if module is not None and hasattr(module, "COMPUTER_AVAILABLE"):
        return bool(module.COMPUTER_AVAILABLE)
    return _desktop_packages_present()


def _research_view(session: object | None = None) -> tuple[str | None, list[dict[str, str]]]:
    module = _optional_module("agent.research")
    step = None
    if session is not None:
        research = getattr(session, "research", None)
        if isinstance(research, dict):
            label = str(research.get("step") or "").strip()
            status = str(research.get("status") or "").strip().lower()
            if label and status not in {"idle", "done", "none", "off"}:
                step = label[:180]
            elif status in {"running", "pending"}:
                step = (label or status)[:180]
    rows: list[dict[str, str]] = []
    if module is not None:
        for name in ("current_step", "research_status"):
            fn = getattr(module, name, None)
            if not callable(fn):
                continue
            step = _public_step(fn())
            break
        for name in ("list_reports", "recent_reports", "list_research"):
            fn = getattr(module, name, None)
            if not callable(fn):
                continue
            rows = _public_research_rows(fn())
            break
        if step is None:
            fn = getattr(module, "status", None)
            if callable(fn):
                data = fn()
                if isinstance(data, list):
                    if not rows:
                        rows = _public_research_rows(data)
                else:
                    step = _public_step(data)
    if not rows:
        rows = _reports_from_disk()
    return step, rows


def _schedule_file_enabled() -> bool:
    path = MEMORY_DIR / "schedule.json"
    if not path.is_file():
        return False
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    if isinstance(data, dict):
        return bool(data.get("enabled"))
    return False


def _schedule_enabled() -> bool:
    module = _optional_module("agent.schedule")
    if module is None:
        return _schedule_file_enabled()
    loader = getattr(module, "load_state", None)
    if callable(loader):
        data = loader()
        if isinstance(data, dict) and "enabled" in data:
            return bool(data["enabled"])
    for name in ("status", "schedule_status"):
        fn = getattr(module, name, None)
        if not callable(fn):
            continue
        data = fn()
        if isinstance(data, dict):
            if "enabled" in data:
                return bool(data["enabled"])
            if "schedule_enabled" in data:
                return bool(data["schedule_enabled"])
        if isinstance(data, bool):
            return data
        return _schedule_file_enabled()
    fn = getattr(module, "enabled", None)
    if callable(fn):
        return bool(fn())
    return _schedule_file_enabled()


def _operation_label(value: object) -> str | None:
    if isinstance(value, dict):
        status = str(value.get("status") or "").strip().lower()
        label = str(value.get("label") or value.get("step") or "").strip()
        if status in {"", "idle", "done", "cancelled", "canceled", "none", "off"}:
            return None
        if status in {"running", "pending"} or label:
            return (label or status)[:180]
    return _public_step(value)


def _computer_view(session: object | None = None) -> tuple[bool, str | None, dict | None]:
    available = _computer_available()
    operation = None
    pending = None
    module = _optional_module("agent.computer")
    if session is not None:
        operation = _operation_label(getattr(session, "operation", None))
        if module is not None and callable(getattr(module, "public_pending", None)):
            pending = _public_pending(module.public_pending(session))
        else:
            pending = _public_pending(getattr(session, "pending_confirm", None))
        return available, operation, pending
    if module is None:
        return available, operation, pending
    for name in ("current_operation", "operation_status"):
        fn = getattr(module, name, None)
        if not callable(fn):
            continue
        operation = _operation_label(fn())
        break
    for name in ("pending_confirm", "pending_confirmation"):
        fn = getattr(module, name, None)
        if not callable(fn):
            continue
        pending = _public_pending(fn())
        break
    return available, operation, pending


def _public_knowledge(rows: object) -> list[dict]:
    if isinstance(rows, dict):
        rows = rows.get("items", rows.get("rows", []))
    if not isinstance(rows, list):
        return []
    cleaned: list[dict] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        item = {}
        for key, value in row.items():
            if str(key).lower() in _SECRET_KEYS:
                continue
            if isinstance(value, str) and len(value) > 8000:
                item[key] = value[:8000]
            else:
                item[key] = value
        cleaned.append(item)
    return cleaned


def _close_store(store: object) -> None:
    closer = getattr(store, "close", None)
    if callable(closer):
        closer()


def _open_knowledge():
    module = _optional_module("agent.knowledge")
    if module is None:
        return None
    opener = getattr(module, "open_store", None)
    if not callable(opener):
        return None
    return opener()


def _knowledge_rows(query: str) -> list[dict] | None:
    module = _optional_module("agent.knowledge")
    if module is None:
        return None
    if query:
        for name in ("search_knowledge",):
            fn = getattr(module, name, None)
            if not callable(fn):
                continue
            try:
                found = fn(query)
            except TypeError:
                found = fn(query=query)
            return _public_knowledge(found)
    for name in ("list_knowledge", "list_items", "list_all"):
        fn = getattr(module, name, None)
        if callable(fn):
            return _public_knowledge(fn())
    store = _open_knowledge()
    if store is None:
        return []
    try:
        if query and callable(getattr(store, "search", None)):
            return _public_knowledge(store.search(query))
        if callable(getattr(store, "list", None)):
            return _public_knowledge(store.list())
        return []
    finally:
        _close_store(store)


def _knowledge_count() -> int:
    module = _optional_module("agent.knowledge")
    if module is None:
        return 0
    for name in ("count", "knowledge_count"):
        fn = getattr(module, name, None)
        if not callable(fn):
            continue
        try:
            return max(0, int(fn()))
        except (TypeError, ValueError):
            break
    store = _open_knowledge()
    if store is None:
        rows = _knowledge_rows("")
        return 0 if not rows else len(rows)
    try:
        counter = getattr(store, "count", None)
        if callable(counter):
            return max(0, int(counter()))
        listed = store.list(limit=10000) if callable(getattr(store, "list", None)) else []
        return len(listed) if isinstance(listed, list) else 0
    finally:
        _close_store(store)


def _delete_knowledge(item_id: str) -> bool:
    module = _optional_module("agent.knowledge")
    if module is None:
        raise ModuleNotFoundError("agent.knowledge")
    store = _open_knowledge()
    if store is not None:
        try:
            deleter = getattr(store, "delete", None)
            if callable(deleter):
                return bool(deleter(item_id))
        finally:
            _close_store(store)
    for name in ("delete", "delete_knowledge", "remove"):
        fn = getattr(module, name, None)
        if not callable(fn):
            continue
        try:
            result = fn(item_id)
        except TypeError:
            try:
                signature = inspect.signature(fn)
            except (TypeError, ValueError):
                raise
            if "id" in signature.parameters:
                result = fn(id=item_id)
            elif "item_id" in signature.parameters:
                result = fn(item_id=item_id)
            else:
                raise
        if result is False:
            return False
        if isinstance(result, dict) and result.get("ok") is False:
            return False
        return True
    raise AttributeError("knowledge delete is not available")


def _idle_lines(mode: str) -> list[str]:
    module = _optional_module("agent.persona")
    if module is None:
        return []
    fn = getattr(module, "idle_lines", None)
    if not callable(fn):
        return []
    try:
        raw = fn(mode or "normal")
    except TypeError:
        raw = fn(mode=mode or "normal")
    if not isinstance(raw, list):
        return []
    return [str(line).strip() for line in raw if str(line).strip()]


def _status_payload(session_id: str = "") -> dict:
    session = get_session(session_id) if session_id else None
    mode = _assistant_mode(session)
    research, recent = _research_view(session)
    available, operation, pending = _computer_view(session)
    return {
        "mode": mode,
        "operation": operation,
        "research": research,
        "knowledge_count": _knowledge_count(),
        "recent_research": recent,
        "schedule_enabled": _schedule_enabled(),
        "computer_available": available,
        "pending_confirm": pending,
        "idle_steps": _idle_steps(),
        "greet_on_load": _greet_on_load(),
    }


def _augment_ask(result: dict) -> dict:
    """Fill persona fields when conversation has not added them yet."""
    if not isinstance(result, dict):
        return result
    persona = _optional_module("agent.persona")
    pending = bool(result.get("pending_confirm"))
    if "expects_reply" not in result and persona is not None:
        fn = getattr(persona, "expects_reply", None)
        if callable(fn):
            result["expects_reply"] = bool(fn(str(result.get("spoken") or ""), pending))
    if "mode" not in result:
        result["mode"] = _assistant_mode()
    if "ended" not in result and persona is not None:
        stopped = str(getattr(persona, "STOPPED", "") or "").strip()
        spoken = str(result.get("spoken") or "").strip()
        result["ended"] = bool(stopped) and spoken == stopped
    return result


def _greeting_body(row: object) -> dict | None:
    if not isinstance(row, dict):
        return None
    text = str(row.get("text") or "").strip()
    if not text:
        return None
    return {
        "id": row.get("id"),
        "text": text,
        "bucket": row.get("bucket"),
        "kind": row.get("kind"),
    }


def _load_graph_payload() -> dict:
    index = index_vault()
    payload = index_to_graph(index)
    payload["demo"] = is_demo()
    return payload


class GilvorHandler(BaseHTTPRequestHandler):
    """Static UI + /api/graph + /api/ask + /api/speak + /api/listen."""

    server_version = "GILVOR/0.4"

    def log_message(self, fmt: str, *args) -> None:
        # The verify request carries the token in the query string. Drop it.
        safe = []
        for arg in args:
            text = str(arg)
            if "/api/whatsapp/webhook" in text:
                text = text.split("?", 1)[0]
            safe.append(text)
        sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % tuple(safe)))

    def _send(
        self,
        code: int,
        body: bytes,
        content_type: str,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        try:
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Access-Control-Allow-Origin", "*")
            if extra_headers:
                for key, value in extra_headers.items():
                    self.send_header(key, value)
            self.end_headers()
            self.wfile.write(body)
        except (ConnectionAbortedError, BrokenPipeError):
            return

    def _send_json(self, code: int, payload: object) -> None:
        body = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
        self._send(code, body, "application/json; charset=utf-8")

    def _read_body(self, max_bytes: int) -> bytes:
        length = int(self.headers.get("Content-Length", "0") or "0")
        if length <= 0:
            return b""
        if length > max_bytes:
            raise ValueError("body too large")
        return self.rfile.read(length)

    def _read_json(self) -> dict:
        raw = self._read_body(MAX_JSON_BYTES)
        if not raw:
            return {}
        return json.loads(raw.decode("utf-8"))

    def _safe_ui_path(self, url_path: str) -> Path | None:
        rel = url_path.lstrip("/")
        if not rel or rel.endswith("/"):
            rel = (rel + "index.html") if rel else "index.html"
        candidate = (UI_ROOT / rel).resolve()
        try:
            candidate.relative_to(UI_ROOT.resolve())
        except ValueError:
            return None
        return candidate

    def do_OPTIONS(self) -> None:  # noqa: N802
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PATCH, DELETE, OPTIONS")
        self.send_header(
            "Access-Control-Allow-Headers",
            "Content-Type, X-GILVOR-Session, X-Hub-Signature-256",
        )
        self.end_headers()

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path or "/"

        if path == "/api/whatsapp/webhook":
            self._handle_whatsapp_get(parsed)
            return

        if path == "/api/graph":
            try:
                self._send_json(200, _load_graph_payload())
            except OSError as exc:
                self._send_json(500, {"error": str(exc)})
            return

        if path in ("/welcome", "/welcome/"):
            path = "/welcome.html"
        if path == "/favicon.ico":
            path = "/favicon.svg"

        if path == "/api/health":
            vs = voice_status()
            outlook = outlook_detail()
            self._send_json(
                200,
                {
                    "ok": True,
                    "demo": is_demo(),
                    "llm_configured": llm_configured(),
                    "llm_kind": llm_kind(),
                    "llm_hint": llm_env_hint(),
                    "voice_configured": vs.configured,
                    "outlook_signin": outlook["state"],
                    "outlook_detail": outlook["detail"],
                    "clickup_token_present": clickup_token_present(),
                    "whatsapp_configured": whatsapp_config_present(),
                    "whatsapp_spool_count": spool_count() if whatsapp_config_present() else 0,
                    "mode": _assistant_mode(),
                    "computer_available": _computer_available(),
                    "voice": {
                        "configured": vs.configured,
                        "stt_model": vs.stt_model,
                        "tts_model": vs.tts_model,
                        "voice_id": vs.voice_id,
                        "detail": vs.detail,
                        "warning": vs.warning,
                        "base": vs.base,
                    },
                },
            )
            return

        if path == "/api/staff":
            self._send_json(200, {"staff": list_staff()})
            return

        if path == "/api/meeting":
            self._send_json(200, meeting_snapshot())
            return

        if path == "/api/greeting":
            self._handle_greeting(parsed)
            return

        if path == "/api/status":
            self._handle_status(parsed)
            return

        if path == "/api/knowledge":
            self._handle_knowledge_list(parsed)
            return

        if path == "/api/idle-lines":
            self._handle_idle_lines(parsed)
            return

        file_path = self._safe_ui_path(path)
        if file_path is None:
            self._send_json(403, {"error": "forbidden"})
            return
        if not file_path.is_file():
            self._send(404, b"Not found", "text/plain; charset=utf-8")
            return

        content_type, _ = mimetypes.guess_type(str(file_path))
        if not content_type:
            content_type = "application/octet-stream"
        if content_type.startswith("text/") or content_type.endswith("+json"):
            content_type = f"{content_type}; charset=utf-8"
        try:
            body = file_path.read_bytes()
        except OSError as exc:
            self._send_json(500, {"error": str(exc)})
            return
        self._send(200, body, content_type)

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path or "/"

        if path == "/api/whatsapp/webhook":
            self._handle_whatsapp_post()
            return
        if path == "/api/ask":
            self._handle_ask()
            return
        if path == "/api/speak":
            self._handle_speak()
            return
        if path == "/api/listen":
            self._handle_listen()
            return
        if path == "/api/meeting/start":
            self._handle_meeting_start()
            return
        if path == "/api/meeting/step":
            self._send_json(200, step_meeting())
            return
        if path == "/api/meeting/interject":
            self._handle_meeting_interject()
            return
        if path == "/api/meeting/close":
            self._send_json(200, close_meeting())
            return
        self._send_json(404, {"error": "not found"})

    def do_DELETE(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path or "/"
        prefix = "/api/knowledge/"
        if path.startswith(prefix) and len(path) > len(prefix):
            item_id = unquote(path[len(prefix) :]).strip("/")
            self._handle_knowledge_delete(item_id)
            return
        self._send_json(404, {"error": "not found"})

    def do_PATCH(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path or "/"
        prefix = "/api/staff/"
        if path.startswith(prefix) and len(path) > len(prefix):
            staff_id = path[len(prefix) :].strip("/")
            self._handle_staff_patch(staff_id)
            return
        self._send_json(404, {"error": "not found"})

    def _handle_whatsapp_get(self, parsed) -> None:
        query = parse_qs(parsed.query, keep_blank_values=False)
        status, body, content_type = handle_webhook_get(query)
        self._send(status, body.encode("utf-8"), content_type)

    def _handle_whatsapp_post(self) -> None:
        try:
            raw = self._read_body(MAX_WEBHOOK_BYTES)
        except ValueError:
            self._send_json(413, {"error": "body too large"})
            return
        signature = self.headers.get("X-Hub-Signature-256", "")
        status, payload = handle_webhook_post(raw, signature)
        self._send_json(status, payload)

    def _handle_ask(self) -> None:
        try:
            payload = self._read_json()
        except (ValueError, json.JSONDecodeError) as exc:
            self._send_json(400, {"error": str(exc)})
            return

        text = str(payload.get("text") or payload.get("message") or "")
        session_id = str(
            payload.get("session")
            or self.headers.get("X-GILVOR-Session")
            or "default"
        )
        raw_location = payload.get("location")
        location = raw_location if isinstance(raw_location, dict) else None
        try:
            result = handle_ask(text, session_id=session_id, location=location)
        except Exception as exc:  # noqa: BLE001
            self._send_json(
                500,
                {"error": str(exc), "spoken": "Something failed.", "card": {}},
            )
            return
        if isinstance(result, dict):
            result = _augment_ask(result)
        self._send_json(200, result)

    def _handle_speak(self) -> None:
        try:
            payload = self._read_json()
        except (ValueError, json.JSONDecodeError) as exc:
            self._send_json(400, {"error": str(exc), "code": "bad_json"})
            return
        text = str(payload.get("text") or "")
        try:
            mp3 = voice_speak(text)
        except VoiceError as exc:
            self._send_json(503, {"error": exc.message, "code": exc.code})
            return
        self._send(
            200,
            mp3,
            "audio/mpeg",
            {"X-GILVOR-TTS-Cache": last_tts_cache_status()},
        )

    def _handle_listen(self) -> None:
        try:
            audio = self._read_body(MAX_AUDIO_BYTES)
        except ValueError as exc:
            self._send_json(400, {"error": str(exc), "code": "too_large"})
            return
        content_type = (self.headers.get("Content-Type") or "audio/webm").split(";")[0]
        filename = "utterance.webm"
        if "ogg" in content_type:
            filename = "utterance.ogg"
        elif "mp4" in content_type or "m4a" in content_type:
            filename = "utterance.m4a"
        elif "wav" in content_type:
            filename = "utterance.wav"
        try:
            result = voice_listen(
                audio,
                content_type=content_type,
                filename=filename,
            )
        except VoiceError as exc:
            self._send_json(503, {"error": exc.message, "code": exc.code})
            return
        self._send_json(200, result)

    def _handle_staff_patch(self, staff_id: str) -> None:
        try:
            payload = self._read_json()
        except (ValueError, json.JSONDecodeError) as exc:
            self._send_json(400, {"error": str(exc)})
            return
        try:
            row = patch_staff(staff_id, payload)
        except StaffError as exc:
            code = 404 if exc.code == "not_found" else 400
            self._send_json(code, {"error": exc.message, "code": exc.code})
            return
        self._send_json(200, row)

    def _handle_meeting_start(self) -> None:
        try:
            payload = self._read_json()
        except (ValueError, json.JSONDecodeError) as exc:
            self._send_json(400, {"error": str(exc)})
            return
        topic = str(payload.get("topic") or "")
        attendees = payload.get("attendees")
        ids = [str(item) for item in attendees] if isinstance(attendees, list) else None
        self._send_json(200, start_meeting(topic, ids))

    def _handle_meeting_interject(self) -> None:
        try:
            payload = self._read_json()
        except (ValueError, json.JSONDecodeError) as exc:
            self._send_json(400, {"error": str(exc)})
            return
        self._send_json(200, interject(str(payload.get("text") or "")))

    def _handle_greeting(self, parsed) -> None:
        query = parse_qs(parsed.query, keep_blank_values=False)
        try:
            hour = _query_hour(query)
            mode = _query_first(query, "mode") or "normal"
            chosen = select_greeting(
                hour,
                first_visit=_query_flag(query, "first_visit"),
                has_turns=_query_flag(query, "has_turns"),
                busy=_query_flag(query, "busy"),
                mode=mode,
                resume=_query_flag(query, "resume"),
            )
        except ValueError as exc:
            self._send_json(400, {"error": str(exc), "greeting": None})
            return
        except Exception as exc:  # noqa: BLE001
            self._send_json(500, {"error": str(exc), "greeting": None})
            return
        self._send_json(200, {"greeting": _greeting_body(chosen)})

    def _handle_status(self, parsed) -> None:
        query = parse_qs(parsed.query, keep_blank_values=False)
        try:
            payload = _status_payload(_query_first(query, "session"))
        except Exception as exc:  # noqa: BLE001
            self._send_json(500, {"error": str(exc)})
            return
        self._send_json(200, payload)

    def _handle_knowledge_list(self, parsed) -> None:
        query = parse_qs(parsed.query, keep_blank_values=False)
        try:
            rows = _knowledge_rows(_query_first(query, "q"))
        except Exception as exc:  # noqa: BLE001
            self._send_json(500, {"error": str(exc)})
            return
        if rows is None:
            self._send_json(503, {"error": "knowledge module not ready", "items": []})
            return
        self._send_json(200, {"items": rows})

    def _handle_knowledge_delete(self, item_id: str) -> None:
        if not _KNOWLEDGE_ID.match(item_id):
            self._send_json(400, {"error": "invalid knowledge id"})
            return
        try:
            removed = _delete_knowledge(item_id)
        except ModuleNotFoundError:
            self._send_json(503, {"error": "knowledge module not ready"})
            return
        except AttributeError as exc:
            self._send_json(503, {"error": str(exc)})
            return
        except Exception as exc:  # noqa: BLE001
            self._send_json(500, {"error": str(exc)})
            return
        if not removed:
            self._send_json(404, {"error": "not found"})
            return
        self._send_json(200, {"ok": True})

    def _handle_idle_lines(self, parsed) -> None:
        query = parse_qs(parsed.query, keep_blank_values=False)
        mode = _query_first(query, "mode") or _assistant_mode()
        try:
            lines = _idle_lines(mode)
        except Exception as exc:  # noqa: BLE001
            self._send_json(500, {"error": str(exc), "lines": []})
            return
        self._send_json(200, {"lines": lines})


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    args = list(sys.argv[1:] if argv is None else argv)
    host = DEFAULT_HOST
    port = DEFAULT_PORT
    if len(args) >= 1:
        port = int(args[0])
    if len(args) >= 2:
        host = args[1]

    if not UI_ROOT.is_dir():
        print(f"UI root missing: {UI_ROOT}", file=sys.stderr)
        return 1

    vs = voice_status()
    server = ThreadingHTTPServer((host, port), GilvorHandler)
    print(f"GILVOR UI  http://{host}:{port}/")
    print(f"Welcome    http://{host}:{port}/welcome")
    print(f"Graph API  http://{host}:{port}/api/graph")
    print(f"Ask API    http://{host}:{port}/api/ask")
    print(f"Speak API  http://{host}:{port}/api/speak")
    print(f"Listen API http://{host}:{port}/api/listen")
    print(f"Status API http://{host}:{port}/api/status")
    print(f"WhatsApp   http://{host}:{port}/api/whatsapp/webhook")
    print(f"Demo mode  {is_demo()}")
    if day_source() == "graph":
        announce_outlook_startup()
        announce_clickup_startup()
        announce_whatsapp_startup()
    print(f"LLM        {'configured' if llm_configured() else 'missing (score fallback)'}")
    print(
        f"Voice      {'VoiceStudio loopback' if voice_configured() else 'VoiceStudio down — text only'}"
    )
    if vs.warning:
        print(f"Warning    {vs.warning}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down.")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
