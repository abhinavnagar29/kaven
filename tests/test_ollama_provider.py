import json

import httpx
import pytest

from brain.providers import GenerationParams, Message, ModelProviderError, OllamaProvider


def provider_with(handler) -> OllamaProvider:
    client = httpx.AsyncClient(base_url="http://127.0.0.1:11434", transport=httpx.MockTransport(handler))
    return OllamaProvider("http://127.0.0.1:11434", "qwen3:4b", client=client)


async def test_generate_sends_schema_seed_and_context_and_reads_usage():
    seen = {}

    def handler(request):
        seen.update(json.loads(request.content))
        return httpx.Response(200, json={"message": {"content": "{}"}, "done_reason": "stop", "prompt_eval_count": 9, "eval_count": 2})

    out = await provider_with(handler).generate([Message("user", "hi")], GenerationParams(json_schema={"type": "object"}, seed=7))
    assert (out.text, out.prompt_tokens, out.completion_tokens) == ("{}", 9, 2)
    assert seen["format"] == {"type": "object"} and seen["think"] is False
    assert seen["options"]["seed"] == 7 and seen["options"]["num_ctx"] == 8192


async def test_stream_yields_text_and_raises_on_an_error_line():
    lines = [{"message": {"content": "a"}}, {"message": {"content": "b"}}, {"error": "out of memory"}]
    provider, got = provider_with(lambda r: httpx.Response(200, text="\n".join(map(json.dumps, lines)))), []
    with pytest.raises(ModelProviderError, match="out of memory"):
        async for piece in provider.stream([Message("user", "hi")]):
            got.append(piece)
    assert got == ["a", "b"]


async def test_healthy_only_if_the_model_is_there():
    def server(name):
        return provider_with(lambda r: httpx.Response(200, json={"models": [{"name": name}]}))

    assert await server("qwen3:4b").health() and not await server("llama3:8b").health()
    assert not await provider_with(lambda r: httpx.Response(500)).health()


async def test_a_failing_server_is_reported_as_a_provider_error():
    with pytest.raises(ModelProviderError):
        await provider_with(lambda r: httpx.Response(500)).generate([Message("user", "hi")])
