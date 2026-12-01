
from __future__ import annotations

import asyncio
import json
import logging
import re

from .llm import FakeLLM
from .memory import MemoryLayer

log = logging.getLogger("aria.extract")

EXTRACT_PROMPT = (
    "You extract durable facts from one user message. Reply with JSON only, no prose. "
    'Format: {"facts": ["..."]}. '
    "Only stable facts about the user: identity, location, work, tools, relationships, "
    "or preferences the user stated as facts. "
    "Do not include questions, transient states, instructions, or secrets. "
    "Write each fact with 'The user' or \"The user's <thing>\" as the subject, "
    "for example \"The user's sister lives in Beijing.\" "
    # Bind "you" to Aria explicitly, or the model generalizes it to "the AI".
    "When the user says 'you', that means Aria. Write 'Aria', never 'the AI', "
    "'the assistant', 'the system' or 'the model'. "
    "\"I like you\" becomes \"The user likes Aria.\" "
    "One English sentence, at most 12 words, ending with a period. "
    "Describe the resulting state, not the event: 'I moved to Shanghai' becomes "
    "'The user lives in Shanghai.' "
    'If nothing qualifies, return {"facts": []}.'
)

MAX_FACTS = 5

QUESTION_START = {
    "what", "who", "whom", "whose", "when", "where", "why", "how", "which",
    "do", "does", "did", "can", "could", "would", "should", "is", "are",
    "was", "were", "will", "shall", "may", "might", "have", "has",
}

SECRET_HINTS = ("sk-", "ghp_", "api key", "api_key", "apikey", "password",
                "passwd", "secret", "bearer ", "token=", "private key")
LONG_BLOB = re.compile(r"[A-Za-z0-9_\-]{32,}")


def looks_secret(text: str) -> bool:
    lowered = text.lower()
    if any(hint in lowered for hint in SECRET_HINTS):
        return True
    return bool(LONG_BLOB.search(text))


def should_extract(text: str) -> bool:
    stripped = text.strip()
    if not stripped:
        return False
    words = re.findall(r"[A-Za-z0-9']+", stripped)
    if len(words) < 3:
        return False
    if stripped.endswith("?"):
        return False
    first = words[0].lower()
    if first in QUESTION_START and not stripped.endswith("."):
        return False
    return True


CONFLICT_PROMPT = (
    "You decide whether a new fact replaces older memories. "
    "You get a JSON list of memories with ids, and one new fact. "
    'Reply with JSON only: {"supersede": ["mem_id", ...]}. '
    "Include an id only when the new fact contradicts that memory: the same attribute "
    "of the same subject with a different value, such as location, name, job, tool, "
    "or a relationship. Related but compatible facts must not be included. "
    'If nothing contradicts, return {"supersede": []}.'
)


def parse_json(raw: str) -> dict | None:
    start, end = raw.find("{"), raw.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        payload = json.loads(raw[start:end + 1])
    except json.JSONDecodeError:
        return None
    return payload if isinstance(payload, dict) else None


def parse_facts(raw: str) -> list[str]:
    payload = parse_json(raw)
    if not payload:
        return []
    facts = payload.get("facts")
    if not isinstance(facts, list):
        return []
    return [str(item).strip() for item in facts if str(item).strip()]


def parse_supersede(raw: str) -> list[str]:
    payload = parse_json(raw)
    if not payload:
        return []
    ids = payload.get("supersede")
    if not isinstance(ids, list):
        return []
    return [str(item).strip() for item in ids if str(item).strip()]


class ConflictResolver:

    def __init__(self, memory: MemoryLayer, llm: FakeLLM) -> None:
        self.memory = memory
        self.llm = llm

    async def conflicts(self, new_fact: str, candidates: list[dict]) -> list[str]:
        if not candidates:
            return []
        listing = json.dumps(
            [{"id": c["id"], "content": c["content"]} for c in candidates],
            ensure_ascii=False,
        )
        messages = [
            {"role": "system", "content": CONFLICT_PROMPT},
            {"role": "user", "content": f"Memories: {listing}\nNew fact: {new_fact}"},
        ]
        raw = "".join([piece async for piece in self.llm.chat(messages)])
        allowed = {c["id"] for c in candidates}
        return [mem_id for mem_id in parse_supersede(raw) if mem_id in allowed]


class MemoryExtractor:
    def __init__(self, memory: MemoryLayer, llm: FakeLLM,
                 resolver: ConflictResolver | None = None) -> None:
        self.memory = memory
        self.llm = llm
        self.resolver = resolver
        self._tasks: set[asyncio.Task] = set()
        self.written: list[str] = []


    def schedule(self, user_text: str, reply_text: str,
                 source_msg_id: str, turn_id: str | None = None,
                 episode_id: str | None = None) -> bool:
        if not should_extract(user_text):
            return False
        task = asyncio.create_task(
            self._run(user_text, reply_text, source_msg_id, turn_id, episode_id)
        )
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return True

    async def drain(self) -> None:
        while self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)

    def cancel_all(self) -> None:
        for task in list(self._tasks):
            try:
                task.cancel()
            except RuntimeError:
                pass


    async def _run(self, user_text: str, reply_text: str,
                   source_msg_id: str, turn_id: str | None,
                   episode_id: str | None = None) -> None:
        try:
            await self.apply(user_text, source_msg_id, episode_id)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            log.exception("提取失败，本轮不写记忆")

    async def apply(self, user_text: str, source_msg_id: str,
                    episode_id: str | None = None) -> list[str]:
        facts = await self.extract(user_text)
        for fact in facts:
            candidates = self.memory.search(fact, limit=5, token_budget=500)
            try:
                mem_id = self.memory.add_memory(
                    fact, kind="fact", source_msg_id=source_msg_id,
                    salience=0.4, confidence=0.6, episode_id=episode_id,
                )
            except ValueError:
                continue
            self.written.append(fact)
            if self.resolver is not None and candidates:
                for old_id in await self.resolver.conflicts(fact, candidates):
                    try:
                        self.memory.supersede(old_id, mem_id)
                    except ValueError:
                        continue
        return facts

    async def extract(self, user_text: str) -> list[str]:
        messages = [
            {"role": "system", "content": EXTRACT_PROMPT},
            {"role": "user", "content": user_text},
        ]
        parts = [piece async for piece in self.llm.chat(messages)]
        raw = "".join(parts)
        facts = parse_facts(raw)
        return self._filter(facts)

    def _filter(self, facts: list[str]) -> list[str]:
        kept: list[str] = []
        seen: set[str] = set()
        for fact in facts:
            fact = fact.strip().rstrip(".")
            if len(fact) < 3 or len(fact) > 200:
                continue
            if looks_secret(fact):
                log.warning("丢弃疑似密钥的记忆：%s", fact[:40])
                continue
            final = fact + "."
            lowered = final.lower()
            if lowered in seen or self.memory.has_active(final):
                continue
            seen.add(lowered)
            kept.append(final)
            if len(kept) >= MAX_FACTS:
                break
        return kept
