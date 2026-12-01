
import os
import pathlib
import shutil
import sys
import tempfile

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

_TMP_ROOT = ROOT / "var" / "tmp"
_TMP_ROOT.mkdir(parents=True, exist_ok=True)
_TMP = pathlib.Path(tempfile.mkdtemp(prefix="aria_test_", dir=_TMP_ROOT))

tempfile.tempdir = str(_TMP_ROOT)

os.environ["ARIA_DB"] = str(_TMP / "aria.db")
os.environ["ARIA_ARTIFACTS"] = str(_TMP / "artifacts")
os.environ["ARIA_AUDIO_DIR"] = str(_TMP / "audio")
os.environ["ARIA_WORKSPACE"] = str(_TMP / "workspace")
(_TMP / "workspace").mkdir(parents=True, exist_ok=True)
os.environ["ARIA_TASK_SECONDS"] = "0.3"
os.environ["ARIA_CHUNK_DELAY_MS"] = "0"
os.environ["ARIA_PLAYBACK_GRACE_MS"] = "0"
os.environ["ARIA_TTS_MS_PER_CHAR"] = "1"
os.environ["ARIA_EMBED"] = "0"
os.environ["ARIA_LLM"] = "fake"
os.environ["ARIA_TTS"] = "fake"
os.environ["ARIA_STT"] = "fake"
os.environ["ARIA_CLOCK"] = "0"
os.environ["ARIA_KEYS_FILE"] = str(_TMP / "keys.json")


def pytest_sessionfinish(session, exitstatus):
    try:
        from src.backend import main

        main.store.conn.close()
    except Exception:  # noqa: BLE001
        pass
    shutil.rmtree(_TMP, ignore_errors=True)


@pytest.fixture(autouse=True)
def fresh_state():
    from src.backend import main

    main.extractor.cancel_all()
    main.runner.abort()
    main.session.reset()
    main.bus.reset()
    yield
    main.extractor.cancel_all()
    main.runner.abort()
