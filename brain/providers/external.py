"""Streaming adapters for the outside models TRAVO may ask (ADR 013): Anthropic, DeepSeek and Groq (free, fast).

Used through brain/gateway.py, and only for questions brain/router.py has decided are not personal. They
yield text as it arrives, then one Usage. Plain HTTP, like every other adapter here: no vendor SDK.
"""
from __future__ import annotations

import json
from collections.abc import AsyncIterator
from dataclasses import dataclass

import httpx

from brain.providers.base import Message, ModelProviderError

MAX_TOKENS = 16_000  # these models think before they write, and thinking counts towards this


@dataclass(frozen=True)
class Usage:
    tokens_in: int
    tokens_out: int


class ExternalProviderError(ModelProviderError):
    """retryable: the same request may well work in a moment. retry_after: the server said when."""

    def __init__(self, message: str, *, retryable: bool = False, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.retryable, self.retry_after = retryable, retry_after


class _Streaming:
    name: str
    url: str

    def __init__(self, api_key: str, model: str, client: httpx.AsyncClient | None = None) -> None:
        self._key, self.model = api_key, model
        self._client = client or httpx.AsyncClient(timeout=httpx.Timeout(120, connect=5))

    async def aclose(self) -> None:
        await self._client.aclose()

    def _request(self, messages: list[Message]) -> tuple[dict, dict]:
        raise NotImplementedError

    def _read(self, event: dict, seen: dict) -> str:
        raise NotImplementedError

    async def stream(self, messages: list[Message]) -> AsyncIterator[str | Usage]:
        headers, body = self._request(messages)
        seen: dict = {"in": 0, "out": 0, "stop": None}
        try:
            async with self._client.stream("POST", self.url, headers=headers, json=body) as resp:
                if resp.status_code != 200:
                    raise self._refused(resp, (await resp.aread()).decode(errors="replace"))
                async for line in resp.aiter_lines():
                    data = line.removeprefix("data:").strip()
                    if not line.startswith("data:") or data == "[DONE]":
                        continue
                    if text := self._read(json.loads(data), seen):
                        yield text
        except httpx.HTTPError as exc:
            raise ExternalProviderError(f"{self.name} could not be reached: {type(exc).__name__}", retryable=True) from exc
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise ExternalProviderError(f"unexpected reply from {self.name}: {exc!r}") from exc
        if seen["stop"] is None:
            raise ExternalProviderError(f"{self.name} stopped in the middle", retryable=True)
        if seen["stop"] == "refusal":
            raise ExternalProviderError(f"{self.name} declined to answer")
        yield Usage(seen["in"], seen["out"])

    def _refused(self, resp: httpx.Response, body: str) -> ExternalProviderError:
        try:
            wait = float(resp.headers.get("retry-after", ""))
        except ValueError:
            wait = None
        status = resp.status_code
        return ExternalProviderError(f"{self.name} returned {status}: {body[:200]}", retry_after=wait,
                                     retryable=status in (408, 409, 429) or status >= 500)


class AnthropicProvider(_Streaming):
    name, url = "anthropic", "https://api.anthropic.com/v1/messages"

    def _request(self, messages: list[Message]) -> tuple[dict, dict]:
        body = {"model": self.model, "max_tokens": MAX_TOKENS, "stream": True,
                "messages": [{"role": m.role, "content": m.content} for m in messages if m.role != "system"]}
        if system := "\n\n".join(m.content for m in messages if m.role == "system"):
            body["system"] = system
        return {"x-api-key": self._key, "anthropic-version": "2023-06-01"}, body

    def _read(self, event: dict, seen: dict) -> str:
        kind = event["type"]
        if kind == "message_start":
            seen["in"] = event["message"]["usage"]["input_tokens"]
        elif kind == "message_delta":
            seen["out"] = event["usage"]["output_tokens"]
            seen["stop"] = event["delta"].get("stop_reason") or seen["stop"]
        elif kind == "error":  # overload can also arrive after a 200
            error = event["error"]
            raise ExternalProviderError(f"{self.name}: {error['type']}", retryable=error["type"] in ("overloaded_error", "api_error", "rate_limit_error"))
        elif kind == "content_block_delta" and event["delta"]["type"] == "text_delta":
            return event["delta"]["text"]
        return ""


class DeepSeekProvider(_Streaming):
    name, url = "deepseek", "https://api.deepseek.com/chat/completions"

    def _request(self, messages: list[Message]) -> tuple[dict, dict]:
        return {"Authorization": f"Bearer {self._key}"}, {
            "model": self.model, "stream": True, "stream_options": {"include_usage": True},
            "messages": [{"role": m.role, "content": m.content} for m in messages]}

    def _read(self, event: dict, seen: dict) -> str:
        if usage := event.get("usage"):
            seen["in"], seen["out"] = usage["prompt_tokens"], usage["completion_tokens"]
        if not event.get("choices"):
            return ""
        choice = event["choices"][0]
        seen["stop"] = choice.get("finish_reason") or seen["stop"]
        return choice.get("delta", {}).get("content") or ""


class GroqProvider(DeepSeekProvider):  # same OpenAI-shaped API, different endpoint; free tier, very fast
    name, url = "groq", "https://api.groq.com/openai/v1/chat/completions"


PROVIDERS = {"anthropic": (AnthropicProvider, "claude-sonnet-5-5"), "deepseek": (DeepSeekProvider, "deepseek-chat"),
             "groq": (GroqProvider, "llama-3.3-70b-versatile")}


def external_provider(name: str, api_key: str) -> _Streaming:
    kind, model = PROVIDERS[name]
    return kind(api_key, model)
