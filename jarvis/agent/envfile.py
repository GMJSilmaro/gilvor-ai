"""Minimal .env loader (stdlib only). Never prints secret values."""

from __future__ import annotations

import ctypes
import os
import stat
from ctypes import wintypes
from pathlib import Path

from agent.data import JARVIS_ROOT

ENV_PATH = JARVIS_ROOT / ".env"

# Principals that may read a private env file. Administrators and SYSTEM are
# the Windows equivalent of root; every other reader is "group/others".
_NT_PRIVATE_SIDS = frozenset(
    {
        "S-1-5-18",  # LOCAL SYSTEM
        "S-1-5-32-544",  # BUILTIN\Administrators
        "S-1-3-0",  # CREATOR OWNER
        "S-1-3-4",  # OWNER RIGHTS
    }
)
_FILE_READ_DATA = 0x0001
_GENERIC_READ = 0x80000000
_GENERIC_ALL = 0x10000000


def load_dotenv(path: Path | None = None) -> Path | None:
    """Load KEY=VALUE pairs into os.environ if not already set."""
    env_path = path or ENV_PATH
    if not env_path.is_file():
        return None
    try:
        text = env_path.read_text(encoding="utf-8")
    except OSError:
        return None
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip("'").strip('"')
        if not key:
            continue
        os.environ.setdefault(key, value)
    return env_path


def env_permission_warning(path: Path | None = None) -> str | None:
    """Return a warning if .env is readable by anyone other than the owner.

    On Windows, Python's st_mode is always 0666 for a writable file, so the
    Unix bit check cannot succeed or fail meaningfully. The DACL is checked
    instead, and the suggested command uses forward slashes so Git Bash does
    not swallow backslashes.
    """
    env_path = path or ENV_PATH
    if not env_path.is_file():
        return None
    if os.name == "nt":
        return _windows_acl_warning(env_path)
    return _posix_mode_warning(env_path)


def _posix_mode_warning(env_path: Path) -> str | None:
    try:
        mode = env_path.stat().st_mode
    except OSError:
        return None
    if mode & (stat.S_IRGRP | stat.S_IWGRP | stat.S_IROTH | stat.S_IWOTH):
        return f"{env_path} is readable by group/others — run: chmod 600 {env_path}"
    return None


def _windows_acl_warning(env_path: Path) -> str | None:
    exposed = _windows_broad_read(env_path)
    if not exposed:
        return None
    shown = env_path.as_posix()
    return (
        f"{env_path} is readable by other Windows accounts - "
        f'run: icacls "{shown}" /inheritance:r /grant:r "$USERNAME:(R,W)"'
    )


def _windows_broad_read(path: Path) -> bool | None:
    """True when a non-owner principal can read the file. None if the ACL cannot be read."""
    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)

    se_file_object = 1
    dacl_security_information = 0x4
    owner_security_information = 0x1
    error_success = 0
    access_allowed_ace_type = 0
    access_allowed_callback_ace_type = 9

    get_named = advapi.GetNamedSecurityInfoW
    get_named.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(ctypes.c_void_p),
    ]
    get_named.restype = wintypes.DWORD

    class ACL(ctypes.Structure):
        _fields_ = [
            ("AclRevision", wintypes.BYTE),
            ("Sbz1", wintypes.BYTE),
            ("AclSize", wintypes.WORD),
            ("AceCount", wintypes.WORD),
            ("Sbz2", wintypes.WORD),
        ]

    class ACE_HEADER(ctypes.Structure):
        _fields_ = [
            ("AceType", wintypes.BYTE),
            ("AceFlags", wintypes.BYTE),
            ("AceSize", wintypes.WORD),
        ]

    class ACCESS_ALLOWED_ACE(ctypes.Structure):
        _fields_ = [
            ("Header", ACE_HEADER),
            ("Mask", wintypes.DWORD),
            ("SidStart", wintypes.DWORD),
        ]

    get_ace = advapi.GetAce
    get_ace.argtypes = [ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p)]
    get_ace.restype = wintypes.BOOL

    convert_sid = advapi.ConvertSidToStringSidW
    convert_sid.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.LPWSTR)]
    convert_sid.restype = wintypes.BOOL

    local_free = kernel.LocalFree
    local_free.argtypes = [ctypes.c_void_p]
    local_free.restype = ctypes.c_void_p

    owner = ctypes.c_void_p()
    dacl = ctypes.c_void_p()
    sd = ctypes.c_void_p()
    status = get_named(
        str(path),
        se_file_object,
        dacl_security_information | owner_security_information,
        ctypes.byref(owner),
        None,
        ctypes.byref(dacl),
        None,
        ctypes.byref(sd),
    )
    if status != error_success:
        return None
    try:
        if not dacl.value:
            return True
        allowed = set(_NT_PRIVATE_SIDS)
        user_sid = _current_user_sid()
        if user_sid:
            allowed.add(user_sid)
        owner_sid = _sid_string(owner, convert_sid, local_free)
        if owner_sid:
            allowed.add(owner_sid)

        acl = ctypes.cast(dacl, ctypes.POINTER(ACL)).contents
        read_bits = _FILE_READ_DATA | _GENERIC_READ | _GENERIC_ALL
        for index in range(acl.AceCount):
            ace_ptr = ctypes.c_void_p()
            if not get_ace(dacl, index, ctypes.byref(ace_ptr)):
                continue
            header = ctypes.cast(ace_ptr, ctypes.POINTER(ACE_HEADER)).contents
            if header.AceType not in (
                access_allowed_ace_type,
                access_allowed_callback_ace_type,
            ):
                continue
            ace = ctypes.cast(ace_ptr, ctypes.POINTER(ACCESS_ALLOWED_ACE)).contents
            if not (ace.Mask & read_bits):
                continue
            sid_addr = ctypes.c_void_p(ace_ptr.value + ACCESS_ALLOWED_ACE.SidStart.offset)
            sid = _sid_string(sid_addr, convert_sid, local_free)
            if sid and sid not in allowed:
                return True
        return False
    finally:
        if sd.value:
            local_free(sd)


def _sid_string(sid: ctypes.c_void_p, convert_sid, local_free) -> str | None:
    if not sid.value:
        return None
    rendered = wintypes.LPWSTR()
    if not convert_sid(sid, ctypes.byref(rendered)):
        return None
    try:
        return rendered.value or None
    finally:
        if rendered:
            local_free(rendered)


def _current_user_sid() -> str | None:
    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    token_query = 0x0008
    token_user = 1

    class SID_AND_ATTRIBUTES(ctypes.Structure):
        _fields_ = [("Sid", ctypes.c_void_p), ("Attributes", wintypes.DWORD)]

    class TOKEN_USER(ctypes.Structure):
        _fields_ = [("User", SID_AND_ATTRIBUTES)]

    open_token = advapi.OpenProcessToken
    open_token.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    open_token.restype = wintypes.BOOL

    get_info = advapi.GetTokenInformation
    get_info.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
    ]
    get_info.restype = wintypes.BOOL

    convert_sid = advapi.ConvertSidToStringSidW
    convert_sid.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.LPWSTR)]
    convert_sid.restype = wintypes.BOOL

    close_handle = kernel.CloseHandle
    close_handle.argtypes = [wintypes.HANDLE]
    close_handle.restype = wintypes.BOOL

    local_free = kernel.LocalFree
    local_free.argtypes = [ctypes.c_void_p]
    local_free.restype = ctypes.c_void_p

    token = wintypes.HANDLE()
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    if not open_token(kernel.GetCurrentProcess(), token_query, ctypes.byref(token)):
        return None
    try:
        needed = wintypes.DWORD(0)
        get_info(token, token_user, None, 0, ctypes.byref(needed))
        if not needed.value:
            return None
        buffer = ctypes.create_string_buffer(needed.value)
        if not get_info(token, token_user, buffer, needed.value, ctypes.byref(needed)):
            return None
        info = ctypes.cast(buffer, ctypes.POINTER(TOKEN_USER)).contents
        return _sid_string(ctypes.c_void_p(info.User.Sid), convert_sid, local_free)
    finally:
        close_handle(token)
