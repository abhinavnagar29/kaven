"""The coding agent on a tiny broken project, with a scripted model; and recording, replay and divergence."""
import json

import pytest

from core import agent, sandbox
from core.config import get_settings
from core.trace import Diverged, Replay, Trace, summary
from tests.conftest import ScriptedProvider

needs_cell = pytest.mark.skipif(not sandbox.isolated(), reason="cell cannot run here: see sandbox/README.md")


@pytest.fixture(autouse=True)
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("TRAVO_DATA_DIR", str(tmp_path / "data"))
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def project(tmp_path):
    folder = tmp_path / "project"
    (folder / ".git").mkdir(parents=True)
    (folder / ".git/config").write_text("x")
    (folder / ".env").write_text("KEY=secret")
    (folder / "add.py").write_text("def add(a, b):\n    return a - b\n\n\ndef sub(a, b):\n    return a - b\n")
    (folder / "test_add.py").write_text("import unittest\nfrom add import add\n\n\nclass T(unittest.TestCase):\n    def test(self):\n        self.assertEqual(add(2, 2), 4)\n")
    return folder


def step(action, input="", old="", new=""):
    return {"why": "", "action": action, "input": input, "old": old, "new": new}


FIX = step("edit", "add.py", "def add(a, b):\n    return a - b", "def add(a, b):\n    return a + b")
TEST = step("run", "python -m unittest")


async def work(project, tmp_path, *steps, **kw):
    provider = ScriptedProvider()
    for s in steps:
        provider.queue(s)
    tools = agent.Coding(project, tmp_path / "copy")
    job = await agent.run(agent.Job(goal="fix it", repo=str(project)), provider, tools=tools, **kw)
    return job, tools, provider


@needs_cell
async def test_fixes_a_bug_and_changes_the_project_only_when_applied(project, tmp_path):
    job, tools, _ = await work(project, tmp_path, TEST, step("read", "add.py"), FIX, step("finish", "wrong sign"))
    assert (job.status, job.result) == ("done", "wrong sign")
    assert "FAILED" in job.steps[0]["result"] and "OK" in job.steps[2]["result"]  # the edit ran the test by itself
    assert "-    return a - b\n+    return a + b" in job.diff and "a - b" in (project / "add.py").read_text()[:40]
    assert tools.apply() == ["add.py"] and "a + b" in (project / "add.py").read_text()


@needs_cell
async def test_cannot_finish_while_the_tests_fail(project, tmp_path):
    wrong = step("edit", "add.py", "def add(a, b):\n    return a - b", "def add(a, b):\n    return a * b + 1")
    job, _, _ = await work(project, tmp_path, wrong, step("finish", "done!"), TEST, step("finish", "done!"),
                           step("edit", "add.py", "a * b + 1", "a + b"), TEST, step("finish", "really done"))
    assert [s["action"] for s in job.steps] == ["edit", "check", "run", "check", "edit", "run"] and job.result == "really done"


async def test_secrets_and_git_are_never_copied(project, tmp_path):
    assert sorted(agent.Coding(project, tmp_path / "copy").original) == ["add.py", "test_add.py"]


async def test_apply_refuses_if_the_project_moved_on(project, tmp_path):
    _, tools, _ = await work(project, tmp_path, FIX, max_steps=1)
    (project / "add.py").write_text("# he edited this meanwhile\n")
    with pytest.raises(ValueError, match="changed since"):
        tools.apply()
    assert (project / "add.py").read_text() == "# he edited this meanwhile\n"


@pytest.mark.parametrize("name", ["../x.py", "/etc/passwd", "a/../../x", "."])
def test_paths_stay_inside_the_copy(project, tmp_path, name):
    tools = agent.Coding(project, tmp_path / "copy")
    for call in (lambda: tools.read(name), lambda: tools.edit(name, "", "x")):
        with pytest.raises(ValueError):
            call()


def test_edits_must_be_exact_unique_and_valid(project, tmp_path):
    tools = agent.Coding(project, tmp_path / "copy")
    for old, new, why in [("return a - b", "x", "2 times"), ("def add(a,b):", "x", "closest line is: 'def add"),
                          ("def add(a, b):", "def add(a, b)", "syntax error")]:
        with pytest.raises(ValueError, match=why):
            tools.edit("add.py", old, new)
    assert not tools.changes()


def test_long_results_keep_their_start_and_end():
    text = agent.shorten("A" * 5000 + "the real error", 300)
    assert text.startswith("AAA") and text.endswith("the real error") and len(text) < 400


@needs_cell
async def test_a_recording_replays_without_model_or_tools(project, tmp_path):
    # the early finish is refused because the tests have not passed: replay must know that too
    steps = [FIX, step("finish", "early"), TEST, step("finish", "wrong sign")]
    job, _, _ = await work(project, tmp_path, *steps)
    events = Trace.read(agent.trace_path(job.id))
    assert summary(events)["model_calls"] == 4 and summary(events)["tool_calls"] == 2
    replay = Replay(events)
    again, _, provider = await work(project, tmp_path / "2", trace=replay)
    assert (again.status, again.result, again.steps) == (job.status, job.result, job.steps)
    assert replay.finished() and provider.calls == []


async def test_replay_reports_where_behaviour_changed(project, tmp_path, monkeypatch):
    job, _, _ = await work(project, tmp_path, step("read", "add.py"), step("search", "add"), step("finish", "x"))
    events = Trace.read(agent.trace_path(job.id))
    monkeypatch.setattr(agent, "RECENT_STEPS", 1)  # a change to how context is trimmed
    again, _, _ = await work(project, tmp_path / "2", trace=Replay(events))
    assert again.status == "failed" and "model call 3: the prompt differs" in again.result
    events[1]["step"]["input"] = "other.py"
    with pytest.raises(Diverged):
        await Replay(events).tool(json.loads(json.dumps(step("read", "add.py"))), None)


@needs_cell
async def test_going_back_to_a_version_that_failed_is_refused(project, tmp_path):
    def change(a, b):
        return step("edit", "add.py", f"def add(a, b):\n    return {a}", f"def add(a, b):\n    return {b}")
    job, tools, _ = await work(project, tmp_path, TEST, change("a - b", "a * b + 1"), change("a * b + 1", "a - b"), change("a * b + 1", "a + b"), step("finish", "ok"))
    assert "already tried" in job.steps[2]["result"] and job.result == "ok" and "+    return a + b" in job.diff


@needs_cell
@pytest.mark.parametrize("code,out", [("1 + 1", "2"), ("x = 5\nx * 2", "10"), ("print(3)", "3"), ("x = 1", ""), ("def f():\n    return 'é'\nf()  # note", "é"),
                                      ("[\n  n\n  for n in range(3)\n]", "[0, 1, 2]"), ("None", ""), ("x = 'é'; x", "é")])
def test_the_value_of_the_last_line_is_shown(code, out):
    assert sandbox.run(code) == f"exit code 0\n{out}".strip()


async def test_a_stuck_model_gets_more_randomness(project, tmp_path):
    same = step("read", "add.py")
    _, _, provider = await work(project, tmp_path, same, same, same, step("finish", "x"), seed=1)
    assert [round(p.temperature, 1) for _, p in provider.calls] == [0.2, 0.2, 0.6, 1.0] and len({p.seed for _, p in provider.calls}) == 4
