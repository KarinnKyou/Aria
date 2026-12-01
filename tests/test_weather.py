
import asyncio

from src.backend import weather


def test_recognises_weather_questions():
    assert weather.is_weather("What will the weather be like in Wuhan tomorrow?")
    assert weather.is_weather("武汉明天天气怎么样")
    assert not weather.is_weather("What is the price of the RTX 5080?")


def test_extracts_place():
    assert weather.extract_place("What will the weather be like in Wuhan tomorrow?") == "Wuhan"
    assert weather.extract_place("武汉明天天气怎么样") == "武汉"
    assert weather.extract_place("tell me the weather") is None


def test_answer_asks_for_a_city():
    reply = asyncio.run(weather.answer("what is the weather like"))
    assert "Which city" in reply


def test_answer_without_key(monkeypatch):
    monkeypatch.setattr(weather, "OPENWEATHER_KEY", "")
    reply = asyncio.run(weather.answer("weather in Wuhan tomorrow"))
    assert "not configured" in reply


def test_answer_reports_unreachable(monkeypatch):
    async def boom(url, params):
        raise RuntimeError("network down")

    monkeypatch.setattr(weather, "OPENWEATHER_KEY", "test")
    monkeypatch.setattr(weather, "_get_json", boom)
    reply = asyncio.run(weather.answer("weather in Wuhan tomorrow"))
    assert "could not reach" in reply
