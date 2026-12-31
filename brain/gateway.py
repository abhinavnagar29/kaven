"""One door to every model (ADR 032): try the best route, survive its failures, and measure all of it.

A route is one model. A request goes down the list of routes until one answers:
  - before its first word a route may fail freely: it is retried once if that can help, then the next is tried
  - after its first word there is no going back, because the reader has already seen it: the answer ends with an error
  - a route that keeps failing is skipped for a while (a circuit breaker), then tested with a single request
Each attempt becomes one line in logs/gateway.jsonl: time to first token, total time, tokens, cost, outcome.

Answers are cached only when the very same question is asked again. Matching "similar" questions was left out
on purpose: "tasks due today" and "tasks due tomorrow" are very similar, and one wrong answer costs more
trust than a cache can save.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import random
import time
from collections import OrderedDict
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from brain.providers.base import Message, ModelProviderError
from brain.providers.external import ExternalProviderError, Usage

FAILURES_TO_OPEN, OPEN_SECONDS = 3, 30
FIRST_TOKEN_SECONDS = 30
LONGEST_WAIT = 4  # a longer retry-after means: go to the next route now
CACHE_SECONDS, CACHE_SIZE = 3600, 256


class Breaker:
    """closed: all requests pass. open: none do. After a pause, one request may try; it decides which comes next."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock, self._failures, self._until, self._testing = clock, 0, 0.0, False

    def allows(self) -> bool:
        if self._failures < FAILURES_TO_OPEN:
            return True
        if self._testing or self._clock() < self._until:
            return False
        self._testing = True
        return True

    def record(self, ok: bool) -> None:
        self._testing = False
        self._failures = 0 if ok else self._failures + 1
        if self._failures >= FAILURES_TO_OPEN:
            self._until = self._clock() + OPEN_SECONDS

    def abandon(self) -> None:
        """The reader left. That says nothing about the route."""
        self._testing = False


@dataclass
class Route:
    name: str
    stream: Callable[[list[Message]], AsyncIterator[str | Usage]]
    price: tuple[float, float] | None = None  # US dollars per million tokens, in and out; None if not known
    breaker: Breaker = field(default_factory=Breaker)

    def cost(self, usage: Usage | None) -> float | None:
        if usage is None or self.price is None:
            return None
        return (usage.tokens_in * self.price[0] + usage.tokens_out * self.price[1]) / 1e6


@dataclass(frozen=True)
class Served:
    """Sent once, before the first word: who is answering."""
    route: str
    cached: bool = False


class Gateway:
    def __init__(self, log: Path | None = None, sleep: Callable = asyncio.sleep, first_token_s: float = FIRST_TOKEN_SECONDS) -> None:
        self._log, self._sleep, self._first_token_s = log, sleep, first_token_s
        self._cache: OrderedDict[str, tuple[float, str, str]] = OrderedDict()

    def _record(self, route: str, outcome: str, start: float, first: float | None = None, usage: Usage | None = None,
                cost: float | None = None) -> None:
        if not self._log:
            return
        now = time.perf_counter()
        row = {"when": datetime.now(timezone.utc).isoformat(timespec="milliseconds"), "route": route, "outcome": outcome,
               "ttft_ms": None if first is None else round((first - start) * 1000), "total_ms": round((now - start) * 1000),
               "tokens_in": usage and usage.tokens_in, "tokens_out": usage and usage.tokens_out, "cost_usd": cost}
        self._log.parent.mkdir(parents=True, exist_ok=True)
        with self._log.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")

    async def ask(self, messages: list[Message], routes: list[Route], cache: bool = False) -> AsyncIterator[str | Served]:
        key = hashlib.sha256(json.dumps([[m.role, m.content] for m in messages]).encode()).hexdigest()
        start = time.perf_counter()
        if cache and (hit := self._cache.get(key)) and time.monotonic() - hit[0] < CACHE_SECONDS:
            self._cache.move_to_end(key)
            self._record(hit[1], "cached", start, time.perf_counter())
            yield Served(hit[1], cached=True)
            yield hit[2]
            return
        problems = []
        for route in routes:
            for attempt in (1, 2):
                if not route.breaker.allows():
                    problems.append(f"{route.name}: resting after repeated failures")
                    break
                start, first, usage, parts = time.perf_counter(), None, None, []
                stream = route.stream(messages)
                try:
                    while True:
                        left = None if first else self._first_token_s
                        try:
                            piece = await asyncio.wait_for(anext(stream), left)
                        except StopAsyncIteration:
                            break
                        if isinstance(piece, Usage):
                            usage = piece
                            continue
                        if first is None:
                            first = time.perf_counter()
                            yield Served(route.name)
                        parts.append(piece)
                        yield piece
                    if first is None:
                        raise ExternalProviderError(f"{route.name} returned nothing", retryable=True)
                except (GeneratorExit, asyncio.CancelledError):
                    route.breaker.abandon()
                    self._record(route.name, "abandoned", start, first)
                    raise
                except (ModelProviderError, TimeoutError) as exc:
                    route.breaker.record(ok=False)
                    self._record(route.name, "broke" if first else "failed", start, first)
                    if first:
                        raise ModelProviderError(f"{route.name} stopped in the middle of its answer") from exc
                    problems.append(str(exc) or f"{route.name}: no answer within {self._first_token_s:g}s")
                    wait = getattr(exc, "retry_after", None)
                    if attempt == 2 or not getattr(exc, "retryable", False) or (wait or 0) > LONGEST_WAIT:
                        break
                    await self._sleep(wait if wait is not None else random.uniform(0.2, 0.8))  # spread out retries
                else:
                    route.breaker.record(ok=True)
                    self._record(route.name, "ok", start, first, usage, route.cost(usage))
                    if cache and route is routes[0]:  # a stand-in's answer should not outlive the outage
                        self._cache[key] = (time.monotonic(), route.name, "".join(parts))
                        if len(self._cache) > CACHE_SIZE:
                            self._cache.popitem(last=False)
                    return
                finally:
                    await stream.aclose()
        raise ModelProviderError("no model could answer. " + "; ".join(problems))


def report(log: Path, last: int = 5000) -> list[dict]:
    """Per route: how often it answered, how fast, and what it cost."""
    if not log.is_file():
        return []
    rows: dict[str, list[dict]] = {}
    for line in log.read_text(encoding="utf-8").splitlines()[-last:]:
        row = json.loads(line)
        rows.setdefault(row["route"], []).append(row)

    def at(values: list[int], q: float) -> int | None:
        return sorted(values)[min(len(values) - 1, int(q * len(values)))] if values else None

    out = []
    for route, group in rows.items():
        ok = [r for r in group if r["outcome"] == "ok"]
        tried = [r for r in group if r["outcome"] in ("ok", "failed", "broke")]
        first = [r["ttft_ms"] for r in ok]
        out.append({"route": route, "requests": len(tried), "answered": len(ok), "cached": sum(r["outcome"] == "cached" for r in group),
                    "ttft_p50_ms": at(first, .5), "ttft_p95_ms": at(first, .95), "total_p95_ms": at([r["total_ms"] for r in ok], .95),
                    "tokens_out": sum(r["tokens_out"] or 0 for r in ok), "cost_usd": round(sum(r["cost_usd"] or 0 for r in ok), 6)})
    return out
