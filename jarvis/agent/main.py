"""GILVOR local HTTP server — UI, vault, ask, and ElevenLabs voice (stdlib only)."""

from __future__ import annotations

import json
import mimetypes
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from agent.conversation import handle_ask
from agent.data import JARVIS_ROOT, day_source, is_demo, llm_env_hint
from agent.envfile import load_dotenv
from agent.live_clickup import announce_clickup_startup, clickup_token_present
from agent.live_day import announce_outlook_startup, outlook_signin_state
from agent.live_whatsapp import (
    announce_whatsapp_startup,
    handle_webhook_get,
    handle_webhook_post,
    spool_count,
    whatsapp_config_present,
)
from agent.llm import llm_configured
from agent.vault import index_to_graph, index_vault
from agent.voice import VoiceError, listen as voice_listen
from agent.voice import speak as voice_speak
from agent.voice import voice_configured, voice_status

UI_ROOT = JARVIS_ROOT / "ui"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8765
MAX_JSON_BYTES = 256_000
MAX_AUDIO_BYTES = 12 * 1024 * 1024
# History chunks are larger than an ask. Kept separate from MAX_JSON_BYTES.
MAX_WEBHOOK_BYTES = 8 * 1024 * 1024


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

    def _send(self, code: int, body: bytes, content_type: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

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
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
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

        if path == "/api/health":
            vs = voice_status()
            self._send_json(
                200,
                {
                    "ok": True,
                    "demo": is_demo(),
                    "llm_configured": llm_configured(),
                    "llm_hint": llm_env_hint(),
                    "voice_configured": vs.configured,
                    "outlook_signin": outlook_signin_state(),
                    "clickup_token_present": clickup_token_present(),
                    "whatsapp_configured": whatsapp_config_present(),
                    "whatsapp_spool_count": spool_count(),
                    "voice": {
                        "configured": vs.configured,
                        "stt_model": vs.stt_model,
                        "tts_model": vs.tts_model,
                        "voice_id": vs.voice_id,
                        "detail": vs.detail,
                        "warning": vs.warning,
                    },
                },
            )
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
        try:
            result = handle_ask(text, session_id=session_id)
        except Exception as exc:  # noqa: BLE001
            self._send_json(
                500,
                {"error": str(exc), "spoken": "Something failed.", "card": {}},
            )
            return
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
        self._send(200, mp3, "audio/mpeg")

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
    print(f"WhatsApp   http://{host}:{port}/api/whatsapp/webhook")
    print(f"Demo mode  {is_demo()}")
    if day_source() == "graph":
        announce_outlook_startup()
        announce_clickup_startup()
        announce_whatsapp_startup()
    print(f"LLM        {'configured' if llm_configured() else 'missing (score fallback)'}")
    print(
        f"Voice      {'configured' if voice_configured() else 'MISSING KEY — see .env.example'}"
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
