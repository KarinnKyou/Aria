
import sqlite3

import pytest

from src.backend.db import connect, integrity_check


def test_new_database_is_healthy(tmp_path):
    conn = connect(tmp_path / "aria.db")
    try:
        assert integrity_check(conn) == "ok"
    finally:
        conn.close()


def test_corrupt_database_is_refused(tmp_path):
    path = tmp_path / "broken.db"
    path.write_bytes(b"this is not a sqlite database")
    with pytest.raises(sqlite3.DatabaseError):
        connect(path)
