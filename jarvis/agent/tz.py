"""Manila timezone helpers — stdlib only (works on Windows without tzdata)."""

from __future__ import annotations

from datetime import timedelta, timezone, tzinfo
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

# Fixed UTC+8 labeled Asia/Manila — PH has no DST; safe when IANA tzdb is absent.
_MANILA_FIXED = timezone(timedelta(hours=8), name="Asia/Manila")


def manila_tz() -> tzinfo:
    """Return Asia/Manila via ZoneInfo, or a fixed UTC+8 fallback.

    Windows Python ships without an IANA tzdb unless the optional ``tzdata``
    package is installed. This project stays stdlib-only, so we fall back
    instead of requiring pip.
    """
    try:
        return ZoneInfo("Asia/Manila")
    except (ZoneInfoNotFoundError, OSError):
        return _MANILA_FIXED


MANILA = manila_tz()
