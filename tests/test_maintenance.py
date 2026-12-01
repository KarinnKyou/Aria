
import asyncio
import datetime as dt
import os

import pytest

from src.backend import maintenance, tts, vault
from src.backend.db import connect
from src.backend.memory import MemoryLayer


class StubLLM:
    def __init__(self, text="Master worked late."):
        self.text = text

    async def chat(self, messages, chunk_delay_ms=None):
        for char in self.text:
            yield char


@pytest.fixture()
def layer(tmp_path):
    return MemoryLayer(connect(tmp_path / "aria.db"))


def _episode(layer, when="2026-11-01T06:00:00Z"):
    episode_id = layer.add_episode(title="Hello", summary="Master: hi\nAria: ready")
    layer.conn.execute(
        "update episodes set started_at=?, ended_at=? where id=?", (when, when, episode_id)
    )
    layer.conn.commit()
    return episode_id



def test_parse_at():
    assert maintenance.parse_at("03:30") == (3, 30)
    assert maintenance.parse_at("7") == (7, 0)


def test_seconds_until_target_later_today():
    now = dt.datetime(2026, 11, 1, 1, 0, 0)
    assert maintenance.seconds_until("03:30", now) == 2.5 * 3600


def test_seconds_until_rolls_to_tomorrow_when_passed():
    now = dt.datetime(2026, 11, 1, 4, 0, 0)
    assert maintenance.seconds_until("03:30", now) == 23.5 * 3600


def test_seconds_until_exact_target_is_tomorrow():
    now = dt.datetime(2026, 11, 1, 3, 30, 0)
    assert maintenance.seconds_until("03:30", now) == 24 * 3600



def _wav(folder, name, age_days, now):
    path = folder / name
    path.write_bytes(b"RIFF")
    stamp = now - age_days * 86400
    os.utime(path, (stamp, stamp))
    return path


def test_prune_audio_removes_only_expired(tmp_path):
    now = 1_800_000_000.0
    old = _wav(tmp_path, "utt_0001_01.wav", 5, now)
    fresh = _wav(tmp_path, "utt_0002_01.wav", 1, now)

    result = tts.prune_audio(tmp_path, keep_days=3, now=now)

    assert result["deleted"] == 1
    assert result["bytes"] == 4
    assert not old.exists()
    assert fresh.exists()


def test_prune_audio_leaves_unknown_files(tmp_path):
    now = 1_800_000_000.0
    other = _wav(tmp_path, "notes.wav", 30, now)
    keep = _wav(tmp_path, "utt_0001_01.mp3", 30, now)

    tts.prune_audio(tmp_path, keep_days=3, now=now)

    assert other.exists()
    assert keep.exists()


def test_prune_audio_missing_folder_is_not_an_error(tmp_path):
    assert tts.prune_audio(tmp_path / "nope", keep_days=3) == {"deleted": 0, "bytes": 0}



def test_prune_snapshots_keeps_newest(tmp_path):
    names = [f"2026100{i}T030000Z" for i in range(1, 6)]
    for name in names:
        folder = tmp_path / name
        folder.mkdir()
        (folder / "manifest.json").write_text("{}", encoding="utf-8")

    removed = maintenance.prune_snapshots(tmp_path, keep=2)

    assert removed == 3
    assert sorted(item.name for item in tmp_path.iterdir()) == names[-2:]


def test_prune_snapshots_ignores_folders_without_manifest(tmp_path):
    manual = tmp_path / "20260101T000000Z"
    manual.mkdir()
    (manual / "keep.txt").write_text("x", encoding="utf-8")

    maintenance.prune_snapshots(tmp_path, keep=0)
    maintenance.prune_snapshots(tmp_path, keep=1)

    assert manual.exists()



def test_due_when_no_state_file(tmp_path):
    assert maintenance.due_for_catch_up(tmp_path / "missing") is True


def test_not_due_right_after_a_run(tmp_path):
    state = tmp_path / "last"
    now = dt.datetime(2026, 11, 1, 9, 0, 0)
    state.write_text(now.isoformat(timespec="seconds"), encoding="utf-8")
    assert maintenance.due_for_catch_up(state, now) is False


def test_due_after_a_night_off(tmp_path):
    state = tmp_path / "last"
    yesterday = dt.datetime(2026, 10, 31, 22, 0, 0)
    state.write_text(yesterday.isoformat(timespec="seconds"), encoding="utf-8")
    assert maintenance.due_for_catch_up(state, dt.datetime(2026, 11, 1, 9)) is True


def test_due_after_several_days(tmp_path):
    state = tmp_path / "last"
    state.write_text("2026-10-25T03:30:00", encoding="utf-8")
    assert maintenance.due_for_catch_up(state, dt.datetime(2026, 11, 1, 9)) is True


def test_mark_run_round_trip(tmp_path):
    state = tmp_path / "sub" / "last"
    maintenance.mark_run(state)
    previous = maintenance.last_run(state)
    assert previous is not None
    assert (dt.datetime.now() - previous).total_seconds() < 5


def test_catch_up_runs_once_then_stays_quiet(tmp_path, layer):
    _episode(layer)
    state = tmp_path / "last"
    kwargs = dict(snapshot_root=tmp_path / "snapshots",
                  vault_root=tmp_path / "vault",
                  audio_dir=tmp_path / "audio")

    first = asyncio.run(maintenance.catch_up_if_due(layer, StubLLM(), state, **kwargs))
    second = asyncio.run(maintenance.catch_up_if_due(layer, StubLLM(), state, **kwargs))

    assert first is not None and "snapshot" in first
    assert second is None



def test_run_once_does_all_three(tmp_path, layer):
    _episode(layer)
    audio = tmp_path / "audio"
    audio.mkdir()
    _wav(audio, "utt_0001_01.wav", 10, dt.datetime.now().timestamp())

    result = asyncio.run(maintenance.run_once(
        layer, StubLLM(),
        snapshot_root=tmp_path / "snapshots",
        vault_root=tmp_path / "vault",
        audio_dir=audio,
        keep_days=3,
    ))

    assert (tmp_path / "snapshots").is_dir()
    assert len(list((tmp_path / "snapshots").iterdir())) == 1
    assert result["audio"]["deleted"] == 1
    assert result["vault"]["diaries"] == 1
    assert (tmp_path / "vault/Journal/2026-11-01.md").exists()
    assert "snapshot_error" not in result
    assert "vault_error" not in result


def test_run_once_failure_does_not_stop_other_steps(tmp_path, layer):
    _episode(layer)
    audio = tmp_path / "audio"
    audio.mkdir()

    class BrokenLayer:

        def __init__(self, real):
            self.conn = real.conn

        def export_jsonl(self, folder):
            raise RuntimeError("库坏了")

    result = asyncio.run(maintenance.run_once(
        BrokenLayer(layer), StubLLM(),
        snapshot_root=tmp_path / "snapshots",
        vault_root=tmp_path / "vault",
        audio_dir=audio,
    ))

    assert "snapshot_error" in result
    assert result["vault"]["diaries"] == 1
    assert (tmp_path / "vault/Journal/2026-11-01.md").exists()


def test_vault_disabled_when_no_root(tmp_path, layer):
    result = asyncio.run(maintenance.run_once(
        layer, StubLLM(),
        snapshot_root=tmp_path / "snapshots",
        vault_root=None,
        audio_dir=tmp_path / "audio",
    ))
    assert "vault" not in result
    assert not (tmp_path / "vault").exists()
