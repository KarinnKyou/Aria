
from __future__ import annotations

import os
import pathlib
import shutil
import sys
from datetime import datetime, timedelta, timezone

FRONTEND = pathlib.Path(__file__).resolve().parent.parent
ROOT = FRONTEND.parent
sys.path.insert(0, str(ROOT))

PORT = int(os.environ.get("ARIA_E2E_PORT", "8431"))
TMP = ROOT / "var" / "tmp" / "console-e2e"
if TMP.exists():
    shutil.rmtree(TMP, ignore_errors=True)
(TMP / "audio").mkdir(parents=True)
(TMP / "artifacts").mkdir(parents=True)

os.environ["ARIA_DB"] = str(TMP / "aria.db")
os.environ["ARIA_AUDIO_DIR"] = str(TMP / "audio")
os.environ["ARIA_ARTIFACTS"] = str(TMP / "artifacts")
os.environ["ARIA_LLM"] = "fake"
os.environ["ARIA_TTS"] = "fake"
os.environ["ARIA_CHUNK_DELAY_MS"] = "0"
os.environ["ARIA_TTS_MS_PER_CHAR"] = "1"
os.environ["ARIA_PLAYBACK_GRACE_MS"] = "1200"
os.environ["ARIA_TASK_SECONDS"] = "0.4"

from src.backend import main  # noqa: E402

SEED = [
    (
        "turn_seed_01",
        "Turn notes.txt into one page of key points",
        "I turned the notes into one page and left the artifact on file, Master.",
        0,
    ),
    (
        "turn_seed_02",
        "Fix bug.py please",
        "bug.py is fixed. The failing case now passes, Master.",
        1,
    ),
    (
        "turn_seed_03",
        "Plan the week around the Thursday review",
        "Thursday is the anchor. Monday and Tuesday carry the preparation, Master.",
        2,
    ),
]

conn = main.memory.conn
for index, (turn_id, user, aria, days_ago) in enumerate(SEED):
    at = (datetime.now(timezone.utc) - timedelta(days=days_ago)).isoformat(
        timespec="seconds"
    ).replace("+00:00", "Z")
    conn.execute(
        "insert into messages(id, conversation_id, role, content, lang, created_at, turn_id) "
        "values(?,?,?,?,?,?,?)",
        (f"msg_seed_{index}_u", main.memory.conversation_id, "user", user, "en", at, turn_id),
    )
    conn.execute(
        "insert into messages(id, conversation_id, role, content, lang, created_at, turn_id) "
        "values(?,?,?,?,?,?,?)",
        (f"msg_seed_{index}_a", main.memory.conversation_id, "aria", aria, "en", at, turn_id),
    )
    conn.execute(
        "insert into episodes(id, title, summary, started_at, ended_at, conversation_id, "
        "salience, callback_eligible, key_moments_json, created_at) "
        "values(?,?,?,?,?,?,?,?,?,?)",
        (
            f"ep_seed_{index}",
            user,
            f"Master: {user}\nAria: {aria}",
            at,
            at,
            main.memory.conversation_id,
            0.4,
            0,
            f'{{"turn_id":"{turn_id}"}}',
            at,
        ),
    )
conn.commit()

if __name__ == "__main__":
    import uvicorn

    uvicorn.run(main.app, host="127.0.0.1", port=PORT, log_level="warning")
