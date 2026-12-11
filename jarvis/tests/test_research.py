"""Research reports use fetched pages only. No live DuckDuckGo calls."""

from __future__ import annotations

import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from agent.llm import LlmResult
from agent.research import ResearchError, run_research, write_report
from agent.tools import research_web
from agent.tz import MANILA

NOW = datetime(2026, 12, 11, 21, 6, tzinfo=MANILA)
HTML = """
<html><body>
<a class="result__a" href="https://duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fai&amp;rut=1">AI News</a>
<a class="result__snippet">Models shipped this week.</a>
<a class="result__a" href="https://example.org/agents">Agents</a>
<a class="result__snippet">A comparison of coding agents.</a>
</body></html>
"""
PAGE = """
<html><head><title>AI News</title></head>
<body><p>Models shipped this week from the lab.</p></body></html>
"""


class ResearchTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_report_without_sources_fails(self) -> None:
        with self.assertRaises(ResearchError):
            write_report(
                objective="empty",
                summary="nothing",
                sources=[],
                analysis="[assumption] none",
                recommendations="[fact] none",
                root=self.root,
                now=NOW,
            )
        self.assertEqual(list(self.root.rglob("*.md")), [])

    def test_search_failure_returns_the_error_and_no_urls(self) -> None:
        def boom(url: str) -> str:
            self.assertTrue(url.startswith("https://html.duckduckgo.com/html/?q="))
            raise OSError("timed out")

        with patch("agent.research.urllib.request.urlopen") as urlopen:
            result = run_research(
                "research the latest AI developments",
                search_fetch=boom,
                page_fetch=lambda url: PAGE,
                root=self.root,
                now=NOW,
                complete=lambda messages: LlmResult(status="missing", detail="unset"),
            )
        urlopen.assert_not_called()
        self.assertFalse(result.ok)
        self.assertEqual(result.sources, [])
        self.assertIsNone(result.report_path)
        self.assertIn("timed out", result.spoken)
        self.assertNotIn("http://", result.spoken)
        self.assertNotIn("https://", result.spoken)
        self.assertEqual(result.card["items"], [])

    def test_fetched_report_keeps_real_urls_and_drops_invented_ones(self) -> None:
        seen: list[str] = []

        def search_fetch(url: str) -> str:
            self.assertTrue(url.startswith("https://html.duckduckgo.com/html/?q="))
            self.assertIn("latest", url.lower())
            return HTML

        def page_fetch(url: str) -> str:
            seen.append(url)
            if url == "https://example.org/agents":
                raise OSError("connection refused")
            return PAGE

        def complete(messages: list[dict[str, str]]) -> LlmResult:
            blob = messages[-1]["content"]
            self.assertIn("https://example.com/ai", blob)
            self.assertNotIn("https://example.org/agents", blob)
            return LlmResult(
                status="ok",
                text="See https://evil.example/fake for more. The excerpt says models shipped.",
            )

        with patch("agent.research.urllib.request.urlopen") as urlopen:
            result = run_research(
                "research the latest AI developments",
                search_fetch=search_fetch,
                page_fetch=page_fetch,
                complete=complete,
                root=self.root,
                now=NOW,
            )
        urlopen.assert_not_called()
        self.assertEqual(seen, ["https://example.com/ai", "https://example.org/agents"])
        self.assertTrue(result.ok)
        self.assertEqual([item["url"] for item in result.sources], ["https://example.com/ai"])
        assert result.report_path is not None
        body = Path(result.report_path).read_text(encoding="utf-8")
        self.assertIn("https://example.com/ai", body)
        self.assertNotIn("evil.example", body)
        self.assertNotIn("https://example.org/agents", body)
        self.assertIn("2026-12-11 21:06", body)
        self.assertIn("Asia/Manila", body)
        self.assertIn("## Executive summary", body)
        self.assertIn("## Findings", body)
        self.assertIn("## Sources", body)
        self.assertIn("## Analysis", body)
        self.assertIn("## Recommendations", body)
        self.assertIn("[fact]", body)
        self.assertNotIn("evil.example", result.spoken)
        self.assertNotEqual(result.spoken.strip(), result.card["title"].strip())
        self.assertFalse((self.root / "knowledge.sqlite").exists())

    def test_model_missing_keeps_excerpts_and_the_real_error(self) -> None:
        result = run_research(
            "compare the latest AI coding agents",
            search_fetch=lambda url: HTML,
            page_fetch=lambda url: PAGE,
            complete=lambda messages: LlmResult(
                status="missing",
                detail="GILVOR_LLM_BASE_URL/API_KEY unset",
            ),
            root=self.root,
            now=NOW,
        )
        self.assertTrue(result.ok)
        self.assertIn("Model missing", result.spoken)
        self.assertIn("GILVOR_LLM_BASE_URL/API_KEY unset", result.error)
        self.assertIn("Models shipped this week from the lab.", result.sources[0]["excerpt"])
        assert result.report_path is not None
        body = Path(result.report_path).read_text(encoding="utf-8")
        self.assertIn("GILVOR_LLM_BASE_URL/API_KEY unset", body)

    def test_unfetched_pages_do_not_become_a_report(self) -> None:
        result = run_research(
            "research ai",
            search_fetch=lambda url: HTML,
            page_fetch=lambda url: (_ for _ in ()).throw(OSError("empty")),
            root=self.root,
            now=NOW,
        )
        self.assertFalse(result.ok)
        self.assertEqual(result.sources, [])
        self.assertIsNone(result.report_path)
        self.assertIn("empty", result.spoken)

    def test_research_web_delegates_and_keeps_spoken_off_the_title(self) -> None:
        from agent.research import ResearchResult

        fake = ResearchResult(
            ok=False,
            spoken="Search failed (down). I will not invent sources.",
            card={
                "kind": "research_web",
                "title": "Research unavailable",
                "items": [],
                "sources": [],
                "path": None,
                "step": "Search failed",
                "error": "down",
            },
            sources=[],
            report_path=None,
            error="down",
            step="Search failed",
            model_status="missing",
            model_detail="down",
        )
        with patch("agent.tools.run_research", return_value=fake) as runner:
            result = research_web("research ai", index=None)
        runner.assert_called_once()
        self.assertNotEqual(result.spoken.strip(), result.card["title"].strip())
        self.assertEqual(result.card["items"], [])
        self.assertNotIn("http", result.spoken)


if __name__ == "__main__":
    unittest.main()
