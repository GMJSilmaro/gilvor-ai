"""Dynamic greetings and the VoiceStudio TTS cache."""

from __future__ import annotations

import json
import os
import random
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agent import greeting, voice

EXPECTED: dict[str, str] = {
    "morning-1": (
        "Good morning, Sir Gilbert. I trust you've had a productive rest. "
        "Shall we get started?"
    ),
    "morning-2": (
        "Morning, sir. All systems are operational. What are we accomplishing today?"
    ),
    "morning-3": (
        "Good morning, sir Gilbert. Another day, another opportunity to make "
        "something extraordinary."
    ),
    "morning-4": "Rise and shine, sir. I've been standing by and awaiting your instructions.",
    "morning-5": "Good morning, sir. Your assistant is online and ready to serve.",
    "afternoon-1": "Good afternoon, Sir Gilbert. I hope the day has been treating you well.",
    "afternoon-2": "Welcome back, sir. Shall we continue where we left off?",
    "afternoon-3": "Good afternoon, sir. All systems are ready. What's our next objective?",
    "afternoon-4": (
        "Afternoon, sir Gilbert. I trust we're not planning to waste another "
        "productive day?"
    ),
    "afternoon-5": "Good afternoon, sir. At your service. What requires our attention?",
    "evening-1": "Good evening, Sir Gilbert. What can I do for you today?",
    "evening-2": "Evening, sir. I've been standing by. What shall we work on tonight?",
    "evening-3": "Welcome back, sir Gilbert. The evening is still young. What's the plan?",
    "evening-4": (
        "Good evening, sir. Shall we tackle something productive, or are we "
        "simply exploring?"
    ),
    "evening-5": "Good evening, sir. All systems operational. Awaiting your instructions.",
    "late-1": "Still awake, Sir Gilbert? I see we're not quite finished for today.",
    "late-2": "Good evening, sir. Burning the midnight oil again, I see.",
    "late-3": (
        "Welcome back, sir. The rest of the world may be asleep, but I'm always available."
    ),
    "late-4": "Sir Gilbert, working late again? I do hope there's a good reason.",
    "late-5": "At this hour, sir? Very well. Let's make this time worthwhile.",
    "personality-1": "Ah, Sir Gilbert. I was beginning to wonder when you'd need me again.",
    "personality-2": "There you are, sir. I was starting to enjoy the silence.",
    "personality-3": (
        "Welcome back, sir. Your computer and I have been getting along quite well."
    ),
    "personality-4": "At your service, sir. I assume we're doing something interesting today?",
    "personality-5": "Finally, sir. I was beginning to think you'd replaced me.",
    "personality-6": (
        "Good to see you again, sir. Shall we make some questionable decisions... "
        "strategically, of course?"
    ),
    "personality-7": (
        "Sir Gilbert. Excellent timing. Well, depending on what you're about to ask."
    ),
}

RESUME_IDS = {
    "afternoon-2",
    "evening-3",
    "late-3",
    "personality-1",
    "personality-2",
    "personality-3",
}

HOURS = {
    8: "morning",
    14: "afternoon",
    19: "evening",
    23: "late_night",
    2: "late_night",
}


def _pick(
    hour: int,
    path: Path,
    rng: random.Random,
    *,
    first_visit: bool = False,
    has_turns: bool = False,
    busy: bool = False,
    mode: str = "normal",
    resume: bool = False,
    wit_rate: float | None = 0.0,
    enabled: bool | None = None,
) -> dict | None:
    return greeting.select_greeting(
        hour,
        first_visit=first_visit,
        has_turns=has_turns,
        busy=busy,
        mode=mode,
        resume=resume,
        wit_rate=wit_rate,
        enabled=enabled,
        state_path=path,
        rng=rng,
    )


class BucketTests(unittest.TestCase):
    def test_named_hours(self) -> None:
        for hour, bucket in HOURS.items():
            self.assertEqual(greeting.bucket_for_hour(hour), bucket)

    def test_edges_and_invalid(self) -> None:
        self.assertEqual(greeting.bucket_for_hour(5), "morning")
        self.assertEqual(greeting.bucket_for_hour(11), "morning")
        self.assertEqual(greeting.bucket_for_hour(12), "afternoon")
        self.assertEqual(greeting.bucket_for_hour(17), "afternoon")
        self.assertEqual(greeting.bucket_for_hour(18), "evening")
        self.assertEqual(greeting.bucket_for_hour(21), "evening")
        self.assertEqual(greeting.bucket_for_hour(22), "late_night")
        self.assertEqual(greeting.bucket_for_hour(0), "late_night")
        self.assertEqual(greeting.bucket_for_hour(4), "late_night")
        for hour in (-1, 24, 99):
            with self.assertRaises(ValueError):
                greeting.bucket_for_hour(hour)
        with self.assertRaises(ValueError):
            greeting.bucket_for_hour(True)  # type: ignore[arg-type]


class GreetingSelectionTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.path = Path(self._tmp.name) / "greeting-state.json"
        self.rng = random.Random(11)
        self._env = patch.dict(
            os.environ,
            {"GILVOR_GREET_ON_LOAD": "1", "GILVOR_GREETING_WIT_RATE": "0.25"},
            clear=False,
        )
        self._env.start()

    def tearDown(self) -> None:
        self._env.stop()
        self._tmp.cleanup()

    def test_all_27_texts_are_unique_and_exact(self) -> None:
        self.assertEqual(len(EXPECTED), 27)
        self.assertEqual(len(set(EXPECTED.values())), 27)
        found: dict[str, str] = {}
        for hour, bucket in ((8, "morning"), (14, "afternoon"), (19, "evening"), (23, "late_night")):
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "state.json"
                rng = random.Random(3)
                for _ in range(5):
                    row = _pick(hour, path, rng, first_visit=True, wit_rate=0)
                    self.assertIsNotNone(row)
                    assert row is not None
                    self.assertEqual(row["bucket"], bucket)
                    self.assertEqual(row["kind"], "time")
                    self.assertEqual(row["text"], EXPECTED[row["id"]])
                    found[row["id"]] = row["text"]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "state.json"
            rng = random.Random(5)
            _pick(8, path, rng, first_visit=True, wit_rate=0)
            for _ in range(7):
                row = _pick(8, path, rng, first_visit=False, wit_rate=1, resume=False)
                self.assertIsNotNone(row)
                assert row is not None
                self.assertEqual(row["kind"], "personality")
                self.assertEqual(row["bucket"], "morning")
                self.assertEqual(row["text"], EXPECTED[row["id"]])
                found[row["id"]] = row["text"]
        self.assertEqual(found, EXPECTED)

    def test_hour_two_uses_late_night_lines(self) -> None:
        row = _pick(2, self.path, self.rng, first_visit=True)
        self.assertIsNotNone(row)
        assert row is not None
        self.assertEqual(row["bucket"], "late_night")
        self.assertTrue(row["id"].startswith("late-"))
        self.assertEqual(row["text"], EXPECTED[row["id"]])

    def test_no_immediate_repeat(self) -> None:
        previous = ""
        for _ in range(24):
            row = _pick(8, self.path, self.rng, first_visit=True, wit_rate=0)
            assert row is not None
            self.assertNotEqual(row["id"], previous)
            previous = row["id"]

    def test_bag_does_not_repeat_until_pool_is_exhausted(self) -> None:
        cycles: list[list[str]] = []
        for _ in range(3):
            cycle: list[str] = []
            for _index in range(5):
                row = _pick(14, self.path, self.rng, first_visit=True, wit_rate=0)
                assert row is not None
                self.assertEqual(row["bucket"], "afternoon")
                cycle.append(row["id"])
            self.assertEqual(len(cycle), len(set(cycle)))
            self.assertEqual(set(cycle), {f"afternoon-{index}" for index in range(1, 6)})
            cycles.append(cycle)
        self.assertNotEqual(cycles[0][-1], cycles[1][0])
        self.assertNotEqual(cycles[1][-1], cycles[2][0])

    def test_first_visit_never_returns_personality(self) -> None:
        _pick(8, self.path, self.rng, first_visit=True, wit_rate=0)
        for hour in (8, 14, 19, 23, 2):
            for _ in range(4):
                row = _pick(hour, self.path, self.rng, first_visit=True, wit_rate=1, resume=True)
                assert row is not None
                self.assertEqual(row["kind"], "time")
                self.assertFalse(row["id"].startswith("personality-"))
                self.assertEqual(row["bucket"], HOURS[hour])

    def test_has_turns_and_busy_return_none(self) -> None:
        self.assertIsNone(_pick(8, self.path, self.rng, first_visit=True, has_turns=True))
        self.assertIsNone(_pick(8, self.path, self.rng, first_visit=True, busy=True))
        self.assertIsNone(
            _pick(8, self.path, self.rng, first_visit=False, has_turns=True, resume=True)
        )
        self.assertFalse(self.path.exists())

    def test_resume_uses_only_the_welcome_back_set(self) -> None:
        _pick(8, self.path, self.rng, first_visit=True, wit_rate=0)
        seen: list[str] = []
        for _ in range(12):
            row = _pick(19, self.path, self.rng, first_visit=False, resume=True, wit_rate=1)
            assert row is not None
            self.assertEqual(row["kind"], "resume")
            self.assertEqual(row["bucket"], "evening")
            self.assertIn(row["id"], RESUME_IDS)
            self.assertEqual(row["text"], EXPECTED[row["id"]])
            seen.append(row["id"])
        self.assertEqual(set(seen[:6]), RESUME_IDS)
        for earlier, later in zip(seen, seen[1:]):
            self.assertNotEqual(earlier, later)

    def test_last_id_is_not_chosen_from_another_bag(self) -> None:
        self.path.write_text(
            json.dumps(
                {
                    "last_id": "afternoon-2",
                    "bags": {
                        "resume": [
                            "afternoon-2",
                            "evening-3",
                            "late-3",
                            "personality-1",
                            "personality-2",
                            "personality-3",
                        ]
                    },
                }
            ),
            encoding="utf-8",
        )
        row = _pick(14, self.path, random.Random(0), first_visit=False, resume=True)
        assert row is not None
        self.assertEqual(row["kind"], "resume")
        self.assertNotEqual(row["id"], "afternoon-2")
        self.assertIn(row["id"], RESUME_IDS)

    def test_serious_mode_never_returns_personality(self) -> None:
        _pick(8, self.path, self.rng, first_visit=True, wit_rate=0)
        for _ in range(16):
            row = _pick(
                14,
                self.path,
                self.rng,
                first_visit=False,
                mode="serious",
                wit_rate=1,
                resume=False,
            )
            assert row is not None
            self.assertEqual(row["kind"], "time")
            self.assertEqual(row["bucket"], "afternoon")
            self.assertFalse(row["id"].startswith("personality-"))

    def test_return_visit_uses_wit_rate(self) -> None:
        _pick(8, self.path, self.rng, first_visit=True, wit_rate=0)
        witty = _pick(8, self.path, random.Random(1), first_visit=False, wit_rate=1, resume=False)
        assert witty is not None
        self.assertEqual(witty["kind"], "personality")
        plain = _pick(8, self.path, random.Random(1), first_visit=False, wit_rate=0, resume=False)
        assert plain is not None
        self.assertEqual(plain["kind"], "time")

    def test_greet_on_load_zero_returns_none(self) -> None:
        with patch.dict(os.environ, {"GILVOR_GREET_ON_LOAD": "0"}, clear=False):
            self.assertIsNone(_pick(8, self.path, self.rng, first_visit=True))
            self.assertIsNone(
                greeting.select_greeting(
                    8,
                    first_visit=True,
                    has_turns=False,
                    busy=False,
                    state_path=self.path,
                )
            )
            self.assertFalse(self.path.exists())
            forced = _pick(8, self.path, self.rng, first_visit=True, enabled=True)
        self.assertIsNotNone(forced)

    def test_wit_rate_env_default(self) -> None:
        _pick(8, self.path, self.rng, first_visit=True, wit_rate=0)
        with patch.dict(os.environ, {"GILVOR_GREETING_WIT_RATE": "1"}, clear=False):
            row = greeting.select_greeting(
                8,
                first_visit=False,
                has_turns=False,
                busy=False,
                state_path=self.path,
                rng=random.Random(2),
            )
        assert row is not None
        self.assertEqual(row["kind"], "personality")


class _BytesResponse:
    def __init__(self, raw: bytes) -> None:
        self._raw = raw
        self.status = 200

    def __enter__(self) -> "_BytesResponse":
        return self

    def __exit__(self, *args: object) -> bool:
        return False

    def read(self) -> bytes:
        return self._raw


class TtsCacheTests(unittest.TestCase):
    def test_second_speak_is_a_cache_hit(self) -> None:
        posts: list[bytes] = []

        def fake_urlopen(req: object, timeout: float = 0) -> _BytesResponse:
            method = getattr(req, "get_method", lambda: "GET")()
            if method == "GET":
                return _BytesResponse(b'{"status":"ok"}')
            posts.append(bytes(getattr(req, "data")))
            return _BytesResponse(b"ID3cached")

        with tempfile.TemporaryDirectory() as tmp:
            env = {
                "VOICESTUDIO_BASE_URL": "http://127.0.0.1:3900/elevenlabs",
                "VOICESTUDIO_TTS_MODEL": "kittentts",
                "VOICESTUDIO_VOICE_ID": "expr-voice-5-m",
                "VOICESTUDIO_TTS_SPEED": "0.9",
                "GILVOR_TTS_CACHE_DIR": tmp,
            }
            with patch.dict(os.environ, env, clear=False):
                with patch("agent.voice.urllib.request.urlopen", fake_urlopen):
                    first = voice.speak("Good morning, sir.")
                    self.assertEqual(voice.last_tts_cache_status(), "miss")
                    second = voice.speak("Good morning, sir.")
                    self.assertEqual(voice.last_tts_cache_status(), "hit")
                    self.assertEqual(len(posts), 1)
                    voice.speak("A different line, sir.")
                    self.assertEqual(voice.last_tts_cache_status(), "miss")
        self.assertEqual(first, b"ID3cached")
        self.assertEqual(second, first)
        self.assertEqual(len(posts), 2)
        body = json.loads(posts[0])
        self.assertEqual(body["text"], "Good morning, sir.")
        self.assertEqual(body["model_id"], "kittentts")
        self.assertAlmostEqual(body["voice_settings"]["speed"], 0.95)
        self.assertEqual(set(body["voice_settings"]), {"speed"})


if __name__ == "__main__":
    unittest.main()
