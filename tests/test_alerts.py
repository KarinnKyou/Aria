import asyncio
import datetime as dt
import json

import pytest

from src.backend import alerts


def day(tmin=None, tmax=None, precip=0.0, rain_from=None, date="2026-11-22"):
    return {"date": date, "tmin": tmin, "tmax": tmax,
            "precip": precip, "rain_from": rain_from}


def test_a_mild_ordinary_day_says_nothing():
    assert alerts.decide(day(tmin=12, tmax=19, precip=0.1),
                         day(tmin=11, tmax=20, precip=0.2)) is None


def test_no_forecast_says_nothing():
    assert alerts.decide(None, None) is None


def test_rain_over_threshold_asks_for_an_umbrella():
    verdict = alerts.decide(day(tmin=12, tmax=19, precip=0.72, rain_from=15),
                            day(tmin=12, tmax=19))
    assert verdict is not None
    assert verdict["kinds"] == ["rain"]
    assert "umbrella" in verdict["text"]
    assert "15:00" in verdict["text"]


def test_rain_just_under_threshold_stays_silent():
    assert alerts.decide(day(tmin=12, tmax=19, precip=0.59),
                         day(tmin=12, tmax=19)) is None


def test_a_big_drop_tomorrow_asks_for_a_coat():
    verdict = alerts.decide(day(tmin=10, tmax=22, precip=0.0),
                            day(tmin=6, tmax=11, precip=0.0))
    assert verdict is not None
    assert verdict["kinds"] == ["cold"]
    assert "coat" in verdict["text"]
    assert "tomorrow" in verdict["text"]


def test_a_small_drop_stays_silent():
    assert alerts.decide(day(tmin=10, tmax=22), day(tmin=10, tmax=15)) is None


def test_freezing_tomorrow_is_announced():
    verdict = alerts.decide(day(tmin=3, tmax=7), day(tmin=-2, tmax=6))
    assert verdict is not None
    assert verdict["kinds"] == ["freeze"]
    assert "freezes" in verdict["text"]


def test_already_freezing_today_is_not_re_announced():
    assert alerts.decide(day(tmin=-3, tmax=5), day(tmin=-1, tmax=4)) is None


def test_several_reasons_combine_into_one_sentence():
    verdict = alerts.decide(day(tmin=4, tmax=21, precip=0.8, rain_from=8),
                            day(tmin=-2, tmax=9))
    assert sorted(verdict["kinds"]) == ["cold", "freeze", "rain"]
    assert verdict["text"].count("Master") == 1
    assert verdict["text"].endswith(".")


def test_checks_only_inside_the_morning_window():
    spoken = None
    assert alerts.should_check(dt.datetime(2026, 11, 22, 4, 59), spoken) is False
    assert alerts.should_check(dt.datetime(2026, 11, 22, 5, 0), spoken) is True
    assert alerts.should_check(dt.datetime(2026, 11, 22, 10, 59), spoken) is True
    assert alerts.should_check(dt.datetime(2026, 11, 22, 11, 0), spoken) is False


def test_does_not_check_again_once_it_has_spoken_today():
    now = dt.datetime(2026, 11, 22, 7, 0)
    assert alerts.should_check(now, "2026-11-22") is False
    assert alerts.should_check(now, "2026-11-21") is True


def test_state_round_trip(tmp_path):
    path = tmp_path / "alerts.last"
    assert alerts.read_state(path) is None
    alerts.write_state(path, dt.date(2026, 11, 22), ["rain"])
    assert alerts.read_state(path) == "2026-11-22"
    assert json.loads(path.read_text(encoding="utf-8"))["kinds"] == ["rain"]


def test_corrupt_state_file_reads_as_nothing(tmp_path):
    path = tmp_path / "alerts.last"
    path.write_text("{not json", encoding="utf-8")
    assert alerts.read_state(path) is None


def test_a_quiet_day_is_still_marked_as_checked(tmp_path, monkeypatch):
    """Record the check even when nothing is said, or the API is hit every ten minutes."""
    path = tmp_path / "alerts.last"

    async def forecast(place, days=2):
        return [{"date": "2026-11-22", "tmin": 12, "tmax": 19,
                 "precip": 0.1, "rain_from": None}]

    monkeypatch.setattr(alerts.weather, "daily_forecast", forecast)
    text = asyncio.run(alerts.check_once(place="Shanghai", state_path=path, now=dt.datetime(2026, 11, 22, 6, 0)))

    assert text is None
    assert alerts.read_state(path) == "2026-11-22"


def test_missing_forecast_does_not_mark_the_day_as_checked(tmp_path, monkeypatch):
    """An API failure must not count as "checked today" — leave the next chance open."""
    path = tmp_path / "alerts.last"

    async def forecast(place, days=2):
        return []

    monkeypatch.setattr(alerts.weather, "daily_forecast", forecast)
    assert asyncio.run(alerts.check_once(place="Shanghai", state_path=path, now=dt.datetime(2026, 11, 22, 6, 0))) is None
    assert alerts.read_state(path) is None


def test_check_once_speaks_when_rain_crosses_the_line(tmp_path, monkeypatch):
    path = tmp_path / "alerts.last"

    async def forecast(place, days=2):
        return [{"date": "2026-11-22", "tmin": 12, "tmax": 18,
                 "precip": 0.75, "rain_from": 14},
                {"date": "2026-11-23", "tmin": 12, "tmax": 18,
                 "precip": 0.1, "rain_from": None}]

    monkeypatch.setattr(alerts.weather, "daily_forecast", forecast)
    text = asyncio.run(alerts.check_once(place="Shanghai", state_path=path, now=dt.datetime(2026, 11, 22, 6, 0)))

    assert text is not None and "umbrella" in text
    assert json.loads(path.read_text(encoding="utf-8"))["kinds"] == ["rain"]


def test_no_second_check_on_the_same_day(tmp_path, monkeypatch):
    path = tmp_path / "alerts.last"
    calls = []

    async def forecast(place, days=2):
        calls.append(place)
        return [{"date": "2026-11-22", "tmin": 12, "tmax": 18,
                 "precip": 0.75, "rain_from": 14}]

    monkeypatch.setattr(alerts.weather, "daily_forecast", forecast)
    asyncio.run(alerts.check_once(place="Shanghai", state_path=path,
                                  now=dt.datetime(2026, 11, 22, 6, 0)))
    asyncio.run(alerts.check_once(place="Shanghai", state_path=path,
                                  now=dt.datetime(2026, 11, 22, 8, 0)))
    assert calls == ["Shanghai"]


class StubLLM:
    """Emit a fixed JSON blob as the model's output."""

    def __init__(self, payload):
        self.payload = payload

    async def chat(self, messages):
        if isinstance(self.payload, Exception):
            raise self.payload
        yield json.dumps(self.payload)


def rainy_days():
    return [{"date": "2026-11-22", "tmin": 12.0, "tmax": 18.0, "precip": 0.75,
             "rain_from": 14, "wind": 5.2,
             "hours": [{"h": 14, "t": 17.0, "pop": 0.75, "wind": 5.2}]},
            {"date": "2026-11-23", "tmin": 11.0, "tmax": 19.0, "precip": 0.1,
             "rain_from": None, "wind": 3.0, "hours": []}]


def test_fact_map_exposes_citable_keys():
    facts = alerts.fact_map(rainy_days())
    assert facts["today.pop_max"] == "0.75"
    assert facts["today.rain_from"] == "14"
    assert facts["today.h14.pop"] == "0.75"
    assert facts["today.tmax"] == "18.0"
    assert facts["tomorrow.tmax"] == "19.0"


def test_fact_map_names_days_honestly():
    """`daily_forecast` covers the future only: day two is tomorrow, not an invented past."""
    facts = alerts.fact_map(rainy_days())
    assert "today.tmax" in facts
    assert "tomorrow.tmax" in facts
    assert "yesterday.tmax" not in facts


def test_daily_forecast_parses_the_real_response_shape(monkeypatch):
    """Test parsing against the shape OpenWeather actually returns.

    This one is a catch-up: the first version used the field `temp_tmin`, while the API has
    `temp_min`, so tmin/tmax were always None and the cooling and icing rules could never
    fire. A hand-written test dict bypassed the parsing code, so it did not catch that.
    """

    async def fake_get_json(url, params):
        if "geo" in url:
            return [{"name": "Wuhan", "lat": 30.58, "lon": 114.27}]
        return {"city": {"timezone": 28800}, "list": [
            {"dt": 1763802000, "pop": 0.0, "wind": {"speed": 1.9},
             "main": {"temp": 17.0, "temp_min": 14.6, "temp_max": 17.0}},
            {"dt": 1763812800, "pop": 0.78, "wind": {"speed": 6.0},
             "main": {"temp": 16.4, "temp_min": 13.7, "temp_max": 16.4}},
        ]}

    monkeypatch.setattr(alerts.weather, "OPENWEATHER_KEY", "test")
    monkeypatch.setattr(alerts.weather, "_get_json", fake_get_json)

    days = asyncio.run(alerts.weather.daily_forecast("Wuhan", 2))

    assert days, "解析没产出任何一天"
    assert all(d["tmin"] is not None and d["tmax"] is not None for d in days)
    assert min(d["tmin"] for d in days) == 13.7
    assert max(d["tmax"] for d in days) == 17.0
    assert max(d["precip"] for d in days) == 0.78
    assert days[0]["hours"], "逐时条目没解析出来"


def test_state_records_the_day_and_what_was_said(tmp_path):
    path = tmp_path / "alerts.last"
    alerts.write_state(path, dt.date(2026, 11, 22), ["rain"])
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload == {"day": "2026-11-22", "kinds": ["rain"]}


def test_validation_accepts_a_grounded_sentence():
    facts = alerts.fact_map(rainy_days())
    text, reason = alerts.validate(
        {"speak": True, "because": ["today.pop_max", "today.rain_from"],
         "text": "Master, rain is likely from 14:00, take an umbrella."}, facts)
    assert text is not None, reason


def test_validation_rejects_speaking_without_evidence():
    facts = alerts.fact_map(rainy_days())
    text, reason = alerts.validate({"speak": True, "because": [], "text": "x"},
                                   facts)
    assert text is None
    assert "没给出依据" in reason


def test_validation_rejects_citing_a_fact_that_does_not_exist():
    facts = alerts.fact_map(rainy_days())
    text, reason = alerts.validate(
        {"speak": True, "because": ["today.precipitation_total"],
         "text": "Master, rain."}, facts)
    assert text is None
    assert "不存在的事实" in reason


def test_validation_rejects_an_invented_number():
    facts = alerts.fact_map(rainy_days())
    text, reason = alerts.validate(
        {"speak": True, "because": ["today.pop_max"],
         "text": "Master, rain from 14:00, 92% likely."}, facts)
    assert text is None
    assert "92" in reason


def test_validation_compares_numbers_not_strings():
    """Fact table says 16.0, model says 16 degrees — the same value, not fabrication."""
    facts = alerts.fact_map(rainy_days())
    text, reason = alerts.validate(
        {"speak": True, "because": ["today.tmax"],
         "text": "Master, the high is 18 today."}, facts)
    assert text is not None, reason


def test_validation_accepts_silence_from_the_model():
    facts = alerts.fact_map(rainy_days())
    text, reason = alerts.validate({"speak": False}, facts)
    assert text is None
    assert "不必开口" in reason


def test_model_judgement_is_used_when_it_holds_up(tmp_path, monkeypatch):
    path = tmp_path / "alerts.last"

    async def forecast(place, days=2):
        return rainy_days()

    monkeypatch.setattr(alerts.weather, "daily_forecast", forecast)
    stub = StubLLM({"speak": True, "because": ["today.pop_max", "today.rain_from"],
                    "text": "Master, rain is likely from 14:00, take an umbrella."})
    text = asyncio.run(alerts.check_once(place="Shanghai", state_path=path, llm=stub,
                                         now=dt.datetime(2026, 11, 22, 6, 0)))
    assert text == "Master, rain is likely from 14:00, take an umbrella."


def test_a_lying_model_falls_back_to_the_rules(tmp_path, monkeypatch):
    path = tmp_path / "alerts.last"

    async def forecast(place, days=2):
        return [{"date": "2026-11-22", "tmin": 12.0, "tmax": 19.0, "precip": 0.1,
                 "rain_from": None, "wind": 2.0,
                 "hours": [{"h": 9, "t": 15.0, "pop": 0.1, "wind": 2.0}]},
                {"date": "2026-11-23", "tmin": 12.0, "tmax": 19.0, "precip": 0.1,
                 "rain_from": None, "wind": 2.0, "hours": []}]

    monkeypatch.setattr(alerts.weather, "daily_forecast", forecast)
    stub = StubLLM({"speak": True, "because": ["today.pop_max"],
                    "text": "Master, a severe storm is coming with 95% rain."})
    text = asyncio.run(alerts.check_once(place="Shanghai", state_path=path, llm=stub,
                                         now=dt.datetime(2026, 11, 22, 6, 0)))
    assert text is None


def test_model_that_declines_keeps_aria_silent_even_when_rules_would_not(
        tmp_path, monkeypatch):
    path = tmp_path / "alerts.last"

    async def forecast(place, days=2):
        return rainy_days()

    monkeypatch.setattr(alerts.weather, "daily_forecast", forecast)
    stub = StubLLM({"speak": False})
    text = asyncio.run(alerts.check_once(place="Shanghai", state_path=path, llm=stub,
                                         now=dt.datetime(2026, 11, 22, 6, 0)))
    assert text is not None and "umbrella" in text


def test_a_broken_model_does_not_break_the_check(tmp_path, monkeypatch):
    path = tmp_path / "alerts.last"

    async def forecast(place, days=2):
        return rainy_days()

    monkeypatch.setattr(alerts.weather, "daily_forecast", forecast)
    stub = StubLLM(RuntimeError("model down"))
    text = asyncio.run(alerts.check_once(place="Shanghai", state_path=path, llm=stub,
                                         now=dt.datetime(2026, 11, 22, 6, 0)))
    assert text is not None and "umbrella" in text
