"""Inference-observability side channel: the complete record of one conversation turn.

Read-only: it changes no reasoning path, no product event, no state machine. On by
default; `ARIA_SCOPE=0` disables it. The controller polls
`GET /scope/state?since=<seq>` for incremental tokens; other fields return for the whole
turn.

What it records is grouped by the shape of the data itself:
  timeline   phases: accept / retrieve / prefill / generate / compose / done (ms stamps)
  budget     prompt: tokens and caps for persona / scene / memory / history / clock+question
  retrieval  memory: rows injected, tokens injected, rows cut by the budget
  per-token  tokens: text, probability, top-k candidates, relative instant
"""

from __future__ import annotations

import collections
import os
import time

CAPACITY = 4096


class ScopeBus:
    def __init__(self, capacity: int = CAPACITY) -> None:
        self.tokens: collections.deque[dict] = collections.deque(maxlen=capacity)
        self.turn_id = ""
        self.turn_no = 0
        self.seq = 0
        self.stats: dict = {}
        self.started = 0.0
        self.started_at = ""
        self.phases: dict[str, float] = {}
        self.prompt: dict = {}
        self.memory: dict = {}
        self.speech: dict = {}

    def begin(self, turn_id: str = "") -> None:
        self.turn_id = turn_id
        self.turn_no += 1
        self.tokens.clear()
        self.seq = 0
        self.stats = {}
        self.phases = {"received": 0.0}
        self.prompt = {}
        self.memory = {}
        self.speech = {}
        self.started = time.time()
        self.started_at = time.strftime("%Y-%m-%dT%H:%M:%S")

    def mark(self, name: str) -> None:
        if not self.started:
            return
        self.phases[name] = round((time.time() - self.started) * 1000, 1)

    def set_prompt(self, segments: dict[str, int], total: int, budget: int) -> None:
        self.prompt = {"segments": segments, "total": total, "budget": budget}

    def set_memory(self, label: str, injected: int, tokens: int,
                   candidates: int, dropped: int, budget: int) -> None:
        blocks = self.memory.setdefault("blocks", [])
        blocks.append({
            "label": label,
            "injected": injected,
            "tokens": tokens,
            "candidates": candidates,
            "dropped": dropped,
            "budget": budget,
        })
        self.memory["injected"] = sum(b["injected"] for b in blocks)
        self.memory["tokens"] = sum(b["tokens"] for b in blocks)
        self.memory["candidates"] = sum(b["candidates"] for b in blocks)
        self.memory["dropped"] = sum(b["dropped"] for b in blocks)

    def set_speech(self, sentences: int, audio_ms: int) -> None:
        self.speech = {"sentences": sentences, "audio_ms": audio_ms}

    def token(self, tok: str, p: float, top: list[list], stream: str = "content") -> None:
        self.seq += 1
        self.tokens.append({
            "i": self.seq,
            "t": tok,
            "p": round(p, 4),
            "top": top,
            "s": stream,
            "ms": round((time.time() - self.started) * 1000, 1),
        })

    def end(self, stats: dict) -> None:
        self.stats = stats
        self.mark("generated")

    def since(self, cursor: int) -> dict:
        return {
            "turn_id": self.turn_id,
            "turn_no": self.turn_no,
            "started_at": self.started_at,
            "seq": self.seq,
            "total": len(self.tokens),
            "done": bool(self.stats),
            "stats": self.stats,
            "phases": self.phases,
            "prompt": self.prompt,
            "memory": self.memory,
            "speech": self.speech,
            "tokens": [t for t in self.tokens if t["i"] > cursor],
        }


def enabled() -> bool:
    return os.environ.get("ARIA_SCOPE", "1").strip() != "0"


def count_tokens(text: str, base_url: str = "http://127.0.0.1:8080") -> int:
    """Real token count via llama-server /tokenize; returns 0 on failure, never blocks the turn."""
    if not text:
        return 0
    try:
        import json
        import urllib.request

        req = urllib.request.Request(
            base_url.rstrip("/") + "/tokenize",
            json.dumps({"content": text}).encode("utf-8"),
            {"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=3) as resp:
            return len(json.loads(resp.read()).get("tokens") or [])
    except Exception:  # noqa: BLE001
        return 0
