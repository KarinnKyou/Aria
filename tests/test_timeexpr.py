import datetime as dt

import pytest

from src.backend import timeexpr

NOW = dt.datetime(2026, 11, 22, 15, 30)


def _d(month, day, hour=0, minute=0, second=0):
    return dt.datetime(2026, month, day, hour, minute, second)


def test_yesterday_is_a_whole_day():
    window = timeexpr.parse("what did I say yesterday?", NOW)
    assert window["start"] == _d(11, 21)
    assert window["end"] == _d(11, 21, 23, 59, 59)


def test_today_and_tomorrow():
    assert timeexpr.parse("today", NOW)["start"] == _d(11, 22)
    assert timeexpr.parse("tomorrow", NOW)["start"] == _d(11, 23)


def test_chinese_day_words():
    assert timeexpr.parse("我昨天说过什么", NOW)["start"] == _d(11, 21)
    assert timeexpr.parse("今天", NOW)["start"] == _d(11, 22)
    assert timeexpr.parse("明天再说", NOW)["start"] == _d(11, 23)


def test_last_week_is_the_previous_monday_to_sunday():
    window = timeexpr.parse("what did we talk about last week?", NOW)
    assert window["start"] == _d(11, 9)
    assert window["end"] == _d(11, 15, 23, 59, 59)


def test_this_week_starts_on_monday():
    window = timeexpr.parse("本周", NOW)
    assert window["start"] == _d(11, 16)
    assert window["end"] == _d(11, 22, 23, 59, 59)


def test_last_month_is_a_calendar_month():
    window = timeexpr.parse("last month", NOW)
    assert window["start"] == _d(10, 1)
    assert window["end"] == _d(10, 31, 23, 59, 59)


def test_last_n_days_includes_today():
    window = timeexpr.parse("the last 3 days", NOW)
    assert window["start"] == _d(11, 20)
    assert window["end"] == _d(11, 22, 23, 59, 59)


def test_n_days_ago_is_that_single_day():
    window = timeexpr.parse("3 days ago you told me", NOW)
    assert window["start"] == _d(11, 19)
    assert window["end"] == _d(11, 19, 23, 59, 59)


def test_chinese_relative_days():
    assert timeexpr.parse("三天前", NOW)["start"] == _d(11, 19)
    assert timeexpr.parse("最近三天", NOW)["start"] == _d(11, 20)


def test_an_hour_offset_is_a_point_not_a_window():
    window = timeexpr.parse("two hours ago", NOW)
    assert window is None
    window = timeexpr.parse("2 hours ago", NOW)
    assert window["start"] == window["end"] == NOW - dt.timedelta(hours=2)


def test_unrecognized_text_returns_nothing():
    assert timeexpr.parse("explain how a hurricane forms", NOW) is None
    assert timeexpr.parse("", NOW) is None


def test_describe_gives_the_model_a_ready_date_range():
    window = timeexpr.parse("last week", NOW)
    text = timeexpr.describe(window)
    assert "2026-11-09" in text
    assert "2026-11-15" in text
    assert "Monday" in text and "Sunday" in text


def test_describe_of_a_single_day_has_no_range():
    text = timeexpr.describe(timeexpr.parse("yesterday", NOW))
    assert text == "yesterday = 2026-11-21"


def test_future_point_in_minutes():
    assert timeexpr.future_point("in 30 minutes", NOW) == NOW + dt.timedelta(minutes=30)


def test_future_point_in_hours():
    assert timeexpr.future_point("in 2 hours", NOW) == NOW + dt.timedelta(hours=2)


def test_future_point_chinese():
    assert timeexpr.future_point("半小时后", NOW) == NOW + dt.timedelta(minutes=30)
    assert timeexpr.future_point("两小时后", NOW) == NOW + dt.timedelta(hours=2)
    assert timeexpr.future_point("45分钟后", NOW) == NOW + dt.timedelta(minutes=45)


def test_future_point_rejects_a_clock_time():
    assert timeexpr.future_point("at 21:30", NOW) is None
    assert timeexpr.future_point("明天八点", NOW) is None


def test_compose_injects_the_resolved_range():
    from src.backend import prompts

    window = timeexpr.parse("last week", NOW)
    messages = prompts.compose("PERSONA", "", [], "what did I say last week",
                               "CLOCK", time_hint=timeexpr.describe(window))

    injected = messages[-1]["content"]
    assert "2026-11-09" in injected and "2026-11-15" in injected
    assert "do not recompute" in injected
    assert injected.endswith("what did I say last week")


def test_compose_without_a_hint_is_unchanged():
    from src.backend import prompts

    messages = prompts.compose("PERSONA", "", [], "hello", "CLOCK")
    assert "resolved to exact dates" not in messages[-1]["content"]


def test_reminder_accepts_a_relative_time():
    from src.backend import reminders

    parsed = reminders.parse("remind me in 30 minutes to stretch", NOW)

    assert parsed is not None
    assert parsed.kind == "ok"
    assert parsed.due_at == NOW + dt.timedelta(minutes=30)
    assert parsed.body == "stretch"


def test_reminder_accepts_a_chinese_relative_time():
    from src.backend import reminders

    parsed = reminders.parse("半小时后提醒我喝水", NOW)

    assert parsed is not None
    assert parsed.kind == "ok"
    assert parsed.due_at == NOW + dt.timedelta(minutes=30)
    assert parsed.body == "喝水"


def test_absolute_clock_time_still_wins_over_the_relative_parser():
    from src.backend import reminders

    parsed = reminders.parse("remind me at 21:30 to take the pills", NOW)

    assert parsed.kind == "ok"
    assert parsed.due_at.hour == 21 and parsed.due_at.minute == 30


def test_a_reminder_with_no_time_at_all_is_still_no_time():
    from src.backend import reminders

    assert reminders.parse("remind me to stretch", NOW).kind == "no_time"
