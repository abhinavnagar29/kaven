"""What the gateway does when models fail, in every order that matters."""
import asyncio

import pytest

from brain import gateway
from brain.gateway import Breaker, Gateway, Route, Served, report
from brain.providers import Message, ModelProviderError
from brain.providers.external import ExternalProviderError, Usage

ASK = [Message("user", "hi")]
BUSY = ExternalProviderError("busy", retryable=True)


def route(name, *plans, **kw):
    """Each plan is what one attempt does: yield these pieces, raise any error, wait for any number."""
    calls = []

    async def stream(messages):
        plan = plans[min(len(calls), len(plans) - 1)]
        calls.append(messages)
        for piece in plan:
            if isinstance(piece, Exception):
                raise piece
            if isinstance(piece, float):
                await asyncio.sleep(piece)
                continue
            yield piece

    r = Route(name, stream, **kw)
    r.calls = calls
    return r


@pytest.fixture
def waits():
    return []


@pytest.fixture
def gate(tmp_path, waits):
    async def sleep(seconds):
        waits.append(seconds)
    return Gateway(tmp_path / "gateway.jsonl", sleep, first_token_s=0.05)


async def ask(gate, *routes, **kw):
    out = [x async for x in gate.ask(ASK, list(routes), **kw)]
    return out[0], "".join(out[1:])


async def test_the_first_route_answers_and_its_cost_is_known(gate):
    b = route("b", ["no"])
    served, text = await ask(gate, route("a", ["Hel", "lo", Usage(1000, 500)], price=(2, 10)), b)
    assert (served, text, b.calls) == (Served("a"), "Hello", [])
    row = report(gate._log)[0]
    assert (row["requests"], row["answered"], row["tokens_out"], row["cost_usd"]) == (1, 1, 500, 0.007)


async def test_a_busy_route_is_retried_once_then_left(gate, waits):
    assert (await ask(gate, route("a", [BUSY], ["second time lucky"])))[1] == "second time lucky" and len(waits) == 1
    a = route("a", [BUSY])
    assert await ask(gate, a, route("b", ["ok"])) == (Served("b"), "ok") and len(a.calls) == 2


@pytest.mark.parametrize("error,calls,slept", [
    (ExternalProviderError("wrong key"), 1, []), (ExternalProviderError("later", retryable=True, retry_after=2), 2, [2]),
    (ExternalProviderError("much later", retryable=True, retry_after=60), 1, [])])
async def test_retries_follow_what_the_server_said(gate, waits, error, calls, slept):
    a = route("a", [error])
    await ask(gate, a, route("b", ["ok"]))
    assert len(a.calls) == calls and waits == slept


async def test_a_silent_route_is_given_up_after_the_time_limit(gate):
    assert (await ask(gate, route("slow", [1.0, "too late"]), route("b", ["ok"])))[0] == Served("b")


async def test_a_slow_but_started_answer_is_not_cut(gate):
    assert (await ask(gate, route("a", ["one ", 0.1, "two"])))[1] == "one two"


async def test_an_empty_answer_counts_as_a_failure(gate):
    assert (await ask(gate, route("a", [Usage(1, 0)]), route("b", ["ok"])))[0] == Served("b")


async def test_never_switches_model_in_the_middle_of_an_answer(gate):
    b, got = route("b", ["other"]), []
    with pytest.raises(ModelProviderError, match="middle"):
        async for piece in gate.ask(ASK, [route("a", ["half an ans", BUSY]), b]):
            got.append(piece)
    assert got == [Served("a"), "half an ans"] and b.calls == []


async def test_a_failing_route_is_rested_then_tested_by_one_request(gate):
    now = [0.0]
    a = route("a", [ExternalProviderError("down")], breaker=Breaker(lambda: now[0]))
    for _ in range(5):
        await ask(gate, a, route("b", ["ok"]))
    assert len(a.calls) == 3
    now[0] = gateway.OPEN_SECONDS + 1
    assert [a.breaker.allows() for _ in range(4)] == [True, False, False, False]
    a.breaker.record(ok=False)
    assert not a.breaker.allows()
    now[0] *= 3
    assert a.breaker.allows()
    a.breaker.record(ok=True)
    assert all(a.breaker.allows() for _ in range(4))


async def test_a_reader_who_leaves_does_not_count_against_the_route(gate):
    a = route("a", ["one", "two"])
    stream = gate.ask(ASK, [a])
    await anext(stream)
    await stream.aclose()
    assert a.breaker._failures == 0 and "abandoned" in gate._log.read_text()


async def test_the_same_question_is_answered_from_the_cache_and_stand_ins_are_not_saved(gate):
    a = route("a", [ExternalProviderError("down")], ["real"])
    assert (await ask(gate, a, route("local", ["stand-in"]), cache=True))[1] == "stand-in"
    assert await ask(gate, a, cache=True) == (Served("a"), "real")
    assert await ask(gate, a, cache=True) == (Served("a", cached=True), "real") and len(a.calls) == 2


async def test_when_everything_fails_the_reasons_are_given(gate):
    with pytest.raises(ModelProviderError, match="wrong key.*no answer within"):
        await ask(gate, route("a", [ExternalProviderError("wrong key")]), route("b", [1.0]))


async def test_many_readers_at_once(gate):
    a = route("a", ["x", 0.01, "y"])
    assert await asyncio.gather(*[ask(gate, a) for _ in range(50)]) == [(Served("a"), "xy")] * 50
    assert report(gate._log)[0]["answered"] == 50
