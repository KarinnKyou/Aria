
from __future__ import annotations

import pathlib
import sys

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.backend.db import connect  # noqa: E402
from src.backend.embeddings import Embedder  # noqa: E402

DB = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "var" / "aria.db"
BATCH = 16


def main() -> int:
    conn = connect(DB)
    embedder = Embedder()
    if not embedder.available():
        print("嵌入器不可用：检查 fastembed 与模型缓存。")
        return 1

    rows = list(conn.execute(
        "select m.id, m.content from memories m"
        " where not exists (select 1 from memory_vectors v where v.memory_id = m.id)"
        " order by m.seq"
    ))
    print(f"待补向量：{len(rows)}")

    written = 0
    for offset in range(0, len(rows), BATCH):
        batch = rows[offset:offset + BATCH]
        vectors = embedder.encode([row["content"] for row in batch])
        if vectors is None:
            print("批编码失败，停止。")
            return 1
        for row, vector in zip(batch, vectors):
            data = np.asarray(vector, dtype="<f4")
            conn.execute(
                "insert or replace into memory_vectors(memory_id, dim, embedding, created_at)"
                " values(?,?,?,datetime('now'))",
                (row["id"], int(data.shape[0]), memory_vectors_binary(data)),
            )
        conn.commit()
        written += len(batch)
        print(f"  {written}/{len(rows)}")

    total = conn.execute("select count(*) from memory_vectors").fetchone()[0]
    print(f"完成。向量总数：{total}")
    return 0


def memory_vectors_binary(data: np.ndarray):
    import sqlite3
    return sqlite3.Binary(data.tobytes())


if __name__ == "__main__":
    sys.exit(main())
