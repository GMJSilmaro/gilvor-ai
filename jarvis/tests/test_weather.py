"""Weather intent stays empty until a real Open-Meteo reading exists."""

from __future__ import annotations

import json
import unittest
from unittest.mock import patch

from agent.conversation import get_session, handle_ask, route_intent
from agent.weather import WeatherError, fetch_forecast, forecast_spoken


SAMPLE = {
    "timezone": "Asia/Manila",
    "current": {
        "time": "2026-12-11T20:00",
        "temperature_2m": 28.4,
        "weather_code": 2,
    },
    "hourly": {
        "time": [
            "2026-12-11T19:00",
            "2026-12-11T20:00",
            "2026-12-11T21:00",
            "2026-12-11T22:00",
        ],
        "temperature_2m": [29.0, 28.4, 27.5, 27.0],
        "weather_code": [1, 2, 2, 3],
    },
}


class _FakeResponse:
    def __init__(self, payload: dict) -> None:
        self._raw = json.dumps(payload).encode("utf-8")

    def __enter__(self) -> "_FakeResponse":
        return self

    def __exit__(self, *args: object) -> bool:
        return False

    def read(self) -> bytes:
        return self._raw


class WeatherIntentTests(unittest.TestCase):
    def test_routes_weather_phrases(self) -> None:
        session = get_session("weather-route")
        self.assertEqual(route_intent("check the weather", session), "check_weather")
        self.assertEqual(route_intent("Check the weather today", session), "check_weather")
        self.assertEqual(route_intent("weather today", session), "check_weather")
        self.assertEqual(route_intent("how's the weather today", session), "check_weather")
        self.assertEqual(route_intent("hows the weather", session), "check_weather")
        self.assertEqual(route_intent("How's the weather", session), "check_weather")

    def test_missing_location_does_not_invent_a_forecast(self) -> None:
        with patch("agent.conversation.fetch_forecast") as fetch:
            with patch("agent.conversation.llm_configured", return_value=False):
                result = handle_ask("weather today", session_id="weather-missing")
        fetch.assert_not_called()
        self.assertTrue(result["card"]["needs_location"])
        self.assertNotIn("weather", result["card"])
        self.assertIn("location", result["spoken"].lower())
        self.assertNotRegex(result["spoken"], r"\d")

    def test_forecast_is_grounded_in_open_meteo_numbers(self) -> None:
        def fake_urlopen(req: object, timeout: float = 0) -> _FakeResponse:
            self.assertIn("api.open-meteo.com", str(getattr(req, "full_url", "")))
            self.assertNotIn("apikey", str(getattr(req, "full_url", "")).lower())
            return _FakeResponse(SAMPLE)

        with patch("agent.weather.urllib.request.urlopen", fake_urlopen):
            report = fetch_forecast(14.5995, 120.9842)
        self.assertEqual(report["lat"], 14.5995)
        self.assertEqual(report["lon"], 120.9842)
        self.assertNotIn("city", report)
        self.assertEqual(report["condition"], "Partly cloudy")
        self.assertEqual(report["temperature_c"], 28.4)
        self.assertEqual(report["hourly"][0]["time"], "20:00")
        self.assertEqual(report["hourly"][0]["temperature_c"], 28.4)
        spoken = forecast_spoken(report)
        self.assertIn("28.4", spoken)
        self.assertIn("partly cloudy", spoken)
        self.assertIn("27", spoken)

        with patch("agent.conversation.fetch_forecast", return_value=report):
            with patch("agent.conversation.llm_configured", return_value=False):
                result = handle_ask(
                    "check the weather",
                    session_id="weather-live",
                    location={"lat": 14.5995, "lon": 120.9842},
                )
        self.assertEqual(result["tool"], "check_weather")
        self.assertFalse(result["card"]["needs_location"])
        self.assertEqual(result["card"]["weather"]["temperature_c"], 28.4)
        self.assertIn("28.4", result["spoken"])
        self.assertNotIn("needs_location", result["spoken"])

    def test_service_failure_does_not_invent_a_forecast(self) -> None:
        with patch(
            "agent.conversation.fetch_forecast",
            side_effect=WeatherError("unreachable"),
        ):
            with patch("agent.conversation.llm_configured", return_value=False):
                result = handle_ask(
                    "check the weather today",
                    session_id="weather-down",
                    location={"lat": 14.6, "lon": 121.0},
                )
        self.assertNotIn("weather", result["card"])
        self.assertIn("will not invent", result["spoken"])
        self.assertNotRegex(result["spoken"], r"\d+\s*degrees")


if __name__ == "__main__":
    unittest.main()
