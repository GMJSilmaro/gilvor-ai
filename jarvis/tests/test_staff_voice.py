"""Staff overlays, VoiceStudio loopback, meeting LLM gate. No network spend."""

from __future__ import annotations

import email.message
import io
import json
import os
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

from agent import llm, staff, voice
from agent.data import memory_dir
from agent.meeting import start_meeting
from agent.staff import initials_for, list_staff, patch_staff


class StaffRosterTests(unittest.TestCase):
    def setUp(self) -> None:
        self.override = memory_dir() / "staff-overrides.json"
        self._previous = self.override.read_text(encoding="utf-8") if self.override.is_file() else None

    def tearDown(self) -> None:
        if self._previous is None:
            if self.override.is_file():
                self.override.unlink()
        else:
            self.override.write_text(self._previous, encoding="utf-8")

    def test_factory_tree_has_ai_roles_only(self) -> None:
        rows = {row["id"]: row for row in list_staff()}
        self.assertEqual(
            list(rows),
            ["you", "gilvor", "architect", "forge", "signal", "sentinel", "quill"],
        )
        self.assertFalse(rows["you"]["renameable"])
        self.assertTrue(rows["architect"]["ai"])
        self.assertEqual(rows["you"]["status"], "you")

    def test_rename_writes_memory_overlay_and_reset(self) -> None:
        updated = patch_staff("forge", {"callsign": "Anvil", "role": "Builder"})
        self.assertEqual(updated["id"], "forge")
        self.assertEqual(updated["callsign"], "Anvil")
        self.assertEqual(updated["initials"], "AN")
        data = json.loads(Path(memory_dir() / "staff-overrides.json").read_text(encoding="utf-8"))
        self.assertEqual(data["forge"]["callsign"], "Anvil")
        reset = patch_staff("forge", {"reset": True})
        self.assertEqual(reset["callsign"], "Forge")

    def test_you_card_not_renameable(self) -> None:
        with self.assertRaises(staff.StaffError):
            patch_staff("you", {"callsign": "Nope"})

    def test_initials(self) -> None:
        self.assertEqual(initials_for("GILVOR"), "GI")
        self.assertEqual(initials_for("Chief of staff"), "CO")


class _IsolatedTtsCache:
    """Keep speak() tests on a fresh cache so the first clip still posts."""

    def setUp(self) -> None:
        self._tts_cache = tempfile.TemporaryDirectory()
        self._tts_cache_env = patch.dict(
            os.environ,
            {"GILVOR_TTS_CACHE_DIR": self._tts_cache.name},
            clear=False,
        )
        self._tts_cache_env.start()

    def tearDown(self) -> None:
        self._tts_cache_env.stop()
        self._tts_cache.cleanup()


def _prepared_line(text: str) -> tuple[str, float]:
    """Stand-in for speech.prepare so these tests ignore prose rules."""
    return (f"{text} spoken", 1.0)


class VoiceLoopbackTests(_IsolatedTtsCache, unittest.TestCase):
    def setUp(self) -> None:
        super().setUp()
        self._prepare = patch("agent.voice.speech.prepare", side_effect=_prepared_line)
        self._prepare.start()

    def tearDown(self) -> None:
        self._prepare.stop()
        super().tearDown()

    def test_rejects_cloud_elevenlabs(self) -> None:
        with patch.dict(os.environ, {"VOICESTUDIO_BASE_URL": "https://api.elevenlabs.io"}, clear=False):
            with self.assertRaises(voice.VoiceError) as ctx:
                voice.voice_base_url()
            self.assertEqual(ctx.exception.code, "non_loopback")
            status = voice.voice_status()
            self.assertFalse(status.configured)

    def test_default_voice_id(self) -> None:
        with patch.dict(
            os.environ,
            {
                "VOICESTUDIO_BASE_URL": "http://127.0.0.1:3900/elevenlabs",
                "VOICESTUDIO_TTS_MODEL": "",
                "VOICESTUDIO_VOICE_ID": "",
                "ELEVENLABS_API_KEY": "not-sent-to-loopback",
                "VOICESTUDIO_API_KEY": "not-sent-to-loopback",
            },
            clear=False,
        ):
            self.assertEqual(voice.voice_base_url(), "http://127.0.0.1:3900/elevenlabs")
            self.assertEqual(voice.DEFAULT_TTS_MODEL, "sherpa-onnx")
            self.assertEqual(voice.DEFAULT_VOICE_ID, "default")
            self.assertEqual(voice.DEFAULT_TTS_SPEED, 1.0)
            status = voice.voice_status()
            self.assertEqual(status.voice_id, "default")
            self.assertEqual(status.tts_model, "sherpa-onnx")
            self.assertNotIn("xi-api-key", voice._auth_headers())

    def test_speak_requests_mp3_output_format(self) -> None:
        captured: dict[str, object] = {}

        class _FakeAudio:
            def __enter__(self) -> "_FakeAudio":
                return self

            def __exit__(self, *args: object) -> bool:
                return False

            def read(self) -> bytes:
                return b"ID3mp3"

        def fake_urlopen(req: object, timeout: float = 0) -> _FakeAudio:
            captured["url"] = getattr(req, "full_url", "")
            captured["body"] = getattr(req, "data", b"")
            headers = {str(key).lower(): value for key, value in req.header_items()}  # type: ignore[attr-defined]
            captured["headers"] = headers
            return _FakeAudio()

        status = voice.VoiceStatus(
            configured=True,
            stt_model="sherpa-whisper-tiny",
            tts_model="sherpa-onnx",
            voice_id="default",
            base="http://127.0.0.1:3900/elevenlabs",
        )
        with patch.object(voice, "_require_studio", return_value=status):
            with patch("agent.voice.urllib.request.urlopen", fake_urlopen):
                audio = voice.speak("Hello sir")
        self.assertEqual(audio, b"ID3mp3")
        url = str(captured["url"])
        self.assertIn("http://127.0.0.1:3900/elevenlabs/v1/text-to-speech/default", url)
        self.assertIn("output_format=mp3_44100_128", url)
        headers = captured["headers"]
        assert isinstance(headers, dict)
        self.assertNotIn("xi-api-key", headers)
        self.assertNotIn("authorization", headers)
        posted = json.loads(captured["body"])
        self.assertEqual(posted["text"], "Hello sir spoken")
        self.assertEqual(posted["model_id"], "sherpa-onnx")


class _BytesResponse:
    def __init__(self, raw: bytes, status: int = 200) -> None:
        self._raw = raw
        self.status = status

    def __enter__(self) -> "_BytesResponse":
        return self

    def __exit__(self, *args: object) -> bool:
        return False

    def read(self) -> bytes:
        return self._raw


def _http_error(
    url: str,
    code: int,
    body: bytes,
    retry_after: str | None = None,
) -> urllib.error.HTTPError:
    headers = email.message.Message()
    if retry_after is not None:
        headers["Retry-After"] = retry_after
    return urllib.error.HTTPError(url, code, "error", headers, io.BytesIO(body))


def _voice_env(**overrides: str) -> dict[str, str]:
    env = {
        "VOICESTUDIO_BASE_URL": "http://127.0.0.1:3900/elevenlabs",
        "VOICESTUDIO_TTS_MODEL": "",
        "VOICESTUDIO_VOICE_ID": "",
        "VOICESTUDIO_TTS_SPEED": "",
        "ELEVENLABS_API_KEY": "not-sent-to-loopback",
        "VOICESTUDIO_API_KEY": "not-sent-to-loopback",
    }
    env.update(overrides)
    return env


class VoiceReadyAndQueueTests(_IsolatedTtsCache, unittest.TestCase):
    def setUp(self) -> None:
        super().setUp()
        self._prepare = patch("agent.voice.speech.prepare", side_effect=_prepared_line)
        self._prepare.start()

    def tearDown(self) -> None:
        self._prepare.stop()
        super().tearDown()

    def test_starting_health_is_not_configured(self) -> None:
        cases = ("response", "http-error")
        for case in cases:
            with self.subTest(case=case):

                def fake_urlopen(req: object, timeout: float = 0, case: str = case) -> object:
                    url = str(getattr(req, "full_url", ""))
                    self.assertTrue(url.endswith("/health"), url)
                    self.assertNotIn("/elevenlabs/health", url)
                    raw = b'{"status":"starting","label":"Loading ML runtime (PyTorch)"}'
                    if case == "http-error":
                        raise _http_error(url, 503, raw)
                    return _BytesResponse(raw, status=200)

                with patch.dict(os.environ, _voice_env(), clear=False):
                    with patch("agent.voice.urllib.request.urlopen", fake_urlopen):
                        status = voice.voice_status()
                self.assertFalse(status.configured)
                self.assertEqual(status.detail, "VoiceStudio is still loading PyTorch.")

    def test_refused_socket_is_not_configured(self) -> None:
        def fake_urlopen(req: object, timeout: float = 0) -> object:
            raise urllib.error.URLError(ConnectionRefusedError("refused"))

        with patch.dict(os.environ, _voice_env(), clear=False):
            with patch("agent.voice.urllib.request.urlopen", fake_urlopen):
                status = voice.voice_status()
        self.assertFalse(status.configured)
        self.assertEqual(
            status.detail,
            "VoiceStudio stopped and is not reachable on 127.0.0.1:3900. "
            "Start it separately (do not vendor it here). Text chat still works.",
        )
        self.assertNotIn("PyTorch", status.detail)

    def test_speak_sends_sherpa_voice_and_speed(self) -> None:
        captured: list[object] = []

        def fake_urlopen(req: object, timeout: float = 0) -> _BytesResponse:
            if getattr(req, "get_method", lambda: "")() == "GET":
                return _BytesResponse(b'{"status":"ok"}')
            captured.append(req)
            return _BytesResponse(b"ID3mp3")

        with patch.dict(os.environ, _voice_env(), clear=False):
            with patch("agent.voice.urllib.request.urlopen", fake_urlopen):
                audio = voice.speak("Hello sir")
        self.assertEqual(audio, b"ID3mp3")
        self.assertEqual(len(captured), 1)
        req = captured[0]
        url = str(getattr(req, "full_url", ""))
        self.assertIn("/v1/text-to-speech/default", url)
        self.assertIn("output_format=mp3_44100_128", url)
        self.assertNotIn("api.elevenlabs.io", url)
        body = json.loads(getattr(req, "data"))
        self.assertEqual(body["text"], "Hello sir spoken")
        self.assertEqual(body["model_id"], "sherpa-onnx")
        self.assertEqual(set(body["voice_settings"]), {"speed"})
        self.assertIsInstance(body["voice_settings"]["speed"], float)
        self.assertAlmostEqual(body["voice_settings"]["speed"], 1.0)
        raw = getattr(req, "data").decode("utf-8")
        self.assertNotIn("stability", raw)
        self.assertNotIn("similarity_boost", raw)
        self.assertNotIn("style", raw)
        headers = {str(key).lower(): value for key, value in req.header_items()}  # type: ignore[attr-defined]
        self.assertNotIn("xi-api-key", headers)
        self.assertNotIn("authorization", headers)

        captured.clear()
        with patch.dict(os.environ, _voice_env(VOICESTUDIO_VOICE_ID="kit-override"), clear=False):
            with patch("agent.voice.urllib.request.urlopen", fake_urlopen):
                voice.speak("Hello sir")
        override_url = str(getattr(captured[0], "full_url", ""))
        self.assertIn("/v1/text-to-speech/kit-override", override_url)

    def test_429_then_200_returns_audio_once(self) -> None:
        posts: list[bytes] = []

        def fake_urlopen(req: object, timeout: float = 0) -> _BytesResponse:
            if getattr(req, "get_method", lambda: "")() == "GET":
                return _BytesResponse(b'{"status":"ok"}')
            data = bytes(getattr(req, "data"))
            posts.append(data)
            headers = {str(key).lower(): value for key, value in req.header_items()}  # type: ignore[attr-defined]
            self.assertNotIn("xi-api-key", headers)
            if len(posts) == 1:
                raise _http_error(str(getattr(req, "full_url", "")), 429, b'{"detail":"queued"}', "30")
            if len(posts) > 2:
                raise AssertionError("speak retried more than once")
            return _BytesResponse(b"ID3mp3")

        with patch.dict(os.environ, _voice_env(), clear=False):
            with patch("agent.voice.urllib.request.urlopen", fake_urlopen):
                with patch("agent.voice.time.sleep") as sleep:
                    audio = voice.speak("Hold on")
        self.assertEqual(audio, b"ID3mp3")
        self.assertEqual(len(posts), 2)
        self.assertEqual(posts[0], posts[1])
        body = json.loads(posts[0])
        self.assertEqual(body["text"], "Hold on spoken")
        self.assertEqual(body["model_id"], "sherpa-onnx")
        self.assertAlmostEqual(body["voice_settings"]["speed"], 1.0)
        sleep.assert_called_once()
        self.assertEqual(sleep.call_args.args[0], 8.0)
        self.assertEqual(voice._capped_retry_seconds("30"), 8.0)
        self.assertEqual(voice._capped_retry_seconds("2"), 2.0)

    def test_second_429_is_busy_and_does_not_loop(self) -> None:
        posts = {"n": 0}

        def fake_urlopen(req: object, timeout: float = 0) -> _BytesResponse:
            if getattr(req, "get_method", lambda: "")() == "GET":
                return _BytesResponse(b'{"status":"ok"}')
            posts["n"] += 1
            if posts["n"] > 2:
                raise AssertionError("speak retried more than once")
            raise _http_error(str(getattr(req, "full_url", "")), 429, b'{"detail":"queued"}', "30")

        with patch.dict(os.environ, _voice_env(), clear=False):
            with patch("agent.voice.urllib.request.urlopen", fake_urlopen):
                with patch("agent.voice.time.sleep") as sleep:
                    with self.assertRaises(voice.VoiceError) as ctx:
                        voice.speak("Hold on")
        self.assertEqual(posts["n"], 2)
        self.assertEqual(sleep.call_count, 1)
        self.assertEqual(
            ctx.exception.message,
            "VoiceStudio's one local worker is busy, nothing was started.",
        )

    def test_429_when_health_is_down_does_not_retry(self) -> None:
        posts = {"n": 0}
        gets = {"n": 0}

        def fake_urlopen(req: object, timeout: float = 0) -> _BytesResponse:
            if getattr(req, "get_method", lambda: "")() == "GET":
                gets["n"] += 1
                if gets["n"] == 1:
                    return _BytesResponse(b'{"status":"ok"}')
                if gets["n"] > 2:
                    raise AssertionError("health probe loop")
                raise urllib.error.URLError(ConnectionRefusedError("refused"))
            posts["n"] += 1
            if posts["n"] > 1:
                raise AssertionError("retried while VoiceStudio was down")
            raise _http_error(str(getattr(req, "full_url", "")), 429, b"{}", "30")

        with patch.dict(os.environ, _voice_env(), clear=False):
            with patch("agent.voice.urllib.request.urlopen", fake_urlopen):
                with patch("agent.voice.time.sleep") as sleep:
                    with self.assertRaises(voice.VoiceError) as ctx:
                        voice.speak("Hold on")
        self.assertEqual(posts["n"], 1)
        sleep.assert_not_called()
        self.assertEqual(ctx.exception.message, "VoiceStudio stopped.")

    def test_429_while_starting_does_not_retry(self) -> None:
        posts = {"n": 0}
        gets = {"n": 0}

        def fake_urlopen(req: object, timeout: float = 0) -> _BytesResponse:
            url = str(getattr(req, "full_url", ""))
            if getattr(req, "get_method", lambda: "")() == "GET":
                gets["n"] += 1
                if gets["n"] == 1:
                    return _BytesResponse(b'{"status":"ok"}')
                raise _http_error(url, 503, b'{"status":"starting"}')
            posts["n"] += 1
            if posts["n"] > 1:
                raise AssertionError("retried while VoiceStudio was starting")
            raise _http_error(url, 429, b"{}", "2")

        with patch.dict(os.environ, _voice_env(), clear=False):
            with patch("agent.voice.urllib.request.urlopen", fake_urlopen):
                with patch("agent.voice.time.sleep") as sleep:
                    with self.assertRaises(voice.VoiceError) as ctx:
                        voice.speak("Hold on")
        self.assertEqual(posts["n"], 1)
        sleep.assert_not_called()
        self.assertEqual(ctx.exception.message, "VoiceStudio is still loading PyTorch.")

    def test_env_speed_overrides_prepare_and_clamps(self) -> None:
        captured: list[object] = []

        def fake_urlopen(req: object, timeout: float = 0) -> _BytesResponse:
            if getattr(req, "get_method", lambda: "")() == "GET":
                return _BytesResponse(b'{"status":"ok"}')
            captured.append(req)
            return _BytesResponse(b"ID3mp3")

        def speak_once(env_speed: str, prepared: tuple[str, float]) -> dict[str, object]:
            captured.clear()
            with patch.dict(os.environ, _voice_env(VOICESTUDIO_TTS_SPEED=env_speed), clear=False):
                with patch("agent.voice.speech.prepare", return_value=prepared):
                    with patch("agent.voice.urllib.request.urlopen", fake_urlopen):
                        voice.speak(prepared[0])
            self.assertEqual(len(captured), 1)
            body = json.loads(getattr(captured[0], "data"))
            self.assertIsInstance(body, dict)
            return body

        unset = speak_once("", ("Ready check.", 0.98))
        self.assertEqual(unset["text"], "Ready check.")
        self.assertAlmostEqual(unset["voice_settings"]["speed"], 0.98)

        explicit = speak_once("1.0", ("Env pace.", 0.96))
        self.assertEqual(explicit["text"], "Env pace.")
        self.assertAlmostEqual(explicit["voice_settings"]["speed"], 1.0)

        fast = speak_once("2", ("Too fast.", 1.0))
        self.assertAlmostEqual(fast["voice_settings"]["speed"], 1.05)

        slow = speak_once("0.5", ("Too slow.", 1.0))
        self.assertAlmostEqual(slow["voice_settings"]["speed"], 0.95)

        invalid = speak_once("not-a-speed", ("Fallback pace.", 0.97))
        self.assertEqual(invalid["text"], "Fallback pace.")
        self.assertAlmostEqual(invalid["voice_settings"]["speed"], 0.97)
        self.assertEqual(set(invalid["voice_settings"]), {"speed"})

    def test_missing_sherpa_voice_does_not_fall_back(self) -> None:
        posts = {"n": 0}

        def fake_urlopen(req: object, timeout: float = 0) -> _BytesResponse:
            if getattr(req, "get_method", lambda: "")() == "GET":
                return _BytesResponse(b'{"status":"ok"}')
            posts["n"] += 1
            if posts["n"] > 1:
                raise AssertionError("missing voice retried or fell back")
            raw = b'{"detail":"voice_not_found","model":"sherpa-onnx","path":"model.onnx"}'
            raise _http_error(str(getattr(req, "full_url", "")), 404, raw)

        with patch.dict(os.environ, _voice_env(), clear=False):
            with patch("agent.voice.urllib.request.urlopen", fake_urlopen):
                with self.assertRaises(voice.VoiceError) as ctx:
                    voice.speak("Hello sir")
        self.assertEqual(posts["n"], 1)
        self.assertEqual(ctx.exception.code, "tts_model_missing")
        self.assertEqual(
            ctx.exception.message,
            "The British voice is not loaded in VoiceStudio.",
        )
        self.assertNotIn("kittentts", ctx.exception.message)
        self.assertNotIn("model.onnx", ctx.exception.message)


class _FakeLlmResponse:
    def __enter__(self) -> "_FakeLlmResponse":
        return self

    def __exit__(self, *args: object) -> bool:
        return False

    def read(self) -> bytes:
        return b'{"choices":[{"message":{"content":"ok"}}]}'


class LlmTimeoutTests(unittest.TestCase):
    def test_loopback_waits_and_caps_tokens(self) -> None:
        captured: dict[str, object] = {}

        def fake_urlopen(req, timeout=0):
            captured["timeout"] = timeout
            captured["body"] = req.data
            return _FakeLlmResponse()

        env = {
            "GILVOR_LLM_BASE_URL": "http://127.0.0.1:11434/v1",
            "GILVOR_LLM_API_KEY": "local",
            "GILVOR_LLM_MODEL": "qwen3:8b",
        }
        with patch.dict(os.environ, env, clear=False):
            with patch("agent.llm.urllib.request.urlopen", fake_urlopen):
                result = llm.chat_complete(
                    [{"role": "user", "content": "hi"}],
                    timeout=12.0,
                    max_tokens=800,
                )
        self.assertEqual(result.status, "ok")
        self.assertEqual(captured["timeout"], 120.0)
        body = json.loads(captured["body"])
        self.assertEqual(body["max_tokens"], 400)

    def test_cloud_keeps_short_timeout(self) -> None:
        captured: dict[str, object] = {}

        def fake_urlopen(req, timeout=0):
            captured["timeout"] = timeout
            captured["body"] = req.data
            return _FakeLlmResponse()

        env = {
            "GILVOR_LLM_BASE_URL": "https://openrouter.ai/api/v1",
            "GILVOR_LLM_API_KEY": "local",
            "GILVOR_LLM_MODEL": "gpt-4o-mini",
        }
        with patch.dict(os.environ, env, clear=False):
            with patch("agent.llm.urllib.request.urlopen", fake_urlopen):
                result = llm.chat_complete([{"role": "user", "content": "hi"}])
        self.assertEqual(result.status, "ok")
        self.assertEqual(captured["timeout"], 12.0)
        body = json.loads(captured["body"])
        self.assertEqual(body["max_tokens"], 800)


class MeetingLlmGateTests(unittest.TestCase):
    def test_missing_model_does_not_open_room(self) -> None:
        with patch.dict(os.environ, {"GILVOR_LLM_BASE_URL": "", "GILVOR_LLM_API_KEY": ""}, clear=False):
            result = start_meeting("Ship the org chart")
            self.assertFalse(result["ok"])
            self.assertIn("Model missing", result["spoken"])
            self.assertFalse(result["meeting"]["active"])

    def test_cloud_is_not_the_meeting_target(self) -> None:
        env = {
            "GILVOR_LLM_BASE_URL": "https://openrouter.ai/api/v1",
            "GILVOR_LLM_API_KEY": "dummy",
            "GILVOR_MEETING_ALLOW_CLOUD": "0",
        }
        with patch.dict(os.environ, env, clear=False):
            ready, detail = llm.meeting_llm_ready()
            self.assertFalse(ready)
            self.assertIn("11434", detail)


if __name__ == "__main__":
    unittest.main()
