"""ElevenLabs TTS + Scribe STT — API key stays server-side only."""

from __future__ import annotations

import json
import os
import uuid
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any

from agent.envfile import env_permission_warning, load_dotenv

ELEVEN_BASE = "https://api.elevenlabs.io"
STT_PATH = "/v1/speech-to-text"
TTS_PATH = "/v1/text-to-speech/{voice_id}"
DEFAULT_STT_MODEL = "scribe_v1"
DEFAULT_TTS_MODEL = "eleven_multilingual_v2"
# Public default voice id (George) — override with ELEVENLABS_VOICE_ID
DEFAULT_VOICE_ID = "JBFqnCBsd6RMkjVDRZzb"


class VoiceError(Exception):
    """Loud, user-safe voice failure (never includes API key)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class VoiceStatus:
    configured: bool
    stt_model: str
    tts_model: str
    voice_id: str
    warning: str | None = None
    detail: str = ""


def _ensure_env() -> None:
    load_dotenv()


def api_key() -> str:
    _ensure_env()
    return os.environ.get("ELEVENLABS_API_KEY", "").strip()


def voice_configured() -> bool:
    return bool(api_key())


def voice_status() -> VoiceStatus:
    _ensure_env()
    key = api_key()
    warn = env_permission_warning()
    return VoiceStatus(
        configured=bool(key),
        stt_model=os.environ.get("ELEVENLABS_STT_MODEL", DEFAULT_STT_MODEL).strip()
        or DEFAULT_STT_MODEL,
        tts_model=os.environ.get("ELEVENLABS_TTS_MODEL", DEFAULT_TTS_MODEL).strip()
        or DEFAULT_TTS_MODEL,
        voice_id=os.environ.get("ELEVENLABS_VOICE_ID", DEFAULT_VOICE_ID).strip()
        or DEFAULT_VOICE_ID,
        warning=warn,
        detail="" if key else "ELEVENLABS_API_KEY missing — copy .env.example to .env",
    )


def _require_key() -> str:
    key = api_key()
    if not key:
        raise VoiceError(
            "missing_key",
            "ELEVENLABS_API_KEY is not set. Add it to jarvis/.env and keep that "
            "file private to your user — see .env.example. Voice is unavailable until then.",
        )
    return key


def _multipart_body(
    fields: dict[str, str],
    file_field: str,
    filename: str,
    file_bytes: bytes,
    file_content_type: str,
) -> tuple[bytes, str]:
    boundary = f"----GilvorBoundary{uuid.uuid4().hex}"
    chunks: list[bytes] = []
    for name, value in fields.items():
        chunks.append(f"--{boundary}\r\n".encode("ascii"))
        chunks.append(
            f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode("utf-8")
        )
        chunks.append(value.encode("utf-8"))
        chunks.append(b"\r\n")
    chunks.append(f"--{boundary}\r\n".encode("ascii"))
    chunks.append(
        (
            f'Content-Disposition: form-data; name="{file_field}"; '
            f'filename="{filename}"\r\n'
            f"Content-Type: {file_content_type}\r\n\r\n"
        ).encode("utf-8")
    )
    chunks.append(file_bytes)
    chunks.append(b"\r\n")
    chunks.append(f"--{boundary}--\r\n".encode("ascii"))
    return b"".join(chunks), f"multipart/form-data; boundary={boundary}"


def speak(text: str) -> bytes:
    """TTS → mp3 bytes via ElevenLabs."""
    cleaned = (text or "").strip()
    if not cleaned:
        raise VoiceError("empty_text", "Nothing to speak.")
    key = _require_key()
    status = voice_status()
    url = (
        f"{ELEVEN_BASE}{TTS_PATH.format(voice_id=status.voice_id)}"
        f"?output_format=mp3_44100_128"
    )
    payload = {
        "text": cleaned,
        "model_id": status.tts_model,
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        method="POST",
        headers={
            "xi-api-key": key,
            "Content-Type": "application/json",
            "Accept": "audio/mpeg",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            audio = resp.read()
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:240]
        raise VoiceError(
            "tts_http",
            f"ElevenLabs TTS failed (HTTP {exc.code}). {detail}",
        ) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise VoiceError(
            "tts_network",
            f"ElevenLabs TTS unreachable: {exc}",
        ) from exc
    if not audio:
        raise VoiceError("tts_empty", "ElevenLabs returned empty audio.")
    return audio


def listen(
    audio: bytes,
    *,
    content_type: str = "audio/webm",
    filename: str = "utterance.webm",
) -> dict[str, Any]:
    """STT via POST /v1/speech-to-text with model scribe_v1 (configurable)."""
    if not audio:
        raise VoiceError("empty_audio", "No audio received for transcription.")
    key = _require_key()
    status = voice_status()
    body, multipart_type = _multipart_body(
        {"model_id": status.stt_model},
        "file",
        filename or "utterance.webm",
        audio,
        content_type or "application/octet-stream",
    )
    req = urllib.request.Request(
        f"{ELEVEN_BASE}{STT_PATH}",
        data=body,
        method="POST",
        headers={
            "xi-api-key": key,
            "Content-Type": multipart_type,
            "Accept": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=90) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:240]
        raise VoiceError(
            "stt_http",
            f"ElevenLabs Scribe STT failed (HTTP {exc.code}). {detail}",
        ) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise VoiceError(
            "stt_network",
            f"ElevenLabs Scribe unreachable: {exc}",
        ) from exc

    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise VoiceError("stt_parse", "Transcriber returned non-JSON.") from exc

    text = (data.get("text") or "").strip()
    if not text:
        raise VoiceError(
            "stt_empty",
            "Transcriber returned empty text — speak again, closer to the mic.",
        )
    return {
        "text": text,
        "language_code": data.get("language_code"),
        "model": status.stt_model,
    }
