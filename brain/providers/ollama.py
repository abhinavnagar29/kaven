"""ModelProvider adapter for Ollama, the usual way to run local models on Linux."""
from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

import httpx

from .base import Completion, GenerationParams, Message, ModelProviderError


class OllamaProvider:
    def __init__(self, base_url: str, model: str, timeout_s: float = 120.0, context: int = 8192,
                 client: httpx.AsyncClient | None = None) -> None:
        self._model, self._context = model, context
        self._client = client or httpx.AsyncClient(base_url=base_url, timeout=timeout_s)

    def _payload(self, messages: list[Message], params: GenerationParams, stream: bool) -> dict[str, Any]:
        options: dict[str, Any] = {"temperature": params.temperature, "num_predict": params.max_tokens, "num_ctx": self._context}
        if params.stop:
            options["stop"] = params.stop
        if params.seed is not None:
            options["seed"] = params.seed
        payload: dict[str, Any] = {"model": self._model, "stream": stream, "think": params.thinking, "options": options,
                                   "messages": [{"role": m.role, "content": m.content} for m in messages]}
        if params.json_schema is not None:
            payload["format"] = params.json_schema
        return payload

    async def generate(self, messages: list[Message], params: GenerationParams | None = None) -> Completion:
        try:
            resp = await self._client.post("/api/chat", json=self._payload(messages, params or GenerationParams(), stream=False))
            resp.raise_for_status()
            data = resp.json()
            return Completion(text=data["message"].get("content") or "", finish_reason=data.get("done_reason"),
                              prompt_tokens=data.get("prompt_eval_count"), completion_tokens=data.get("eval_count"))
        except httpx.HTTPError as exc:
            raise ModelProviderError(f"Ollama request failed: {exc}") from exc
        except (KeyError, ValueError) as exc:
            raise ModelProviderError(f"unexpected Ollama response: {exc}") from exc

    async def stream(self, messages: list[Message], params: GenerationParams | None = None) -> AsyncIterator[str]:
        try:
            payload = self._payload(messages, params or GenerationParams(), stream=True)
            async with self._client.stream("POST", "/api/chat", json=payload) as resp:
                resp.raise_for_status()
                async for line in resp.aiter_lines():
                    if not line.strip():
                        continue
                    data = json.loads(line)
                    if "error" in data:
                        raise ModelProviderError(f"Ollama stopped: {data['error']}")
                    if text := data.get("message", {}).get("content"):
                        yield text
        except httpx.HTTPError as exc:
            raise ModelProviderError(f"Ollama stream failed: {exc}") from exc
        except ValueError as exc:
            raise ModelProviderError(f"unexpected Ollama stream line: {exc}") from exc

    async def health(self) -> bool:
        """Running, and has the model."""
        try:
            resp = await self._client.get("/api/tags", timeout=5.0)
            wanted = {self._model, f"{self._model}:latest"}
            return resp.status_code == 200 and any(m["name"] in wanted for m in resp.json().get("models", []))
        except (httpx.HTTPError, ValueError, KeyError):
            return False

    async def aclose(self) -> None:
        await self._client.aclose()
