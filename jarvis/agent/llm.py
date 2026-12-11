"""Optional OpenAI-compatible chat client (stdlib urllib only).

Env:
  GILVOR_LLM_BASE_URL  Prefer http://127.0.0.1:11434/v1 (Ollama Qwen3).
                       Cloud OpenAI-compatible URLs remain a documented fallback.
  GILVOR_LLM_API_KEY   Dummy string is fine for local Ollama.
  GILVOR_LLM_MODEL     Prefer qwen3:8b (or qwen3:4b on CPU).
  GILVOR_MEETING_LOCAL_ONLY  If 1, staff meetings refuse non-loopback URLs.

If unset or unreachable → status \"missing\" / \"error\". Never invent replies.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse


@dataclass
class LlmResult:
    status: str  # ok | missing | error
    text: str = ""
    detail: str = ""


LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


def llm_configured() -> bool:
    return bool(os.environ.get("GILVOR_LLM_BASE_URL", "").strip()) and bool(
        os.environ.get("GILVOR_LLM_API_KEY", "").strip()
    )


def is_loopback_url(url: str) -> bool:
    return (urlparse(url).hostname or "").lower() in LOOPBACK_HOSTS


def llm_kind() -> str:
    """Non-secret classifier for health chips: missing | ollama | loopback | cloud."""
    base = os.environ.get("GILVOR_LLM_BASE_URL", "").strip()
    key = os.environ.get("GILVOR_LLM_API_KEY", "").strip()
    if not base or not key:
        return "missing"
    parsed = urlparse(base)
    host = (parsed.hostname or "").lower()
    port = parsed.port
    if host in LOOPBACK_HOSTS and port == 11434:
        return "ollama"
    if host in LOOPBACK_HOSTS:
        return "loopback"
    return "cloud"


def meeting_llm_ready() -> tuple[bool, str]:
    """Meetings prefer loopback Ollama. Never fake speech when unset."""
    if not llm_configured():
        return (
            False,
            "Set GILVOR_LLM_BASE_URL=http://127.0.0.1:11434/v1 and a dummy "
            "GILVOR_LLM_API_KEY. Prefer qwen3:8b (or qwen3:4b).",
        )
    base = os.environ.get("GILVOR_LLM_BASE_URL", "").strip()
    if is_loopback_url(base):
        return True, ""
    allow_cloud = os.environ.get("GILVOR_MEETING_ALLOW_CLOUD", "0").strip() == "1"
    if not allow_cloud:
        return (
            False,
            "Staff meetings target loopback Ollama Qwen3 on 127.0.0.1:11434. "
            "Cloud chat is not the meeting target. I will not fake employee speech. "
            "Set GILVOR_MEETING_ALLOW_CLOUD=1 only if you accept that spend.",
        )
    return True, ""


def chat_completions_url(base: str) -> str:
    """API root (https://host/v1) or a URL that already ends at /chat/completions."""
    cleaned = base.strip().rstrip("/")
    if cleaned.endswith("/chat/completions"):
        return cleaned
    return f"{cleaned}/chat/completions"


def _request_headers(url: str, key: str) -> dict[str, str]:
    """Auth plus OpenRouter attribution headers. Other hosts stay unchanged."""
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {key}",
    }
    host = (urlparse(url).hostname or "").lower()
    if host == "openrouter.ai":
        headers["HTTP-Referer"] = "http://127.0.0.1:8765"
        headers["X-Title"] = "GILVOR"
    return headers


def _provider_error_message(raw: str, key: str) -> str:
    """Short provider text for an HTTP error. Never includes the API key."""
    text = raw.strip()
    message = text
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        data = None
    if isinstance(data, dict):
        err = data.get("error")
        if isinstance(err, dict):
            message = str(err.get("message") or err.get("code") or "").strip()
        elif isinstance(err, str):
            message = err.strip()
        elif data.get("message"):
            message = str(data["message"]).strip()
    message = " ".join(message.split())
    if key:
        message = message.replace(key, "[redacted]")
    if len(message) > 160:
        message = message[:157].rstrip() + "..."
    return message


def chat_complete(
    messages: list[dict[str, str]],
    *,
    temperature: float = 0.3,
    timeout: float = 12.0,
    max_tokens: int | None = None,
) -> LlmResult:
    base = os.environ.get("GILVOR_LLM_BASE_URL", "").strip().rstrip("/")
    key = os.environ.get("GILVOR_LLM_API_KEY", "").strip()
    model = os.environ.get("GILVOR_LLM_MODEL", "gpt-4o-mini").strip() or "gpt-4o-mini"

    if not base or not key:
        return LlmResult(status="missing", detail="GILVOR_LLM_BASE_URL/API_KEY unset")

    url = chat_completions_url(base)
    if is_loopback_url(base):
        # Local Qwen is slower than the cloud 12s budget. Cap the reply length
        # so a brief rewrite can finish inside this window.
        timeout = 120.0
        max_tokens = 400 if max_tokens is None else min(max_tokens, 400)
    payload: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
    }
    # OpenRouter prices the call against max_tokens. Its default (16384) 402s
    # when the key can only afford a smaller completion. Spoken replies are short.
    if (urlparse(url).hostname or "").lower() == "openrouter.ai":
        payload["max_tokens"] = max_tokens or 800
    elif max_tokens:
        payload["max_tokens"] = max_tokens
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers=_request_headers(url, key),
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
        data = json.loads(raw)
        choices = data.get("choices") or []
        if not choices:
            return LlmResult(status="error", detail="empty choices")
        message = choices[0].get("message") or {}
        text = (message.get("content") or "").strip()
        if not text:
            return LlmResult(status="error", detail="empty content")
        return LlmResult(status="ok", text=text)
    except urllib.error.HTTPError as exc:
        raw = ""
        try:
            raw = exc.read().decode("utf-8", errors="replace")
        except OSError:
            raw = ""
        message = _provider_error_message(raw, key)
        detail = f"HTTP {exc.code}"
        if message:
            detail = f"{detail}: {message}"
        return LlmResult(status="error", detail=detail)
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
        detail = str(exc) or exc.__class__.__name__
        if key:
            detail = detail.replace(key, "[redacted]")
        return LlmResult(status="error", detail=detail)
