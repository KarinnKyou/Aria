
import datetime as dt
import sqlite3

import pytest

from src.backend import reminders

NOW = dt.datetime(2026, 11, 19, 12, 0, 0)


@pytest.mark.parametrize("text,hour,minute", [
    ("提醒我 21:30 吃药", 21, 30),
    ("提醒我21:30吃药", 21, 30),
    ("提醒我 13:05 交报告", 13, 5),
    ("remind me at 21:30 to stretch", 21, 30),
    ("remind me 21:30 to call mom", 21, 30),
])
def test_parses_absolute_time(text, hour, minute):
    parsed = reminders.parse(text, NOW)
    assert parsed is not None
    assert parsed.kind == "ok"
    assert parsed.due_at == NOW.replace(hour=hour, minute=minute)


def test_keeps_the_body():
    parsed = reminders.parse("提醒我 21:30 吃药", NOW)
    assert parsed is not None
    assert parsed.body == "吃药"

    parsed = reminders.parse("remind me at 21:30 to stretch", NOW)
    assert parsed is not None
    assert parsed.body == "stretch"


def test_rejects_late_time():
    parsed = reminders.parse("提醒我 09:00 吃药", NOW)
    assert parsed is not None
    assert parsed.kind == "past"


def test_missing_time():
    parsed = reminders.parse("提醒我吃药", NOW)
    assert parsed is not None
    assert parsed.kind == "no_time"


def test_missing_body():
    parsed = reminders.parse("提醒我 21:30", NOW)
    assert parsed is not None
    assert parsed.kind == "no_body"


def test_not_a_reminder():
    assert reminders.parse("今天天气不错", NOW) is None
    assert reminders.parse("21:30", NOW) is None


def test_invalid_minute_is_not_a_time():
    parsed = reminders.parse("提醒我 21:75 吃药", NOW)
    assert parsed is not None
    assert parsed.kind == "no_time"


def _conn():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute(
        "create table commitments ("
        "id text primary key, direction text, text text, due_at text,"
        "status text, subject text, created_at text, fulfilled_at text)"
    )
    return conn


def test_store_and_list_due():
    conn = _conn()
    due_at = NOW + dt.timedelta(minutes=5)
    cmt_id = reminders.add(conn, "吃药", due_at, NOW)

    assert reminders.due(conn, NOW) == []
    rows = reminders.due(conn, NOW + dt.timedelta(minutes=6))
    assert [row["id"] for row in rows] == [cmt_id]
    assert rows[0]["text"] == "吃药"

    reminders.complete(conn, cmt_id, NOW + dt.timedelta(minutes=7))
    assert reminders.due(conn, NOW + dt.timedelta(minutes=8)) == []


def test_reply_mentions_time_and_body():
    parsed = reminders.parse("提醒我 21:30 吃药", NOW)
    assert parsed is not None
    reply = reminders.reply_for(parsed)
    assert "21:30" in reply
    assert "吃药" in reply



from fastapi.testclient import TestClient  # noqa: E402

from src.backend import main  # noqa: E402

client = TestClient(main.app)


def test_turn_routes_reminder_without_a_time():
    client.post("/client/ready")
    response = client.post("/turn", json={"text": "remind me later"})
    assert response.status_code == 200
    assert response.json()["route"] == "reminder"


def test_turn_stores_a_reminder():
    now = dt.datetime.now()
    due = now + dt.timedelta(minutes=10)
    if due.date() != now.date():
        pytest.skip("跨零点时不适合用绝对时间")

    client.post("/client/ready")
    response = client.post("/turn", json={"text": f"remind me at {due:%H:%M} to stretch"})
    assert response.json()["route"] == "reminder"

    row = main.conn.execute(
        "select text, status from commitments order by created_at desc limit 1"
    ).fetchone()
    assert row["text"] == "stretch"
    assert row["status"] == "open"

