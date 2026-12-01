
from __future__ import annotations

import time

from .memory import estimate_tokens, now_iso
from .prompts import compose_diary

MAX_EPISODES = 12
MAX_DAYS_PER_RUN = 3
MAX_FACTS = 20


def _dicts(cursor) -> list[dict]:
    columns = [item[0] for item in cursor.description]
    return [dict(zip(columns, row)) for row in cursor.fetchall()]


def day_episodes(conn, day: str) -> list[dict]:
    return _dicts(conn.execute(
        "select id, title, summary, started_at from episodes "
        "where substr(started_at, 1, 10) = ? order by started_at, rowid",
        (day,),
    ))


def sample(episodes: list[dict], limit: int = MAX_EPISODES) -> list[dict]:
    if limit <= 0 or len(episodes) <= limit:
        return list(episodes)
    if limit == 1:
        return [episodes[0]]
    step = (len(episodes) - 1) / (limit - 1)
    return [episodes[round(index * step)] for index in range(limit)]


def active_facts(conn, limit: int = MAX_FACTS) -> list[str]:
    rows = _dicts(conn.execute(
        "select content from memories where status = 'active' "
        "and kind in ('fact','preference') order by salience desc, created_at desc "
        "limit ?",
        (limit,),
    ))
    return [row["content"] for row in rows]


def get(conn, day: str) -> dict | None:
    row = conn.execute("select * from diaries where date = ?", (day,)).fetchone()
    return dict(row) if row else None


def save(conn, day: str, text: str, *, model: str, prompt_tokens: int = 0,
         completion_tokens: int = 0, elapsed_ms: int = 0) -> None:
    conn.execute(
        "insert into diaries(date, text, model, prompt_tokens, completion_tokens, "
        "elapsed_ms, created_at) values(?,?,?,?,?,?,?) "
        "on conflict(date) do update set text=excluded.text, model=excluded.model, "
        "prompt_tokens=excluded.prompt_tokens, "
        "completion_tokens=excluded.completion_tokens, "
        "elapsed_ms=excluded.elapsed_ms, created_at=excluded.created_at",
        (day, text, model, prompt_tokens, completion_tokens, elapsed_ms, now_iso()),
    )
    conn.commit()


def all_days(conn) -> list[str]:
    rows = conn.execute(
        "select distinct substr(started_at, 1, 10) as day from episodes "
        "where day is not null order by day"
    ).fetchall()
    return [row["day"] for row in rows]


def missing_days(conn, limit: int = MAX_DAYS_PER_RUN) -> list[str]:
    rows = conn.execute(
        "select distinct substr(started_at, 1, 10) as day from episodes "
        "where day is not null and day not in (select date from diaries) "
        "order by day"
    ).fetchall()
    return [row["day"] for row in rows][:max(0, limit)]


async def generate(llm, conn, day: str, *, force: bool = False,
                   model: str = "") -> dict | None:
    if not force and get(conn, day) is not None:
        return None

    episodes = day_episodes(conn, day)
    if not episodes:
        return None

    picked = sample(episodes)
    messages = compose_diary(day, picked, active_facts(conn))
    prompt_tokens = sum(estimate_tokens(item["content"]) for item in messages)

    started = time.perf_counter()
    chunks: list[str] = []
    async for piece in llm.chat(messages):
        chunks.append(piece)
    elapsed_ms = int((time.perf_counter() - started) * 1000)

    text = "".join(chunks).strip()
    if not text:
        return None

    save(conn, day, text, model=model or "unknown",
         prompt_tokens=prompt_tokens,
         completion_tokens=estimate_tokens(text),
         elapsed_ms=elapsed_ms)
    return {
        "date": day,
        "episodes": len(episodes),
        "samples": len(picked),
        "prompt_tokens": prompt_tokens,
        "completion_tokens": estimate_tokens(text),
        "elapsed_ms": elapsed_ms,
    }


async def catch_up(llm, conn, *, days: int = MAX_DAYS_PER_RUN,
                   force: bool = False, model: str = "") -> list[dict]:
    if days <= 0:
        return []
    if force:
        targets = all_days(conn)[-days:]
    else:
        targets = missing_days(conn, limit=days)

    out: list[dict] = []
    for day in targets:
        record = await generate(llm, conn, day, force=force, model=model)
        if record:
            out.append(record)
    return out
