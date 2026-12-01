
import json
import pathlib
import re
import sqlite3
import sys

ROOT = pathlib.Path(__file__).resolve().parent
FAILED = []


def check(label, ok, detail=""):
    if ok:
        print(f"  ok   {label}")
    else:
        print(f"  FAIL {label} {detail}")
        FAILED.append(label)


print("sqlite:", sqlite3.sqlite_version)

con = sqlite3.connect(":memory:")
has_fts5 = bool(
    con.execute(
        "select count(*) from pragma_compile_options where compile_options like '%FTS5%'"
    ).fetchone()[0]
)
check("FTS5 可用", has_fts5)

sql = (ROOT / "db" / "schema.sql").read_text(encoding="utf-8")

sql_test = re.sub(
    r"CREATE VIRTUAL TABLE vec_memories USING vec0\(\s*memory_id TEXT PRIMARY KEY,"
    r"\s*embedding FLOAT\[1024\]\s*\);",
    "CREATE TABLE vec_memories (memory_id TEXT PRIMARY KEY, embedding BLOB);",
    sql,
)
if "CREATE VIRTUAL TABLE vec_memories USING vec0" in sql_test:
    check("vec0 替身替换", False)
    sys.exit(1)

try:
    con.executescript(sql_test)
    check("DDL 全部可执行", True)
except Exception as e:  # noqa: BLE001
    check("DDL 全部可执行", False, f"{type(e).__name__}: {e}")
    sys.exit(1)

objects = [
    r[0]
    for r in con.execute(
        "select name from sqlite_master where type in ('table','view') order by 1"
    )
]
print("  对象数:", len(objects))

con.execute(
    "insert into conversations(id,started_at,channel) values('conv_1','2026-10-29','voice')"
)
con.execute(
    "insert into messages(id,conversation_id,role,content,created_at) "
    "values('msg_1','conv_1','user','hello','2026-10-29')"
)

for stmt, label in [
    ("update messages set content='x' where id='msg_1'", "messages 拒绝 UPDATE（append-only）"),
    ("delete from messages where id='msg_1'", "messages 拒绝 DELETE（append-only）"),
]:
    try:
        con.execute(stmt)
        check(label, False, "没有被拒绝")
    except sqlite3.DatabaseError:
        check(label, True)

con.execute(
    "insert into memories(id,kind,content,lang,source_msg_id,created_at) "
    "values('mem_1','fact','user lives in Shanghai','en','msg_1','2026-10-29')"
)
hit = con.execute(
    "select rowid, content from memories_fts where memories_fts match 'Shanghai'"
).fetchall()
check("FTS5 检索命中", bool(hit), str(hit))

try:
    con.execute(
        "insert into memories(id,kind,content,lang,sensitivity,created_at) "
        "values('mem_2','fact','api key sk-xxx','en','secret','2026-10-29')"
    )
    check("secret 级记忆被拒绝", False, "没有拒绝")
except sqlite3.IntegrityError:
    check("secret 级记忆被拒绝", True)

try:
    con.execute(
        "insert into voices(id,engine,model,lang,voice_key,sample_rate,canonical,created_at) "
        "values('kokoro.zf_xiaoyi','kokoro','Kokoro-82M-v1.1-zh','zh-CN','zf_xiaoyi',"
        "24000,1,'2026-10-29')"
    )
    check("canonical voice 唯一", False, "第二个 canonical 没有被拒绝")
except sqlite3.IntegrityError:
    check("canonical voice 唯一", True)


print()
if FAILED:
    print(f"FAILED: {len(FAILED)} 项 -> {', '.join(FAILED)}")
    sys.exit(1)
print("ALL GREEN")
