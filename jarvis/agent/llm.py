"""Optional OpenAI-compatible chat client (stdlib urllib only).

Env:
  GILVOR_LLM_BASE_URL  e.g. https://api.openai.com/v1
  GILVOR_LLM_API_KEY
  GILVOR_LLM_MODEL     e.g. gpt-4o-mini

If unset or unreachable → status \"missing\" / \"error\". Never invent replies.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any


@dataclass
class LlmResult:
    status: str  # ok | missing | error
    text: str = ""
    detail: str = ""


def llm_configured() -> bool:
    return bool(os.environ.get("GILVOR_LLM_BASE_URL", "").strip()) and bool(
        os.environ.get("GILVOR_LLM_API_KEY", "").strip()
    )


def chat_complete(
    messages: list[dict[str, str]],
    *,
    temperature: float = 0.3,
    timeout: float = 12.0,
) -> LlmResult:
    base = os.environ.get("GILVOR_LLM_BASE_URL", "").strip().rstrip("/")
    key = os.environ.get("GILVOR_LLM_API_KEY", "").strip()
    model = os.environ.get("GILVOR_LLM_MODEL", "gpt-4o-mini").strip() or "gpt-4o-mini"

    if not base or not key:
        return LlmResult(status="missing", detail="GILVOR_LLM_BASE_URL/API_KEY unset")

    url = f"{base}/chat/completions"
    payload: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
    }
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {key}",
        },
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
        return LlmResult(status="error", detail=f"HTTP {exc.code}")
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
        return LlmResult(status="error", detail=str(exc) or exc.__class__.__name__)
