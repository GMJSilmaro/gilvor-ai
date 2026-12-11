"""Live local weather from Open-Meteo. No API key and no invented forecast."""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

OPEN_METEO = "https://api.open-meteo.com/v1/forecast"
HOURLY_LIMIT = 6


class WeatherError(Exception):
    """User-safe weather failure. Never invents a forecast."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


def parse_coords(location: dict[str, Any] | None) -> tuple[float, float] | None:
    """Return lat/lon or None. Out-of-range values are treated as missing."""
    if not isinstance(location, dict):
        return None
    raw_lat = location.get("lat", location.get("latitude"))
    raw_lon = location.get("lon", location.get("longitude"))
    try:
        lat = float(raw_lat)
        lon = float(raw_lon)
    except (TypeError, ValueError):
        return None
    if lat != lat or lon != lon:
        return None
    if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
        return None
    return lat, lon


def condition_label(code: int) -> str:
    """Map a WMO weather code to a short condition name."""
    if code == 0:
        return "Clear"
    if code == 1:
        return "Mainly clear"
    if code == 2:
        return "Partly cloudy"
    if code == 3:
        return "Overcast"
    if code in (45, 48):
        return "Fog"
    if code in (51, 53, 55, 56, 57):
        return "Drizzle"
    if code in (61, 63, 65, 66, 67, 80, 81, 82):
        return "Rain"
    if code in (71, 73, 75, 77, 85, 86):
        return "Snow"
    if code in (95, 96, 99):
        return "Thunderstorm"
    return "Unknown"


def forecast_spoken(report: dict[str, Any]) -> str:
    """One or two sentences using only the numbers in the report."""
    temp = float(report["temperature_c"])
    condition = str(report["condition"]).lower()
    spoken = f"It is {temp:g} degrees and {condition}."
    hourly = report.get("hourly") or []
    temps = [float(slot["temperature_c"]) for slot in hourly]
    if not temps:
        return spoken
    low = min(temps)
    high = max(temps)
    if low == high:
        return f"{spoken} Over the next few hours it holds near {low:g} degrees."
    return (
        f"{spoken} Over the next few hours it stays between {low:g} and {high:g} degrees."
    )


def _hourly_strip(payload: dict[str, Any], current_time: str) -> list[dict[str, Any]]:
    hourly = payload.get("hourly") or {}
    times = list(hourly.get("time") or [])
    temps = list(hourly.get("temperature_2m") or [])
    codes = list(hourly.get("weather_code") or [])
    hour_key = (current_time or "")[:13]
    start = 0
    if hour_key:
        for index, stamp in enumerate(times):
            if str(stamp)[:13] >= hour_key:
                start = index
                break
    rows: list[dict[str, Any]] = []
    end = min(start + HOURLY_LIMIT, len(times), len(temps), len(codes))
    for index in range(start, end):
        stamp = str(times[index])
        label = stamp[11:16] if len(stamp) >= 16 else stamp
        rows.append(
            {
                "time": label,
                "temperature_c": round(float(temps[index]), 1),
                "condition": condition_label(int(codes[index])),
            }
        )
    return rows


def fetch_forecast(lat: float, lon: float) -> dict[str, Any]:
    """Current condition, temperature, and a short hourly strip for one point."""
    query = urllib.parse.urlencode(
        {
            "latitude": f"{lat:.5f}",
            "longitude": f"{lon:.5f}",
            "current": "temperature_2m,weather_code",
            "hourly": "temperature_2m,weather_code",
            "forecast_days": "2",
            "timezone": "auto",
        }
    )
    req = urllib.request.Request(
        f"{OPEN_METEO}?{query}",
        headers={"Accept": "application/json", "User-Agent": "GILVOR/1.0"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        raise WeatherError(f"HTTP {exc.code}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise WeatherError("unreachable") from exc
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise WeatherError("unreadable response") from exc
    current = payload.get("current") if isinstance(payload, dict) else None
    if not isinstance(current, dict):
        raise WeatherError("missing current conditions")
    if "temperature_2m" not in current or "weather_code" not in current:
        raise WeatherError("missing current conditions")
    try:
        temperature = round(float(current["temperature_2m"]), 1)
        code = int(current["weather_code"])
    except (TypeError, ValueError) as exc:
        raise WeatherError("missing current conditions") from exc
    return {
        "lat": lat,
        "lon": lon,
        "condition": condition_label(code),
        "weather_code": code,
        "temperature_c": temperature,
        "hourly": _hourly_strip(payload, str(current.get("time") or "")),
        "timezone": str(payload.get("timezone") or ""),
    }
