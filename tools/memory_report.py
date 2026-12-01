
from __future__ import annotations

import argparse
import pathlib
import re
import sqlite3
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.backend.extract import QUESTION_START, should_extract  # noqa: E402


def open_readonly(path: pathlib.Path) -> sqlite3.Connection:
    conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def classify(text: str) -> str:
    stripped = text.strip()
    if not stripped:
        return "empty"
    words = re.findall(r"[A-Za-z0-9']+", stripped)
    if len(words) < 3:
        return "too_short"
    if stripped.endswith("?"):
        return "question"
    if words[0].lower() in QUESTION_START and not stripped.endswith("."):
        return "question"
    return "extract"


def scalar(conn: sqlite3.Connection, sql: str, args: tuple = ()) -> int:
    row = conn.execute(sql, args).fetchone()
    return int(row[0] or 0)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", default=str(ROOT / "var" / "aria.db"))
    args = parser.parse_args()
    path = pathlib.Path(args.db)
    if not path.exists():
        print(f"找不到数据库：{path}")
        return 1

    conn = open_readonly(path)
    try:
        users = [r["content"] for r in conn.execute(
            "select content from messages where role = 'user' order by rowid"
        )]
        reasons: dict[str, int] = {}
        for text in users:
            reason = classify(text)
            reasons[reason] = reasons.get(reason, 0) + 1

        aria_count = scalar(
            conn, "select count(*) from messages where role='aria'")
        print("== Aria 记忆产出报告 ==")
        print(f"库：{path}")
        print()
        print(f"消息：user {len(users)} 条，aria {aria_count} 条")
        print("用户消息形式过滤（不等于含事实）：")
        labels = {
            "extract": "通过长度/非问句",
            "question": "问句",
            "too_short": "太短",
            "empty": "空",
        }
        for name in ("extract", "question", "too_short", "empty"):
            if reasons.get(name):
                print(f"  {labels[name]:16} {reasons[name]:4}")
        print(f"  形式通过：{sum(1 for t in users if should_extract(t))} 条"
              "（寒暄、指令和纯聊天也会通过）")
        self_count = sum(
            1 for text in users
            if re.search(r"\b(?:i|i'm|i've|i'd|i'll|my|me|we|our)\b", text, re.I)
            and not text.strip().endswith("?")
        )
        print(f"  含第一人称陈述：{self_count} 条")
        linked = scalar(
            conn, "select count(distinct source_msg_id) from memories "
                  "where source_msg_id is not null")
        print(f"  有记忆落地的用户消息：{linked} 条")
        print()

        episodes = scalar(conn, "select count(*) from episodes")
        callback = scalar(conn, "select count(*) from episodes where callback_eligible = 1")
        avg_salience = conn.execute(
            "select avg(salience) from episodes").fetchone()[0] or 0.0
        print(f"Episode：{episodes} 条，可回提 {callback} 条，平均 salience {avg_salience:.2f}")
        print()

        rows = conn.execute(
            "select status, count(*) n from memories group by status order by status"
        ).fetchall()
        total = sum(int(r["n"]) for r in rows)
        print(f"记忆：{total} 条")
        for row in rows:
            print(f"  {row['status']:12} {row['n']:4}")
        print(f"  挂在 episode 上：{scalar(conn, 'select count(*) from memories where episode_id is not null')}")
        print(f"  用户确认过：{scalar(conn, 'select count(*) from memories where confirmed_by_user = 1')}")
        print(f"  缺出处：{scalar(conn, 'select count(*) from memories where source_msg_id is null and confirmed_by_user = 0')}")
        kinds = conn.execute(
            "select kind, count(*) n from memories group by kind order by kind"
        ).fetchall()
        for row in kinds:
            print(f"  {row['kind']:12} {row['n']:4}")
        print()

        subjects = conn.execute(
            "select subject, count(*) n from memories "
            "where subject is not null group by subject order by n desc limit 10"
        ).fetchall()
        if subjects:
            print("主语（前 10）：")
            for row in subjects:
                print(f"  {row['subject']:12} {row['n']:4}")
            print(f"  未识别：{scalar(conn, 'select count(*) from memories where subject is null')}")
            print()

        events = conn.execute(
            "select action, count(*) n from memory_events group by action order by action"
        ).fetchall()
        if events:
            print("记忆变更：")
            for row in events:
                print(f"  {row['action']:12} {row['n']:4}")
            print()
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
