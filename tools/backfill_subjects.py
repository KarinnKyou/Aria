
"""Backfill `subject` on historical memories.

`subject` is a column the schema created and indexed yet left entirely NULL (ADR 0011
records this). The write path is already covered (`add_memory` calls `derive_subject`);
this tool handles the historical rows.

Only empty values are filled: existing ones are left alone, so it can be re-run freely. A
row whose subject cannot be derived stays NULL — no guessing.

    python tools/backfill_subjects.py            # write for real
    python tools/backfill_subjects.py --dry-run  # report counts only
"""

from __future__ import annotations

import argparse
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.backend.db import connect  # noqa: E402
from src.backend.memory import PROPOSITION_KINDS, derive_subject  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", default=str(ROOT / "var" / "aria.db"))
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    path = pathlib.Path(args.db)
    if not path.exists():
        print(f"找不到数据库：{path}")
        return 1

    kinds = ",".join("?" for _ in PROPOSITION_KINDS)
    conn = connect(path)
    try:
        rows = conn.execute(
            f"select id, content from memories "
            f"where subject is null and kind in ({kinds})", PROPOSITION_KINDS
        ).fetchall()
        total = conn.execute("select count(*) from memories").fetchone()[0]
        updates = [(derive_subject(row["content"]), row["id"]) for row in rows]
        filled = [item for item in updates if item[0]]
        skipped = len(updates) - len(filled)

        print(f"记忆总数 {total}，命题型里缺 subject {len(rows)} 条")
        print(f"  能推出主语 {len(filled)} 条，认不出留空 {skipped} 条")

        if args.dry_run:
            print("\n--dry-run：不写库")
            return 0

        conn.executemany(
            "update memories set subject = ? where id = ? and subject is null",
            filled,
        )
        conn.commit()

        counts = conn.execute(
            "select subject, count(*) as n from memories "
            "where subject is not null group by subject order by n desc limit 10"
        ).fetchall()
        if counts:
            print("\n主语分布（前 10）：")
            for row in counts:
                print(f"  {row['subject']:16} {row['n']:4}")
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
