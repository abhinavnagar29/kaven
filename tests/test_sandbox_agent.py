import pytest

from core import agent, sandbox
from core.config import get_settings
from tests.conftest import ScriptedProvider


@pytest.fixture(autouse=True)
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("TRAVO_DATA_DIR", str(tmp_path))
    get_settings.cache_clear()
    yield tmp_path
    get_settings.cache_clear()


async def run(session, monkeypatch, *steps):
    ran = []
    monkeypatch.setattr(sandbox, "isolated", lambda: True)
    monkeypatch.setattr(sandbox, "run", lambda c, files=None: ran.append(c) or f"exit code 0\nran {len(ran)}")
    provider = ScriptedProvider()
    for s in [*steps, *[{"action": "finish", "input": "", "content": "ok"}] * 2]:
        provider.queue(s)
    return await agent.run(agent.Job(goal="x"), provider, session), ran


def code(content, input=""):
    return {"action": "run_code", "input": input, "content": content}


async def test_isolated_code_needs_no_click(session, monkeypatch):
    job, ran = await run(session, monkeypatch, code("print('hi')"))
    assert ran == ["print('hi')"] and "ran 1" in job.steps[0]["result"]


async def test_code_in_the_wrong_field_still_runs(session, monkeypatch):
    assert (await run(session, monkeypatch, code("", input="print(1)")))[1] == ["print(1)"]


async def test_different_code_is_not_mistaken_for_a_repeat(session, monkeypatch):
    job, ran = await run(session, monkeypatch, code("print(1)"), code("print(2)"), code("print(2)"))
    assert ran == ["print(1)", "print(2)"] and "already did" in job.steps[2]["result"]


async def test_code_that_cannot_be_isolated_does_not_run(session, monkeypatch):
    monkeypatch.setattr(sandbox, "cell_path", lambda: None)
    monkeypatch.setattr(sandbox, "_works", False)
    provider = ScriptedProvider()
    for s in [code("print(1)"), *[{"action": "finish", "input": "", "content": "ok"}] * 2]:
        provider.queue(s)
    job = await agent.run(agent.Job(goal="x"), provider, session)
    assert "no one is here to approve" in job.steps[0]["result"]


async def test_code_can_use_the_workspace_but_not_change_it_and_then_the_web_is_closed(session):
    if not sandbox.isolated():
        pytest.skip("cell cannot run here")
    (agent.workspace() / "marks.csv").write_text("a,1\nb,2\n")
    provider = ScriptedProvider()
    for s in [code("t = open('marks.csv').read()\nopen('marks.csv', 'w').write('gone')\nt.count(',')"), {"action": "web_search", "input": "x", "content": ""},
              *[{"action": "finish", "input": "", "content": "ok"}] * 2]:
        provider.queue(s)
    job = await agent.run(agent.Job(goal="x"), provider, session)
    assert job.steps[0]["result"] == "exit code 0\n2" and (agent.workspace() / "marks.csv").read_text() == "a,1\nb,2\n"
    assert "closed" in job.steps[1]["result"]


@pytest.mark.parametrize("yes", [True, False])
async def test_it_asks_for_the_sandbox_when_it_needs_it_and_then_goes_on(session, monkeypatch, yes):
    state, asked, ran = {"on": False}, [], []
    monkeypatch.setattr(sandbox, "isolated", lambda: state["on"])
    monkeypatch.setattr(sandbox, "turn_on", lambda: state.update(on=True))
    monkeypatch.setattr(sandbox, "run", lambda text, files=None: ran.append(text) or "exit code 0")
    work, provider = agent.Job(goal="x"), ScriptedProvider()

    async def approve(step):
        asked.append(work.pending["description"])
        return yes
    for s in [code("print(1)"), code("print(2)") if yes else {"action": "finish", "input": "", "content": "ok"}, *[{"action": "finish", "input": "", "content": "ok"}] * 2]:
        provider.queue(s)
    await agent.run(work, provider, session, approve=approve)
    assert asked == [sandbox.ASK] and ran == (["print(1)", "print(2)"] if yes else [])
    assert yes or work.steps[0]["result"].startswith("refused")
