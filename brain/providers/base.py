"""The ModelProvider interface.

Everything in TRAVO talks to language models through this interface, never through a
vendor SDK. Swapping llama.cpp for vLLM or a future server means writing one new adapter.
"""
from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol, runtime_checkable

Role = Literal["system", "user", "assistant"]


@dataclass(frozen=True)
class Message:
    role: Role
    content: str


@dataclass(frozen=True)
class GenerationParams:
    temperature: float = 0.7
    max_tokens: int = 1024
    # Qwen3.5 "thinks" by default. Off for capture/chat, on for decision analysis.
    thinking: bool = False
    # When set, the server is asked to constrain output to this JSON schema.
    json_schema: dict[str, Any] | None = None
    stop: list[str] = field(default_factory=list)
    seed: int | None = None  # set by evals, so a run can be repeated


@dataclass(frozen=True)
class Completion:
    text: str
    finish_reason: str | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None


class ModelProviderError(RuntimeError):
    """Raised for any failure talking to the model backend (unreachable, bad response, timeout)."""


@runtime_checkable
class ModelProvider(Protocol):
    async def generate(self, messages: list[Message], params: GenerationParams | None = None) -> Completion: ...

    def stream(self, messages: list[Message], params: GenerationParams | None = None) -> AsyncIterator[str]: ...

    async def health(self) -> bool: ...

    async def aclose(self) -> None: ...
