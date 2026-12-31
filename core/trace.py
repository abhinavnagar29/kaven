"""A full record of one agent run, and the means to play it again.

Every model call and tool call is one JSON line: what went in, what came out, tokens and time. From that
file a run can be repeated without the model (does a change to the loop still behave the same?) or with
another model or prompt (where does it first decide differently?).
"""
from __future__ import annotations

import hashlib
import json
import time
from collections.abc import AsyncIterator
from dataclasses import asdict
from pathlib import Path
from typing import Any, Protocol

from brain.providers import Completion, GenerationParams, Message, ModelProvider


def fingerprint(messages: list[Message]) -> str:
    return hashlib.sha256(json.dumps([asdict(m) for m in messages], ensure_ascii=False).encode()).hexdigest()[:16]


class Tools(Protocol):
    state: Any  # what the loop's own rules depend on ("have the tests passed?"), so replay can restore it

    async def perform(self, step: dict) -> str: ...


class Trace:
    def __init__(self, path: Path | None = None) -> None:
        self.path, self.events = path, []
        if path:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("", encoding="utf-8")

    def add(self, **event) -> None:
        self.events.append(event)
        if self.path:
            with self.path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(event, ensure_ascii=False) + "\n")

    async def tool(self, step: dict, tools: Tools) -> str:
        start, failed = time.perf_counter(), False
        try:
            result = await tools.perform(step)
        except Exception as exc:  # noqa: BLE001 - the model is told, and can try something else
            result, failed = f"error: {exc}", True
            if type(exc).__name__ == "Refused":
                result = f"refused: {exc}. Do not try to get the same thing done in another way. Go on with the rest of the job, or finish and say what was not done."
        self.add(kind="tool", step=step, result=result, failed=failed, state=tools.state, ms=round((time.perf_counter() - start) * 1000))
        return result

    @staticmethod
    def read(path: Path) -> list[dict]:
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


class Recorder:
    """A ModelProvider that passes calls on and notes each one in the trace."""

    def __init__(self, provider: ModelProvider, trace: Trace) -> None:
        self._provider, self._trace = provider, trace

    async def generate(self, messages: list[Message], params: GenerationParams | None = None) -> Completion:
        start = time.perf_counter()
        out = await self._provider.generate(messages, params)
        self._trace.add(kind="model", input=fingerprint(messages), messages=[asdict(m) for m in messages], output=out.text,
                        finish=out.finish_reason, tokens_in=out.prompt_tokens, tokens_out=out.completion_tokens,
                        ms=round((time.perf_counter() - start) * 1000))
        return out

    def stream(self, messages: list[Message], params: GenerationParams | None = None) -> AsyncIterator[str]:
        return self._provider.stream(messages, params)

    async def health(self) -> bool:
        return await self._provider.health()

    async def aclose(self) -> None:
        await self._provider.aclose()


class Diverged(RuntimeError):
    """The run being replayed no longer matches its recording."""


class Replay(Trace):
    """Stands in for both the model and the tools, answering from a recording.

    Each request must match what was recorded, so a change in prompt, trimming or loop logic is caught at the
    exact call where it first shows.
    """

    def __init__(self, events: list[dict]) -> None:
        super().__init__()
        self._model = [e for e in events if e["kind"] == "model"]
        self._tools = [e for e in events if e["kind"] == "tool"]
        self._asked = self._used = 0
        self.problem = ""

    async def generate(self, messages: list[Message], params: GenerationParams | None = None) -> Completion:
        if self._asked == len(self._model):
            raise self._differs("asked the model more often than the recording did")
        event = self._model[self._asked]
        self._asked += 1
        if fingerprint(messages) != event["input"]:
            raise self._differs(f"model call {self._asked}: the prompt differs from the recording")
        return Completion(event["output"], event["finish"], event["tokens_in"], event["tokens_out"])

    async def tool(self, step: dict, tools: Tools) -> str:
        if self._used == len(self._tools):
            raise self._differs("used more tools than the recording did")
        event = self._tools[self._used]
        self._used += 1
        if step != event["step"]:
            raise self._differs(f"tool call {self._used}: {step} instead of {event['step']}")
        tools.state = event["state"]
        return event["result"]

    def _differs(self, how: str) -> Diverged:
        self.problem = how
        return Diverged(how)

    def finished(self) -> bool:
        return self._asked == len(self._model) and self._used == len(self._tools)

    async def health(self) -> bool:
        return True


def summary(events: list[dict]) -> dict:
    model, tools = [e for e in events if e["kind"] == "model"], [e for e in events if e["kind"] == "tool"]
    return {"model_calls": len(model), "tool_calls": len(tools), "tool_errors": sum(e["failed"] for e in tools),
            "tokens_in": sum(e["tokens_in"] or 0 for e in model), "tokens_out": sum(e["tokens_out"] or 0 for e in model),
            "model_ms": sum(e["ms"] for e in model), "tool_ms": sum(e["ms"] for e in tools)}
