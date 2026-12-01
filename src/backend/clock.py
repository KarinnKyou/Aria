
from __future__ import annotations

import datetime as dt
import os

_WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday",
             "Friday", "Saturday", "Sunday")


def enabled() -> bool:
    return os.environ.get("ARIA_CLOCK", "1").strip() != "0"


def now() -> dt.datetime:
    return dt.datetime.now().astimezone()


def _offset_label(moment: dt.datetime) -> str:
    total_minutes = int((moment.utcoffset() or dt.timedelta(0)).total_seconds()) // 60
    sign = "+" if total_minutes >= 0 else "-"
    hours, minutes = divmod(abs(total_minutes), 60)
    return f"UTC{sign}{hours:02d}:{minutes:02d}"


def line(moment: dt.datetime | None = None) -> str:
    moment = moment or now()
    return (f"{moment:%Y-%m-%d %H:%M} "
            f"{_offset_label(moment)}, {_WEEKDAYS[moment.weekday()]}")


def to_local(iso: str, tz: dt.tzinfo | None = None) -> dt.datetime | None:
    """Convert a stored UTC timestamp to local time; None if it cannot be parsed.

    The database stores UTC only (`datetime.now(timezone.utc)`), and **every place that shows
    a time to a human or to the model must go through this function**. Slicing the string as
    `iso[11:16]` yields the UTC clock hour: at UTC+8 it renders 10:00 as 02:00 and pushes
    local 00:00–08:00 conversations into the previous day's diary group.
    """
    if not iso:
        return None
    try:
        moment = dt.datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=dt.timezone.utc)
    return moment.astimezone(tz)


def local_stamp(iso: str, fmt: str = "%H:%M",
                tz: dt.tzinfo | None = None) -> str:
    """A formatted local-time string; empty on parse failure, as callers already expect."""
    moment = to_local(iso, tz)
    return moment.strftime(fmt) if moment else ""


def local_date(iso: str, tz: dt.tzinfo | None = None) -> str:
    """Local date `YYYY-MM-DD`; on parse failure, fall back to the original first 10 characters."""
    moment = to_local(iso, tz)
    return moment.strftime("%Y-%m-%d") if moment else str(iso)[:10]
