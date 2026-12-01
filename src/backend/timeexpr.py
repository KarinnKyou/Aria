"""Convert "last week", "three days ago", "in half an hour" into absolute instants.

A 9B model is unreliable at date arithmetic; `HANDOFF §8` lists this as debt, in the
words "the backend should convert to dates and then inject them". This module does only
that: parse, then hand back a range or an instant. Wording is not its concern.

Three call sites share one parser, so the semantics cannot diverge:

- `prompts.compose(time_hint=...)`: injects the range into this turn's prompt, so the
  model only has to read it out
- `reminders.parse()`: relative expressions such as `in 30 minutes` or `half an hour from
  now` land in due_at
- future time-window filtering for retrieval will go through here too

Only enumerated phrasings are recognised. Anything else returns None and the caller
keeps its previous behaviour — no guessing.
"""

from __future__ import annotations

import datetime as dt
import re

_WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday",
             "Friday", "Saturday", "Sunday")

_CN_NUM = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
           "六": 6, "七": 7, "八": 8, "九": 9, "十": 10,
           "十一": 11, "十二": 12}


def _day_start(moment: dt.datetime) -> dt.datetime:
    return moment.replace(hour=0, minute=0, second=0, microsecond=0)


def _day_end(moment: dt.datetime) -> dt.datetime:
    return moment.replace(hour=23, minute=59, second=59, microsecond=0)


def _number(token: str | None) -> int | None:
    if token is None:
        return None
    token = token.strip()
    if token.isdigit():
        return int(token)
    return _CN_NUM.get(token)


def parse(text: str, now: dt.datetime | None = None) -> dict | None:
    """Parse one relative-time expression into ``{"label","start","end"}``; None if unknown.

    The range is closed and has second granularity. For a point event ("two hours ago"),
    start and end are equal.
    """
    if not text:
        return None
    now = now or dt.datetime.now()
    lowered = text.lower()
    today = _day_start(now)

    for pattern, offset in ((r"\byesterday\b", -1), (r"\btoday\b", 0),
                            (r"\btomorrow\b", 1)):
        match = re.search(pattern, lowered)
        if match:
            day = today + dt.timedelta(days=offset)
            return {"label": match.group(0), "start": day, "end": _day_end(day)}
    for word, offset in (("昨天", -1), ("今天", 0), ("明天", 1)):
        if word in text:
            day = today + dt.timedelta(days=offset)
            return {"label": word, "start": day, "end": _day_end(day)}

    match = re.search(r"\blast\s+(\d+)\s+days?\b", lowered) \
        or re.search(r"最近\s*(\d+|[一二两三四五六七八九十]+)\s*天", text) \
        or re.search(r"(?:过去|前)\s*(\d+|[一二两三四五六七八九十]+)\s*天", text)
    if match:
        count = _number(match.group(1))
        if count:
            start = _day_start(now - dt.timedelta(days=count - 1))
            return {"label": match.group(0).strip(), "start": start,
                    "end": _day_end(now)}

    match = re.search(r"\b(\d+)\s+days?\s+ago\b", lowered) \
        or re.search(r"(\d+|[一二两三四五六七八九十]+)\s*天前", text)
    if match:
        count = _number(match.group(1))
        if count:
            day = _day_start(now - dt.timedelta(days=count))
            return {"label": match.group(0).strip(), "start": day,
                    "end": _day_end(day)}

    if re.search(r"\blast\s+week\b", lowered) or "上周" in text:
        monday = today - dt.timedelta(days=today.weekday() + 7)
        return {"label": "last week", "start": monday,
                "end": _day_end(monday + dt.timedelta(days=6))}
    if re.search(r"\bthis\s+week\b", lowered) or "本周" in text:
        monday = today - dt.timedelta(days=today.weekday())
        return {"label": "this week", "start": monday,
                "end": _day_end(monday + dt.timedelta(days=6))}

    if re.search(r"\blast\s+month\b", lowered) or "上个月" in text:
        last = today.replace(day=1) - dt.timedelta(days=1)
        return {"label": "last month", "start": last.replace(day=1),
                "end": _day_end(last)}

    match = re.search(r"\b(\d+)\s+hours?\s+ago\b", lowered) \
        or re.search(r"(\d+|[一二两三四五六七八九十]+)\s*小时前", text)
    if match:
        count = _number(match.group(1))
        if count:
            moment = now - dt.timedelta(hours=count)
            return {"label": match.group(0).strip(), "start": moment, "end": moment}

    return None


def parse_future(text: str, now: dt.datetime | None = None) -> dict | None:
    """Parse "some instant in the future" into ``{"due","span"}``; None if unknown.

    ``span`` is the position of that expression in the source text, and the caller cuts it
    out of the body — a reminder's body is what is left once the time is said, not the whole
    sentence.
    """
    if not text:
        return None
    now = now or dt.datetime.now()
    lowered = text.lower()

    if "半小时后" in text:
        index = text.index("半小时后")
        return {"due": now + dt.timedelta(minutes=30),
                "span": (index, index + len("半小时后"))}
    match = re.search(r"\bin\s+(\d+)\s*(minutes?|mins?|hours?|hrs?)\b", lowered)
    if match:
        count = int(match.group(1))
        unit = match.group(2)
        delta = (dt.timedelta(hours=count) if unit.startswith("h")
                 else dt.timedelta(minutes=count))
        return {"due": now + delta, "span": match.span()}
    for pattern, unit in ((r"(\d+|[一二两三四五六七八九十]+)\s*小时(?:后|以后)", "hours"),
                          (r"(\d+|[一二两三四五六七八九十]+)\s*分钟(?:后|以后)", "minutes")):
        match = re.search(pattern, text)
        if not match:
            continue
        count = _number(match.group(1))
        if not count:
            continue
        delta = (dt.timedelta(hours=count) if unit == "hours"
                 else dt.timedelta(minutes=count))
        return {"due": now + delta, "span": match.span()}
    return None


def future_point(text: str, now: dt.datetime | None = None) -> dt.datetime | None:
    """Convenience wrapper for when only the instant is wanted, not the position."""
    parsed = parse_future(text, now)
    return parsed["due"] if parsed else None


def describe(window: dict) -> str:
    """One line for the model: expression = absolute range. It need not compute, only repeat it."""
    start, end = window["start"], window["end"]
    if start == end:
        return f"{window['label']} = {start:%Y-%m-%d %H:%M}"
    if start.date() == end.date():
        return f"{window['label']} = {start:%Y-%m-%d}"
    return (f"{window['label']} = {start:%Y-%m-%d} to {end:%Y-%m-%d} "
            f"({_WEEKDAYS[start.weekday()]} to {_WEEKDAYS[end.weekday()]})")
