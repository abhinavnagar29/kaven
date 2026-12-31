import json

import pytest

from core import agent
from core.config import get_settings
from tests.conftest import ScriptedProvider


@pytest.fixture(autouse=True)
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("TRAVO_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("TRAVO_TAVILY_API_KEY", "tvly-test")
    get_settings.cache_clear()
    yield tmp_path
    get_settings.cache_clear()


def step(action, input="", content=""):
    return {"action": action, "input": input, "content": content}


async def run(session, *steps, **kw):
    provider = ScriptedProvider()
    for s in steps:
        provider.queue(s)
    if steps[-1]["action"] == "finish":
        provider.queue(steps[-1])  # it checks its work, then finishes again
    return await agent.run(agent.Job(goal="do the job"), provider, session, **kw), provider


async def test_writes_a_file_and_reports(session, data_dir):
    job, _ = await run(session, step("write_file", "plan.md", "# Plan"), step("finish", content="Done."))
    assert (job.status, job.result, job.files) == ("done", "Done.", ["plan.md"])
    assert (data_dir / "workspace" / "plan.md").read_text(encoding="utf-8") == "# Plan"
    assert json.loads(agent.job_path(job.id).read_text(encoding="utf-8"))["status"] == "done"


@pytest.mark.parametrize("name", ["../x.md", "..\\x.md", "C:\\x.md", "/x.md", "sub/x.md", ".env", "run.bat", "x.md:s"])
async def test_refuses_names_outside_the_workspace_or_of_other_types(session, data_dir, name):
    job, _ = await run(session, step("write_file", name, "x"), step("finish", content="ok"))
    assert job.steps[0]["result"].startswith("error:") and job.files == []


async def test_never_overwrites(session, data_dir):
    (data_dir / "workspace").mkdir()
    (data_dir / "workspace" / "a.md").write_text("mine", encoding="utf-8")
    await run(session, step("write_file", "a.md", "new"), step("finish", content="ok"))
    assert (data_dir / "workspace" / "a.md").read_text(encoding="utf-8") == "mine"


async def test_no_web_search_after_reading_private_data(session, monkeypatch):
    queries = []

    async def fake_search(query, api_key, max_results=5):
        queries.append(query)
        return []

    monkeypatch.setattr(agent, "web_search", fake_search)
    job, _ = await run(session, step("web_search", "before"), step("list_tasks"),
                       step("web_search", "after"), step("finish", content="ok"))
    assert queries == ["before"]
    assert job.steps[2]["result"].startswith("error:")


async def test_stops_at_the_step_limit_and_does_not_repeat_a_step(session):
    job, _ = await run(session, step("list_files"), step("list_files"), step("list_tasks"), max_steps=3)
    assert job.status == "stopped" and "already did" in job.steps[1]["result"]


async def test_unreadable_model_output_fails_the_job(session):
    provider = ScriptedProvider(["not json"])
    job = await agent.run(agent.Job(goal="x"), provider, session)
    assert job.status == "failed"


async def test_checks_its_work_before_it_finishes(session):
    job, provider = await run(session, step("list_files"), step("finish", content="ok"))
    assert job.status == "done" and [s["action"] for s in job.steps] == ["list_files", "check"]
    assert "Check your work" in provider.calls[-1][0][-1].content


async def test_carries_on_after_an_unreadable_step(session):
    provider = ScriptedProvider(["cut off {", json.dumps(step("finish", content="ok"))])
    job = await agent.run(agent.Job(goal="x"), provider, session)
    assert job.status == "done"


async def test_long_jobs_stay_small_enough_for_the_model(session):
    job, provider = await run(session, *[step("read_file", f"missing{i}.md") for i in range(12)],
                              step("finish", content="ok"))
    assert job.status == "done"
    last = provider.calls[-1][0]
    assert len(last) == 2 + 2 * agent.RECENT_STEPS and "Steps you already did" in last[1].content


@pytest.mark.parametrize("goal,has,lacks", [
    ("tell me my locker number from my stored records", "search_memory", "install_app"), ("install spotify", "install_app", "search_memory"), ("find my resume and convert it to pdf", "convert_file", "places"),
    ("best hotels in Goa", "places", "convert_file"), ("run my netsim project", "run_project", "change_setting"), ("my wifi is not working", "run_command", "places"), ("delete the old folder", "trash_file", "places")])
def test_a_job_is_shown_only_the_actions_it_needs(goal, has, lacks):
    tools = agent.Everyday(agent.Job(goal=goal), None, None)
    offered = tools.schema["properties"]["action"]["enum"]
    assert has in offered and lacks not in offered and len(offered) < 20 and f"- {has}" in tools.instructions().replace("copy_file, move_file, ", "")


def test_every_action_is_described_and_can_be_reached():
    grouped = set().union(*agent.GROUPS.values()) | agent.ALWAYS | {"make_tool", "use_tool"}
    assert grouped == set(agent.ENTRIES) and agent.PRIVATE_TOOLS | agent.APPROVED_ACTIONS <= set(agent.ENTRIES)


async def test_can_ask_for_more_actions_and_replay_remembers(session):
    from core.trace import Replay, Trace
    steps = step("more_actions", "what is the weather"), step("more_actions", "what is the weather"), step("finish", content="ok")
    job, provider = await run(session, *steps)
    assert "- weather" in provider.calls[1][0][-1].content and "weather" not in provider.calls[0][1].json_schema["properties"]["action"]["enum"]
    assert "weather" in provider.calls[1][1].json_schema["properties"]["action"]["enum"]
    replay = Replay(Trace.read(agent.trace_path(job.id)))
    again = await agent.run(agent.Job(goal="do the job"), provider, session, trace=replay)
    assert replay.finished() and again.steps == job.steps
