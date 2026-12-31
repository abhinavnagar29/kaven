import json

import pytest

from core import training

FAKE_KEY = "sk-" + "0" * 32  # not a real key


def ex(*pairs):
    return [{"role": r, "content": c} for r, c in pairs]


def test_save_appends_a_clean_example(tmp_path):
    msgs = ex(("assistant", "stale greeting"), ("user", "Explain a mutex"), ("assistant", "One batsman at the crease."))
    assert training.save(msgs, edited=True, data_dir=tmp_path) == 1
    line = json.loads(training.examples_path(tmp_path).read_text(encoding="utf-8"))
    assert [m["role"] for m in line["messages"]] == ["user", "assistant"]  # leading assistant turn dropped
    assert line["edited"] is True and line["source"] == "chat"
    assert training.save(msgs, data_dir=tmp_path) == 2


@pytest.mark.parametrize("msgs", [
    ex(("user", "hi")),                                   # no reply
    ex(("user", "a"), ("user", "b"), ("assistant", "c")),  # not alternating
    ex(("user", f"my key is {FAKE_KEY}"), ("assistant", "ok")),
    ex(("user", "set password: hunter2hunter2"), ("assistant", "ok")),
])
def test_bad_examples_are_refused(tmp_path, msgs):
    with pytest.raises(training.ExampleError):
        training.save(msgs, data_dir=tmp_path)
    assert training.count(tmp_path) == 0


def test_long_exchanges_keep_the_last_turns_and_start_with_user():
    msgs = ex(*[("user" if i % 2 == 0 else "assistant", f"m{i}") for i in range(12)])
    out = training.validate(msgs)
    assert len(out) <= training.MAX_TURNS and out[0]["role"] == "user" and out[-1]["content"] == "m11"
