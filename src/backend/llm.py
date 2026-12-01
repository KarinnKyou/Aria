
from __future__ import annotations

import asyncio
import contextvars
import json
import os
from collections.abc import AsyncIterator

import httpx

DEFAULT_CHUNK_DELAY_MS = int(os.environ.get("ARIA_CHUNK_DELAY_MS", "20"))
DEFAULT_BASE_URL = os.environ.get("ARIA_LLM_URL", "http://127.0.0.1:8080")
DEFAULT_MODEL = os.environ.get("ARIA_LLM_MODEL", "local")
MAX_TOKENS = int(os.environ.get("ARIA_LLM_MAX_TOKENS", "256"))

RECORD_TURN: contextvars.ContextVar[bool] = contextvars.ContextVar(
    "aria_record_turn", default=False
)


class LLMUnavailable(RuntimeError):
    pass


class FakeLLM:
    def __init__(self, echo_prefix: str = "You said: ") -> None:
        self.echo_prefix = echo_prefix

    def reply(self, text: str) -> str:
        return f"{self.echo_prefix}{text}"

    async def chat(self, messages: list[dict],
                   chunk_delay_ms: int | None = None,
                   record: bool = False) -> AsyncIterator[str]:
        last_user = next((m["content"] for m in reversed(messages)
                          if m["role"] == "user"), "")
        delay = (
            DEFAULT_CHUNK_DELAY_MS if chunk_delay_ms is None else max(0, chunk_delay_ms)
        ) / 1000
        for ch in self.reply(last_user):
            if delay:
                await asyncio.sleep(delay)
            yield ch


class LlamaLLM:

    def __init__(
        self,
        base_url: str = DEFAULT_BASE_URL,
        model: str = DEFAULT_MODEL,
        max_tokens: int = MAX_TOKENS,
        enable_thinking: bool = False,
        temperature: float = 0.7,
        transport: httpx.AsyncBaseTransport | None = None,
        scope: object | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.max_tokens = max_tokens
        self.enable_thinking = enable_thinking
        self.temperature = temperature
        self.transport = transport
        self.scope = scope

    async def chat(self, messages: list[dict],
                   chunk_delay_ms: int | None = None,
                   record: bool = False) -> AsyncIterator[str]:
        payload = {
            "model": self.model,
            "messages": messages,
            "stream": True,
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
            "chat_template_kwargs": {"enable_thinking": self.enable_thinking},
        }
        # Observe only the user-facing turn; background extraction keeps it unset.
        observe = self.scope is not None and RECORD_TURN.get()
        if observe:
            payload["logprobs"] = True
            payload["top_logprobs"] = 8
        try:
            async with httpx.AsyncClient(timeout=None, transport=self.transport,
                                         trust_env=False) as client:
                async with client.stream(
                    "POST", f"{self.base_url}/v1/chat/completions", json=payload
                ) as resp:
                    resp.raise_for_status()
                    async for line in resp.aiter_lines():
                        if not line.startswith("data: "):
                            continue
                        data = line[6:].strip()
                        if data == "[DONE]":
                            break
                        chunk = json.loads(data)
                        if observe and chunk.get("timings"):
                            self._record_timings(chunk["timings"])
                        choice = chunk["choices"][0] if chunk.get("choices") else {}
                        delta = choice.get("delta") or {}
                        if observe:
                            self._record_logprobs(choice.get("logprobs"))
                        piece = delta.get("content")
                        if piece:
                            yield piece
        except httpx.HTTPError as exc:
            raise LLMUnavailable(f"本地模型不可用：{exc}") from exc

    def _record_logprobs(self, logprobs: dict | None) -> None:
        if not logprobs:
            return
        import math
        for entry in logprobs.get("content") or []:
            tops = [
                [item["token"], round(math.exp(item["logprob"]), 4)]
                for item in (entry.get("top_logprobs") or [])
            ]
            try:
                p = math.exp(entry["logprob"])
            except (KeyError, OverflowError):
                continue
            self.scope.token(entry.get("token", ""), p, tops)

    def _record_timings(self, timings: dict) -> None:
        self.scope.end({
            "predicted_n": timings.get("predicted_n"),
            "predicted_per_second": round(timings.get("predicted_per_second") or 0, 1),
            "prompt_n": timings.get("prompt_n"),
            "prompt_per_second": round(timings.get("prompt_per_second") or 0, 1),
        })

