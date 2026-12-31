"""TRAVO on Windows and on Linux: what it knows about each, and the terminal."""
import asyncio
import sys
import time

import pytest

from core import agent, sandbox, system, terminal
from core.terminal import Shell
from tests.conftest import ScriptedProvider

on_linux = pytest.mark.skipif(sys.platform != "linux", reason="bash")


def pretend_windows(monkeypatch, version="10.0.26300"):
    monkeypatch.setattr(system.platform, "version", lambda: version)
    monkeypatch.setattr(system.platform, "release", lambda: "10")
    return system._windows()


def test_windows_is_described_as_windows(monkeypatch):
    here = pretend_windows(monkeypatch)
    assert (here.name, here.shell, here.family) == ("Windows 11", "PowerShell", "windows")
    assert "winget" in here.facts() and "apt" not in here.facts()
    assert pretend_windows(monkeypatch, "10.0.19045").name == "Windows 10"


def test_ubuntu_is_described_as_ubuntu(monkeypatch):
    monkeypatch.setattr(system.platform, "freedesktop_os_release", lambda: {"NAME": "Ubuntu", "PRETTY_NAME": "Ubuntu 24.04 LTS"})
    monkeypatch.setattr(system.shutil, "which", lambda n: "/usr/bin/" + n if n in ("apt", "snap") else None)
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "ubuntu:GNOME")
    monkeypatch.setenv("XDG_SESSION_TYPE", "x11")
    here = system._linux()
    assert here.name == "Ubuntu 24.04 LTS, GNOME on X11" and here.shell == "bash"
    assert "sudo apt install" in here.facts() and "winget" not in here.facts()


async def test_the_agent_is_told_which_system_it_is_on(session, monkeypatch):
    for here, word, wrong in ((pretend_windows(monkeypatch), "Windows 11", "xdg-open"), (system.current(), system.current().name, "winget")):
        monkeypatch.setattr(system, "current", lambda here=here: here)
        provider = ScriptedProvider(['{"action": "finish", "input": "", "content": "ok"}'])
        await agent.run(agent.Job(goal="x"), provider, session)
        prompt = provider.calls[0][0][0].content
        assert word in prompt and wrong not in prompt


async def test_on_windows_code_waits_for_a_click_and_says_it_is_not_isolated(session, monkeypatch):
    here = pretend_windows(monkeypatch)
    monkeypatch.setattr(system, "current", lambda: here)
    monkeypatch.setattr(sandbox, "run_unisolated", lambda code: f"exit code 0\nran {code}")
    asked = []
    for allowed in (True, False):
        async def approve(step, allowed=allowed):
            asked.append(step)
            return allowed
        provider = ScriptedProvider()
        for s in ("run_code", "finish", "finish"):
            provider.queue({"action": s, "input": "", "content": "print(1)"})
        job = await agent.run(agent.Job(goal="x"), provider, session, approve=approve)
        assert job.steps[0]["result"].startswith("exit code 0" if allowed else "refused:")
    assert len(asked) == 2


@on_linux
def test_the_unisolated_way_does_not_exist_on_linux():
    with pytest.raises(sandbox.SandboxUnavailable):
        sandbox.run_unisolated("print(1)")


async def out(shell, command):
    return "".join([x async for x in shell.run(command)])


@on_linux
async def test_terminal_remembers_its_folder_and_reports_failures(tmp_path):
    shell = Shell(tmp_path)
    (tmp_path / "a b").mkdir()
    assert await out(shell, "cd 'a b' && pwd") == f"{tmp_path}/a b\n" and shell.cwd == tmp_path / "a b"
    assert await out(shell, "echo hi | tr h H; false") == "Hi\n\n[exit 1]"
    assert await out(shell, "cd ..; exit 3") == "\n[exit 3]" and shell.cwd == tmp_path
    assert "not found" in await out(shell, "nosuchcommand") and "syntax error" in await out(shell, "if then")
    assert await out(shell, "for i in 1 2; do\necho $i\ndone") == "1\n2\n"
    (tmp_path / "a b").rmdir()
    shell.cwd = tmp_path / "a b"
    assert await out(shell, "echo still works") == "still works\n"


@on_linux
async def test_terminal_streams_and_can_be_stopped(tmp_path):
    shell, start, seen = Shell(tmp_path), time.time(), []
    async for piece in shell.run("echo first; sleep 30 | cat; echo never"):
        seen.append(piece)
        if len(seen) > 1:
            break
        with pytest.raises(ValueError, match="still running"):
            await anext(shell.run("echo two"))
        assert shell.stop()
    assert time.time() - start < 5 and seen == ["first\n", "\n[stopped]"]
    assert await out(shell, "echo next") == "next\n"


@on_linux
async def test_terminal_output_arrives_whole(tmp_path):
    shell = Shell(tmp_path)
    assert await out(shell, "for i in $(seq 3000); do printf 'नमस्ते😀'; done") == "नमस्ते😀" * 3000
    assert await out(shell, r"printf '\036tra'; sleep .1; printf 'vel'") == "\x1etravel"
    assert "too much output" in await out(shell, "yes")


@on_linux
async def test_terminal_hides_travos_own_secrets(tmp_path, monkeypatch):
    monkeypatch.setenv("TRAVO_DEEPSEEK_API_KEY", "sk-secret")
    assert "sk-secret" not in await out(Shell(tmp_path), "env")


@on_linux
async def test_leaving_the_page_ends_the_command(tmp_path):
    shell = Shell(tmp_path)
    stream = shell.run("echo x; sleep 30")
    await anext(stream)
    await stream.aclose()
    await asyncio.sleep(0.1)
    assert not shell.busy()
