"""The outside models' streams, on recorded shapes of their replies."""
import json

import httpx
import pytest

from brain.providers import Message
from brain.providers.external import AnthropicProvider, DeepSeekProvider, ExternalProviderError, Usage


def sse(*events) -> str:
    return "".join(f"event: x\ndata: {json.dumps(e)}\n\n" for e in events)


def answer(*words, stop="end_turn") -> str:
    return sse({"type": "message_start", "message": {"usage": {"input_tokens": 12}}}, {"type": "ping"},
               {"type": "content_block_start", "index": 0, "content_block": {"type": "thinking"}},
               {"type": "content_block_delta", "index": 0, "delta": {"type": "thinking_delta", "thinking": "hmm"}},
               *[{"type": "content_block_delta", "index": 1, "delta": {"type": "text_delta", "text": w}} for w in words],
               {"type": "message_delta", "delta": {"stop_reason": stop}, "usage": {"output_tokens": 7}}, {"type": "message_stop"})


def provider(kind, reply, seen=None):
    def handler(request):
        if seen is not None:
            seen.update(headers=request.headers, body=json.loads(request.content))
        return reply if isinstance(reply, httpx.Response) else httpx.Response(200, text=reply)
    return kind("sk-test", "some-model", httpx.AsyncClient(transport=httpx.MockTransport(handler)))


async def read(p, *messages):
    return [x async for x in p.stream(list(messages) or [Message("user", "hi")])]


async def test_anthropic_streams_text_only_then_usage():
    seen = {}
    out = await read(provider(AnthropicProvider, answer("Hel", "lo"), seen), Message("system", "be brief"), Message("user", "hi"))
    assert out == ["Hel", "lo", Usage(12, 7)]
    assert seen["body"]["system"] == "be brief" and seen["body"]["messages"] == [{"role": "user", "content": "hi"}]
    assert seen["headers"]["x-api-key"] == "sk-test" and "temperature" not in seen["body"]


async def test_deepseek_streams_text_then_usage():
    reply = sse({"choices": [{"delta": {"role": "assistant", "content": ""}}]}, {"choices": [{"delta": {"content": "Hi"}}]},
                {"choices": [{"delta": {}, "finish_reason": "stop"}]}, {"choices": [], "usage": {"prompt_tokens": 3, "completion_tokens": 1}}) + "data: [DONE]\n\n"
    assert await read(provider(DeepSeekProvider, reply)) == ["Hi", Usage(3, 1)]


@pytest.mark.parametrize("status,retryable", [(400, False), (401, False), (404, False), (429, True), (500, True), (529, True)])
async def test_which_errors_are_worth_retrying(status, retryable):
    with pytest.raises(ExternalProviderError) as e:
        await read(provider(AnthropicProvider, httpx.Response(status, headers={"retry-after": "3"}, text="no")))
    assert e.value.retryable is retryable and e.value.retry_after == 3


@pytest.mark.parametrize("reply,words", [
    (sse({"type": "message_start", "message": {"usage": {"input_tokens": 1}}}, {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "Hel"}}), "stopped in the middle"),
    (answer(stop="refusal"), "declined"),
    (sse({"type": "error", "error": {"type": "overloaded_error", "message": "busy"}}), "overloaded"),
    ("data: not json\n\n", "unexpected reply")])
async def test_a_stream_that_ends_badly_is_never_taken_for_an_answer(reply, words):
    with pytest.raises(ExternalProviderError, match=words):
        await read(provider(AnthropicProvider, reply))


async def test_keys_do_not_appear_in_errors():
    with pytest.raises(ExternalProviderError) as e:
        await read(provider(DeepSeekProvider, httpx.Response(401, text="bad key")))
    assert "sk-test" not in str(e.value)
