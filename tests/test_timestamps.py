import datetime as dt

from src.backend import clock

SHANGHAI = dt.timezone(dt.timedelta(hours=8))


def test_utc_timestamp_becomes_local_time():
    assert clock.local_stamp("2026-11-22T02:00:00Z", "%H:%M",
                             tz=SHANGHAI) == "10:00"


def test_local_date_can_cross_back_a_day():
    assert clock.local_date("2026-11-21T16:30:00Z", tz=SHANGHAI) == "2026-11-22"


def test_local_date_keeps_the_timezone_day():
    assert clock.local_date("2026-11-22T02:00:00Z", tz=SHANGHAI) == "2026-11-22"


def test_offset_timestamp_without_z_is_accepted():
    assert clock.local_stamp("2026-11-22T02:00:00+00:00", "%H:%M",
                             tz=SHANGHAI) == "10:00"


def test_naive_timestamp_is_read_as_utc():
    assert clock.local_stamp("2026-11-22T02:00:00", "%H:%M",
                             tz=SHANGHAI) == "10:00"


def test_unparseable_input_degrades_instead_of_raising():
    assert clock.to_local("not a time") is None
    assert clock.local_stamp("not a time") == ""
    assert clock.local_date("not a time") == "not a time"


def test_empty_input_is_safe():
    assert clock.to_local("") is None
    assert clock.local_date("") == ""
