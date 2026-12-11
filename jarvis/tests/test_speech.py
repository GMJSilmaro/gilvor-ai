"""Speech preparation: wording for TTS and conversational pace. No network."""

from __future__ import annotations

import unittest

from agent.speech import prepare

TELEMETRY = "Your system is operational. CPU: 45%. RAM: 8GB. 3 tasks pending."
TELEMETRY_SPOKEN = (
    "Your system is operating normally. "
    "C.P.U. utilization is at forty-five percent, "
    "eight gigabytes of R.A.M., and three tasks are still pending."
)

PERSONA = (
    (
        "Good evening, Sir Gilbert. All systems are operational. "
        "I've been standing by and I'm ready to assist you.",
        0.98,
    ),
    (
        "Sir, I've completed the research. I found three important developments "
        "that deserve your attention. Allow me to walk you through the findings.",
        0.97,
    ),
    (
        "Serious mode activated. I'm analyzing the available information, "
        "verifying the sources, and preparing a comprehensive intelligence report.",
        0.97,
    ),
    (
        "Of course, sir. I've taken care of that. "
        "Is there anything else you'd like me to investigate?",
        1.0,
    ),
    (
        "Your processor utilization is currently at forty-five percent, "
        "and memory consumption is within normal operating limits.",
        1.0,
    ),
)


class SpeechPrepareTests(unittest.TestCase):
    def test_telemetry_becomes_connected_speech(self) -> None:
        spoken, speed = prepare(TELEMETRY)
        self.assertEqual(spoken, TELEMETRY_SPOKEN)
        self.assertIn("forty-five percent", spoken)
        self.assertIn("gigabytes", spoken)
        self.assertIn("three tasks", spoken)
        self.assertIn("operating normally", spoken)
        for banned in ("45%", "8GB", "8 GB", "CPU:", "RAM:", "**", "##", "`", "http"):
            self.assertNotIn(banned, spoken)
        self.assertNotRegex(spoken, r"\s{2,}")
        self.assertNotIn("\n", spoken)
        self.assertEqual(speed, 1.0)

        self.assertEqual(
            prepare("CPU: 45%")[0],
            "C.P.U. utilization is at forty-five percent.",
        )
        self.assertEqual(prepare("RAM: 8GB")[0], "Eight gigabytes of R.A.M.")
        self.assertEqual(prepare("RAM: 8 GB")[0], "Eight gigabytes of R.A.M.")
        self.assertEqual(prepare("3 tasks pending")[0], "three tasks are still pending.")

    def test_markdown_and_urls_are_not_read(self) -> None:
        raw = "\n".join(
            (
                "## Status update",
                "See [the quarterly report](https://example.com/report) today.",
                "The **panel** is *quiet*.",
                "https://example.com/only-this",
                "```python",
                "print('FENCECONTENT')",
                "```",
                "A raw https://example.com/path address stays out.",
                "Use `inline code` here.",
                "- First bullet",
                "* Second bullet",
            )
        )
        spoken, speed = prepare(raw)
        self.assertIn("Status update", spoken)
        self.assertIn("the quarterly report", spoken)
        self.assertIn("panel", spoken)
        self.assertIn("quiet", spoken)
        self.assertIn("a link", spoken)
        self.assertIn("inline code", spoken)
        self.assertIn("First bullet", spoken)
        self.assertIn("Second bullet", spoken)
        self.assertIn("A raw", spoken)
        for banned in (
            "https://",
            "http://",
            "example.com",
            "FENCECONTENT",
            "```",
            "##",
            "**",
            "`",
            "](",
        ):
            self.assertNotIn(banned, spoken)
        self.assertNotRegex(spoken, r"\s{2,}")
        self.assertGreaterEqual(speed, 0.95)
        self.assertLessEqual(speed, 1.05)
        self.assertEqual(prepare("https://example.com/only")[0], "a link")

    def test_persona_lines_stay_connected(self) -> None:
        for line, pace in PERSONA:
            spoken, speed = prepare(line)
            self.assertIsInstance(spoken, str)
            self.assertEqual(spoken, line)
            self.assertEqual(speed, pace)
            self.assertNotIn("<", spoken)
            self.assertNotIn("/>", spoken)
            self.assertNotRegex(spoken, r"\s{2,}")
            self.assertNotIn("\n", spoken)
            token = "Sir" if "Sir" in line else "sir" if "sir" in line else line[:8]
            self.assertIn(token, spoken)

    def test_speed_stays_within_conversational_range(self) -> None:
        samples = [
            "",
            "   \n\t",
            TELEMETRY,
            "Good morning, sir.",
            "Good afternoon. Standing by.",
            "Greetings.",
            "Warning. The backup failed.",
            "This is an urgent alert.",
            "Careful, that attempt failed.",
            "Serious mode activated.",
            "I am analyzing the research findings.",
            "The intelligence report is ready.",
            "Good evening. The research findings are in.",
            "Of course, sir.",
            "Hello — the CPU load is fine.",
            "https://example.com",
            "```\nsecret\n```",
        ]
        for sample in samples:
            spoken, speed = prepare(sample)
            self.assertIsInstance(spoken, str)
            self.assertGreaterEqual(speed, 0.95)
            self.assertLessEqual(speed, 1.05)
            self.assertNotIn("<speak", spoken.lower())
        self.assertEqual(prepare("")[0], "")
        self.assertEqual(prepare(" \n\t "), ("", 1.0))
        self.assertEqual(prepare("Warning. The backup failed.")[1], 1.03)
        self.assertEqual(prepare("Good evening. The research findings are in.")[1], 0.97)
        self.assertEqual(prepare("Good morning. I am standing by.")[1], 0.98)
        self.assertEqual(prepare("Of course, sir.")[1], 1.0)

    def test_quantities_times_currency_and_dashes(self) -> None:
        spoken, speed = prepare(
            "The meeting is at 3:45 PM on 11 December 2026 and costs $20 or GBP 5."
        )
        self.assertIn("three forty-five P.M.", spoken)
        self.assertIn("the eleventh of December, twenty twenty-six", spoken)
        self.assertIn("twenty dollars", spoken)
        self.assertIn("five pounds", spoken)
        self.assertNotIn("3:45", spoken)
        self.assertNotIn("$", spoken)
        self.assertNotIn("GBP", spoken)
        self.assertGreaterEqual(speed, 0.95)
        self.assertLessEqual(speed, 1.05)

        named, _ = prepare("Sir Gilbert has 2 notes.")
        self.assertIn("Sir Gilbert", named)
        self.assertIn("two notes", named)
        self.assertNotIn("2", named)

        paused, _ = prepare("Wait — the CPU load is fine.")
        self.assertEqual(paused, "Wait, the C.P.U. load is fine.")
        kept, _ = prepare("I've — I'm ready.")
        self.assertIn("I've", kept)
        self.assertIn("I'm", kept)
        self.assertNotIn("—", kept)

        research, pace = prepare("Research findings: alpha; beta.")
        self.assertEqual(pace, 0.97)
        self.assertEqual(research, "Research findings, alpha, beta.")


if __name__ == "__main__":
    unittest.main()
