
from __future__ import annotations

import json
import pathlib
import sqlite3
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.backend.db import connect  # noqa: E402
from src.backend.memory import MemoryLayer  # noqa: E402

DB = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "var" / "aria.db"


def main() -> int:
    conn = connect(DB)
    memory = MemoryLayer(conn)

    rows = list(conn.execute(
        """
        select e.id, e.summary, e.started_at, e.key_moments_json
        from episodes e
        where not exists (
            select 1 from memories m
            where m.episode_id = e.id and m.kind = 'episode'
        )
        order by e.started_at
        """
    ))
    print(f"待回填情节：{len(rows)}")

    written = 0
    skipped = 0
    for row in rows:
        summary = (row["summary"] or "").strip()
        if not summary:
            skipped += 1
            continue
        turn_id = None
        if row["key_moments_json"]:
            try:
                turn_id = json.loads(row["key_moments_json"]).get("turn_id")
            except json.JSONDecodeError:
                turn_id = None
        if not turn_id:
            skipped += 1
            continue
        source = conn.execute(
            "select id from messages where turn_id = ? and role = 'user'"
            " order by created_at limit 1",
            (turn_id,),
        ).fetchone()
        if source is None:
            skipped += 1
            continue

        content = summary.replace("\n", " / ")
        duplicate = conn.execute(
            "select id from memories where source_msg_id = ? and kind = 'episode'"
            " and content = ?",
            (source["id"], content),
        ).fetchone()
        if duplicate is not None:
            skipped += 1
            continue
        try:
            mem_id = memory.add_memory(
                content=content,
                kind="episode",
                source_msg_id=source["id"],
                salience=0.3,
                confidence=0.9,
                episode_id=row["id"],
            )
        except sqlite3.IntegrityError:
            skipped += 1
            continue
        conn.execute("update memories set created_at = ? where id = ?",
                     (row["started_at"], mem_id))
        conn.commit()
        written += 1

    print(f"写入：{written}，跳过：{skipped}")
    total = conn.execute(
        "select count(*) from memories where kind = 'episode'").fetchone()[0]
    print(f"现共有情节记忆：{total}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
