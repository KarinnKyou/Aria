
from __future__ import annotations

import asyncio
import json
import logging
import os
import pathlib
import re
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone

from fastapi import FastAPI, Header, HTTPException, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import diary, maintenance, reminders, vault, weather, websearch
from . import alerts
from . import lan
from . import mdns
from . import scope
from .db import connect
from .embeddings import Embedder
from .events import HEARTBEAT_S, EventBus, frame
from .extract import ConflictResolver, MemoryExtractor
from .llm import FakeLLM, LlamaLLM
from .memory import MemoryLayer
from .state import Session
from .stt import FakeSTT, ParakeetSTT, STTError, WhisperSTT
from .tts import FakeTTS, KokoroTTS
from .vad import MIN_SEGMENT_SECONDS, VadSegmenter, segments_to_pcm
from .turns import TurnRunner

VERSION = "0.1.0"
ROOT = pathlib.Path(__file__).resolve().parents[2]
WEB_DIR = pathlib.Path(__file__).resolve().parent.parent / "web"
INDEX = WEB_DIR / "index.html"
CONSOLE_DIR = WEB_DIR / "console"
DB_PATH = pathlib.Path(os.environ.get("ARIA_DB", str(ROOT / "var" / "aria.db")))

LLM_MODE = os.environ.get("ARIA_LLM", "fake").strip().lower()
TTS_MODE = os.environ.get("ARIA_TTS", "fake").strip().lower()
STT_MODE = os.environ.get("ARIA_STT", "fake").strip().lower()

bus = EventBus()
session = Session(bus=bus)
SCOPE = scope.ScopeBus() if scope.enabled() else None
llm = LlamaLLM(scope=SCOPE) if LLM_MODE == "llama" else FakeLLM()
tts = KokoroTTS() if TTS_MODE == "kokoro" else FakeTTS()
stt = (
    ParakeetSTT() if STT_MODE == "parakeet"
    else WhisperSTT() if STT_MODE == "whisper"
    else FakeSTT()
)
conn = connect(DB_PATH)
embedder = Embedder()
memory = MemoryLayer(conn, embedder=embedder)
if SCOPE is not None:
    memory.trace = SCOPE.set_memory
resolver = ConflictResolver(memory=memory, llm=llm)
extractor = MemoryExtractor(memory=memory, llm=llm, resolver=resolver)
runner = TurnRunner(session=session, bus=bus, llm=llm, tts=tts,
                    memory=memory, extractor=extractor, scope=SCOPE)


REMIND_DRYRUN = os.environ.get("ARIA_REMIND_DRYRUN") == "1"
WEATHER_PLACE = os.environ.get("ARIA_WEATHER_PLACE", "").strip()


class VaultRequest(BaseModel):

    days: int = 0
    force: bool = False


async def _refresh_vault(days: int = 0, force: bool = False) -> dict:
    root = vault.vault_root(os.environ.get("ARIA_VAULT"))
    generated = (
        await diary.catch_up(llm, conn, days=days, force=force, model=LLM_MODE)
        if days > 0 else []
    )
    result = await asyncio.to_thread(vault.export, conn, root)
    return {
        "root": result["root"],
        "generated": generated,
        "entities": result["entities"],
        "written": len(result["written"]),
        "unchanged": len(result["unchanged"]),
        "skipped": result["skipped"],
    }


async def _vault_boot() -> None:
    if os.environ.get("ARIA_VAULT_BOOT") != "1":
        return
    try:
        await _refresh_vault(days=diary.MAX_DAYS_PER_RUN)
    except Exception as exc:  # noqa: BLE001
        print(f"警告：vault 启动刷新失败：{exc}")


@asynccontextmanager
async def lifespan(_: FastAPI):
    try:
        await asyncio.to_thread(
            mdns.publisher.start,
            int(os.environ.get("ARIA_LAN_PORT", "8420")),
        )
    except Exception as exc:  # noqa: BLE001
        log.warning("mDNS: 发布跳过：%s", exc)
    if TTS_MODE == "kokoro":
        await asyncio.to_thread(tts.warmup)
    if STT_MODE in ("whisper", "parakeet"):
        await asyncio.to_thread(stt.warmup)
    embed_task = None
    if os.environ.get("ARIA_EMBED", "1") != "0":
        embed_task = asyncio.create_task(asyncio.to_thread(embedder.available))
    vault_task = asyncio.create_task(_vault_boot())
    maintenance_task = None
    if os.environ.get("ARIA_MAINTENANCE", "1") != "0":
        maintenance_task = asyncio.create_task(maintenance.loop(
            memory, llm,
            snapshot_root=SNAPSHOT_ROOT,
            state_path=ROOT / "var" / "maintenance.last",
            vault_root=(vault.vault_root(os.environ.get("ARIA_VAULT"))
                        if os.environ.get("ARIA_VAULT_BOOT") == "1" else None),
        ))
    reminder_task = asyncio.create_task(reminders.loop(
        conn, session, runner, llm,
        dry_run=REMIND_DRYRUN, log=log,
    ))
    alert_task = None
    if WEATHER_PLACE and os.environ.get("ARIA_ALERTS", "1") != "0":
        alert_task = asyncio.create_task(alerts.loop(
            session, runner, llm=llm,
            place=WEATHER_PLACE,
            state_path=ROOT / "var" / "alerts.last",
            dry_run=REMIND_DRYRUN or os.environ.get("ARIA_ALERT_DRYRUN") == "1",
            log=log,
        ))
    yield
    vault_task.cancel()
    if maintenance_task is not None:
        maintenance_task.cancel()
    reminder_task.cancel()
    if alert_task is not None:
        alert_task.cancel()
    if embed_task is not None:
        embed_task.cancel()
    runner.abort()
    extractor.cancel_all()
    try:
        await asyncio.to_thread(mdns.publisher.stop)
    except Exception as exc:  # noqa: BLE001
        log.warning("mDNS: 注销跳过：%s", exc)


app = FastAPI(title="Aria", version=VERSION, lifespan=lifespan)
app.add_middleware(lan.LanAuthMiddleware)
log = logging.getLogger("uvicorn.error")
# Pin httpx at WARNING: its request URLs carry API keys and would leak at INFO.
logging.getLogger("httpx").setLevel(logging.WARNING)



@app.get("/state")
def get_state() -> dict:
    return session.snapshot()


@app.get("/events")
def get_events(last_event_id: str | None = Header(default=None, alias="Last-Event-ID")):
    queue, backlog = bus.subscribe(last_event_id)

    async def stream():
        try:
            if last_event_id:
                for msg in backlog:
                    yield frame(msg)
            else:
                yield frame(bus.allocate("aria.state", session.snapshot()))

            while True:
                try:
                    msg = await asyncio.wait_for(queue.get(), timeout=HEARTBEAT_S)
                except TimeoutError:
                    yield ": ping\n\n"
                    continue
                yield frame(msg)
        finally:
            bus.unsubscribe(queue)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )



class TurnRequest(BaseModel):
    text: str
    chunk_delay_ms: int | None = None


@app.post("/client/ready")
async def client_ready() -> dict:
    await runner.startup()
    return {"ok": True}


async def _search_context(query: str) -> str:
    if os.environ.get("ARIA_SEARCH", "1") == "0":
        return "[web results — search is disabled.]"
    try:
        results = await websearch.search(query)
    except Exception as exc:  # noqa: BLE001
        log.warning("web search failed: %s", exc)
        results = []
    if not results:
        return "[web results — nothing returned. Say you could not find it.]"

    started = time.monotonic()
    context = websearch.as_context(results)

    log.info("search %r: %d results, %d chars, %.1fs",
             query, len(results), len(context), time.monotonic() - started)
    return context


@app.post("/turn")
async def post_turn(req: TurnRequest) -> dict:
    text = req.text.strip()
    if not text:
        raise HTTPException(status_code=422, detail="text 不能为空")

    parsed = reminders.parse(text)
    if parsed is not None:
        if parsed.kind == "ok" and parsed.due_at is not None:
            reminders.add(conn, parsed.body, parsed.due_at)
            reply = await reminders.phrase(llm, parsed, conn)
        else:
            reply = reminders.reply_for(parsed)
        turn_id = await runner.announce(reply, task_id="reminder")
        return {"route": "reminder", "turn_id": turn_id, "state": session.state}

    if weather.is_weather(text):
        reply = await weather.answer(text)
        turn_id = await runner.start(text, chunk_delay_ms=req.chunk_delay_ms,
                                     reply=reply)
        return {"route": "weather", "turn_id": turn_id, "state": session.state}

    explicit = websearch.split_query(text)
    auto = None if explicit else websearch.needs_search(text)
    if explicit or auto:
        context = await _search_context(explicit or websearch.to_query(auto or text))
        turn_id = await runner.start(explicit or text,
                                     chunk_delay_ms=req.chunk_delay_ms,
                                     context=context)
        return {"route": "search", "turn_id": turn_id, "state": session.state}

    turn_id = await runner.start(text, chunk_delay_ms=req.chunk_delay_ms)
    return {"route": "local", "turn_id": turn_id, "state": session.state}


RANGE = re.compile(r"^bytes=(\d*)-(\d*)$")


@app.get("/audio/{utterance_id}")
def get_audio(utterance_id: str, range: str | None = Header(default=None, alias="Range")):
    path = tts.path(utterance_id)
    if path is None:
        raise HTTPException(status_code=404, detail="没有这段音频")
    data = path.read_bytes()
    total = len(data)

    match = RANGE.match((range or "").strip())
    if match:
        first, last = match.groups()
        if first == "" and last != "":
            start, end = max(0, total - int(last)), total - 1
        else:
            start = int(first or 0)
            end = int(last) if last else total - 1
        end = min(end, total - 1)
        if start > end or start >= total:
            raise HTTPException(
                status_code=416,
                detail="范围不可满足",
                headers={"Content-Range": f"bytes */{total}"},
            )
        chunk = data[start:end + 1]
        return Response(
            content=chunk,
            status_code=206,
            media_type="audio/wav",
            headers={
                "Content-Range": f"bytes {start}-{end}/{total}",
                "Accept-Ranges": "bytes",
            },
        )

    return Response(
        content=data,
        media_type="audio/wav",
        headers={"Accept-Ranges": "bytes", "Content-Length": str(total)},
    )


@app.post("/utterance/{utterance_id}/done")
async def utterance_done(utterance_id: str) -> dict:
    if not runner.mark_played(utterance_id):
        raise HTTPException(status_code=404, detail="没有在等这段音频")
    return {"ok": True}



@app.post("/stt")
async def post_stt(request: Request,
                   sample_rate: int = Header(default=16000, alias="X-Sample-Rate")) -> dict:
    body = await request.body()
    if not body:
        raise HTTPException(status_code=422, detail="空音频")
    try:
        return await asyncio.to_thread(stt.transcribe, body, sample_rate)
    except STTError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def make_vad() -> VadSegmenter:
    return VadSegmenter()


@app.websocket("/listen")
async def listen(websocket: WebSocket) -> None:
    await websocket.accept()
    try:
        segmenter = make_vad()
    except Exception as exc:  # noqa: BLE001
        await websocket.send_json({"type": "error", "message": f"语音输入不可用：{exc}"})
        await websocket.close()
        return

    await websocket.send_json({"type": "ready"})
    tag = f"{websocket.client.host}:{websocket.client.port}" if websocket.client else "?"
    log.info("listen %s: ready", tag)
    chunks = 0

    async def emit(pcm: bytes, seconds: float) -> None:
        if seconds < MIN_SEGMENT_SECONDS:
            return
        try:
            result = await asyncio.to_thread(stt.transcribe, pcm, 16000)
        except STTError as exc:
            await websocket.send_json({"type": "error", "message": str(exc)})
            return
        if result["text"]:
            await websocket.send_json({"type": "final", **result})

    try:
        while True:
            try:
                message = await asyncio.wait_for(websocket.receive(), timeout=1.0)
            except TimeoutError:
                continue

            if message.get("type") == "websocket.disconnect":
                break

            data = message.get("bytes")
            if data:
                chunks += 1
                if chunks % 200 == 0:
                    log.info("listen %s: %d chunks", tag, chunks)
                if session.state != "idle":
                    if chunks % 50 == 1:
                        log.info("listen %s: drop while %s", tag, session.state)
                    segmenter.reset()
                    continue
                for pcm, seconds in segments_to_pcm(segmenter.accept(data)):
                    await emit(pcm, seconds)
                continue

            raw = message.get("text")
            if not raw:
                continue
            try:
                command = json.loads(raw)
            except json.JSONDecodeError:
                continue
            kind = command.get("type")
            if kind == "reset":
                segmenter.reset()
            elif kind == "stop":
                for pcm, seconds in segments_to_pcm(segmenter.flush()):
                    await emit(pcm, seconds)
                break
    except WebSocketDisconnect:
        pass
    finally:
        log.info("listen %s: closed after %d chunks", tag, chunks)
        try:
            await websocket.close()
        except Exception:  # noqa: BLE001
            pass



@app.get("/history")
async def get_history(limit: int = 20) -> dict:
    return {"turns": memory.recent_turns(max(1, min(limit, 100)))}


@app.get("/timeline")
async def get_timeline(limit: int = 20) -> dict:
    return {"episodes": memory.recent_episodes(max(1, min(limit, 100)))}



class MemoryRequest(BaseModel):
    content: str
    kind: str = "fact"
    source_msg_id: str | None = None
    supersedes: str | None = None
    salience: float = 0.5
    sensitivity: str = "personal"
    confirmed_by_user: bool = False


@app.post("/memories")
def post_memory(req: MemoryRequest) -> dict:
    try:
        mem_id = memory.add_memory(
            req.content, kind=req.kind, source_msg_id=req.source_msg_id,
            supersedes=req.supersedes, salience=req.salience,
            sensitivity=req.sensitivity, confirmed_by_user=req.confirmed_by_user,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"id": mem_id}


@app.get("/memories")
def get_memories(status: str = "active", kind: str | None = None,
                 limit: int = 50) -> dict:
    return {"memories": memory.list_memories(status=status, kind=kind,
                                             limit=max(1, min(limit, 200)))}


@app.get("/memories/search")
def search_memories(q: str, limit: int = 8) -> dict:
    return {"hits": memory.search(q, limit=max(1, min(limit, 50)))}


@app.get("/memories/audit")
def audit_memories() -> dict:
    return {"issues": memory.audit()}


@app.get("/memories/{mem_id}/chain")
def memory_chain(mem_id: str) -> dict:
    return {"chain": memory.chain(mem_id)}



@app.patch("/memories/{mem_id}")
async def patch_memory(mem_id: str, body: dict) -> dict:
    try:
        current = memory.edit_memory(
            mem_id,
            content=body.get("content"),
            salience=body.get("salience"),
            confirmed_by_user=body.get("confirmed_by_user"),
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"id": current}


@app.delete("/memories/{mem_id}")
async def delete_memory(mem_id: str) -> dict:
    try:
        memory.archive_memory(mem_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"id": mem_id, "status": "archived"}


@app.post("/memories/{mem_id}/reject")
async def reject_memory(mem_id: str) -> dict:
    try:
        memory.reject_memory(mem_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"id": mem_id, "status": "rejected"}



SNAPSHOT_ROOT = ROOT / "var" / "snapshots"


@app.post("/admin/snapshot")
async def make_snapshot() -> dict:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return memory.export_jsonl(SNAPSHOT_ROOT / stamp)


@app.post("/admin/vault")
async def refresh_vault(body: VaultRequest | None = None) -> dict:
    request = body or VaultRequest()
    return await _refresh_vault(days=request.days, force=request.force)


@app.post("/admin/restore")
async def restore_snapshot(body: dict) -> dict:
    raw = str(body.get("folder") or "").strip()
    if not raw:
        raise HTTPException(status_code=422, detail="缺少 folder")
    root = SNAPSHOT_ROOT.resolve()
    candidate = pathlib.Path(raw)
    folder = (candidate if candidate.is_absolute() else root / candidate).resolve()
    if folder != root and root not in folder.parents:
        raise HTTPException(status_code=400, detail="只允许恢复 var/snapshots 下的快照")
    if not (folder / "manifest.json").exists():
        raise HTTPException(status_code=404, detail="快照不存在")
    try:
        return {"counts": memory.restore_jsonl(folder)}
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc



PROBE_ACTIONS: dict[str, tuple[str, ...]] = {
    "user_input": ("text",),
    "text_done": (),
    "speech_done": (),
    "task_done": ("task_id",),
    "turn_failed": (),
    "emit_needs_input": (),
    "raise_error": (),
    "emit_degraded": (),
}


def _probe_overlay(action: str) -> None:
    if action == "emit_needs_input":
        bus.publish("task.needs_input", {
            "task_id": "probe_task",
            "question_for_aria": "I need one detail before I can finish that task.",
        })
    elif action == "raise_error":
        bus.publish("aria.error", {
            "code": "probe_error",
            "message_for_aria": "A probe error. The console should surface it without changing state.",
            "recoverable": True,
        })
    elif action == "emit_degraded":
        bus.publish("aria.degraded", {
            "capability": "llm",
            "since": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
        })


@app.post("/probe/event")
async def probe_event(body: dict) -> dict:
    action = body.get("action")
    if action not in PROBE_ACTIONS:
        raise HTTPException(status_code=400, detail=f"未知动作：{action}")
    names = PROBE_ACTIONS[action]
    missing = [n for n in names if n not in body]
    if missing:
        raise HTTPException(status_code=422, detail=f"缺参数：{', '.join(missing)}")

    if action in ("emit_needs_input", "raise_error", "emit_degraded"):
        _probe_overlay(action)
        return {"state": session.state, "effects": []}

    effects = session.dispatch(action, *[body[n] for n in names])
    if action == "turn_failed" and "report_error" in effects:
        bus.publish("aria.error", {
            "code": "turn_failed",
            "message_for_aria": "That turn failed before I could finish it.",
            "recoverable": True,
        })
    return {"state": session.state, "effects": effects}


@app.post("/probe/reset")
async def probe_reset() -> dict:
    runner.abort()
    session.reset()
    session.emit()
    bus.publish("aria.reset", {})
    return {"state": session.state}



@app.get("/health")
def health() -> dict:
    return {"status": "ok", "service": "aria-backend", "version": VERSION}


@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    return FileResponse(INDEX, media_type="text/html; charset=utf-8")


if CONSOLE_DIR.exists():
    app.mount("/console", StaticFiles(directory=CONSOLE_DIR, html=True), name="console")


SCOPE_DIR = WEB_DIR / "scope"


@app.get("/scope/state")
def scope_state(since: int = 0) -> dict:
    if SCOPE is None:
        raise HTTPException(status_code=404, detail="scope disabled")
    snap = SCOPE.since(since)
    snap["aria_state"] = session.state
    return snap


if SCOPE_DIR.exists():
    app.mount("/scope/panel", StaticFiles(directory=SCOPE_DIR, html=True), name="scope")
SPLASH_DIR = pathlib.Path(__file__).resolve().parent.parent / "web" / "splash"
app.mount("/splash", StaticFiles(directory=SPLASH_DIR, html=True), name="splash")
