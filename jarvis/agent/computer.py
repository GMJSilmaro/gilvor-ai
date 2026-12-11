"""Serious-mode computer actions. Policy first, then a real tool result.

pyautogui and pygetwindow are optional. When they are missing, focus, type,
and hotkey return an error and do not pretend the desktop moved.
A classify() allow is not proof that a process ran.
"""

from __future__ import annotations

import json
import re
import subprocess
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from datetime import datetime
from pathlib import Path
from typing import Any

from agent.computer_policy import (
    DECISION_ALLOW,
    DECISION_CONFIRM,
    DECISION_REFUSE,
    classify,
)
from agent.data import memory_dir
from agent.guardrails import assert_memory_path
from agent.persona import canonical_mode
from agent.tz import MANILA

try:
    import pyautogui
    import pygetwindow
except Exception:
    pyautogui = None
    pygetwindow = None

COMPUTER_AVAILABLE = pyautogui is not None and pygetwindow is not None
PENDING_TTL = 120.0

_cancel = threading.Event()
_EXE = {
    "notepad": "notepad.exe",
    "explorer": "explorer.exe",
    "calc": "calc.exe",
    "msedge": "msedge.exe",
    "chrome": "chrome.exe",
    "code": "code.cmd",
    "cursor": "Cursor.exe",
}
_PROCESS_NAMES = {
    "notepad": "notepad.exe",
    "explorer": "explorer.exe",
    "calc": "CalculatorApp.exe",
    "msedge": "msedge.exe",
    "chrome": "chrome.exe",
    "code": "Code.exe",
    "cursor": "Cursor.exe",
}
_TITLE_HINTS = {
    "notepad": "Notepad",
    "explorer": "File Explorer",
    "calc": "Calculator",
    "msedge": "Edge",
    "chrome": "Chrome",
    "code": "Visual Studio Code",
    "cursor": "Cursor",
}
_HOTKEY_KEYS = {
    "enter": ["enter"],
    "escape": ["escape"],
    "ctrl+l": ["ctrl", "l"],
    "ctrl+f": ["ctrl", "f"],
    "ctrl+a": ["ctrl", "a"],
    "ctrl+c": ["ctrl", "c"],
    "alt+f4": ["alt", "f4"],
}
_SECRET_LOG = re.compile(
    r"(?i)(api[_-]?key|token|password|secret|authorization)\s*[:=]\s*\S+"
)
_AUTHORIZE_RE = re.compile(r"^\s*(?:authorize|authorise)\s*[.!]?\s*$", re.I)
_DECLINE_RE = re.compile(
    r"^\s*(?:no|nope|cancel|gilvor\s*,?\s*cancel(?:\s+operation)?)\s*[.!]?\s*$",
    re.I,
)
_OPEN_RE = re.compile(r"(?i)^(?:please\s+)?(?:open|launch|start)\s+(.+)$")
_FOCUS_RE = re.compile(r"(?i)^(?:please\s+)?focus(?:\s+the)?\s+(.+?)(?:\s+window)?\s*$")
_TYPE_RE = re.compile(r"(?i)^(?:please\s+)?type\s+(.+)$")
_HOTKEY_RE = re.compile(r"(?i)^(?:please\s+)?(?:hotkey|press|hit)\s+(.+)$")
_RUN_RE = re.compile(r"(?i)^(?:please\s+)?(?:run|execute)\s+(.+)$")
_BARE_SHELL = re.compile(
    r"(?i)^(dir|get-childitem|get-content|tasklist|where(?:\.exe)?|"
    r"remove-item|del|move-item|format|diskpart|shutdown|git|pip|winget|"
    r"msiexec|reg|set-content|out-file|add-content|invoke-expression|powershell)\b"
)
_SKIP_RE = re.compile(r"(?i)\b(?:meeting|inbox)\b|^\s*where\s+is\b")


def cancel_operations() -> None:
    """GILVOR stop and cancel set this before the next shell step."""
    _cancel.set()


def clear_cancel() -> None:
    _cancel.clear()


def parse_intent(text: str) -> dict[str, Any] | None:
    raw = " ".join((text or "").split())
    if not raw or _SKIP_RE.search(raw):
        return None
    opened = _OPEN_RE.match(raw)
    if opened:
        target = opened.group(1).strip().strip("\"'")
        if target.lower().startswith(("http://", "https://", "file:")) or "://" in target:
            url = target.rstrip(".,)")
            return {
                "action": "open_url",
                "url": url,
                "command": f"open {url}",
                "label": "Open URL",
            }
        return {
            "action": "open_app",
            "app": target,
            "command": f"open {target}",
            "label": f"Open {target}",
        }
    focused = _FOCUS_RE.match(raw)
    if focused:
        title = focused.group(1).strip().strip("\"'")
        return {
            "action": "focus_window",
            "title": title,
            "command": f"focus {title}",
            "label": f"Focus {title}",
        }
    typed = _TYPE_RE.match(raw)
    if typed:
        body = typed.group(1).strip()
        return {
            "action": "type_text",
            "text": body,
            "command": f"type {body}",
            "label": "Type text",
        }
    pressed = _HOTKEY_RE.match(raw)
    if pressed:
        chord = re.sub(r"\s+", "", pressed.group(1)).lower()
        return {
            "action": "hotkey",
            "chord": chord,
            "command": f"hotkey {chord}",
            "label": f"Hotkey {chord}",
        }
    ran = _RUN_RE.match(raw)
    if ran:
        shell = ran.group(1).strip()
        return _shell_spec(shell)
    if _BARE_SHELL.match(raw):
        return _shell_spec(raw)
    return None


def perform(session: Any, spec: dict[str, Any]) -> dict[str, Any]:
    if canonical_mode(getattr(session, "mode", "normal")) != "serious":
        result = _outcome(
            False,
            "Serious Mode is required, sir.",
            "refused",
            "Serious Mode is required",
        )
        _set_operation(session, result)
        return result
    command = str(spec.get("command") or "")
    policy = classify(command)
    if policy["decision"] == DECISION_REFUSE:
        result = _outcome(
            False,
            f"I will not do that, sir. {policy['reason']}",
            "refused",
            policy["reason"],
        )
        _set_operation(session, result)
        return result
    if policy["decision"] == DECISION_CONFIRM:
        summary = _summary(spec)
        session.pending_confirm = {
            "summary": summary,
            "spec": spec,
            "created": time.monotonic(),
        }
        spoken = f"{summary} Say authorize to proceed, or no to cancel."
        result = _outcome(False, spoken, "pending", summary)
        result["card"]["items"].append({"label": "Policy", "detail": policy["reason"]})
        _set_operation(session, result)
        return result
    if policy["decision"] != DECISION_ALLOW:
        result = _outcome(False, "I will not do that, sir.", "refused", "Refused")
        _set_operation(session, result)
        return result
    return _execute(session, spec, authorized=False)


def consume_pending(session: Any, text: str, *, now: float | None = None) -> dict[str, Any] | None:
    pending = getattr(session, "pending_confirm", None)
    if not isinstance(pending, dict):
        return None
    clock = time.monotonic() if now is None else now
    if _expired(pending, clock):
        session.pending_confirm = None
        if _is_authorize(text) or _is_decline(text):
            result = _outcome(
                False,
                "That confirmation expired, sir. Nothing ran.",
                "expired",
                "Confirmation expired",
            )
            _set_operation(session, result)
            return result
        return None
    if _is_decline(text):
        session.pending_confirm = None
        cancel_operations()
        result = _outcome(False, "Cancelled, sir. Nothing ran.", "cancelled", "Cancelled")
        _set_operation(session, result)
        return result
    if _is_authorize(text):
        spec = pending.get("spec") if isinstance(pending.get("spec"), dict) else {}
        session.pending_confirm = None
        return _execute(session, spec, authorized=True)
    return None


def public_pending(session: Any, *, now: float | None = None) -> dict[str, str] | None:
    pending = getattr(session, "pending_confirm", None)
    if not isinstance(pending, dict):
        return None
    clock = time.monotonic() if now is None else now
    if _expired(pending, clock):
        session.pending_confirm = None
        return None
    summary = str(pending.get("summary") or "").strip()
    if not summary:
        return None
    return {"summary": summary}


def run_shell(command: str, *, timeout: float = 25.0) -> dict[str, Any]:
    """Run one PowerShell command. The cancel event is checked before start."""
    label = _clip(command, 80)
    if _cancel.is_set():
        return _outcome(
            False,
            "Cancelled before the command started, sir.",
            "cancelled",
            label,
            detail="cancelled",
        )
    try:
        proc = subprocess.Popen(
            ["powershell", "-NoProfile", "-Command", command],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
    except OSError as exc:
        return _outcome(
            False,
            f"The command did not start ({exc}).",
            "error",
            label,
            detail=str(exc),
        )
    deadline = time.monotonic() + timeout
    while proc.poll() is None:
        if _cancel.is_set():
            proc.kill()
            proc.communicate()
            return _outcome(
                False,
                "Cancelled, sir. The command was stopped.",
                "cancelled",
                label,
                detail="cancelled",
            )
        if time.monotonic() >= deadline:
            proc.kill()
            proc.communicate()
            return _outcome(
                False,
                "The command timed out, sir.",
                "error",
                label,
                detail="timeout",
            )
        time.sleep(0.05)
    stdout, stderr = proc.communicate()
    code = int(proc.returncode or 0)
    detail = redact((stdout or stderr or "").strip())[:400]
    if code == 0:
        return _outcome(
            True,
            f"Command finished with exit code {code}, sir.",
            "done",
            label,
            detail=detail or f"exit {code}",
            exit_code=code,
        )
    return _outcome(
        False,
        f"Command failed with exit code {code}, sir.",
        "error",
        label,
        detail=detail or f"exit {code}",
        exit_code=code,
    )


def redact(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(key): redact(item) for key, item in value.items()}
    if isinstance(value, list):
        return [redact(item) for item in value]
    if not isinstance(value, str):
        return value
    text = _SECRET_LOG.sub(r"\1=[redacted]", value)
    text = re.sub(r"(?i)\bBearer\s+\S+", "Bearer [redacted]", text)
    text = re.sub(r"(?i)\bsk-[A-Za-z0-9_\-]{6,}", "[redacted]", text)
    return text


def _execute(session: Any, spec: dict[str, Any], *, authorized: bool) -> dict[str, Any]:
    if canonical_mode(getattr(session, "mode", "normal")) != "serious":
        result = _outcome(
            False,
            "Serious Mode is required, sir.",
            "refused",
            "Serious Mode is required",
        )
        _set_operation(session, result)
        return result
    command = str(spec.get("command") or "")
    policy = classify(command)
    if policy["decision"] == DECISION_REFUSE:
        result = _outcome(
            False,
            f"I will not do that, sir. {policy['reason']}",
            "refused",
            policy["reason"],
        )
        _set_operation(session, result)
        return result
    if policy["decision"] == DECISION_CONFIRM and not authorized:
        return perform(session, spec)
    clear_cancel()
    label = str(spec.get("label") or spec.get("action") or "Computer action")
    session.operation = {"status": "running", "label": label}
    action = str(spec.get("action") or "")
    runner = _ACTIONS.get(action)
    if runner is None:
        result = _outcome(False, "That computer action is not available, sir.", "error", label)
    else:
        try:
            result = runner(spec)
        except (OSError, subprocess.SubprocessError, RuntimeError, ValueError) as exc:
            result = _outcome(False, f"The action failed ({exc}).", "error", label, detail=str(exc))
    try:
        _append_log(
            {
                "time": datetime.now(MANILA).isoformat(timespec="seconds"),
                "action": action,
                "arguments": _log_args(spec),
                "result": {
                    "status": result["status"],
                    "detail": result.get("detail") or "",
                    "exit_code": result.get("exit_code"),
                    "http_status": result.get("http_status"),
                    "window": result.get("window") or "",
                },
            }
        )
    except (OSError, PermissionError) as exc:
        result["card"]["items"].append({"label": "Log", "detail": f"operations log failed ({exc})"})
    _set_operation(session, result)
    return result


def _open_app(spec: dict[str, Any]) -> dict[str, Any]:
    app = str(spec.get("app") or "").strip().strip("\"'")
    executable = _resolve_executable(app)
    if not executable:
        return _outcome(False, "That application is not approved, sir.", "refused", f"Open {app}")
    command = ["cmd", "/c", executable] if executable.lower().endswith((".cmd", ".bat")) else [executable]
    try:
        subprocess.Popen(  # noqa: S603
            command,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError as exc:
        return _outcome(
            False,
            f"The application did not start ({exc}).",
            "error",
            f"Open {app}",
            detail=str(exc),
        )
    visible, title = _process_visible(_process_name(app, executable), _title_hint(app))
    if not visible:
        return _outcome(
            False,
            "The application did not appear, sir.",
            "error",
            f"Open {app}",
            detail="no window or process",
        )
    return _outcome(
        True,
        f"Opened {title}, sir.",
        "done",
        f"Open {app}",
        detail=title,
        window=title,
    )


def _open_url(spec: dict[str, Any]) -> dict[str, Any]:
    url = str(spec.get("url") or "").strip()
    if not url.lower().startswith(("http://", "https://")):
        return _outcome(
            False,
            "Only http and https URLs can be opened, sir.",
            "refused",
            "Open URL",
        )
    try:
        status = _http_status(url)
    except (OSError, urllib.error.URLError, TimeoutError, ValueError) as exc:
        return _outcome(
            False,
            f"The page did not respond ({exc}).",
            "error",
            "Open URL",
            detail=str(exc),
        )
    if status >= 400:
        return _outcome(
            False,
            f"The page returned HTTP {status}, sir.",
            "error",
            "Open URL",
            detail=f"HTTP {status}",
            http_status=status,
        )
    opened = webbrowser.open(url)
    if opened is False:
        return _outcome(
            False,
            f"The browser did not open, sir. HTTP {status}.",
            "error",
            "Open URL",
            detail=f"HTTP {status}",
            http_status=status,
        )
    return _outcome(
        True,
        f"Opened the page, sir. HTTP {status}.",
        "done",
        "Open URL",
        detail=f"HTTP {status}",
        http_status=status,
    )


def _focus_window(spec: dict[str, Any]) -> dict[str, Any]:
    missing = _desktop_missing()
    if missing:
        return _outcome(False, missing, "error", "Focus window")
    title = str(spec.get("title") or "").strip()
    matches = pygetwindow.getWindowsWithTitle(title)
    if not matches:
        return _outcome(
            False,
            f"No window matching {title} appeared, sir.",
            "error",
            f"Focus {title}",
            detail="no window",
        )
    window = matches[0]
    window.activate()
    found = str(getattr(window, "title", "") or title)
    return _outcome(True, f"Focused {found}, sir.", "done", f"Focus {title}", window=found, detail=found)


def _type_text(spec: dict[str, Any]) -> dict[str, Any]:
    missing = _desktop_missing()
    if missing:
        return _outcome(False, missing, "error", "Type text")
    active = pygetwindow.getActiveWindow()
    title = str(getattr(active, "title", "") or "").strip() if active is not None else ""
    if not title:
        return _outcome(
            False,
            "No focused window was available, so I did not type.",
            "error",
            "Type text",
            detail="no window",
        )
    text = str(spec.get("text") or "")
    writer = getattr(pyautogui, "write", None) or getattr(pyautogui, "typewrite", None)
    if writer is None:
        return _outcome(False, _desktop_missing() or "Typing is unavailable, sir.", "error", "Type text")
    writer(text, interval=0.01)
    return _outcome(
        True,
        f"Typed into {title}, sir.",
        "done",
        "Type text",
        window=title,
        detail=title,
    )


def _hotkey(spec: dict[str, Any]) -> dict[str, Any]:
    missing = _desktop_missing()
    if missing:
        return _outcome(False, missing, "error", str(spec.get("label") or "Hotkey"))
    chord = str(spec.get("chord") or "")
    keys = _HOTKEY_KEYS.get(chord)
    if not keys:
        return _outcome(
            False,
            "That hotkey is not on the allowlist, sir.",
            "refused",
            f"Hotkey {chord}",
        )
    pyautogui.hotkey(*keys)
    return _outcome(True, f"Sent {chord}, sir.", "done", f"Hotkey {chord}", detail=chord)


def _run_command(spec: dict[str, Any]) -> dict[str, Any]:
    return run_shell(str(spec.get("shell") or spec.get("command") or ""))


_ACTIONS = {
    "open_app": _open_app,
    "open_url": _open_url,
    "focus_window": _focus_window,
    "type_text": _type_text,
    "hotkey": _hotkey,
    "run_command": _run_command,
}


def _desktop_missing() -> str:
    if COMPUTER_AVAILABLE:
        return ""
    return (
        "Desktop control needs pyautogui and pygetwindow, and they are not installed. "
        "I did not move the mouse or type."
    )


def _process_visible(image: str, title_hint: str) -> tuple[bool, str]:
    """Poll briefly so a launch that needs a moment is not called a failure."""
    deadline = time.monotonic() + 2.5
    while True:
        found = _process_visible_once(image, title_hint)
        if found[0]:
            return found
        if _cancel.is_set() or time.monotonic() >= deadline:
            return False, ""
        time.sleep(0.2)


def _process_visible_once(image: str, title_hint: str) -> tuple[bool, str]:
    hint = title_hint.lower()
    if COMPUTER_AVAILABLE and pygetwindow is not None:
        try:
            titles = [
                title
                for title in pygetwindow.getAllTitles()
                if title and hint and hint in title.lower()
            ]
        except Exception:
            titles = []
        if titles:
            return True, titles[0]
    try:
        proc = subprocess.run(
            ["tasklist", "/FI", f"IMAGENAME eq {image}"],
            capture_output=True,
            text=True,
            timeout=8,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False, ""
    stdout = proc.stdout or ""
    if (
        proc.returncode == 0
        and image.lower() in stdout.lower()
        and "no tasks are running" not in stdout.lower()
    ):
        return True, image
    return False, ""


def _http_status(url: str, timeout: float = 15.0) -> int:
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "GILVOR/1.0"},
        method="GET",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return int(response.status)


def _resolve_executable(app: str) -> str:
    cleaned = app.strip().strip("\"'")
    if re.search(r"[\\/]", cleaned) or re.match(r"^[A-Za-z]:", cleaned):
        return cleaned
    key = cleaned.lower()
    key = {
        "calculator": "calc",
        "edge": "msedge",
        "microsoft edge": "msedge",
        "google chrome": "chrome",
        "vscode": "code",
        "vs code": "code",
        "visual studio code": "code",
    }.get(key, key)
    if key.endswith(".exe"):
        key = key[:-4]
    return _EXE.get(key, "")


def _process_name(app: str, executable: str) -> str:
    key = Path(executable).name
    mapped = _PROCESS_NAMES.get(app.lower())
    if mapped:
        return mapped
    if key.lower().endswith(".cmd"):
        return "Code.exe"
    return key


def _title_hint(app: str) -> str:
    return _TITLE_HINTS.get(app.lower(), app)


def _shell_spec(shell: str) -> dict[str, Any]:
    command = shell.strip()
    return {
        "action": "run_command",
        "shell": command,
        "command": command,
        "label": _clip(command, 80),
    }


def _summary(spec: dict[str, Any]) -> str:
    label = str(spec.get("label") or spec.get("command") or "This action")
    return redact(label)


def _log_args(spec: dict[str, Any]) -> dict[str, Any]:
    hidden = {"spec"}
    return {key: value for key, value in spec.items() if key not in hidden}


def _append_log(record: dict[str, Any]) -> None:
    folder = memory_dir() / "operations"
    folder.mkdir(parents=True, exist_ok=True)
    day = datetime.now(MANILA).strftime("%Y%m%d")
    path = assert_memory_path(folder / f"{day}.jsonl")
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(redact(record), ensure_ascii=False) + "\n")


def _set_operation(session: Any, result: dict[str, Any]) -> None:
    session.operation = {"status": result["status"], "label": result["label"]}


def _expired(pending: dict[str, Any], clock: float) -> bool:
    created = float(pending.get("created") or 0)
    return clock - created > PENDING_TTL


def _is_authorize(text: str) -> bool:
    return _AUTHORIZE_RE.match((text or "").strip()) is not None


def _is_decline(text: str) -> bool:
    return _DECLINE_RE.match((text or "").strip()) is not None


def _outcome(
    ok: bool,
    spoken: str,
    status: str,
    label: str,
    *,
    detail: str = "",
    exit_code: int | None = None,
    http_status: int | None = None,
    window: str = "",
) -> dict[str, Any]:
    items = [{"label": "Status", "detail": status}]
    if detail:
        items.append({"label": "Result", "detail": redact(detail)[:300]})
    if exit_code is not None:
        items.append({"label": "Exit code", "detail": str(exit_code)})
    if http_status is not None:
        items.append({"label": "HTTP", "detail": str(http_status)})
    if window:
        items.append({"label": "Window", "detail": window})
    return {
        "ok": ok,
        "spoken": spoken,
        "status": status,
        "label": label,
        "detail": detail,
        "exit_code": exit_code,
        "http_status": http_status,
        "window": window,
        "card": {
            "kind": "computer",
            "title": "Computer action",
            "subtitle": label,
            "items": items,
        },
    }


def _clip(text: str, limit: int) -> str:
    cleaned = " ".join((text or "").split())
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: limit - 3].rstrip() + "..."
