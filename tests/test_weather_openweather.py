import asyncio
from datetime import datetime, timedelta, timezone

from src.backend import weather


def _tomorrow_entries():
    offset = 8 * 3600
    now_local = datetime.now(timezone.utc) + timedelta(seconds=offset)
    today_local = now_local.replace(hour=9, minute=0, second=0, microsecond=0)
    tomorrow_local = today_local + timedelta(days=1)

    def stamp(local):
        return int((local - timedelta(seconds=offset)).timestamp())

    return [
        {"dt": stamp(today_local), "main": {"temp_min": 20, "temp_max": 25},
         "weather": [{"description": "clear sky"}]},
        {"dt": stamp(tomorrow_local), "main": {"temp_min": 5, "temp_max": 12},
         "weather": [{"description": "light rain"}]},
    ], offset


def test_openweather_answer_uses_tomorrow(monkeypatch):
    entries, offset = _tomorrow_entries()

    async def fake(url, params):
        if "geo/1.0" in url:
            return [{"name": "Wuhan", "lat": 30.5, "lon": 114.2}]
        return {"city": {"timezone": offset}, "list": entries}

    monkeypatch.setattr(weather, "_get_json", fake)
    monkeypatch.setattr(weather, "OPENWEATHER_KEY", "test")

    reply = asyncio.run(weather.answer("What is the weather in Wuhan tomorrow?"))
    assert "tomorrow" in reply
    assert "light rain" in reply
    assert "5 to 12 degrees" in reply


def test_openweather_failure_reports_unreachable(monkeypatch):
    async def boom(url, params):
        raise RuntimeError("401")

    monkeypatch.setattr(weather, "_get_json", boom)
    monkeypatch.setattr(weather, "OPENWEATHER_KEY", "test")

    reply = asyncio.run(weather.answer("weather in Wuhan tomorrow"))
    assert "could not reach" in reply


def test_date_label():
    from datetime import date

    from src.backend.weather import _label

    assert _label(date(2026, 11, 20)) == "20 November"
