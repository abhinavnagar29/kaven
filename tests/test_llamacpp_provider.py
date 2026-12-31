import json

import httpx
import pytest

from brain.providers import GenerationParams, LlamaCppProvider, Message, ModelProviderError


def provider_with(handler) -> LlamaCppProvider:
    client = httpx.AsyncClient(base_url="http://127.0.0.1:8080", transport=httpx.MockTransport(handler))
    return LlamaCppProvider("http://127.0.0.1:8080", "test-model", client=client)


async def test_generate_parses_text_and_usage():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={
            "choices": [{"message": {"role": "assistant", "content": "Hello Asha"}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 12, "completion_tokens": 3},
        })

    p = provider_with(handler)
    out = await p.generate([Message("user", "hi")])
    assert out.text == "Hello Asha"
    assert out.completion_tokens == 3
    assert seen["body"]["chat_template_kwargs"] == {"enable_thinking": False}
    assert "response_format" not in seen["body"]


async def test_json_schema_and_thinking_are_forwarded():
    seen = {}

    def handler(request):
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})

    schema = {"type": "object", "properties": {"title": {"type": "string"}}}
    await provider_with(handler).generate([Message("user", "x")], GenerationParams(thinking=True, json_schema=schema))
    assert seen["body"]["chat_template_kwargs"]["enable_thinking"] is True
    assert seen["body"]["response_format"]["json_schema"]["schema"] == schema


async def test_stream_yields_deltas_until_done():
    chunks = [
        {"choices": [{"delta": {"role": "assistant"}}]},
        {"choices": [{"delta": {"content": "Good "}}]},
        {"choices": [{"delta": {"content": "morning"}}]},
    ]
    body = "".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n"

    def handler(request):
        return httpx.Response(200, text=body, headers={"content-type": "text/event-stream"})

    pieces = [t async for t in provider_with(handler).stream([Message("user", "hi")])]
    assert "".join(pieces) == "Good morning"


async def test_server_error_becomes_provider_error():
    def handler(request):
        return httpx.Response(500, text="boom")

    with pytest.raises(ModelProviderError):
        await provider_with(handler).generate([Message("user", "hi")])


async def test_unreachable_server_reports_unhealthy():
    def handler(request):
        raise httpx.ConnectError("refused")

    assert await provider_with(handler).health() is False


async def test_groq_backend_sends_a_clean_openai_payload_with_auth(monkeypatch):
    import httpx
    from brain.providers.llamacpp import GroqModelProvider
    from brain.providers.base import GenerationParams, Message
    seen = {}

    async def handler(request):
        seen["auth"] = request.headers.get("authorization")
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"choices": [{"message": {"content": "hi"}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 3, "completion_tokens": 1}})
    p = GroqModelProvider("gsk_test", "llama-3.3-70b-versatile")
    p._client = httpx.AsyncClient(base_url="https://api.groq.com/openai", transport=httpx.MockTransport(handler), headers={"Authorization": "Bearer gsk_test"})
    out = await p.generate([Message("user", "hey")], GenerationParams(json_schema={"a": 1}))
    assert out.text == "hi" and seen["auth"] == "Bearer gsk_test"
    assert "chat_template_kwargs" not in seen["body"] and seen["body"]["response_format"] == {"type": "json_object"}
