"""Installing, settings, weather and help, with every command that would change this computer replaced by a fake."""
import subprocess

import httpx
import pytest

from api.main import app  # noqa: F401 - the import itself is checked
from brain import router
from core import agent, commands, computer, fixes, weather
from tests.conftest import ScriptedProvider


@pytest.fixture
def machine(monkeypatch):
    """A pretend Ubuntu: what is installed, what the stores have, what the settings are."""
    state = {"ran": [], "snaps": set(), "debs": {"htop": "3.3"}, "volume": 78, "fail": None}
    store = {"spotify": "Spotify**", "code": "Visual Studio Code (vscode**)", "evil": "Someone (x)"}

    def run(argv, timeout=30):
        out, code = "", 0
        match argv:
            case ["snap", "list", name]:
                out, code = (f"Name Version\n{name} 1.0", 0) if name in state["snaps"] else ("", 1)
            case ["snap", "info", name]:
                out = f"publisher: {store[name]}\n" + ("  latest/stable: 1 classic" if name == "code" else "") if name in store else ""
            case ["snap", "find", *_]:
                out = "Name Version Publisher\nevil 1 x - Evil thing"
            case ["dpkg-query", *_, name]:
                out, code = (f"installed {state['debs'][name]}", 0) if name in state["debs"] else ("", 1)
            case ["apt-cache", "policy", name]:
                out = f"  Candidate: {'2.0' if name in ('vlc', 'cowsay', 'htop') else '(none)'}"
            case ["apt-cache", "search", *_]:
                out = "cowsay - a cow"
            case ["wpctl", "get-volume", _]:
                out = f"Volume: {state['volume'] / 100}"
            case _:
                state["ran"].append(argv)
                if state["fail"]:
                    return subprocess.CompletedProcess(argv, state["fail"], "", "E: broken")
                if argv[:2] == ["snap", "install"]:
                    state["snaps"].add(argv[2])
                if argv[:3] == ["pkexec", "apt-get", "install"]:
                    state["debs"][argv[-1]] = "2.0"
                if argv[:2] == ["wpctl", "set-volume"]:
                    state["volume"] = int(argv[-1].strip("%"))
        return subprocess.CompletedProcess(argv, code, out, "")

    monkeypatch.setattr(computer, "_run", run)
    monkeypatch.setattr(computer, "WINDOWS", False)
    monkeypatch.setattr(computer.shutil, "which", lambda n: "/usr/bin/" + n)
    return state


def test_installs_the_right_package_from_the_right_place(machine):
    plan = computer.plan_install("please install VLC on my laptop")
    assert plan.argv == ["pkexec", "apt-get", "install", "-y", "vlc"] and "password in its own window" in plan.description and machine["ran"] == []
    assert plan.do() == "done. Now: vlc 2.0 is installed"
    assert computer.plan_install("spotfy").argv == ["snap", "install", "spotify"]
    code = computer.plan_install("vs code")
    assert code.argv[-1] == "--classic" and "verified company" in code.description and "full access" in code.description
    assert "already installed" in computer.plan_install("htop")


def test_unknown_apps_become_a_choice_and_unverified_makers_are_named(machine):
    text = computer.plan_install("some cow thing")
    assert "apt:cowsay" in text and "snap:evil" in text and machine["ran"] == []
    assert "NOT verified" in computer.plan_install("snap:evil").description


@pytest.mark.parametrize("name", ["apt:vlc;rm -rf ~", "snap:--dangerous", "apt:-o", "apt:$(id)", "apt:../x", "  ", "install the app"])
def test_strange_names_never_reach_a_command(machine, name):
    with pytest.raises(ValueError):
        computer.plan_install(name)
    assert machine["ran"] == []


def test_a_failed_install_is_reported_as_failed(machine):
    for code, words in ((100, "E: broken"), (126, "password window was closed")):
        machine["fail"] = code
        with pytest.raises(ValueError, match=f"(?s){words}.*not installed"):
            computer.plan_install("vlc").do()


@pytest.mark.parametrize("name,value,final", [("volume", "40", 40), ("sound louder", "+10%", 88), ("volume", "-100", 0), ("volume", "500", 100)])
def test_settings_understand_words_steps_and_limits(machine, name, value, final):
    plan = computer.plan_setting(name, value)
    assert f"from 78 to {final}" in plan.description
    assert plan.do() == f"done. Now: volume is {final} (it was 78)"


def test_settings_can_be_read_and_bad_values_are_refused(machine):
    assert computer.plan_setting("volume", "") == "volume is 78" and computer.plan_setting("volume", "78") == "volume is already 78"
    for name, value in (("volume", "loud"), ("wifi", "maybe"), ("timezone", "x; reboot"), ("self destruct", "on"), ("wallpaper", "/etc/passwd")):
        with pytest.raises(ValueError):
            computer.plan_setting(name, value)
    assert not any("set" in x or "on" in x or "off" in x for argv in machine["ran"] for x in argv if x in ("set", "on", "off", "set-volume", "set-timezone"))


def test_every_windows_plan_can_be_made(machine, monkeypatch):
    monkeypatch.setattr(computer, "WINDOWS", True)
    assert computer.plan_install("vs code").argv[:4] == ["winget", "install", "--id", "Microsoft.VisualStudioCode"]
    for name, value in (("dark mode", "on"), ("brightness", "40"), ("screen timeout", "10"), ("timezone", "India Standard Time")):
        assert isinstance(computer.plan_setting(name, value), computer.Plan)


async def job(session, *steps, answer=True, goal="x", expert=None):
    asked = []

    async def approve(step):
        asked.append(work.pending["description"])
        return answer
    provider, work = ScriptedProvider(), agent.Job(goal=goal)
    for action, arg, content in [*steps, *[("finish", "", "ok")] * 2]:
        provider.queue({"action": action, "input": arg, "content": content})
    await agent.run(work, provider, session, tools=agent.Everyday(work, session, approve, expert=expert))
    return work, asked


async def test_nothing_is_installed_or_changed_without_a_click(session, machine):
    steps = ("install_app", "vlc", ""), ("change_setting", "volume", "10")
    work, asked = await job(session, *steps, answer=False)
    assert machine["ran"] == [] and len(asked) == 2 and work.status == "stopped" and "You said no" in work.result
    work, _ = await job(session, *steps)
    assert len(machine["ran"]) == 2 and "volume is 10" in work.steps[1]["result"]


async def test_the_expert_gets_only_what_he_approved_with_secrets_hidden(session):
    sent = []

    async def expert(question):
        sent.append(question)
        return "Restart it."
    text = "nginx fails: password=hunter2 key sk-ant-abcdefghijklmnop at postgres://me:pw123@db/x token: abc123xyz"
    for answer in (False, True):
        work, asked = await job(session, ("ask_expert", "", text), answer=answer, expert=expert)
        assert "hunter2" not in asked[0] and "nginx fails" in asked[0]
        assert len(sent) == answer
    assert work.steps[0]["result"] == "Restart it." and not any(s in sent[0] for s in ("hunter2", "sk-ant", "pw123", "abc123xyz"))
    work, _ = await job(session, ("ask_expert", "", text))
    assert "no outside model is set up" in work.steps[0]["result"]


def forecast(request):
    if "geocoding" in request.url.host:
        name = request.url.params["name"]
        return httpx.Response(200, json={"results": [{"name": name, "country": "India", "latitude": 1, "longitude": 2}]} if name != "Atlantis" else {})
    return httpx.Response(200, json={
        "current": {"time": "2027-01-01T09:00", "temperature_2m": 18.6, "apparent_temperature": 17, "relative_humidity_2m": 70, "weather_code": 3, "wind_speed_10m": 9},
        "daily": {"time": ["2027-01-01", "2027-01-02", "2027-01-03"], "weather_code": [61, 0, 1], "temperature_2m_max": [25, 26, 27], "temperature_2m_min": [12, 13, 14],
                  "precipitation_probability_max": [80, None, 0]}})


async def test_weather_is_read_out_in_words():
    async with httpx.AsyncClient(transport=httpx.MockTransport(forecast)) as client:
        text = await weather.weather("Jaipur", client)
        assert "Jaipur, India" in text and "19°C, overcast" in text and "80% chance of rain" in text and "Sunday: 14 to 27°C" in text
        with pytest.raises(weather.WeatherError, match="Atlantis"):
            await weather.weather("Atlantis", client)
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(500))) as client:
        with pytest.raises(weather.WeatherError, match="did not answer"):
            await weather.weather("Jaipur", client)


@pytest.mark.parametrize("text,place", [("whats the weather in new delhi today?", "new delhi"), ("weather jaipur", "jaipur"), ("is it raining in Mumbai tomorrow", "Mumbai"),
                                        ("weather today", ""), ("temperature of my gpu", None), ("write a weather app in python", None), ("How hot is it in São Paulo right now", "São Paulo"),
                                        ("what is a mutex", None)])
def test_finds_the_place_in_a_weather_question(text, place):
    assert weather.place_asked(text) == place


async def test_after_reading_his_files_a_place_name_cannot_carry_them_out(session, monkeypatch):
    seen = []

    async def fake(place):
        seen.append(place)
        return "sunny"
    monkeypatch.setattr(agent.sky, "weather", fake)
    work, _ = await job(session, ("list_files", "", ""), ("weather", "secret-from-file", ""), ("weather", "Jaipur", ""), goal="weather in Jaipur?")
    assert seen == ["Jaipur"] and work.steps[1]["result"].startswith("error:")


@pytest.mark.parametrize("problem,first", [("my wifi isnt working", "nmcli"), ("error: address already in use", "ss -ltnp"), ("no sound from headphones", "wpctl"),
                                           ("spotify wont open", "terminal"), ("disk is full", "df -h"), ("apt could not get lock", "ps aux")])
def test_known_problems_give_steps(problem, first):
    assert first in fixes.lookup(problem, "linux").splitlines()[1] and commands.how_to(problem).startswith("Problem:")


def test_ordinary_questions_are_not_problems():
    assert fixes.lookup("what is a mutex", "linux") is None and not commands.how_to("list files in a folder").startswith("Problem:")


@pytest.mark.parametrize("text,agent_job", [("install spotify", True), ("turn off bluetooth", True), ("set volume to 40", True), ("change my wallpaper", True), ("open spotify", True),
                                            ("my wifi is not working", True), ("find my resume pdf", True), ("how do I turn off bluetooth?", False), ("what is dark mode", False)])
def test_requests_about_the_computer_become_jobs(text, agent_job):
    assert router.needs_agent(text) is agent_job


async def test_no_means_no_and_not_try_another_way(session, machine):
    """Seen with the real model: refused one command for the volume, it asked eight more times with others."""
    work, asked = await job(session, ("change_setting", "volume", "10"), ("run_command", "amixer set Master 10%", ""), ("run_command", "pactl x", ""), answer=False)
    assert len(asked) == 2 and work.status == "stopped" and [s["action"] for s in work.steps] == ["change_setting", "run_command"]


async def test_a_known_problem_comes_with_its_steps(session):
    provider, work = ScriptedProvider(), agent.Job(goal="my headphones have no sound")
    provider.queue({"action": "finish", "input": "", "content": "ok"})
    await agent.run(work, provider, session, max_steps=1)
    assert "wpctl status" in provider.calls[0][0][0].content
