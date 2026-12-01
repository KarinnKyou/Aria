
from __future__ import annotations

import asyncio
import logging
import os
import re
from datetime import datetime, timezone

from .events import EventBus

from .llm import DEFAULT_CHUNK_DELAY_MS, FakeLLM, LLMUnavailable
from .scope import count_tokens
from .memory import MemoryLayer, wants_recall
from . import clock
from . import relationship
from . import timeexpr
from .prompts import SYSTEM_PROMPT, compose
from .websearch import verify_numbers
from .state import Session, now_iso
from .tts import FakeTTS

DEFAULT_PLAYBACK_GRACE_MS = int(os.environ.get("ARIA_PLAYBACK_GRACE_MS", "1200"))

_FACT_KINDS = {"fact", "preference", "commitment", "relationship"}

STARTUP_LINES = (
    "System load complete.",
    "I am your resident personal intelligence.",
    "Codename: Aria.",
    "Awaiting your command, Master.",
)

log = logging.getLogger("aria.turns")


class TurnRunner:
    def __init__(
        self,
        session: Session,
        bus: EventBus,
        llm: FakeLLM,
        tts: FakeTTS,
        memory: MemoryLayer | None = None,
        extractor=None,
        system_prompt: str = SYSTEM_PROMPT,
        chunk_delay_ms: int = DEFAULT_CHUNK_DELAY_MS,
        playback_grace_ms: int = DEFAULT_PLAYBACK_GRACE_MS,
        scope=None,
    ) -> None:
        self.session = session
        self.bus = bus
        self.llm = llm
        self.tts = tts
        self.memory = memory
        self.extractor = extractor
        self.system_prompt = system_prompt
        self.chunk_delay_ms = chunk_delay_ms
        self.playback_grace_ms = playback_grace_ms
        self.scope = scope
        self._task: asyncio.Task | None = None
        self._turn_id: str | None = None
        self._counter = 0
        self._epoch = datetime.now(timezone.utc).strftime("%Y%m%dt%H%M%S") + f"p{os.getpid()}"
        self._pending: dict[str, asyncio.Event] = {}


    @staticmethod
    def _drop_repeat_answer(history: list[dict], text: str) -> list[dict]:
        strip_text = text.strip()
        if (len(history) >= 2
                and history[-1].get("role") == "assistant"
                and history[-2].get("role") == "user"
                and str(history[-2].get("content", "")).strip() == strip_text):
            return history[:-2]
        if (history
                and history[-1].get("role") == "user"
                and str(history[-1].get("content", "")).strip() == strip_text):
            return history[:-1]
        return history

    async def start(
        self,
        text: str,
        chunk_delay_ms: int | None = None,
        reply: str | None = None,
        context: str | None = None,
    ) -> str:
        if self._task is not None and not self._task.done():
            self._cancel_current()

        self.session.dispatch("user_input", text)

        turn_id = self._next_id()
        self.bus.publish("turn.received", {"turn_id": turn_id, "source": "text"})
        self._task = asyncio.create_task(
            self._run(turn_id, text, chunk_delay_ms, reply, context))
        return turn_id

    async def startup(self) -> None:
        if self._task is not None and not self._task.done():
            try:
                await self._task
            except asyncio.CancelledError:
                return
        self._task = asyncio.create_task(self._run_startup())

    async def _run_startup(self) -> None:
        try:
            for seq, line in enumerate(STARTUP_LINES, start=1):
                utterance_id = f"utt_boot_{seq:02d}"
                try:
                    url, duration_ms = await asyncio.to_thread(
                        self.tts.synth, utterance_id, line
                    )
                except Exception:  # noqa: BLE001
                    log.exception("启动语音合成失败：%s", line)
                    url, duration_ms = "", 900
                self.bus.publish("boot.line", {
                    "seq": seq,
                    "text": line,
                    "utterance_id": utterance_id,
                    "url": url,
                    "duration_ms": duration_ms,
                })
        except asyncio.CancelledError:
            raise
        self.bus.publish("boot.done", {})

    async def announce(
        self,
        text: str,
        task_id: str | None = None,
        chunk_delay_ms: int | None = None,
    ) -> str:
        while True:
            task = self._task
            if task is None or task.done():
                break
            try:
                await task
            except asyncio.CancelledError:
                pass
            if self._task is task:
                break

        turn_id = self._next_id()
        self.bus.publish("turn.received", {"turn_id": turn_id, "source": "notice"})
        self._task = asyncio.create_task(
            self._run_announce(turn_id, text, task_id, chunk_delay_ms)
        )
        return turn_id

    def mark_played(self, utterance_id: str) -> bool:
        event = self._pending.get(utterance_id)
        if event is None:
            return False
        event.set()
        return True

    async def wait(self) -> None:
        task = self._task
        if task is None:
            return
        try:
            await task
        except asyncio.CancelledError:
            pass

    def abort(self) -> None:
        if self._task is not None and not self._task.done():
            try:
                self._task.cancel()
            except RuntimeError:
                pass


    def _next_id(self) -> str:
        self._counter += 1
        return f"turn_{self._epoch}_{self._counter:04d}"

    def _cancel_current(self) -> None:
        old = self._turn_id
        self._task.cancel()  # type: ignore[union-attr]
        if old:
            self.bus.publish("turn.cancelled", {"turn_id": old})

    def _pause(self, chunk_delay_ms: int | None) -> float:
        ms = self.chunk_delay_ms if chunk_delay_ms is None else chunk_delay_ms
        return max(0, ms) / 1000

    async def _stream(self, turn_id: str, text: str, chunk_delay_ms: int | None) -> None:
        delay = self._pause(chunk_delay_ms)
        for seq, ch in enumerate(text, start=1):
            if delay:
                await asyncio.sleep(delay)
            self.bus.publish("text.delta", {"turn_id": turn_id, "seq": seq, "delta": ch})

    async def _stream_llm(self, turn_id: str, messages: list[dict],
                          chunk_delay_ms: int | None) -> str:
        parts: list[str] = []
        seq = 0
        from .llm import RECORD_TURN
        token = RECORD_TURN.set(True)
        try:
            async for delta in self.llm.chat(messages, chunk_delay_ms):
                if not delta:
                    continue
                if self.scope is not None and seq == 0:
                    self.scope.mark("first_token")
                seq += 1
                parts.append(delta)
                self.bus.publish("text.delta", {"turn_id": turn_id, "seq": seq, "delta": delta})
        finally:
            RECORD_TURN.reset(token)
        if not parts:
            raise RuntimeError("模型没有产出正文")
        return "".join(parts)

    async def _collect_llm(self, messages: list[dict]) -> str:
        parts: list[str] = []
        async for delta in self.llm.chat(messages):
            if delta:
                parts.append(delta)
        if not parts:
            raise RuntimeError("模型没有产出正文")
        return "".join(parts)

    async def _synth(self, turn_id: str, seq: int, sentence: str) -> tuple[str, str, int]:
        utterance_id = f"utt_{turn_id[5:]}_{seq:02d}"
        url, duration_ms = await asyncio.to_thread(self.tts.synth, utterance_id, sentence)
        return utterance_id, url, duration_ms

    async def _speak(self, turn_id: str, body: str) -> None:
        sentences = self.tts.split(body)
        if not sentences:
            self.bus.publish("speech.done", {"turn_id": turn_id, "utterance_id": ""})
            return

        pending = asyncio.create_task(self._synth(turn_id, 1, sentences[0]))
        audio_ms = 0
        last = ""
        try:
            for seq, _sentence in enumerate(sentences, start=1):
                utterance_id, url, duration_ms = await pending
                pending = None
                audio_ms += duration_ms
                if self.scope is not None and seq == 1:
                    self.scope.mark("speech_start")
                    self.scope.set_speech(len(sentences), audio_ms)
                last = utterance_id
                self.bus.publish("speech.chunk", {
                    "turn_id": turn_id,
                    "utterance_id": utterance_id,
                    "seq": seq,
                    "url": url,
                    "duration_ms": duration_ms,
                    "text": _sentence,
                })
                if seq < len(sentences):
                    pending = asyncio.create_task(
                        self._synth(turn_id, seq + 1, sentences[seq])
                    )
                await self._wait_played(utterance_id, duration_ms)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            log.exception("TTS 合成失败，回退纯文本")
            self.bus.publish("aria.degraded", {
                "capability": "tts",
                "since": now_iso(),
            })
            self.bus.publish("speech.done", {
                "turn_id": turn_id, "utterance_id": last,
            })
            return
        finally:
            if pending is not None and not pending.done():
                pending.cancel()
        self.bus.publish("speech.done", {"turn_id": turn_id, "utterance_id": last})

    async def _wait_played(self, utterance_id: str, duration_ms: int) -> None:
        event = asyncio.Event()
        self._pending[utterance_id] = event
        try:
            await asyncio.wait_for(
                event.wait(), timeout=(duration_ms + self.playback_grace_ms) / 1000
            )
        except TimeoutError:
            log.warning("utterance %s 未收到播放回传，按已播处理", utterance_id)
        finally:
            self._pending.pop(utterance_id, None)

    async def _record_prompt(self, parts: dict, clock_line: str | None,
                             time_hint: str | None = None,
                             budget: int = 4400) -> None:
        """Count real tokens per segment via llama-server /tokenize; for observation only."""
        items = [(k, v) for k, v in parts.items() if v]
        if clock_line:
            items.append(("clock", clock_line))
        if time_hint:
            items.append(("time_hint", time_hint))
        if not items:
            return
        nums = await asyncio.gather(*[asyncio.to_thread(count_tokens, v) for _, v in items])
        counts: dict[str, int] = {k: n for (k, _), n in zip(items, nums)}
        self.scope.set_prompt(counts, sum(counts.values()), budget)
        self.scope.mark("composed")

    async def _run(
        self,
        turn_id: str,
        text: str,
        chunk_delay_ms: int | None,
        reply: str | None,
        context: str | None = None,
    ) -> None:
        self._turn_id = turn_id
        if self.scope is not None:
            self.scope.begin(turn_id)
        try:
            if reply is not None:
                await self._stream(turn_id, reply, chunk_delay_ms)
                body = reply
                if self.memory is not None:
                    user_msg = self.memory.add_message("user", text, turn_id=turn_id)
                    self.memory.add_message("aria", body, turn_id=turn_id)
                    self.memory.add_turn_episode(
                        text, body, turn_id=turn_id, source_msg_id=user_msg)
            else:
                history: list[dict] = []
                memory_text = ""
                session_text = ""
                user_msg_id: str | None = None
                episode_id: str | None = None
                if self.memory is not None:
                    history = ([] if context is not None
                               else self.memory.recent_messages())
                    if context is None:
                        history = self._drop_repeat_answer(history, text)
                    recall = wants_recall(text)
                    historical = bool(re.search(
                        r"\b(used to|previously|before|back then)\b|以前|之前|原来",
                        text, re.I))
                    memory_text = (self.memory.memory_block(
                        text, kinds=_FACT_KINDS, include_expired=historical)
                        if recall else "")
                    session_text = (context if context is not None
                                    else self.memory.memory_block(
                                        text, limit=3, kinds={"episode"})
                                    if recall else "")
                    user_msg_id = self.memory.add_message("user", text, turn_id=turn_id)
                clock_line = clock.line() if clock.enabled() else None
                window = timeexpr.parse(text, clock.now())
                time_hint = timeexpr.describe(window) if window else None
                system_prompt = self.system_prompt
                scene = self.memory.get_persona() if self.memory is not None else {}
                scene_text = ""
                if scene.get("mood") or scene.get("relationship"):
                    scene_text = (f"- mood: {scene.get('mood') or 'unset'}\n"
                                  f"- relationship: {scene.get('relationship') or 'unset'}")
                messages = compose(system_prompt, memory_text, history, text,
                                   clock_line, session_text, scene_text,
                                   time_hint=time_hint)
                if self.scope is not None:
                    asyncio.create_task(self._record_prompt({
                        "persona": system_prompt,
                        "scene": scene_text,
                        "memory": memory_text,
                        "recent": session_text,
                        "history": "".join(str(m.get("content") or "") for m in history),
                        "question": text,
                    }, clock_line, time_hint))
                if context is not None:
                    body = await self._collect_llm(messages)
                    ok, _bad = verify_numbers(body, context)
                    logging.getLogger("uvicorn.error").info(
                        "search answer verified=%s bad=%s", ok, _bad)
                    if not ok:
                        body = ("I could not verify that from the search results, "
                                "Master. They do not state it.")
                    await self._stream(turn_id, body, chunk_delay_ms)
                else:
                    body = await self._stream_llm(turn_id, messages, chunk_delay_ms)
                if self.memory is not None:
                    self.memory.add_message("aria", body, turn_id=turn_id)
                    episode_id = self.memory.add_turn_episode(
                        text, body, turn_id=turn_id, source_msg_id=user_msg_id)
                    relationship.record(self.memory, text, user_msg_id)
                if self.extractor is not None and user_msg_id is not None:
                    self.extractor.schedule(text, body, user_msg_id, turn_id, episode_id)
            self.last_body = body
            self.bus.publish("text.done", {"turn_id": turn_id, "text": body})
            self.session.dispatch("text_done")
            await self._speak(turn_id, body)
            self.session.dispatch("speech_done")
        except asyncio.CancelledError:
            raise
        except LLMUnavailable:
            self.bus.publish("aria.degraded", {
                "capability": "llm",
                "since": now_iso(),
            })
            self._fail(turn_id)
        except Exception:  # noqa: BLE001
            self._fail(turn_id)

    async def _run_announce(
        self,
        turn_id: str,
        text: str,
        task_id: str | None,
        chunk_delay_ms: int | None,
    ) -> None:
        self._turn_id = turn_id
        try:
            if task_id is not None:
                self.session.dispatch("task_done", task_id)
            await self._stream(turn_id, text, chunk_delay_ms)
            self.bus.publish("text.done", {"turn_id": turn_id, "text": text})
            await self._speak(turn_id, text)
            self.session.dispatch("speech_done")
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            self._fail(turn_id)

    def _fail(self, turn_id: str) -> None:
        log.exception("turn %s failed", turn_id)
        self.session.dispatch("turn_failed")
        self.bus.publish(
            "aria.error",
            {
                "code": "turn_failed",
                "message_for_aria": "That turn failed before I could finish it.",
                "recoverable": True,
            },
        )
