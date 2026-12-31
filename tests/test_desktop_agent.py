"""Agent-side tests for desktop_* actions. core.desktop itself is mocked here; its own
pywinauto calls are exercised separately once a desktop is available (manual/live check)."""
import pytest

from core import agent, desktop
from core.config import get_settings
from tests.conftest import ScriptedProvider


@pytest.fixture(autouse=True)
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("TRAVO_DATA_DIR", str(tmp_path))
    get_settings.cache_clear()
    yield tmp_path
    get_settings.cache_clear()


def step(action, input="", content=""):
    return {"action": action, "input": input, "content": content}


async def run(session, monkeypatch, *steps, approve=None, overrides=None, **kw):
    defaults = {
        "list_windows": lambda: "- Notepad\n- Calculator",
        "focus": lambda title: f"focused: {title}",
        "find": lambda q: "#0 <Button> Save",
        "describe": lambda ref: f"{ref}: <Button> 'Save' in 'Notepad'",
        "click": lambda ref: f"clicked {ref}",
        "type_into": lambda ref, text: f"typed into {ref}",
    }
    for name, fn in (defaults | (overrides or {})).items():
        monkeypatch.setattr(desktop, name, fn)
    provider = ScriptedProvider()
    for s in steps:
        provider.queue(s)
    if steps[-1]["action"] == "finish":
        provider.queue(steps[-1])
    return await agent.run(agent.Job(goal="desktop"), provider, session, approve=approve, **kw)


async def test_list_focus_and_find_need_no_approval(session, monkeypatch):
    job = await run(session, monkeypatch, step("desktop_list_windows"), step("desktop_focus", "Notepad"),
                    step("desktop_find", "save"), step("finish", content="ok"))
    assert job.status == "done"
    actions = [s["action"] for s in job.steps]
    assert actions[:3] == ["desktop_list_windows", "desktop_focus", "desktop_find"]


async def test_click_needs_approval_and_shows_what_it_is(session, monkeypatch):
    seen = {}

    async def approve(n):
        seen["n"] = n
        return True

    job = await run(session, monkeypatch, step("desktop_focus", "Notepad"), step("desktop_click", "#0"),
                    step("finish", content="ok"), approve=approve)
    assert job.status == "done" and seen["n"] == 2
    assert job.steps[1]["result"] == "clicked #0"


async def test_denied_click_does_not_run(session, monkeypatch):
    async def deny(n):
        return False

    job = await run(session, monkeypatch, step("desktop_focus", "Notepad"), step("desktop_click", "#0"),
                    step("finish", content="ok"), approve=deny)
    assert job.steps[1]["result"].startswith("refused:") and "said no" in job.steps[1]["result"]


async def test_unattended_click_is_refused(session, monkeypatch):
    job = await run(session, monkeypatch, step("desktop_click", "#0"), step("finish", content="ok"), approve=None)
    assert job.steps[0]["result"].startswith("error:")


async def test_reading_the_screen_closes_web_search(session, monkeypatch):
    job = await run(session, monkeypatch, step("desktop_list_windows"), step("web_search", "x"),
                    step("finish", content="ok"))
    assert job.steps[1]["result"].startswith("error:") and "closed" in job.steps[1]["result"]


async def test_a_frozen_window_times_out_instead_of_hanging_the_job(session, monkeypatch):
    import asyncio

    async def approve(n):
        return True

    def hang(ref):
        import time
        time.sleep(0.6)

    monkeypatch.setattr(agent, "DESKTOP_TIMEOUT_S", 0.2)
    job = await run(session, monkeypatch, step("desktop_click", "#0"), step("finish", content="ok"),
                    approve=approve, overrides={"click": hang})
    assert job.steps[0]["result"].startswith("error:")
