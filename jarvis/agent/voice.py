"""Local VoiceStudio TTS + STT via the ElevenLabs-compatible loopback API.

GILVOR talks only to 127.0.0.1 / localhost. Cloud api.elevenlabs.io is unused.
configured means GET /health finished starting. A "starting" status is not ready.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
import time
import uuid
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NoReturn
from urllib.parse import urlencode, urlparse

from agent import speech
from agent.envfile import env_permission_warning, load_dotenv

DEFAULT_BASE = "http://127.0.0.1:3900/elevenlabs"
STT_PATH = "/v1/speech-to-text"
TTS_PATH = "/v1/text-to-speech/{voice_id}"
DEFAULT_STT_MODEL = "sherpa-whisper-tiny"
DEFAULT_TTS_MODEL = "sherpa-onnx"
DEFAULT_VOICE_ID = "default"
DEFAULT_TTS_SPEED = 1.0
_TTS_SPEED_MIN = 0.95
_TTS_SPEED_MAX = 1.05
_BRITISH_VOICE_MESSAGE = "The British voice is not loaded in VoiceStudio."
_BRITISH_MISSING_MARKERS = (
    "voice_not_found",
    "unknown model",
    "sherpa",
    "model.onnx",
    "omnivoice_sherpa",
)
TTS_OUTPUT_FORMAT = "mp3_44100_128"
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
_RETRY_CAP_SECONDS = 8.0
_STARTING_DETAIL = "VoiceStudio is still loading PyTorch."
_STOPPED_MESSAGE = "VoiceStudio stopped."
_BUSY_MESSAGE = "VoiceStudio's one local worker is busy, nothing was started."
_SPEAK_LOCK = threading.Lock()
_UNREADY_STATUS = frozenset({"error", "failed", "down", "unavailable"})
_TTS_CACHE_STATUS = threading.local()
_JARVIS_ROOT = Path(__file__).resolve().parent.parent


class VoiceError(Exception):
    """Loud, user-safe voice failure (never includes API keys)."""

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
    base: str = DEFAULT_BASE


def _ensure_env() -> None:
    load_dotenv()


def _loopback_host(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return host in LOOPBACK_HOSTS


def voice_base_url() -> str:
    _ensure_env()
    raw = os.environ.get("VOICESTUDIO_BASE_URL", DEFAULT_BASE).strip() or DEFAULT_BASE
    if not _loopback_host(raw):
        raise VoiceError(
            "non_loopback",
            "VoiceStudio must be on 127.0.0.1 (loopback). "
            "Cloud ElevenLabs is not used.",
        )
    return raw.rstrip("/")


def _voice_models() -> tuple[str, str, str]:
    _ensure_env()
    stt_model = (
        os.environ.get("VOICESTUDIO_STT_MODEL", DEFAULT_STT_MODEL).strip() or DEFAULT_STT_MODEL
    )
    tts_model = (
        os.environ.get("VOICESTUDIO_TTS_MODEL", DEFAULT_TTS_MODEL).strip() or DEFAULT_TTS_MODEL
    )
    voice_id = (
        os.environ.get("VOICESTUDIO_VOICE_ID", DEFAULT_VOICE_ID).strip() or DEFAULT_VOICE_ID
    )
    return stt_model, tts_model, voice_id


def _parse_speed(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    try:
        speed = float(value)
    except ValueError:
        return None
    if speed != speed:
        return None
    return speed


def _explicit_tts_speed() -> float | None:
    """Clamped VOICESTUDIO_TTS_SPEED when it is a real number. Otherwise None."""
    _ensure_env()
    raw = os.environ.get("VOICESTUDIO_TTS_SPEED", "").strip()
    if not raw:
        return None
    speed = _parse_speed(raw)
    if speed is None:
        return None
    if speed < _TTS_SPEED_MIN:
        return _TTS_SPEED_MIN
    if speed > _TTS_SPEED_MAX:
        return _TTS_SPEED_MAX
    return speed


def _resolve_tts_speed(prepared: object) -> float:
    """Env speed wins when it is set and numeric. Invalid env uses prepare()."""
    override = _explicit_tts_speed()
    if override is not None:
        return override
    prepared_speed = _parse_speed(prepared)
    if prepared_speed is None:
        return DEFAULT_TTS_SPEED
    return prepared_speed


def _down_detail(base: str) -> str:
    host = urlparse(base).netloc or "127.0.0.1:3900"
    return (
        f"VoiceStudio stopped and is not reachable on {host}. "
        "Start it separately (do not vendor it here). Text chat still works."
    )


def _health_url(base: str) -> str:
    parsed = urlparse(base)
    return f"{parsed.scheme}://{parsed.netloc}/health"


def _health_status_name(raw: bytes) -> str:
    try:
        payload = json.loads(raw.decode("utf-8", errors="replace"))
    except json.JSONDecodeError:
        return ""
    if not isinstance(payload, dict):
        return ""
    return str(payload.get("status") or "").strip().lower()


def _probe_studio(base: str) -> tuple[str, str]:
    """Return (ready|starting|down, detail). HTTP errors are not treated as ready."""
    req = urllib.request.Request(_health_url(base), method="GET")
    http_ok = False
    raw = b""
    try:
        with urllib.request.urlopen(req, timeout=1.5) as resp:
            raw = resp.read()
            http_ok = 200 <= int(getattr(resp, "status", 200)) < 300
    except urllib.error.HTTPError as exc:
        # HTTPError subclasses URLError. Read the body; do not assume the
        # process has finished starting just because a status code came back.
        try:
            raw = exc.read() or b""
        except (OSError, ValueError):
            raw = b""
        http_ok = False
    except (urllib.error.URLError, TimeoutError, OSError):
        return "down", _down_detail(base)

    status_name = _health_status_name(raw)
    if status_name == "starting":
        return "starting", _STARTING_DETAIL
    if not http_ok or status_name in _UNREADY_STATUS:
        return "down", _down_detail(base)
    return "ready", f"VoiceStudio loopback at {base}"


def voice_configured() -> bool:
    try:
        base = voice_base_url()
    except VoiceError:
        return False
    state, _detail = _probe_studio(base)
    return state == "ready"


def voice_status() -> VoiceStatus:
    _ensure_env()
    warn = env_permission_warning()
    stt_model, tts_model, voice_id = _voice_models()
    try:
        base = voice_base_url()
    except VoiceError as exc:
        return VoiceStatus(
            configured=False,
            stt_model=stt_model,
            tts_model=tts_model,
            voice_id=voice_id,
            warning=warn,
            detail=exc.message,
            base="",
        )
    state, detail = _probe_studio(base)
    return VoiceStatus(
        configured=state == "ready",
        stt_model=stt_model,
        tts_model=tts_model,
        voice_id=voice_id,
        warning=warn,
        detail=detail,
        base=base,
    )


def _require_studio() -> VoiceStatus:
    status = voice_status()
    if status.configured:
        return status
    code = "studio_starting" if status.detail == _STARTING_DETAIL else "studio_down"
    raise VoiceError(code, status.detail or _down_detail(DEFAULT_BASE))


def _auth_headers() -> dict[str, str]:
    """VoiceStudio is loopback-only. Never forward an ElevenLabs key."""
    return {}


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


@dataclass
class _TtsPost:
    audio: bytes | None = None
    busy: bool = False
    retry_after: str | None = None
    stopped: bool = False
    error: VoiceError | None = None


def _capped_retry_seconds(header: str | None) -> float:
    """One wait. Never the full Retry-After when VoiceStudio asks for 30s."""
    if header is None or not header.strip():
        return _RETRY_CAP_SECONDS
    try:
        seconds = float(header.strip())
    except ValueError:
        return _RETRY_CAP_SECONDS
    if seconds != seconds or seconds < 0 or seconds > _RETRY_CAP_SECONDS:
        return _RETRY_CAP_SECONDS
    return seconds


def _post_tts(url: str, body: bytes) -> _TtsPost:
    """One TTS POST. No xi-api-key. 429 is busy, not a user-facing JSON dump."""
    headers = {
        "Content-Type": "application/json",
        "Accept": "audio/mpeg",
    }
    req = urllib.request.Request(url, data=body, method="POST", headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            audio = resp.read()
    except urllib.error.HTTPError as exc:
        retry_after = exc.headers.get("Retry-After") if exc.headers is not None else None
        try:
            detail_raw = exc.read() or b""
        except (OSError, ValueError):
            detail_raw = b""
        if exc.code == 429:
            return _TtsPost(busy=True, retry_after=retry_after)
        detail_full = detail_raw.decode("utf-8", errors="replace")
        reason = str(getattr(exc, "reason", "") or "")
        if _british_voice_missing(f"{reason}\n{detail_full}"):
            return _TtsPost(
                error=VoiceError("tts_model_missing", _BRITISH_VOICE_MESSAGE)
            )
        detail = detail_full[:240]
        return _TtsPost(
            error=VoiceError(
                "tts_http",
                f"VoiceStudio TTS failed (HTTP {exc.code}). {detail}",
            )
        )
    except (urllib.error.URLError, TimeoutError, OSError):
        return _TtsPost(stopped=True)
    if not audio:
        return _TtsPost(error=VoiceError("tts_empty", "VoiceStudio returned empty audio."))
    return _TtsPost(audio=audio)


def _raise_post(result: _TtsPost) -> NoReturn:
    if result.stopped:
        raise VoiceError("tts_stopped", _STOPPED_MESSAGE)
    if result.error is not None:
        raise result.error
    if result.busy:
        raise VoiceError("tts_busy", _BUSY_MESSAGE)
    raise VoiceError("tts_empty", "VoiceStudio returned empty audio.")


def _ensure_still_ready(base: str) -> None:
    """Retry only while /health is up. Starting or a dead socket stops the attempt."""
    state, detail = _probe_studio(base)
    if state == "ready":
        return
    if state == "starting":
        raise VoiceError("studio_starting", detail)
    raise VoiceError("studio_down", _STOPPED_MESSAGE)


def _british_voice_missing(detail: str) -> bool:
    lowered = detail.lower()
    return any(marker in lowered for marker in _BRITISH_MISSING_MARKERS)


def _speak_locked(spoken: str, speed: float) -> bytes:
    status = _require_studio()
    query = urlencode({"output_format": TTS_OUTPUT_FORMAT})
    url = f"{status.base}{TTS_PATH.format(voice_id=status.voice_id)}?{query}"
    payload = {
        "text": spoken,
        "model_id": status.tts_model,
        "voice_settings": {"speed": speed},
    }
    body = json.dumps(payload).encode("utf-8")
    first = _post_tts(url, body)
    if first.audio is not None:
        return first.audio
    if not first.busy:
        _raise_post(first)
    _ensure_still_ready(status.base)
    time.sleep(_capped_retry_seconds(first.retry_after))
    _ensure_still_ready(status.base)
    second = _post_tts(url, body)
    if second.audio is not None:
        return second.audio
    _raise_post(second)


def last_tts_cache_status() -> str:
    """Value for the X-GILVOR-TTS-Cache header after the latest speak() on this thread."""
    status = getattr(_TTS_CACHE_STATUS, "status", "miss")
    if status not in ("hit", "miss"):
        return "miss"
    return status


def _remember_tts_cache_status(status: str) -> None:
    _TTS_CACHE_STATUS.status = status


def _tts_cache_dir() -> Path:
    raw = os.environ.get("GILVOR_TTS_CACHE_DIR", "").strip()
    if raw:
        return Path(raw).expanduser()
    return _JARVIS_ROOT / "cache" / "tts"


def _tts_cache_key(text: str, voice_id: str, tts_model: str, speed: float) -> str:
    material = json.dumps(
        [text, voice_id, tts_model, format(speed, ".6f")],
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def _tts_cache_path(text: str, voice_id: str, tts_model: str, speed: float) -> Path:
    return _tts_cache_dir() / f"{_tts_cache_key(text, voice_id, tts_model, speed)}.mp3"


def _read_tts_cache(path: Path) -> bytes | None:
    try:
        if not path.is_file():
            return None
        audio = path.read_bytes()
    except OSError:
        return None
    if not audio:
        return None
    return audio


def _write_tts_cache(path: Path, audio: bytes) -> None:
    if not audio:
        return
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".mp3.tmp")
        temporary.write_bytes(audio)
        temporary.replace(path)
    except OSError:
        return


def speak(text: str) -> bytes:
    """TTS → audio bytes via local VoiceStudio. One HTTP call at a time.

    speech.prepare shapes the spoken line and a pace in range. An explicit
    VOICESTUDIO_TTS_SPEED overrides that pace and is clamped to 0.95–1.05.
    Exact prepared text, voice id, TTS model, and speed are cached as mp3.
    A hit returns those bytes and does not call VoiceStudio.
    """
    cleaned = (text or "").strip()
    if not cleaned:
        raise VoiceError("empty_text", "Nothing to speak.")
    with _SPEAK_LOCK:
        _ensure_env()
        spoken_raw, prepared_speed = speech.prepare(cleaned)
        spoken = str(spoken_raw or "").strip()
        if not spoken:
            raise VoiceError("empty_text", "Nothing to speak.")
        speed = _resolve_tts_speed(prepared_speed)
        voice_parts = _voice_models()
        tts_model = voice_parts[1]
        voice_id = voice_parts[2]
        cache_path = _tts_cache_path(spoken, voice_id, tts_model, speed)
        cached = _read_tts_cache(cache_path)
        if cached is not None:
            _remember_tts_cache_status("hit")
            return cached
        _remember_tts_cache_status("miss")
        audio = _speak_locked(spoken, speed)
        _write_tts_cache(cache_path, audio)
        return audio


def listen(
    audio: bytes,
    *,
    content_type: str = "audio/webm",
    filename: str = "utterance.webm",
) -> dict[str, Any]:
    """STT via local VoiceStudio (Whisper-tiny class models)."""
    if not audio:
        raise VoiceError("empty_audio", "No audio received for transcription.")
    status = _require_studio()
    body, multipart_type = _multipart_body(
        {"model_id": status.stt_model},
        "file",
        filename or "utterance.webm",
        audio,
        content_type or "application/octet-stream",
    )
    headers = {
        **_auth_headers(),
        "Content-Type": multipart_type,
        "Accept": "application/json",
    }
    req = urllib.request.Request(
        f"{status.base}{STT_PATH}",
        data=body,
        method="POST",
        headers=headers,
    )
    try:
        with urllib.request.urlopen(req, timeout=90) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:240]
        raise VoiceError(
            "stt_http",
            f"VoiceStudio STT failed (HTTP {exc.code}). {detail}",
        ) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise VoiceError(
            "stt_network",
            f"VoiceStudio STT unreachable: {exc}",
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
