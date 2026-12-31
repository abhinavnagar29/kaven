"""ModelProvider adapter for llama.cpp's llama-server (OpenAI-style HTTP API)."""
from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

import httpx

from .base import Completion, GenerationParams, Message, ModelProviderError


class LlamaCppProvider:
    def __init__(
        self,
        base_url: str,
        model: str,
        timeout_s: float = 120.0,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._model = model
        self._client = client or httpx.AsyncClient(base_url=base_url, timeout=timeout_s)

    def _payload(self, messages: list[Message], params: GenerationParams, stream: bool) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": self._model,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "temperature": params.temperature,
            "max_tokens": params.max_tokens,
            "stream": stream,
            # Passed to the model's chat template; Qwen templates read enable_thinking.
            "chat_template_kwargs": {"enable_thinking": params.thinking},
        }
        if params.seed is not None:
            payload["seed"] = params.seed
        if params.stop:
            payload["stop"] = params.stop
        if params.json_schema is not None:
            # Verify against your llama-server build in Milestone 1, step 4.
            payload["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "output", "schema": params.json_schema},
            }
        return payload

    async def generate(self, messages: list[Message], params: GenerationParams | None = None) -> Completion:
        params = params or GenerationParams()
        try:
            resp = await self._client.post("/v1/chat/completions", json=self._payload(messages, params, stream=False))
            resp.raise_for_status()
            data = resp.json()
            choice = data["choices"][0]
            usage = data.get("usage") or {}
            return Completion(
                text=choice["message"].get("content") or "",
                finish_reason=choice.get("finish_reason"),
                prompt_tokens=usage.get("prompt_tokens"),
                completion_tokens=usage.get("completion_tokens"),
            )
        except httpx.HTTPError as exc:
            raise ModelProviderError(f"llama-server request failed: {exc}") from exc
        except (KeyError, IndexError, ValueError) as exc:
            raise ModelProviderError(f"unexpected llama-server response: {exc}") from exc

    async def stream(self, messages: list[Message], params: GenerationParams | None = None) -> AsyncIterator[str]:
        params = params or GenerationParams()
        try:
            async with self._client.stream(
                "POST", "/v1/chat/completions", json=self._payload(messages, params, stream=True)
            ) as resp:
                resp.raise_for_status()
                async for line in resp.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    chunk = line[len("data:"):].strip()
                    if chunk == "[DONE]":
                        return
                    delta = json.loads(chunk)["choices"][0].get("delta", {})
                    text = delta.get("content")
                    if text:
                        yield text
        except httpx.HTTPError as exc:
            raise ModelProviderError(f"llama-server stream failed: {exc}") from exc
        except (KeyError, IndexError, ValueError) as exc:
            raise ModelProviderError(f"unexpected llama-server stream chunk: {exc}") from exc

    async def health(self) -> bool:
        try:
            resp = await self._client.get("/health", timeout=5.0)
            return resp.status_code == 200
        except httpx.HTTPError:
            return False

    async def aclose(self) -> None:
        await self._client.aclose()


class GroqModelProvider(LlamaCppProvider):
    """Groq as TRAVO's main model (ADR 048), for the cloud server when the laptop's own model is not there.
    OpenAI-compatible, so it reuses the logic above with a clean payload (no llama.cpp-only fields)."""

    def __init__(self, api_key: str, model: str, timeout_s: float = 60.0) -> None:
        client = httpx.AsyncClient(base_url="https://api.groq.com/openai", timeout=timeout_s,
                                   headers={"Authorization": f"Bearer {api_key}"})
        super().__init__("https://api.groq.com/openai", model, timeout_s, client)

    def _payload(self, messages: list[Message], params: GenerationParams, stream: bool) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": self._model,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "temperature": params.temperature,
            "max_tokens": params.max_tokens,
            "stream": stream,
        }
        if params.seed is not None:
            body["seed"] = params.seed
        if params.stop:
            body["stop"] = params.stop
        if params.json_schema is not None:  # Groq takes JSON mode, not a full schema
            body["response_format"] = {"type": "json_object"}
        return body

    async def health(self) -> bool:
        try:
            resp = await self._client.get("/v1/models", timeout=8.0)
            return resp.status_code == 200
        except httpx.HTTPError:
            return False
