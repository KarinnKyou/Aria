"""Threshold-triggered proactive announcements.

Unlike `reminders`, which fires when the clock reaches a time the user set, this module
fires when a monitored change, judged against a threshold, matters for today's decisions.

Principle: **silent by default.** A day of silence beats reporting "cloudy, high of 19" —
something the user learns by looking up. Speak only with a next action: take an umbrella,
add a layer, watch for ice.

Decision and wording are both code and templates, never the model, following the
`weather.answer()` precedent: a number that passes through the model can be restated
wrongly, and the credibility of the number is the entire value of this feature.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import json
import logging
import pathlib
import re

from . import weather
from .extract import parse_json

JUDGE_SYSTEM = (
    "You decide whether Aria should speak to her Master about today's weather. "
    "You get a fact sheet of keys and values; you may only use those. "
    'Reply with JSON only, no prose: {"speak": bool, "because": [key, ...], '
    '"text": "one short sentence"}. '
    "Silence is the default. Only speak if a fact changes what Master would do "
    "today: carry an umbrella, wear a coat, avoid ice, move something indoors. "
    "Ordinary weather is not worth a word. Ignore how unusual a number sounds in "
    "the abstract; weigh it against yesterday and against how long it lasts. "
    "If speak is true you must name at least one key in because. "
    "rain_from is the hour rain becomes likely, not a deadline — it is a start, "
    "not an end. Write clock times as HH:00 (e.g. 14:00), never as 'hour 14'. "
    "If speak is false, because and text may be empty. "
    "text must be one calm, short sentence addressed to Master in English, and "
    "every number in it must appear verbatim in the fact sheet."
)

WINDOW = (5, 11)
RAIN_POP = 0.6
DROP_C = 8.0
FREEZE_C = 0.0
CHECK_INTERVAL = 600.0


def should_check(now: dt.datetime, spoken_day: str | None) -> bool:
    """Check only if nothing was said today and the current time is inside the window."""
    if spoken_day == now.date().isoformat():
        return False
    return WINDOW[0] <= now.hour < WINDOW[1]


def decide(today: dict | None, tomorrow: dict | None) -> dict | None:
    """Given today and tomorrow, return the line to say; None if no threshold is crossed.

    Only the two days present in the forecast are compared, with no pretence of knowing
    yesterday: a 3-hourly forecast covers the future only, so "yesterday" is either
    unavailable or would have to be accumulated, and an accumulated baseline is empty on day
    one while during an afternoon check it reads "half a day of today left" as "today is
    cold". Today against tomorrow, both buckets are complete.

    Compare deltas, not absolutes: 30°C is unremarkable in summer, 22→14 is worth speaking
    up about. "Rain" is an event, judged on absolute probability, and it refers to today —
    the umbrella is for today.
    """
    if not today:
        return None

    clauses: list[str] = []
    kinds: list[str] = []

    if float(today.get("precip") or 0.0) >= RAIN_POP:
        kinds.append("rain")
        start = today.get("rain_from")
        window = f" from {int(start):02d}:00" if isinstance(start, int) else ""
        clauses.append(f"rain is likely today{window}, take an umbrella")

    if tomorrow:
        today_high = today.get("tmax")
        tomorrow_high = tomorrow.get("tmax")
        if today_high is not None and tomorrow_high is not None \
                and float(today_high) - float(tomorrow_high) >= DROP_C:
            kinds.append("cold")
            clauses.append(f"tomorrow the high drops to {float(tomorrow_high):.0f}, "
                           "take a coat")

        today_low = today.get("tmin")
        tomorrow_low = tomorrow.get("tmin")
        if today_low is not None and tomorrow_low is not None \
                and float(tomorrow_low) <= FREEZE_C < float(today_low):
            kinds.append("freeze")
            clauses.append(f"it freezes tomorrow night, low {float(tomorrow_low):.0f}")

    if not kinds:
        return None
    return {"kinds": kinds, "text": "Master, " + "; ".join(clauses) + "."}


def fact_map(days: list[dict]) -> dict[str, str]:
    """Lay the forecast out as a key/value table that can be cited.

    Keys must be quotable verbatim by the model and checkable verbatim by code; both sides
    use the same table, otherwise validation degenerates into guessing. Values are strings so
    they splice straight into the prompt and still compare as numbers.

    Only today and tomorrow: the forecast API returns the future only, so there is no
    "yesterday" to cite. Keys use the real dates; no fictional comparison day is invented.
    """
    facts: dict[str, str] = {}
    for index, day in enumerate(days):
        name = ("today", "tomorrow", "day2")[index] if index < 3 else f"day{index}"
        if day.get("tmin") is not None:
            facts[f"{name}.tmin"] = f"{float(day['tmin']):.1f}"
        if day.get("tmax") is not None:
            facts[f"{name}.tmax"] = f"{float(day['tmax']):.1f}"
        facts[f"{name}.pop_max"] = f"{float(day.get('precip') or 0):.2f}"
        if day.get("rain_from") is not None:
            facts[f"{name}.rain_from"] = f"{int(day['rain_from']):02d}"
        if day.get("wind") is not None:
            facts[f"{name}.wind_max"] = f"{float(day['wind']):.1f}"
        for hour in day.get("hours") or []:
            tag = f"{name}.h{int(hour['h']):02d}"
            facts[f"{tag}.t"] = f"{float(hour['t']):.1f}"
            facts[f"{tag}.pop"] = f"{float(hour['pop']):.2f}"
            facts[f"{tag}.wind"] = f"{float(hour['wind']):.1f}"
    return facts


def render_facts(facts: dict[str, str]) -> str:
    lines = [f"{key} = {value}" for key, value in facts.items()]
    return "\n".join(lines)


def validate(verdict: dict | None, facts: dict[str, str]) -> tuple[str | None, str]:
    """Check the model's judgement. Returns (usable text or None, reason).

    Two hard requirements: if it says to speak, it must cite at least one fact that really
    exists; and every number in the sentence must be findable in the fact table. The model
    may be conservative or bold, but it may not invent a number — exactly what the
    cognitive-discipline rule "certainty must be provable" forbids.
    """
    if not verdict:
        return None, "判断不是合法 JSON"
    if not verdict.get("speak"):
        return None, "模型判断不必开口"

    because = verdict.get("because")
    if not isinstance(because, list) or not because:
        return None, "说要开口，却没给出依据"
    unknown = [str(key) for key in because if str(key) not in facts]
    if unknown:
        return None, f"引用了不存在的事实：{', '.join(unknown)}"

    text = str(verdict.get("text") or "").strip()
    if not text:
        return None, "说要开口，但没给出一句话"

    known_numbers = {float(token) for value in facts.values()
                     for token in re.findall(r"\d+(?:\.\d+)?", value)}
    without_times = re.sub(r"\b\d{1,2}:\d{2}\b", " ", text)
    invented = [token for token in re.findall(r"\d+(?:\.\d+)?", without_times)
                if float(token) not in known_numbers]
    if invented:
        return None, f"句子里有事实表里没有的数字：{', '.join(invented)}"
    return text, "模型判断成立"


async def judge(llm, facts: dict[str, str], timeout: float = 8.0) -> dict | None:
    """Ask the model whether to speak. Fact table only, no prose, so every ground is citable."""
    messages = [
        {"role": "system", "content": JUDGE_SYSTEM},
        {"role": "user", "content": render_facts(facts)},
    ]
    pieces: list[str] = []

    async def drain() -> None:
        async for piece in llm.chat(messages):
            pieces.append(piece)

    try:
        await asyncio.wait_for(drain(), timeout=timeout)
    except Exception:  # noqa: BLE001
        return None
    return parse_json("".join(pieces))


def read_state(path: pathlib.Path) -> str | None:
    try:
        return str(json.loads(path.read_text(encoding="utf-8")).get("day") or "") or None
    except (OSError, json.JSONDecodeError, AttributeError):
        return None


def write_state(path: pathlib.Path, day: dt.date, kinds: list[str] | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"day": day.isoformat(), "kinds": kinds or []},
                               ensure_ascii=False), encoding="utf-8")


async def check_once(*, place: str, state_path: pathlib.Path, llm=None,
                     now: dt.datetime | None = None, timeout: float = 8.0,
                     log: logging.Logger | None = None) -> str | None:
    """Run one check and return the line to say (None when there is nothing to say).

    Order of judgement: the model reads the fact table → code checks the evidence and the
    numbers it cites → if that fails, fall back to the hard rules. An unavailable model, a
    timeout, or invalid output never yields nonsense, only the fallback judgement.

    Either way, a forecast obtained marks today as checked; no forecast does not, which
    leaves the next attempt a chance.
    """
    log = log or logging.getLogger("uvicorn.error")
    now = now or dt.datetime.now()
    if not should_check(now, read_state(state_path)):
        return None

    days = await weather.daily_forecast(place, 2)
    if not days:
        log.info("alerts: no forecast for %s, staying silent", place)
        return None

    facts = fact_map(days)
    marked: list[str] = []
    text: str | None = None
    if llm is not None:
        verdict = await judge(llm, facts, timeout)
        text, reason = validate(verdict, facts)
        if text is not None:
            marked = [str(key) for key in verdict.get("because") or []]
            log.info("alerts: model speaks (%s)", reason)
        else:
            log.info("alerts: model did not produce a usable alert (%s)", reason)

    if text is None:
        fallback = decide(days[0], days[1] if len(days) > 1 else None)
        if fallback:
            text = fallback["text"]
            marked = fallback["kinds"]
            log.info("alerts: rule fallback speaks (%s)", ", ".join(marked))

    write_state(state_path, now.date(), marked or None)
    if text:
        log.info("alerts: %s", text)
    else:
        log.info("alerts: nothing worth saying today")
    return text


async def loop(session, runner, *, place: str, state_path: pathlib.Path, llm=None,
               interval: float = CHECK_INTERVAL, dry_run: bool = False,
               log: logging.Logger | None = None) -> None:
    log = log or logging.getLogger("uvicorn.error")
    while True:
        await asyncio.sleep(interval)
        try:
            if session.state != "idle":
                continue
            text = await check_once(place=place, state_path=state_path, llm=llm,
                                    log=log)
            if not text:
                continue
            if dry_run:
                log.info("alerts dry-run: %s", text)
                continue
            await runner.announce(text, task_id="alert")
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            log.warning("alert loop failed: %s", exc)
