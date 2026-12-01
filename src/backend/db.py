
from __future__ import annotations

import pathlib
import re
import sqlite3

ROOT = pathlib.Path(__file__).resolve().parents[2]
SCHEMA = ROOT / "db" / "schema.sql"

VEC0 = re.compile(r"CREATE VIRTUAL TABLE\s+vec_memories\s+USING\s+vec0\([^;]*\);", re.S)
TABLE_DDL = re.compile(r"CREATE TABLE (?P<name>[a-z_]+) \(.*?\n\);", re.S)


def _apply_missing_tables(conn: sqlite3.Connection) -> None:
    existing = {
        row[0] for row in conn.execute(
            "select name from sqlite_master where type='table'"
        )
    }
    ddl = SCHEMA.read_text(encoding="utf-8")
    for match in TABLE_DDL.finditer(ddl):
        if match.group("name") not in existing:
            conn.executescript(match.group(0))


def integrity_check(conn: sqlite3.Connection) -> str:
    row = conn.execute("PRAGMA quick_check").fetchone()
    return str(row[0]) if row else "unknown"


def _load_vec(conn: sqlite3.Connection) -> bool:
    try:
        import sqlite_vec

        conn.enable_load_extension(True)
        conn.load_extension(sqlite_vec.loadable_path())
        conn.enable_load_extension(False)
        conn.execute("select vec_version()").fetchone()
        return True
    except Exception:  # noqa: BLE001
        return False


def vec_ready(conn: sqlite3.Connection) -> bool:
    try:
        conn.execute("select vec_version()").fetchone()
        return True
    except Exception:  # noqa: BLE001
        return False


def _migrate(conn: sqlite3.Connection) -> None:
    columns = {row[1] for row in conn.execute("PRAGMA table_info(memories)")}
    if "valid_from" not in columns:
        conn.execute("ALTER TABLE memories ADD COLUMN valid_from TEXT")
    if "valid_to" not in columns:
        conn.execute("ALTER TABLE memories ADD COLUMN valid_to TEXT")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_mem_validity ON memories(kind, valid_to)"
    )
    conn.execute(
        "UPDATE memories SET valid_from = created_at WHERE valid_from IS NULL"
    )
    conn.execute(
        "UPDATE memories SET valid_to = COALESCE(last_confirmed_at, created_at)"
        " WHERE status = 'superseded' AND valid_to IS NULL"
    )
    conn.commit()


def connect(db_path: pathlib.Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path, check_same_thread=False)
    _load_vec(conn)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    ready = conn.execute(
        "select count(*) from sqlite_master where type='table' and name='memories'"
    ).fetchone()[0]
    if not ready:
        ddl = VEC0.sub("-- vec_memories 跳过：需要 sqlite-vec 扩展\n",
                       SCHEMA.read_text(encoding="utf-8"))
        conn.executescript(ddl)
    else:
        _apply_missing_tables(conn)
    _migrate(conn)
    state = integrity_check(conn)
    if state != "ok":
        conn.close()
        raise sqlite3.DatabaseError(f"数据库完整性检查失败：{state}")
    return conn
