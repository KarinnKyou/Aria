
import asyncio
import json

import httpx
import pytest

from src.backend.llm import LLMUnavailable, LlamaLLM

SSE_BODY = (
    'data: {"choices":[{"delta":{"content":"hi"}}]}\n\n'
    "data: [DONE]\n\n"
)

MESSAGES = [
    {"role": "system", "content": "you are aria"},
    {"role": "user", "content": "hello"},
]


def _chat(llm: LlamaLLM, messages: list[dict] | None = None) -> list[str]:
    async def run():
        return [piece async for piece in llm.chat(messages or MESSAGES)]

    return asyncio.run(run())


def test_request_disables_thinking_and_streams():
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured.update(json.loads(request.content))
        return httpx.Response(
            200, headers={"content-type": "text/event-stream"}, content=SSE_BODY.encode()
        )

    llm = LlamaLLM(transport=httpx.MockTransport(handler))
    assert _chat(llm) == ["hi"]

    assert captured["stream"] is True
    assert captured["chat_template_kwargs"] == {"enable_thinking": False}
    assert captured["messages"][0]["role"] == "system"
    assert captured["messages"][-1] == {"role": "user", "content": "hello"}


def test_thinking_can_be_requested():
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured.update(json.loads(request.content))
        return httpx.Response(
            200, headers={"content-type": "text/event-stream"},
            content=b"data: [DONE]\n\n",
        )

    _chat(LlamaLLM(enable_thinking=True, transport=httpx.MockTransport(handler)))
    assert captured["chat_template_kwargs"] == {"enable_thinking": True}


def test_http_error_becomes_llm_unavailable():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"error": "down"})

    with pytest.raises(LLMUnavailable):
        _chat(LlamaLLM(transport=httpx.MockTransport(handler)))


def test_reasoning_only_stream_yields_nothing():
    body = (
        'data: {"choices":[{"delta":{"reasoning_content":"thinking"}}]}\n\n'
        "data: [DONE]\n\n"
    )

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"content-type": "text/event-stream"},
                              content=body.encode())

    assert _chat(LlamaLLM(transport=httpx.MockTransport(handler))) == []
