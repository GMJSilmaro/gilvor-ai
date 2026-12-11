"""Shape a reply for speech. The on-screen string is left unchanged.

`prepare` strips markup, says quantities as words, and picks a conversational
pace. It does not add SSML, sound effects, or extra personality.
"""

from __future__ import annotations

import re

_SPEED_MIN = 0.95
_SPEED_MAX = 1.05

_ONES = (
    "zero",
    "one",
    "two",
    "three",
    "four",
    "five",
    "six",
    "seven",
    "eight",
    "nine",
    "ten",
    "eleven",
    "twelve",
    "thirteen",
    "fourteen",
    "fifteen",
    "sixteen",
    "seventeen",
    "eighteen",
    "nineteen",
)
_TENS = (
    "",
    "",
    "twenty",
    "thirty",
    "forty",
    "fifty",
    "sixty",
    "seventy",
    "eighty",
    "ninety",
)
_ORDINALS = {
    1: "first",
    2: "second",
    3: "third",
    4: "fourth",
    5: "fifth",
    6: "sixth",
    7: "seventh",
    8: "eighth",
    9: "ninth",
    10: "tenth",
    11: "eleventh",
    12: "twelfth",
    13: "thirteenth",
    14: "fourteenth",
    15: "fifteenth",
    16: "sixteenth",
    17: "seventeenth",
    18: "eighteenth",
    19: "nineteenth",
    20: "twentieth",
    30: "thirtieth",
}
_MONTHS = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)
_MONTH_NUM = {name.lower(): index for index, name in enumerate(_MONTHS, start=1)}
_MONTH_ALT = "|".join(_MONTHS)

_IMAGE = re.compile(r"!\[([^\]]*)\]\([^)]*\)")
_LINK = re.compile(r"\[([^\]]+)\]\([^)]*\)")
_REF_LINK = re.compile(r"\[([^\]]+)\]\[[^\]]*\]")
_INLINE_CODE = re.compile(r"`([^`\n]+)`")
_BOLD = re.compile(r"\*\*([^*]+)\*\*")
_UNDER_BOLD = re.compile(r"__([^_]+)__")
_STRIKE = re.compile(r"~~([^~]+)~~")
_ITALIC = re.compile(r"(?<!\*)\*([^*\n]+)\*(?!\*)")
_UNDER_ITALIC = re.compile(r"(?<!_)_([^_\n]+)_(?!_)")
_HEADING = re.compile(r"^\s{0,3}#{1,6}\s+")
_BULLET = re.compile(r"^\s*(?:[-*+]|•)\s+")
_ORDERED = re.compile(r"^\s*\d+[.)]\s+")
_QUOTE = re.compile(r"^\s*>\s?")
_RULE = re.compile(r"^\s*(?:---|\*\*\*|___)\s*$")
_INLINE_URL = re.compile(r"<?(?:https?://|www\.)[^\s<>]+>?", re.IGNORECASE)
_LONE_URL = re.compile(r"(?:https?://|www\.)\S+", re.IGNORECASE)
_CPU_RE = re.compile(r"\bCPU\s*:\s*(\d{1,3})\s*%", re.IGNORECASE)
_RAM_RE = re.compile(r"\bRAM\s*:\s*(\d{1,6})\s*GB\b", re.IGNORECASE)
_ISO_DATE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_DMY_DATE = re.compile(
    rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+({_MONTH_ALT})\s+(\d{{4}})\b",
    re.IGNORECASE,
)
_MDY_DATE = re.compile(
    rf"\b({_MONTH_ALT})\s+(\d{{1,2}})(?:st|nd|rd|th)?(?:,\s*|\s+)(\d{{4}})\b",
    re.IGNORECASE,
)
_CLOCK = re.compile(
    r"\b(\d{1,2}):(\d{2})(?:\s*((?:[AaPp][Mm]|[AaPp]\.[Mm]\.)))?(?!\w)"
)
_MONEY = re.compile(
    r"(?<!\w)(?P<sym>\$|£)\s*(?P<a>\d{1,3}(?:,\d{3})+|\d+)(?:\.(?P<c>\d{2}))?"
    r"|\bGBP\s*(?P<ga>\d{1,3}(?:,\d{3})+|\d+)(?:\.(?P<gc>\d{2}))?\b",
    re.IGNORECASE,
)
_PERCENT = re.compile(r"\b(\d{1,3}(?:\.\d+)?)\s*%")
_GB_AMOUNT = re.compile(r"\b(\d{1,6})\s*GB\b", re.IGNORECASE)
_GB_WORD = re.compile(r"\bGB\b")
_PLAIN_NUMBER = re.compile(
    r"(?<![\w.:])(\d{1,3}(?:,\d{3})+|\d{1,6})(?:\.(\d+))?(?![\w.:])"
)
_WARNING_RE = re.compile(
    r"\b(?:warning|alert|urgent|failed|failure|error|careful)\b",
    re.IGNORECASE,
)
_SERIOUS_RE = re.compile(
    r"\b(?:serious mode|analyzing|research|findings|intelligence report)\b",
    re.IGNORECASE,
)
_GREETING_RE = re.compile(
    r"\b(?:good morning|good afternoon|good evening|greetings|standing by)\b",
    re.IGNORECASE,
)
_TASK_CORE = re.compile(
    r"[A-Za-z][A-Za-z -]* tasks? (?:are|is) still pending",
    re.IGNORECASE,
)
_INITIALISM = re.compile(r"\b(?:[A-Z]\.){2,}")


def prepare(text: str) -> tuple[str, float]:
    """Return (spoken_text, speed).

    spoken_text is what TTS should say. speed is conversational pace in [0.95, 1.05].
    """
    if not text or not text.strip():
        return "", 1.0
    cleaned = text.replace("\r\n", "\n").replace("\r", "\n")
    cleaned = (
        cleaned.replace("\u2019", "'")
        .replace("\u2018", "'")
        .replace("\u201c", '"')
        .replace("\u201d", '"')
    )
    cleaned = _strip_markdown(cleaned)
    cleaned = _rewrite_urls(cleaned)
    if not cleaned.strip():
        return "", 1.0
    spoken = _render_document(cleaned)
    spoken = _spell_initialisms(spoken)
    spoken = _speak_quantities(spoken)
    spoken = _pause_dashes(spoken)
    spoken = _tidy(spoken)
    if _is_serious(spoken):
        spoken = _tidy(_deliberate_commas(spoken))
    if not spoken:
        return "", 1.0
    return spoken, _clamp(_pace(spoken))


def _strip_markdown(text: str) -> str:
    text = _strip_fences(text)
    text = _IMAGE.sub(lambda match: match.group(1), text)
    text = _LINK.sub(lambda match: match.group(1), text)
    text = _REF_LINK.sub(lambda match: match.group(1), text)
    text = _INLINE_CODE.sub(lambda match: match.group(1), text)
    text = _BOLD.sub(lambda match: match.group(1), text)
    text = _UNDER_BOLD.sub(lambda match: match.group(1), text)
    text = _STRIKE.sub(lambda match: match.group(1), text)
    text = _ITALIC.sub(lambda match: match.group(1), text)
    text = _UNDER_ITALIC.sub(lambda match: match.group(1), text)
    lines: list[str] = []
    for line in text.split("\n"):
        if _RULE.match(line):
            continue
        if re.match(r"^\s*\[[^\]]+\]:\s*\S+\s*$", line):
            continue
        heading = _HEADING.match(line) is not None
        bullet = _BULLET.match(line) is not None or _ORDERED.match(line) is not None
        line = _HEADING.sub("", line)
        line = _BULLET.sub("", line)
        line = _ORDERED.sub("", line)
        line = _QUOTE.sub("", line)
        line = line.strip()
        if not line:
            continue
        if (heading or bullet) and line[-1] not in ".!?":
            line += "."
        lines.append(line)
    return "\n".join(lines)


def _strip_fences(text: str) -> str:
    kept: list[str] = []
    fence: str | None = None
    for line in text.split("\n"):
        marker = line.strip()
        if fence is None:
            if marker.startswith("```") or marker.startswith("~~~"):
                fence = marker[:3]
                continue
            kept.append(line)
            continue
        if marker.startswith(fence):
            fence = None
    return "\n".join(kept)


def _rewrite_urls(text: str) -> str:
    lines: list[str] = []
    for line in text.split("\n"):
        stripped = line.strip()
        if not stripped:
            continue
        bare = stripped.strip("<>\"'").rstrip(".,;:!?")
        if _LONE_URL.fullmatch(bare):
            lines.append("a link")
            continue
        cleaned = _INLINE_URL.sub(" ", line)
        cleaned = re.sub(r"\(\s*\)", " ", cleaned)
        cleaned = re.sub(r"\s{2,}", " ", cleaned).strip()
        if cleaned:
            lines.append(cleaned)
    return "\n".join(lines)


def _render_document(text: str) -> str:
    pieces: list[tuple[str, bool]] = []
    saw_telemetry = False
    for chunk in _split_chunks(text):
        spoken, pure, hit = _render_chunk(chunk)
        saw_telemetry = saw_telemetry or hit
        pieces.append((spoken, pure))
    if saw_telemetry:
        pieces = [(_replace_operational(spoken), pure) for spoken, pure in pieces]
    return _collapse(pieces)


def _split_chunks(text: str) -> list[str]:
    chunks: list[str] = []
    for line in text.split("\n"):
        line = line.strip()
        if not line:
            continue
        for part in re.split(r"(?<=[.!?])\s+", line):
            part = part.strip()
            if part:
                chunks.append(part)
    return chunks


def _render_chunk(chunk: str) -> tuple[str, bool, bool]:
    body = chunk.strip()
    terminal = ""
    if body and body[-1] in ".!?":
        terminal = body[-1]
        body = body[:-1].rstrip()
    if not body:
        return chunk.strip(), False, False
    special = _special_sentence(body)
    if special is not None:
        phrase = special
        if terminal in "!?" and phrase.endswith(".") and not phrase.endswith("R.A.M."):
            phrase = phrase[:-1] + terminal
        return phrase, True, True
    updated, hit = _inline_labels(body)
    if terminal:
        updated = f"{updated}{terminal}"
    return updated, False, hit


def _special_sentence(body: str) -> str | None:
    cpu = re.fullmatch(r"CPU\s*:\s*(\d{1,3})\s*%", body, re.IGNORECASE)
    if cpu:
        words = _int_words(int(cpu.group(1)))
        return f"C.P.U. utilization is at {words} percent."
    ram = re.fullmatch(r"RAM\s*:\s*(\d{1,6})\s*GB", body, re.IGNORECASE)
    if ram:
        words = _int_words(int(ram.group(1)))
        return f"{words} gigabytes of R.A.M."
    tasks = re.fullmatch(r"(\d{1,4})\s+tasks?\s+pending", body, re.IGNORECASE)
    if tasks:
        count = int(tasks.group(1))
        if count == 1:
            return "one task is still pending."
        return f"{_int_words(count)} tasks are still pending."
    generic = re.fullmatch(
        r"([A-Za-z]{2,20})\s*:\s*(\d{1,6})(?:\s*(%|GB))?",
        body,
        re.IGNORECASE,
    )
    if generic is None:
        return None
    label = generic.group(1)
    if label.upper() in {"CPU", "RAM"}:
        return None
    words = _int_words(int(generic.group(2)))
    unit = (generic.group(3) or "").upper()
    if unit == "%":
        value = f"{words} percent"
    elif unit == "GB":
        value = f"{words} gigabytes"
    else:
        value = words
    return f"{label} is at {value}."


def _inline_labels(body: str) -> tuple[str, bool]:
    hit = False

    def cpu(match: re.Match[str]) -> str:
        nonlocal hit
        hit = True
        return f"C.P.U. utilization is at {_int_words(int(match.group(1)))} percent"

    def ram(match: re.Match[str]) -> str:
        nonlocal hit
        hit = True
        return f"{_int_words(int(match.group(1)))} gigabytes of R.A.M."

    updated = _CPU_RE.sub(cpu, body)
    updated = _RAM_RE.sub(ram, updated)
    return updated, hit


def _replace_operational(text: str) -> str:
    def repl(match: re.Match[str]) -> str:
        if match.group(0)[:1].isupper():
            return "Operating normally"
        return "operating normally"

    return re.sub(
        r"(?<![A-Za-z-])operational(?![A-Za-z-])",
        repl,
        text,
        flags=re.IGNORECASE,
    )


def _collapse(pieces: list[tuple[str, bool]]) -> str:
    out: list[str] = []
    group: list[str] = []

    def flush() -> None:
        nonlocal group
        if group:
            out.append(_join_telemetry(group))
            group = []

    for spoken, pure in pieces:
        if pure:
            group.append(spoken)
            continue
        flush()
        if spoken:
            out.append(spoken)
    flush()
    return " ".join(out)


def _join_telemetry(group: list[str]) -> str:
    cores = [_core_phrase(item) for item in group]
    if len(cores) == 1:
        return _single_telemetry(cores[0])
    parts = [_as_sentence_start(cores[0])]
    parts.extend(_as_continuation(core) for core in cores[1:])
    if len(parts) == 2:
        joined = f"{parts[0]}, and {parts[1]}"
    else:
        joined = ", ".join(parts[:-1]) + f", and {parts[-1]}"
    if joined.endswith(".") or joined.endswith("R.A.M."):
        return joined
    return joined + "."


def _core_phrase(phrase: str) -> str:
    phrase = phrase.strip()
    if phrase.endswith("R.A.M."):
        return phrase
    if phrase.endswith((".", "!", "?")):
        return phrase[:-1]
    return phrase


def _single_telemetry(core: str) -> str:
    phrase = _as_sentence_start(core)
    if phrase.endswith((".", "!", "?")) or phrase.endswith("R.A.M."):
        return phrase
    return phrase + "."


def _as_sentence_start(core: str) -> str:
    if _TASK_CORE.fullmatch(core):
        return core[:1].lower() + core[1:]
    if core.startswith(("C.P.U.", "R.A.M.")):
        return core
    if core[:1].islower():
        return core[:1].upper() + core[1:]
    return core


def _as_continuation(core: str) -> str:
    if core.startswith(("C.P.U.", "R.A.M.")):
        return core
    if core[:1].isupper():
        return core[:1].lower() + core[1:]
    return core


def _spell_initialisms(text: str) -> str:
    text = re.sub(r"\bCPU\b", "C.P.U.", text, flags=re.IGNORECASE)
    text = re.sub(r"\bRAM\b", "R.A.M.", text, flags=re.IGNORECASE)
    return text


def _speak_quantities(text: str) -> str:
    text = _ISO_DATE.sub(_iso_date, text)
    text = _DMY_DATE.sub(_dmy_date, text)
    text = _MDY_DATE.sub(_mdy_date, text)
    text = _CLOCK.sub(_clock, text)
    text = _MONEY.sub(_money, text)
    text = _PERCENT.sub(_percent, text)
    text = _GB_AMOUNT.sub(_gigabytes, text)
    text = _GB_WORD.sub("gigabytes", text)
    text = _PLAIN_NUMBER.sub(_plain_number, text)
    return text


def _iso_date(match: re.Match[str]) -> str:
    phrase = _date_phrase(int(match.group(2)), int(match.group(3)), int(match.group(1)))
    return phrase if phrase else match.group(0)


def _dmy_date(match: re.Match[str]) -> str:
    month = _MONTH_NUM.get(match.group(2).lower())
    if month is None:
        return match.group(0)
    phrase = _date_phrase(month, int(match.group(1)), int(match.group(3)))
    return phrase if phrase else match.group(0)


def _mdy_date(match: re.Match[str]) -> str:
    month = _MONTH_NUM.get(match.group(1).lower())
    if month is None:
        return match.group(0)
    phrase = _date_phrase(month, int(match.group(2)), int(match.group(3)))
    return phrase if phrase else match.group(0)


def _date_phrase(month: int, day: int, year: int) -> str | None:
    if not (1 <= month <= 12 and 1 <= day <= 31 and 1000 <= year <= 9999):
        return None
    return f"the {_ordinal(day)} of {_MONTHS[month - 1]}, {_year_words(year)}"


def _clock(match: re.Match[str]) -> str:
    hour = int(match.group(1))
    minute = int(match.group(2))
    period = match.group(3)
    if minute > 59 or hour > 23:
        return match.group(0)
    if period and hour > 12:
        return match.group(0)
    return _clock_words(hour, minute, period)


def _clock_words(hour: int, minute: int, period: str | None) -> str:
    suffix = _period_label(period)
    if period:
        spoken_hour = 12 if hour in (0, 12) else hour
    elif hour == 0:
        spoken_hour = 12
    else:
        spoken_hour = hour
    hour_words = _int_words(spoken_hour)
    if minute == 0:
        body = f"{hour_words} o'clock"
    elif minute < 10:
        body = f"{hour_words} oh {_int_words(minute)}"
    else:
        body = f"{hour_words} {_int_words(minute)}"
    if suffix:
        return f"{body} {suffix}"
    return body


def _period_label(period: str | None) -> str:
    if not period:
        return ""
    compact = period.upper().replace(".", "")
    if compact == "AM":
        return "A.M."
    if compact == "PM":
        return "P.M."
    return ""


def _money(match: re.Match[str]) -> str:
    if match.group("sym"):
        amount = match.group("a")
        cents = match.group("c")
        if match.group("sym") == "$":
            return _money_words(amount, cents, "dollar", "cent")
        return _money_words(amount, cents, "pound", "pence")
    return _money_words(match.group("ga"), match.group("gc"), "pound", "pence")


def _money_words(amount: str, cents: str | None, unit: str, cent_name: str) -> str:
    count = int(amount.replace(",", ""))
    spoken = _int_words(count)
    noun = unit if count == 1 else f"{unit}s"
    if unit == "pence":
        noun = "pence"
    if not cents or int(cents) == 0:
        return f"{spoken} {noun}"
    cent_count = int(cents)
    if cent_name == "pence":
        cent_noun = "penny" if cent_count == 1 else "pence"
    else:
        cent_noun = "cent" if cent_count == 1 else "cents"
    return f"{spoken} {noun} and {_int_words(cent_count)} {cent_noun}"


def _percent(match: re.Match[str]) -> str:
    return f"{_quantity_words(match.group(1))} percent"


def _gigabytes(match: re.Match[str]) -> str:
    return f"{_int_words(int(match.group(1)))} gigabytes"


def _plain_number(match: re.Match[str]) -> str:
    whole = match.group(1)
    frac = match.group(2)
    if frac is None:
        return _int_words(int(whole.replace(",", "")))
    return f"{_int_words(int(whole.replace(',', '')))} point {_fraction_words(frac)}"


def _quantity_words(token: str) -> str:
    if "." in token:
        whole, frac = token.split(".", 1)
        return f"{_int_words(int(whole))} point {_fraction_words(frac)}"
    return _int_words(int(token))


def _fraction_words(frac: str) -> str:
    if frac.startswith("0") or len(frac) > 2:
        return " ".join(_ONES[int(digit)] for digit in frac)
    return _int_words(int(frac))


def _ordinal(day: int) -> str:
    if day in _ORDINALS:
        return _ORDINALS[day]
    if 21 <= day <= 29:
        return f"twenty-{_ORDINALS[day - 20]}"
    if day == 31:
        return "thirty-first"
    return _int_words(day)


def _year_words(year: int) -> str:
    if 2010 <= year <= 2099:
        return f"twenty {_int_words(year - 2000)}"
    if 2000 <= year <= 2009:
        rest = year - 2000
        if rest == 0:
            return "two thousand"
        return f"two thousand {_int_words(rest)}"
    if 1100 <= year <= 1999:
        high, low = divmod(year, 100)
        if low == 0:
            return f"{_int_words(high)} hundred"
        return f"{_int_words(high)} {_int_words(low)}"
    return _int_words(year)


def _int_words(number: int) -> str:
    if number < 0:
        return "minus " + _int_words(-number)
    if number < 20:
        return _ONES[number]
    if number < 100:
        tens, ones = divmod(number, 10)
        if ones == 0:
            return _TENS[tens]
        return f"{_TENS[tens]}-{_ONES[ones]}"
    if number < 1000:
        hundreds, rest = divmod(number, 100)
        head = f"{_ONES[hundreds]} hundred"
        if rest == 0:
            return head
        return f"{head} and {_int_words(rest)}"
    if number < 1_000_000:
        return _join_scale(number, 1000, "thousand")
    if number < 1_000_000_000:
        return _join_scale(number, 1_000_000, "million")
    return str(number)


def _join_scale(number: int, scale: int, name: str) -> str:
    count, rest = divmod(number, scale)
    head = f"{_int_words(count)} {name}"
    if rest == 0:
        return head
    if rest < 100:
        return f"{head} and {_int_words(rest)}"
    return f"{head} {_int_words(rest)}"


def _pause_dashes(text: str) -> str:
    text = re.sub(r"\s*[—–]\s*", ", ", text)
    text = re.sub(r",\s*,+", ",", text)
    return text


def _deliberate_commas(text: str) -> str:
    text = re.sub(r"\s*;\s*", ", ", text)
    text = re.sub(r"(?<=[A-Za-z])\s*:\s+(?=[A-Za-z])", ", ", text)
    return text


def _tidy(text: str) -> str:
    text = re.sub(r"(\b(?:[A-Z]\.){2,})\.", r"\1", text)
    protected, saved = _protect_initialisms(text)
    protected = re.sub(r"\s+([.,;:?!])", r"\1", protected)
    protected = re.sub(r"([,;:?!])(?=\S)", r"\1 ", protected)
    protected = re.sub(r"\.(?=[A-Za-z])", ". ", protected)
    protected = re.sub(r"\s+", " ", protected).strip()
    for key, value in saved.items():
        protected = protected.replace(key, value)
    protected = re.sub(r"\s+,", ",", protected)
    protected = re.sub(r",(?=\S)", ", ", protected)
    protected = re.sub(r",\s*,+", ",", protected)
    protected = re.sub(r"\s+", " ", protected).strip()
    return protected


def _protect_initialisms(text: str) -> tuple[str, dict[str, str]]:
    saved: dict[str, str] = {}

    def repl(match: re.Match[str]) -> str:
        key = f"\x00{len(saved)}\x00"
        saved[key] = match.group(0)
        return key

    return _INITIALISM.sub(repl, text), saved


def _is_serious(text: str) -> bool:
    return _WARNING_RE.search(text) is None and _SERIOUS_RE.search(text) is not None


def _pace(text: str) -> float:
    # Warning wins, then serious or research, then a greeting, otherwise normal.
    if _WARNING_RE.search(text):
        return 1.03
    if _SERIOUS_RE.search(text):
        return 0.97
    if _GREETING_RE.search(text):
        return 0.98
    return 1.0


def _clamp(speed: float) -> float:
    if speed < _SPEED_MIN:
        return _SPEED_MIN
    if speed > _SPEED_MAX:
        return _SPEED_MAX
    return speed
