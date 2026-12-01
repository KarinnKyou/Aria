from __future__ import annotations

import logging
import os
import re
from datetime import datetime, timedelta, timezone

import httpx

from .keys import load_keys

log = logging.getLogger("uvicorn.error")

OW_GEOCODE = "https://api.openweathermap.org/geo/1.0/direct"
OW_FORECAST = "https://api.openweathermap.org/data/2.5/forecast"
TIMEOUT = 10.0

# Must run before reading the env: keys live in var/keys.json, not the environment.
load_keys()
OPENWEATHER_KEY = os.environ.get("ARIA_OPENWEATHER_KEY", "").strip()

DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
MONTHS = ("January", "February", "March", "April", "May", "June", "July",
          "August", "September", "October", "November", "December")

CN = re.compile(r"([\u4e00-\u9fff]{2,10})的?天气")
EN = re.compile(r"\b(?:in|at|for)\b\s+([A-Za-z][A-Za-z .'\-]{1,30})", re.I)
NOISE = re.compile(r"\b(tomorrow|today|tonight|now|like|please)\b", re.I)

FILLER = {
    "the", "a", "an", "me", "tell", "what", "is", "will", "be", "like",
    "weather", "forecast", "please", "how", "s", "it", "in", "at", "for",
}


def _label(day) -> str:
    try:
        return f"{day.day} {MONTHS[day.month - 1]}"
    except Exception:  # noqa: BLE001
        return ""


async def daily_forecast(place: str, days: int = 2) -> list[dict]:
    """Per-day aggregated forecast, for alerts to judge on, not for conversation.

    Conversation goes through `answer()`, which emits one human sentence. What is wanted
    here is the data — whether to speak is a code decision, not something a model infers from
    a paragraph of prose. Numbers do not pass through the model; that is the precedent
    `answer()` set.

    Returns ``[{"date": "2026-11-22", "tmin": 12.0, "tmax": 19.0,
    "precip": 0.72, "rain_from": 15}]``, sorted by date ascending. `precip` is the maximum
    `pop` across the day's slots; `rain_from` is the first local hour with `pop >= 0.5`, or
    None when unavailable. A missing key, an unresolvable location and a failed request all
    return an empty list and raise nothing.
    """
    if not OPENWEATHER_KEY or not place:
        return []
    try:
        geo = await _get_json(OW_GEOCODE, {
            "q": place, "limit": 1, "appid": OPENWEATHER_KEY})
        if not geo:
            return []
        spot = geo[0]
        log.info("weather: %r -> %s / %s / %s (%.3f, %.3f)", place,
                 spot.get("name"), spot.get("state"), spot.get("country"),
                 float(spot["lat"]), float(spot["lon"]))
        payload = await _get_json(OW_FORECAST, {
            "lat": spot["lat"], "lon": spot["lon"],
            "units": "metric", "appid": OPENWEATHER_KEY})
    except Exception:  # noqa: BLE001
        return []

    entries = payload.get("list") or []
    offset = int((payload.get("city") or {}).get("timezone") or 0)
    buckets: dict[str, dict] = {}
    for item in entries:
        local = datetime.fromtimestamp(item["dt"], tz=timezone.utc) + timedelta(seconds=offset)
        key = local.date().isoformat()
        bucket = buckets.get(key)
        if bucket is None:
            bucket = {"date": key, "tmin": None, "tmax": None,
                      "precip": 0.0, "rain_from": None,
                      "wind": 0.0, "hours": []}
            buckets[key] = bucket
        main = item.get("main") or {}
        for field, api_key, pick in (("tmin", "temp_min", min),
                                     ("tmax", "temp_max", max)):
            value = main.get(api_key)
            if value is None:
                continue
            value = float(value)
            bucket[field] = value if bucket[field] is None else pick(bucket[field], value)
        pop = float(item.get("pop") or 0.0)
        bucket["precip"] = max(bucket["precip"], pop)
        if pop >= 0.5 and bucket["rain_from"] is None:
            bucket["rain_from"] = local.hour
        bucket["wind"] = max(bucket["wind"], float((item.get("wind") or {}).get("speed") or 0.0))
        if main.get("temp") is not None:
            bucket["hours"].append({
                "h": local.hour,
                "t": round(float(main["temp"]), 1),
                "pop": round(pop, 2),
                "wind": round(float((item.get("wind") or {}).get("speed") or 0.0), 1),
            })
    return [buckets[key] for key in sorted(buckets)][:days]


def is_weather(text: str) -> bool:
    return "天气" in text or re.search(r"\bweather\b", text, re.I) is not None


def _clean_place(raw: str) -> str | None:
    words = [w for w in re.split(r"\s+", NOISE.sub("", raw).strip(" .'-?,")) if w]
    words = [w for w in words if w.lower() not in FILLER]
    place = " ".join(words).strip()
    return place or None


def extract_place(text: str) -> str | None:
    chinese = CN.search(text)
    if chinese:
        place = chinese.group(1)
        place = re.sub(r"^(今天|明天|今日|明日|现在)", "", place)
        place = re.sub(r"(今天|明天|今日|明日|现在)$", "", place)
        return place or None

    english = EN.search(text)
    if english:
        return _clean_place(english.group(1))

    head = re.match(r"\s*([A-Z][A-Za-z .'-]{1,30})\s+weather\b", text)
    if head:
        return _clean_place(head.group(1))
    return None


async def _get_json(url: str, params: dict) -> dict:
    async with httpx.AsyncClient(timeout=TIMEOUT, trust_env=False) as client:
        response = await client.get(url, params=params)
        response.raise_for_status()
        return response.json()


async def answer(text: str) -> str:
    place = extract_place(text)
    if not place:
        return "Which city, Master?"
    if not OPENWEATHER_KEY:
        return "The weather service is not configured, Master."

    try:
        geo = await _get_json(OW_GEOCODE, {
            "q": place, "limit": 1, "appid": OPENWEATHER_KEY})
        if not geo:
            return f"I could not find a place called {place}, Master."
        spot = geo[0]
        name = spot.get("name") or place

        payload = await _get_json(OW_FORECAST, {
            "lat": spot["lat"], "lon": spot["lon"],
            "units": "metric", "appid": OPENWEATHER_KEY})
    except Exception:  # noqa: BLE001
        return "I could not reach the weather service, Master."

    entries = payload.get("list") or []
    if not entries:
        return "The weather service returned no forecast, Master."

    offset = int((payload.get("city") or {}).get("timezone") or 0)
    now_local = datetime.now(timezone.utc) + timedelta(seconds=offset)
    tomorrow = "tomorrow" in text.lower() or "明天" in text
    target = (now_local + timedelta(days=1 if tomorrow else 0)).date()

    picked = []
    for item in entries:
        local = datetime.fromtimestamp(item["dt"], tz=timezone.utc) + timedelta(seconds=offset)
        if local.date() == target:
            picked.append((local.hour, item))
    if not picked:
        picked = sorted(
            ((datetime.fromtimestamp(i["dt"], tz=timezone.utc) + timedelta(seconds=offset)).hour, i)
            for i in entries)[:8]

    lows = [float(item["main"]["temp_min"]) for _hour, item in picked]
    highs = [float(item["main"]["temp_max"]) for _hour, item in picked]
    midday = min(picked, key=lambda pair: abs(pair[0] - 12))[1]
    description = (midday.get("weather") or [{}])[0].get("description") or "unsettled weather"

    label = _label(target)
    when = f"{'tomorrow' if tomorrow else 'today'}, {label}," if label else (
        "tomorrow" if tomorrow else "today")
    return (f"Master, {when} in {name}: "
            f"{description}, {min(lows):.0f} to {max(highs):.0f} degrees.")
