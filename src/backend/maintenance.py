
from __future__ import annotations

import asyncio
import datetime as dt
import os
import pathlib

from . import diary, prompts, tts, vault

DEFAULT_AT = os.environ.get("ARIA_MAINTENANCE_AT", "03:30")
DEFAULT_KEEP_SNAPSHOTS = int(os.environ.get("ARIA_SNAPSHOT_KEEP", "30"))
DEFAULT_VAULT_DAYS = 3


def parse_at(value: str) -> tuple[int, int]:
    hour, _, minute = value.partition(":")
    return int(hour), int(minute or 0)


def seconds_until(at: str = DEFAULT_AT, now: dt.datetime | None = None) -> float:
    hour, minute = parse_at(at)
    moment = now or dt.datetime.now()
    target = moment.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if target <= moment:
        target += dt.timedelta(days=1)
    return (target - moment).total_seconds()


def snapshot(layer, root: pathlib.Path) -> dict:
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return layer.export_jsonl(pathlib.Path(root) / stamp)


def last_run(state_path: pathlib.Path) -> dt.datetime | None:
    try:
        raw = pathlib.Path(state_path).read_text(encoding="utf-8").strip()
        return dt.datetime.fromisoformat(raw)
    except (OSError, ValueError):
        return None


def mark_run(state_path: pathlib.Path) -> None:
    path = pathlib.Path(state_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(dt.datetime.now().isoformat(timespec="seconds"),
                    encoding="utf-8", newline="\n")


def due_for_catch_up(state_path: pathlib.Path,
                     now: dt.datetime | None = None) -> bool:
    previous = last_run(state_path)
    if previous is None:
        return True
    moment = now or dt.datetime.now()
    return previous.date() < moment.date()




def prune_snapshots(root: pathlib.Path,
                    keep: int = DEFAULT_KEEP_SNAPSHOTS) -> int:
    root = pathlib.Path(root)
    if not root.exists() or keep <= 0:
        return 0
    folders = sorted(
        (item for item in root.iterdir() if item.is_dir() and (item / "manifest.json").exists()),
        key=lambda item: item.name,
    )
    removed = 0
    for folder in folders[:-keep]:
        try:
            for child in folder.iterdir():
                child.unlink()
            folder.rmdir()
            removed += 1
        except OSError:
            continue
    return removed


async def run_once(layer, llm, *, snapshot_root: pathlib.Path,
                   vault_root: pathlib.Path | None = None,
                   audio_dir: pathlib.Path | None = None,
                   keep_days: float | None = None,
                   keep_snapshots: int = DEFAULT_KEEP_SNAPSHOTS,
                   vault_days: int = DEFAULT_VAULT_DAYS) -> dict:
    result: dict = {}

    try:
        result["snapshot"] = snapshot(layer, snapshot_root)
        result["snapshot_pruned"] = prune_snapshots(snapshot_root, keep_snapshots)
    except Exception as exc:  # noqa: BLE001
        result["snapshot_error"] = str(exc)


    try:
        result["audio"] = tts.prune_audio(
            audio_dir or tts.AUDIO_DIR,
            tts.DEFAULT_AUDIO_KEEP_DAYS if keep_days is None else keep_days,
        )
    except Exception as exc:  # noqa: BLE001
        result["audio_error"] = str(exc)

    if vault_root is not None:
        try:
            generated = await diary.catch_up(llm, layer.conn, days=vault_days,
                                             model="daily")
            exported = await asyncio.to_thread(vault.export, layer.conn, vault_root)
            result["vault"] = {
                "diaries": len(generated),
                "written": len(exported["written"]),
            }
        except Exception as exc:  # noqa: BLE001
            result["vault_error"] = str(exc)

    return result


async def _run_and_mark(layer, llm, state_path: pathlib.Path | None, **kwargs) -> dict:
    report = await run_once(layer, llm, **kwargs)
    if state_path is not None:
        mark_run(state_path)
    return report


async def catch_up_if_due(layer, llm, state_path: pathlib.Path,
                          **kwargs) -> dict | None:
    if not due_for_catch_up(state_path):
        return None
    return await _run_and_mark(layer, llm, state_path, **kwargs)


async def loop(layer, llm, *, at: str = DEFAULT_AT,
               state_path: pathlib.Path | None = None, **kwargs) -> None:
    if state_path is not None:
        try:
            report = await catch_up_if_due(layer, llm, state_path, **kwargs)
            if report is not None:
                print(f"启动补跑维护：{report}", flush=True)
        except Exception as exc:  # noqa: BLE001
            print(f"警告：启动补跑维护失败：{exc}", flush=True)

    while True:
        await asyncio.sleep(seconds_until(at))
        try:
            report = await _run_and_mark(layer, llm, state_path, **kwargs)
            print(f"每日维护：{report}", flush=True)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            print(f"警告：每日维护失败：{exc}", flush=True)
