"""Live research reports from fetched pages. No invented citations.

Search uses the public DuckDuckGo HTML endpoint. Pass search_fetch and
page_fetch in tests so nothing touches the network. Findings are not
written to the knowledge store here.
"""

from __future__ import annotations

import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Callable

from agent.data import memory_dir
from agent.guardrails import assert_memory_path
from agent.llm import LlmResult, chat_complete, llm_configured
from agent.tz import MANILA

SEARCH_ENDPOINT = "https://html.duckduckgo.com/html/"
PAGE_CAP = 4
EXCERPT_CAP = 480
_USER_AGENT = "GILVOR-research/1.0"


class ResearchError(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


@dataclass
class ResearchResult:
    ok: bool
    spoken: str
    card: dict[str, Any]
    sources: list[dict[str, str]] = field(default_factory=list)
    report_path: str | None = None
    error: str = ""
    step: str = ""
    model_status: str = "missing"
    model_detail: str = ""


def search_url(query: str) -> str:
    return SEARCH_ENDPOINT + "?" + urllib.parse.urlencode({"q": query})


def objective_from(text: str) -> str:
    cleaned = (text or "").strip()
    cleaned = re.sub(r"^\s*gilvor\s*,?\s*", "", cleaned, flags=re.I)
    cleaned = re.sub(
        r"^\s*(?:please\s+)?(?:research|look\s+up|look\s+into|compare)\s+",
        "",
        cleaned,
        flags=re.I,
    )
    return cleaned.strip() or (text or "").strip()


def default_fetch(url: str, timeout: float = 20.0) -> str:
    request = urllib.request.Request(
        url,
        headers={"User-Agent": _USER_AGENT},
        method="GET",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read(1_000_000)
            charset = response.headers.get_content_charset() or "utf-8"
            return raw.decode(charset, errors="replace")
    except urllib.error.HTTPError as exc:
        raise OSError(f"HTTP {exc.code}") from exc
    except urllib.error.URLError as exc:
        reason = getattr(exc, "reason", exc)
        raise OSError(str(reason)) from exc


def run_research(
    text: str,
    *,
    search_fetch: Callable[[str], str] | None = None,
    page_fetch: Callable[[str], str] | None = None,
    complete: Callable[[list[dict[str, str]]], LlmResult] | None = None,
    root: Path | None = None,
    now: datetime | None = None,
    on_step: Callable[[str], None] | None = None,
) -> ResearchResult:
    objective = objective_from(text)
    fetch_search = search_fetch or default_fetch
    fetch_page = page_fetch or default_fetch
    _step(on_step, "Understanding the objective")
    if not objective:
        return _failure("The research objective was empty. I will not invent sources.", "Understanding the objective")

    _step(on_step, "Searching")
    try:
        html = fetch_search(search_url(objective))
    except (OSError, urllib.error.URLError, TimeoutError, ValueError) as exc:
        message = str(exc).strip() or exc.__class__.__name__
        return _failure(
            f"Search failed ({message}). I will not invent sources.",
            "Search failed",
        )
    hits = parse_search_results(html)[: PAGE_CAP + 2]
    if not hits:
        return _failure(
            "Search returned no results. I will not invent sources.",
            "Search failed",
        )

    _step(on_step, "Reading sources")
    sources: list[dict[str, str]] = []
    errors: list[str] = []
    for hit in hits:
        if len(sources) >= PAGE_CAP:
            break
        url = hit["url"]
        try:
            page = fetch_page(url)
        except (OSError, urllib.error.URLError, TimeoutError, ValueError) as exc:
            errors.append(f"{url}: {exc}")
            continue
        extracted = extract_page(page)
        excerpt = (extracted["excerpt"] or hit.get("snippet") or "").strip()
        title = (extracted["title"] or hit.get("title") or url).strip()
        if not excerpt and not title:
            errors.append(f"{url}: empty page")
            continue
        sources.append(
            {
                "url": url,
                "title": title[:180],
                "excerpt": _clip(excerpt, EXCERPT_CAP),
            }
        )
    if not sources:
        detail = "; ".join(errors) or "no page returned text"
        return _failure(
            f"I could not fetch any source ({detail}). I will not invent sources.",
            "Reading sources",
        )

    _step(on_step, "Summarizing")
    llm = _summarize(objective, sources, complete)
    summary = _sanitize(llm.text, sources) if llm.status == "ok" else ""
    if not summary:
        summary = _excerpt_digest(sources)
    analysis, recommendations = _analysis_block(llm, summary)
    note = "" if llm.status == "ok" else llm.detail
    _step(on_step, "Writing the report")
    try:
        path = write_report(
            objective=objective,
            summary=summary,
            sources=sources,
            analysis=analysis,
            recommendations=recommendations,
            root=root,
            now=now,
            model_note=note,
        )
    except ResearchError as exc:
        return _failure(exc.message, "Writing the report")

    spoken = _spoken(summary, llm)
    if spoken.strip() == "Research report":
        spoken = "The report is ready, sir."
    error = "" if llm.status == "ok" else llm.detail
    card = _card(objective, sources, path, "Report written", error)
    card["model_status"] = llm.status
    card["model_detail"] = llm.detail
    return ResearchResult(
        ok=True,
        spoken=spoken,
        card=card,
        sources=sources,
        report_path=str(path),
        error=error,
        step="Report written",
        model_status=llm.status,
        model_detail=llm.detail,
    )


def write_report(
    *,
    objective: str,
    summary: str,
    sources: list[dict[str, str]],
    analysis: str,
    recommendations: str,
    root: Path | None = None,
    now: datetime | None = None,
    model_note: str = "",
) -> Path:
    fetched = [item for item in sources if (item.get("url") or "").startswith(("http://", "https://"))]
    if not fetched:
        raise ResearchError("Refusing to write a research report with no fetched sources.")
    current = _as_manila(now)
    folder = _research_dir(root)
    stamp = current.strftime("%Y%m%dT%H%M%S")
    path = folder / f"{stamp}-{_slug(objective)}.md"
    if root is None:
        path = assert_memory_path(path)
    findings = "\n".join(
        f"- [fact] {item['title']}: {item['excerpt']} (source: {item['url']})"
        for item in fetched
    )
    source_lines = "\n".join(f"- {item['title']} — {item['url']}" for item in fetched)
    note = f"\n- model: {model_note}\n" if model_note else "\n"
    body = (
        f"# Research — {objective}\n\n"
        f"- objective: {objective}\n"
        f"- saved_local: {current.strftime('%Y-%m-%d %H:%M')} Asia/Manila\n"
        f"{note}"
        f"## Executive summary\n\n{summary.strip()}\n\n"
        f"## Findings\n\n{findings}\n\n"
        f"## Sources\n\n{source_lines}\n\n"
        f"## Analysis\n\n{analysis.strip()}\n\n"
        f"## Recommendations\n\n{recommendations.strip()}\n"
    )
    path.write_text(body, encoding="utf-8")
    return path


def list_reports(root: Path | None = None, limit: int = 20) -> list[dict[str, str]]:
    folder = (Path(root) / "research") if root is not None else (memory_dir() / "research")
    if not folder.is_dir():
        return []
    files = sorted(folder.glob("*.md"), key=lambda item: item.stat().st_mtime, reverse=True)
    out: list[dict[str, str]] = []
    for path in files[:limit]:
        try:
            preview = path.read_text(encoding="utf-8")[:240]
        except OSError:
            continue
        out.append({"file": path.name, "path": str(path), "preview": preview})
    return out


def parse_search_results(html: str) -> list[dict[str, str]]:
    parser = _ResultParser()
    parser.feed(html or "")
    parser.close()
    seen: set[str] = set()
    results: list[dict[str, str]] = []
    for item in parser.results:
        url = item["url"]
        if url in seen or "duckduckgo.com" in urllib.parse.urlparse(url).netloc:
            continue
        seen.add(url)
        results.append(item)
    return results


def extract_page(html: str) -> dict[str, str]:
    parser = _PageParser()
    parser.feed(html or "")
    parser.close()
    title = " ".join(parser.title.split())
    excerpt = " ".join(" ".join(parser.parts).split())
    return {"title": title, "excerpt": _clip(excerpt, EXCERPT_CAP)}


def unwrap_url(href: str) -> str:
    raw = (href or "").strip()
    if raw.startswith("//"):
        raw = "https:" + raw
    parsed = urllib.parse.urlparse(raw)
    query = urllib.parse.parse_qs(parsed.query)
    if query.get("uddg"):
        raw = query["uddg"][0]
        parsed = urllib.parse.urlparse(raw)
    if parsed.scheme not in {"http", "https"}:
        return ""
    return raw


class _ResultParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.results: list[dict[str, str]] = []
        self._capture: str | None = None
        self._tag = ""
        self._href = ""
        self._buf: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr = {key: (value or "") for key, value in attrs}
        classes = attr.get("class", "").split()
        if tag == "a" and "result__a" in classes:
            self._capture = "title"
            self._tag = tag
            self._href = attr.get("href", "")
            self._buf = []
        elif "result__snippet" in classes:
            self._capture = "snippet"
            self._tag = tag
            self._buf = []

    def handle_endtag(self, tag: str) -> None:
        if self._capture is None or tag != self._tag:
            return
        text = " ".join("".join(self._buf).split())
        if self._capture == "title":
            url = unwrap_url(self._href)
            if url:
                self.results.append({"url": url, "title": text or url, "snippet": ""})
        elif self._capture == "snippet" and self.results and not self.results[-1]["snippet"]:
            self.results[-1]["snippet"] = text
        self._capture = None
        self._buf = []

    def handle_data(self, data: str) -> None:
        if self._capture is not None:
            self._buf.append(data)


class _PageParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title = ""
        self.parts: list[str] = []
        self._skip = 0
        self._in_title = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"script", "style", "noscript"}:
            self._skip += 1
        if tag == "title":
            self._in_title = True

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style", "noscript"} and self._skip:
            self._skip -= 1
        if tag == "title":
            self._in_title = False

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title += data
        elif not self._skip:
            self.parts.append(data)


def _summarize(
    objective: str,
    sources: list[dict[str, str]],
    complete: Callable[[list[dict[str, str]]], LlmResult] | None,
) -> LlmResult:
    packet = "\n\n".join(
        f"Title: {item['title']}\nURL: {item['url']}\nExcerpt: {item['excerpt']}"
        for item in sources
    )
    messages = [
        {
            "role": "system",
            "content": (
                "Summarize only the excerpts below. Label points as fact, opinion, "
                "or assumption. Do not add URLs, quotes, or claims that are not in the excerpts."
            ),
        },
        {
            "role": "user",
            "content": f"Objective: {objective}\n\nExcerpts:\n{packet}",
        },
    ]
    if complete is not None:
        return complete(messages)
    if not llm_configured():
        return LlmResult(status="missing", detail="GILVOR_LLM_BASE_URL/API_KEY unset")
    return chat_complete(messages, temperature=0.2, timeout=40.0)


def _analysis_block(llm: LlmResult, summary: str) -> tuple[str, str]:
    if llm.status == "ok" and summary:
        analysis = summary if "[opinion]" in summary.lower() or "[fact]" in summary.lower() else f"[opinion] {summary}"
        recommendations = (
            "[assumption] Recommendations are limited to what the fetched excerpts support."
        )
        return analysis, recommendations
    detail = llm.detail or llm.status
    analysis = (
        f"[assumption] No synthesis beyond the fetched excerpts, because the model "
        f"was not used ({detail})."
    )
    recommendations = "[fact] No recommendation was generated from a model."
    return analysis, recommendations


def _spoken(summary: str, llm: LlmResult) -> str:
    if llm.status == "missing":
        return (
            "Model missing. I saved excerpts from the pages I fetched and did not invent citations."
        )
    if llm.status != "ok":
        detail = llm.detail or "unknown error"
        return (
            f"The model call failed ({detail}). The report uses the fetched excerpts only."
        )
    parts = re.split(r"(?<=[.!?])\s+", " ".join(summary.split()))
    spoken = " ".join(part for part in parts[:2] if part).strip()
    if len(spoken) > 320:
        spoken = spoken[:317].rstrip() + "..."
    return spoken or "The fetched pages are summarized in the report."


def _excerpt_digest(sources: list[dict[str, str]]) -> str:
    return " ".join(
        f"[fact] {item['title']}: {item['excerpt']}"
        for item in sources
        if item.get("excerpt")
    )


def _sanitize(text: str, sources: list[dict[str, str]]) -> str:
    allowed = {item["url"] for item in sources}

    def replace(match: re.Match[str]) -> str:
        url = match.group(0).rstrip(").,")
        if url in allowed:
            return match.group(0)
        return ""

    return " ".join(re.sub(r"https?://\S+", replace, text or "").split())


def _card(
    objective: str,
    sources: list[dict[str, str]],
    path: Path | None,
    step: str,
    error: str,
) -> dict[str, Any]:
    return {
        "kind": "research_web",
        "title": "Research report",
        "subtitle": objective,
        "step": step,
        "path": str(path) if path else None,
        "items": [{"label": item["title"], "detail": item["url"]} for item in sources],
        "sources": sources,
        "error": error,
        "model_status": "",
        "model_detail": "",
        "note": "Sources are pages that were fetched. No citations were invented.",
    }


def _failure(message: str, step: str) -> ResearchResult:
    card = _card("", [], None, step, message)
    card["title"] = "Research unavailable"
    card["subtitle"] = "No fetched sources"
    card["items"] = []
    card["sources"] = []
    return ResearchResult(
        ok=False,
        spoken=message,
        card=card,
        sources=[],
        report_path=None,
        error=message,
        step=step,
        model_status="missing",
        model_detail=message,
    )


def _research_dir(root: Path | None) -> Path:
    if root is not None:
        folder = Path(root) / "research"
        folder.mkdir(parents=True, exist_ok=True)
        return folder
    folder = memory_dir() / "research"
    folder.mkdir(parents=True, exist_ok=True)
    return assert_memory_path(folder)


def _as_manila(now: datetime | None) -> datetime:
    current = now or datetime.now(MANILA)
    if current.tzinfo is None:
        return current.replace(tzinfo=MANILA)
    return current.astimezone(MANILA)


def _slug(text: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "-", text.strip().lower()).strip("-")
    return (cleaned or "research")[:48]


def _clip(text: str, limit: int) -> str:
    cleaned = " ".join((text or "").split())
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: limit - 3].rstrip() + "..."


def _step(callback: Callable[[str], None] | None, label: str) -> None:
    if callback is not None:
        callback(label)
