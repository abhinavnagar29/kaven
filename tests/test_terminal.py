import pytest

from core import agent, terminal
from core.config import get_settings
from tests.conftest import ScriptedProvider


@pytest.fixture(autouse=True)
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("TRAVO_DATA_DIR", str(tmp_path))
    get_settings.cache_clear()
    yield tmp_path
    get_settings.cache_clear()


async def run(session, monkeypatch, command, approve):
    ran = []
    monkeypatch.setattr(terminal, "run", lambda c, cwd: ran.append(c) or "exit code 0\nhi")
    provider = ScriptedProvider()
    provider.queue({"action": "run_command", "input": command, "content": ""})
    for _ in range(2):
        provider.queue({"action": "finish", "input": "", "content": "ok"})
    job = await agent.run(agent.Job(goal="x"), provider, session, approve=approve)
    return job, ran


async def test_runs_only_after_approval_and_shows_the_exact_command(session, monkeypatch):
    async def yes(step):
        return True

    job, ran = await run(session, monkeypatch, "Get-Date", yes)
    assert ran == ["Get-Date"] and job.pending is None and "hi" in job.steps[0]["result"]


async def test_denied_or_unattended_commands_do_not_run(session, monkeypatch):
    async def no(step):
        return False

    for approve in (no, None):
        job, ran = await run(session, monkeypatch, "Remove-Item x", approve)
        assert ran == [] and job.steps[0]["result"].startswith("refused:" if approve else "error:")


@pytest.mark.parametrize("command", ["", "x" * 601, "dir \u202e txt", "a\rb"])
def test_refuses_commands_that_cannot_be_reviewed(command):
    with pytest.raises(ValueError):
        terminal.validate(command)


def test_travo_secrets_are_not_passed_to_commands(monkeypatch, tmp_path):
    seen = {}
    monkeypatch.setenv("TRAVO_DEEPSEEK_API_KEY", "secret")
    class Fake:
        returncode = 0

        def __init__(self, command, **kw):
            seen.update(kw)

        def communicate(self, timeout=None):
            return "", ""

    monkeypatch.setattr(terminal.subprocess, "Popen", Fake)
    terminal.run("Get-Date", tmp_path)
    assert not any(k.startswith("TRAVO_") for k in seen["env"])


def test_stop_kills_a_running_command(tmp_path):
    import threading
    import time

    threading.Timer(1, terminal.stop_current).start()
    started = time.time()
    terminal.run("Start-Sleep -Seconds 60" if terminal.SHELL == "PowerShell" else "sleep 60 | cat", tmp_path)
    assert time.time() - started < 30
