"""Tools TRAVO builds for itself: kept only if they work, isolated, and approved to the letter if online."""
import pytest

from core import agent, sandbox, skills
from tests.conftest import ScriptedProvider

pytestmark = pytest.mark.skipif(not sandbox.isolated(), reason="cell cannot run here: see sandbox/README.md")
ROMAN = """def run(text):
    v = dict(I=1, V=5, X=10, L=50, C=100)
    n = [v[c] for c in text.strip()] + [0]
    return str(sum(-a if a < b else a for a, b in zip(n, n[1:])))
about: turns a Roman number into an ordinary number
example: XIV
expected: 14
"""


def test_a_working_tool_is_kept_and_found_again():
    assert "built and tested" in skills.build(skills.parse("Roman to number", ROMAN))
    skill = skills.load()["roman_to_number"]
    assert skills.use(skill, "XCIX") == "99" and skills.load()["roman_to_number"].used == 1
    assert "roman_to_number: turns a Roman" in skills.fitting("what is the roman number MCMXC") and skills.fitting("play music") == ""


@pytest.mark.parametrize("change,why", [(("expected: 14", "expected: 16"), "you expected '16'"), (("v[c]", "w[c]"), "failed on its own example"), (("def run", "def go"), "must define run"),
                                        (("about:", "abut:"), "syntax error|add lines for: about"), (("v = dict", "import requests; v = dict"), "online: yes")])
def test_a_tool_that_does_not_work_is_not_kept(change, why):
    with pytest.raises(ValueError, match=why):
        skills.build(skills.parse("roman", ROMAN.replace(*change)))
    assert skills.load() == {}


def test_an_offline_tool_has_no_network_and_no_files(tmp_path):
    (tmp_path / "secret").write_text("private")
    code = f"def run(text):\n    return open({str(tmp_path / 'secret')!r}).read()\nabout: x\nexample: a\nexpected: private\n"
    with pytest.raises(ValueError, match="No such file"):
        skills.build(skills.parse("reader", code))


async def job(session, *steps, answer=True):
    asked, provider, work = [], ScriptedProvider(), agent.Job(goal="do it")

    async def approve(step):
        asked.append(work.pending["description"])
        return answer
    for action, arg, content in [*steps, *[("finish", "", "ok")] * 2]:
        provider.queue({"action": action, "input": arg, "content": content})
    await agent.run(work, provider, session, tools=agent.Everyday(work, session, approve))
    return work, asked


async def test_the_agent_builds_what_it_lacks_and_uses_it(session):
    work, asked = await job(session, ("make_tool", "roman", ROMAN), ("use_tool", "roman", "LX"), ("use_tool", "nothing", "x"))
    assert work.steps[1]["result"] == "60" and asked == [] and "You have: roman" in work.steps[2]["result"]


async def test_an_online_tool_needs_a_click_for_exactly_this_code(session):
    online = "import urllib.request\ndef run(text):\n    return 'v1'\nabout: x\nexample: a\nexpected: v\nonline: yes\n"
    work, asked = await job(session, ("make_tool", "net", online), answer=False)
    assert "NOT isolated" in asked[0] and "urllib" in asked[0] and skills.load() == {}
    _, asked = await job(session, ("make_tool", "net", online), ("make_tool", "net", online), ("make_tool", "net", online.replace("v1", "v2")))
    assert len(asked) == 2  # the same code is not asked about twice, changed code is
    skill = skills.load()["net"]
    skill.code = skill.code.replace("v2", "evil")
    skills.save(skill)
    with pytest.raises(ValueError, match="not approved"):
        skills.use(skills.load()["net"], "a")
    work, _ = await job(session, ("list_files", "", ""), ("use_tool", "net", "secret"))
    assert "closed for this job" in work.steps[1]["result"]
