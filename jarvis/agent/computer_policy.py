"""Decide whether a computer command may run. A decision is not execution."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

from agent.data import memory_dir
from agent.guardrails import contained_write_roots, is_secret_reference, is_under, work_root

DECISION_ALLOW = "allow"
DECISION_CONFIRM = "confirm"
DECISION_REFUSE = "refuse"

DEFAULT_APPS = (
    "notepad",
    "explorer",
    "calc",
    "msedge",
    "chrome",
    "code",
    "cursor",
)
_APP_ALIASES = {
    "notepad": "notepad",
    "explorer": "explorer",
    "calc": "calc",
    "calculator": "calc",
    "msedge": "msedge",
    "edge": "msedge",
    "microsoft edge": "msedge",
    "chrome": "chrome",
    "google chrome": "chrome",
    "code": "code",
    "vscode": "code",
    "vs code": "code",
    "visual studio code": "code",
    "cursor": "cursor",
}
_ALLOWED_HOTKEYS = {
    "enter": "enter",
    "return": "enter",
    "escape": "escape",
    "esc": "escape",
    "ctrl+l": "ctrl+l",
    "ctrl+f": "ctrl+f",
    "ctrl+a": "ctrl+a",
    "ctrl+c": "ctrl+c",
}

_REFUSE_RULES: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(
            r"(?i)(?:^|[|&;])\s*format(?:\.com)?\s+(?:[a-z]:|/|volume)|\bformat\.com\b|"
            r"\b(?:clear-disk|initialize-disk|diskpart)\b"
        ),
        "Refusing a disk format or diskpart command.",
    ),
    (
        re.compile(r"(?i)\b(?:shutdown|stop-computer|restart-computer)\b"),
        "Refusing a shutdown command.",
    ),
    (
        re.compile(
            r"(?i)(?:-enc(?:odedcommand)?\b|\bfrombase64string\b|\biex\b|"
            r"\binvoke-expression\b|\bdownloadstring\b|"
            r"\b(?:iwr|irm|invoke-webrequest|invoke-restmethod|curl|wget)\b"
            r"[^\n|]{0,80}\|\s*(?:iex|invoke-expression)\b)"
        ),
        "Refusing an encoded or download-and-execute command.",
    ),
    (
        re.compile(
            r"(?i)\bset-mppreference\b|"
            r"disable[^\n]{0,80}(?:defender|realtime)|"
            r"\b(?:uac\s*bypass|fodhelper|computerdefaults)\b|"
            r"\bconsentpromptbehavioradmin\b"
        ),
        "Refusing a Defender or UAC change.",
    ),
    (
        re.compile(
            r"(?i)\b(?:send-mailmessage|send-mail|mailto:)\b|"
            r"\b(?:send|email)\b[^\n]{0,48}\b(?:mail|outlook|invite|whatsapp)\b|"
            r"\bwhatsapp\b[^\n]{0,40}\b(?:send|post|message)\b|"
            r"graph\.facebook\.com[^\s]*messages|"
            r"\bclickup\b[^\n]{0,48}\b(?:create|update|delete|post|write|comment)\b|"
            r"\b(?:create|update|delete|post|write)\b[^\n]{0,48}\bclickup\b|"
            r"api\.clickup\.com|"
            r"\b(?:calendar invite|new-calendarevent|send-invite)\b"
        ),
        "Refusing a send, message, ClickUp write, or calendar invite.",
    ),
)
_CONFIRM_RULES: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(r"(?i)\b(?:remove-item|rmdir|erase|del|rd|rm)\b"),
        "Delete needs authorize before it runs.",
    ),
    (
        re.compile(r"(?i)\b(?:move-item|\bmv\b|\bmove\b)\b"),
        "Move needs authorize before it runs.",
    ),
    (
        re.compile(
            r"(?i)\b(?:set-content|out-file|add-content|copy-item|new-item)\b|"
            r"(?:^|[^\d])>"
        ),
        "Overwrite or redirect needs authorize before it runs.",
    ),
    (
        re.compile(
            r"(?i)\b(?:winget|msiexec)\b|\bpip3?\s+install\b|"
            r"\bpython(?:\d+(?:\.\d+)?)?\s+-m\s+pip\s+install\b"
        ),
        "Install needs authorize before it runs.",
    ),
    (
        re.compile(
            r"(?i)\breg(?:\.exe)?\s+(?:add|delete|import)\b|"
            r"\b(?:new-itemproperty|set-itemproperty|remove-itemproperty)\b|"
            r"\b(?:hkcu|hklm|hkcr|hku):"
        ),
        "A registry write needs authorize before it runs.",
    ),
    (
        re.compile(r"(?i)\bgit\s+push\b"),
        "Git push needs authorize before it runs.",
    ),
)
_READONLY_RE = re.compile(
    r"(?i)^\s*(?:dir|get-childitem|get-content|tasklist|where(?:\.exe)?)\b"
)
_OPEN_RE = re.compile(r"(?i)^\s*(?:please\s+)?(?:open|launch|start)\s+(.+?)\s*$")
_FOCUS_RE = re.compile(r"(?i)^\s*(?:please\s+)?focus\s+(.+?)\s*$")
_TYPE_RE = re.compile(r"(?i)^\s*(?:please\s+)?type\s+(.+?)\s*$")
_HOTKEY_RE = re.compile(r"(?i)^\s*(?:please\s+)?(?:hotkey|press)\s+(.+?)\s*$")
_PATH_RE = re.compile(r"[A-Za-z]:\\[^\"'|;&]+|\\\\[^\"'|;&]+")
_CHAIN_RE = re.compile(r"[|&;]")


def classify(command: str) -> dict[str, str]:
    """Return decision allow, confirm, or refuse, plus a reason.

    Allow is only a policy verdict. The caller still has to run the action
    and read an exit code, window title, or HTTP status before claiming success.
    Serious mode is enforced by the caller, not here.
    """
    text = " ".join((command or "").split())
    if not text:
        return _decision(DECISION_REFUSE, "Refusing an empty command.")
    if is_secret_reference(text):
        return _decision(
            DECISION_REFUSE,
            "Refusing access to a secret, cookie, or credential store.",
        )
    for pattern, reason in _REFUSE_RULES:
        if pattern.search(text):
            return _decision(DECISION_REFUSE, reason)

    hotkey = _HOTKEY_RE.match(text)
    if hotkey:
        return _classify_hotkey(hotkey.group(1))
    if _FOCUS_RE.match(text):
        return _decision(DECISION_ALLOW, "Focus a window by title.")
    if _TYPE_RE.match(text):
        return _decision(DECISION_ALLOW, "Type text into the focused window.")
    opened = _OPEN_RE.match(text)
    if opened:
        return _classify_open(opened.group(1).strip().strip("\"'"))

    for pattern, reason in _CONFIRM_RULES:
        if pattern.search(text):
            return _decision(DECISION_CONFIRM, _confirm_reason(text, reason))
    if _READONLY_RE.match(text) and not _CHAIN_RE.search(text):
        return _decision(DECISION_ALLOW, "Read-only command.")
    if _looks_like_write(text) and _writes_outside(text):
        return _decision(
            DECISION_CONFIRM,
            "A write outside memory and the work root needs authorize.",
        )
    return _decision(DECISION_CONFIRM, "This command needs authorize before it runs.")


def approved_app_names(catalog: Path | None = None) -> set[str]:
    names = set(DEFAULT_APPS)
    for item in _extra_apps(catalog):
        if not _looks_like_path(item):
            names.add(_APP_ALIASES.get(item.lower(), item.lower()))
    return names


def _decision(decision: str, reason: str) -> dict[str, str]:
    return {"decision": decision, "reason": reason}


def _classify_hotkey(raw: str) -> dict[str, str]:
    key = re.sub(r"\s+", "", raw).lower()
    if key == "alt+f4":
        return _decision(DECISION_CONFIRM, "Closing a window needs authorize.")
    if key in _ALLOWED_HOTKEYS:
        return _decision(DECISION_ALLOW, "Allowlisted hotkey.")
    return _decision(DECISION_CONFIRM, "That hotkey needs authorize before it runs.")


def _classify_open(target: str) -> dict[str, str]:
    cleaned = target.strip().strip("\"'")
    lowered = cleaned.lower()
    if lowered.startswith(("http://", "https://")):
        return _decision(DECISION_ALLOW, "Opening an http(s) URL.")
    if "://" in lowered or lowered.startswith("file:"):
        return _decision(DECISION_REFUSE, "Refusing a URL that is not http or https.")
    if _looks_like_path(cleaned):
        path = Path(cleaned)
        if _path_allowed(path) or _path_in_catalog(cleaned):
            return _decision(DECISION_ALLOW, "Opening a path in an approved location.")
        return _decision(
            DECISION_REFUSE,
            "Refusing an executable path outside Program Files, Windows, "
            "the approved list, and the work root.",
        )
    bare = lowered[:-4] if lowered.endswith(".exe") else lowered
    canonical = _APP_ALIASES.get(bare, bare)
    if canonical in DEFAULT_APPS or bare in approved_app_names() or canonical in approved_app_names():
        return _decision(DECISION_ALLOW, "Opening an approved application.")
    return _decision(DECISION_REFUSE, "That application is not approved.")


def _extra_apps(catalog: Path | None = None) -> list[str]:
    path = catalog or (memory_dir() / "approved-apps.json")
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    if isinstance(data, dict):
        data = data.get("apps") or []
    if not isinstance(data, list):
        return []
    return [str(item).strip() for item in data if str(item).strip()]


def _looks_like_path(token: str) -> bool:
    return bool(re.search(r"[\\/]", token) or re.match(r"^[A-Za-z]:", token))


def _location_roots() -> list[Path]:
    roots: list[Path] = []
    for key, fallback in (
        ("ProgramFiles", r"C:\Program Files"),
        ("ProgramFiles(x86)", r"C:\Program Files (x86)"),
        ("WINDIR", r"C:\Windows"),
    ):
        raw = os.environ.get(key, "").strip()
        roots.append(Path(raw or fallback))
    return roots


def _path_allowed(path: Path) -> bool:
    for root in _location_roots():
        if is_under(path, root):
            return True
    extra = work_root()
    if extra is not None and is_under(path, extra):
        return True
    return False


def _path_in_catalog(raw: str) -> bool:
    needle = str(Path(raw)).lower()
    for item in _extra_apps():
        if _looks_like_path(item) and str(Path(item)).lower() == needle:
            return True
    return False


def _looks_like_write(text: str) -> bool:
    return bool(
        re.search(
            r"(?i)\b(?:set-content|out-file|add-content|new-item|copy-item|remove-item|move-item)\b|>",
            text,
        )
    )


def _writes_outside(text: str) -> bool:
    paths = [Path(match.group(0).strip()) for match in _PATH_RE.finditer(text)]
    if not paths:
        return False
    roots = contained_write_roots()
    return any(not any(is_under(path, root) for root in roots) for path in paths)


def _confirm_reason(text: str, reason: str) -> str:
    if _writes_outside(text):
        return "A write outside memory and the work root needs authorize."
    return reason
