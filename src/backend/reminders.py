
from __future__ import annotations

import asyncio
import dataclasses
import datetime as dt
import logging
import re
import uuid
from typing import Any

from . import timeexpr

TIME = re.compile(r"(?<![\d:])([01]?\d|2[0-3]):([0-5]\d)(?![\d:])")
TRIGGER_CN = "提醒我"
TRIGGER_EN = re.compile(r"\bremind\s+me\b", re.I)
LEAD = re.compile(r"^\s*(?:to|that|about|说|一下)\s+", re.I)
STRIP = " \t,.;:!?，。、；：！？"


@dataclasses.dataclass(frozen=True)
class Parsed:

    kind: str
    body: str = ""
    due_at: dt.datetime | None = None


def _is_trigger(text: str) -> bool:
    return TRIGGER_CN in text or bool(TRIGGER_EN.search(text))


def parse(text: str, now: dt.datetime | None = None) -> Parsed | None:
    if not _is_trigger(text):
        return None

    now = now or dt.datetime.now()
    match = TIME.search(text)
    if match is None:
        relative = timeexpr.parse_future(text, now)
        if relative is None:
            return Parsed("no_time")
        due = relative["due"]
        start, end = relative["span"]
        body = text[:start] + text[end:]
        body = TRIGGER_EN.sub(" ", body).replace(TRIGGER_CN, " ")
        body = re.sub(r"\s{2,}", " ", body).strip(STRIP)
        body = LEAD.sub("", body).strip(STRIP)
        if not body:
            return Parsed("no_body", due_at=due)
        return Parsed("ok", body=body, due_at=due)

    hour, minute = int(match.group(1)), int(match.group(2))
    due = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if due <= now:
        return Parsed("past", due_at=due)

    body = text[match.end():]
    body = LEAD.sub("", body).strip(STRIP)
    if not body:
        return Parsed("no_body", due_at=due)

    return Parsed("ok", body=body, due_at=due)


def fmt(moment: dt.datetime) -> str:
    return moment.strftime("%Y-%m-%d %H:%M:%S")


def add(conn, body: str, due_at: dt.datetime, now: dt.datetime | None = None) -> str:
    now = now or dt.datetime.now()
    cmt_id = f"cmt_{now:%Y%m%dT%H%M%S}_{uuid.uuid4().hex[:4]}"
    conn.execute(
        "insert into commitments"
        " (id, direction, text, due_at, status, created_at)"
        " values (?, 'aria_to_user', ?, ?, 'open', ?)",
        (cmt_id, body, fmt(due_at), fmt(now)),
    )
    conn.commit()
    return cmt_id


def due(conn, now: dt.datetime | None = None) -> list[Any]:
    now = now or dt.datetime.now()
    return list(conn.execute(
        "select id, text, due_at from commitments"
        " where status = 'open' and due_at is not null and due_at <= ?"
        " order by due_at",
        (fmt(now),),
    ))


def complete(conn, cmt_id: str, now: dt.datetime | None = None) -> None:
    now = now or dt.datetime.now()
    conn.execute(
        "update commitments set status = 'fulfilled', fulfilled_at = ?"
        " where id = ? and status = 'open'",
        (fmt(now), cmt_id),
    )
    conn.commit()


def reply_for(parsed: Parsed) -> str:
    if parsed.kind == "no_time":
        return "Give me a time in hours and minutes, like 21:30, and I'll remind you."
    if parsed.kind == "no_body":
        return "What should I remind you about?"
    if parsed.kind == "past":
        moment = parsed.due_at.strftime("%H:%M") if parsed.due_at else "that time"
        return f"{moment} has already passed today. Give me a later time."
    moment = parsed.due_at.strftime("%H:%M") if parsed.due_at else ""
    return f"Noted, Master. {moment}, {parsed.body}. I'll bring it up then."



PHRASE_HEAD = (
    "You are Aria, a local personal intelligence speaking to Master. "
    "Write one or two short sentences (at most 30 words). Calm, precise, faintly warm. "
    "Use only the facts given; never invent names, places, reasons or feelings. "
    "Address Master at most once. State the exact time and the reminder text. "
    "Mention the count only when it is above one, and only as continuity. "
    "You are the one reminding him: never say 'yourself' or 'remind yourself'. "
    "No greetings, no exclamation marks, no emoji, no questions. Answer in English."
)

ACK_SYSTEM = PHRASE_HEAD + (
    "\nYou are confirming a reminder you will give later. Do not say it is due now.\n"
    "Examples:\n"
    "21:30, Master. The stretch, held.\n"
    "Noted. The stretch at 21:30, the third time this week."
)

DUE_SYSTEM = PHRASE_HEAD + (
    "\nYou are reminding him now. Do not say 'held' and do not promise to remind him later.\n"
    "Examples:\n"
    "It is 21:30, Master. The stretch.\n"
    "21:30, Master. The stretch you set this morning."
)

CJK = re.compile(r"[\u4e00-\u9fff]")


def _facts(parsed: Parsed, created_at: str, count: int, now: dt.datetime) -> str:
    lines = [
        f"Reminder text: {parsed.body}",
        f"Due at: {parsed.due_at:%H:%M}" if parsed.due_at else "",
        f"Set at: {created_at}",
        f"Now: {now:%H:%M}",
    ]
    if count > 1:
        lines.append(f"Times the same reminder was set in the last 7 days: {count}")
    return "\n".join(line for line in lines if line).strip()


COUNT_WORDS = re.compile(r"\b(first|second|third|fourth|fifth)\b|\btimes\b", re.I)


def _valid(text: str, parsed: Parsed, count: int) -> bool:
    if not text or len(text) > 220 or "!" in text:
        return False
    if parsed.due_at is None or f"{parsed.due_at:%H:%M}" not in text:
        return False
    if parsed.body and not CJK.search(parsed.body):
        if parsed.body.lower() not in text.lower():
            return False
    if count <= 1 and COUNT_WORDS.search(text):
        return False
    allowed = {str(parsed.due_at.hour), str(parsed.due_at.minute)}
    if count > 1:
        allowed.add(str(count))
    for number in re.findall(r"\d+", text):
        if number not in allowed:
            return False
    return True


async def _collect(llm, system: str, facts: str, timeout: float) -> str:
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": facts},
    ]
    pieces: list[str] = []

    async def drain() -> None:
        async for piece in llm.chat(messages):
            pieces.append(piece)

    await asyncio.wait_for(drain(), timeout=timeout)
    return "".join(pieces).strip()


def _count_recent(conn, body: str, now: dt.datetime, days: int = 7) -> int:
    since = fmt(now - dt.timedelta(days=days))
    row = conn.execute(
        "select count(*) from commitments where text = ? and created_at >= ?",
        (body, since),
    ).fetchone()
    return int(row[0]) if row else 0


async def phrase(llm, parsed: Parsed, conn, now: dt.datetime | None = None,
                 timeout: float = 5.0) -> str:
    now = now or dt.datetime.now()
    try:
        count = _count_recent(conn, parsed.body, now)
        facts = _facts(parsed, fmt(now), count, now)
        text = await _collect(llm, ACK_SYSTEM, facts, timeout)
        if _valid(text, parsed, count):
            return text
    except Exception:
        pass
    return reply_for(parsed)


async def announce_text(llm, row, conn, now: dt.datetime | None = None,
                        timeout: float = 5.0) -> str:
    now = now or dt.datetime.now()
    body = row["text"]
    due_at = dt.datetime.strptime(row["due_at"], "%Y-%m-%d %H:%M:%S")
    parsed = Parsed("ok", body=body, due_at=due_at)
    fallback = f"It is {due_at:%H:%M}, Master. You asked me to remind you: {body}."
    try:
        count = _count_recent(conn, body, now)
        facts = _facts(parsed, "", count, now)
        text = await _collect(llm, DUE_SYSTEM, facts, timeout)
        if _valid(text, parsed, count):
            return text
    except Exception:
        pass
    return fallback


async def loop(conn, session, runner, llm, *, interval: float = 20.0,
               dry_run: bool = False,
               log: logging.Logger | None = None) -> None:
    log = log or logging.getLogger("uvicorn.error")
    while True:
        await asyncio.sleep(interval)
        try:
            if session.state != "idle":
                continue
            now = dt.datetime.now()
            rows = due(conn, now)
            if not rows:
                continue
            row = rows[0]
            text = await announce_text(llm, row, conn, now)
            if dry_run:
                log.info("reminder dry-run: %s", text)
                continue
            await runner.announce(text, task_id="reminder")
            complete(conn, row["id"], now)
            log.info("reminder spoken: %s", text)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            log.warning("reminder loop failed: %s", exc)
