from pathlib import Path

import pytest

from core import sandbox

needs_cell = pytest.mark.skipif(not sandbox.isolated(), reason="cell cannot run here: see sandbox/README.md")


def test_validate_rejects_empty_code():
    with pytest.raises(ValueError):
        sandbox.validate("   ")


def test_validate_rejects_oversized_code():
    with pytest.raises(ValueError):
        sandbox.validate("x = 1\n" * (sandbox.MAX_CODE // 4))


@needs_cell
def test_runs_code_and_captures_output():
    out = sandbox.run("print('hello from sandbox')")
    assert "exit code 0" in out and "hello from sandbox" in out


@needs_cell
def test_captures_a_traceback_without_raising():
    out = sandbox.run("1 / 0")
    assert "exit code 1" in out and "ZeroDivisionError" in out


@needs_cell
def test_leaves_nothing_behind(tmp_path, monkeypatch):
    monkeypatch.setattr(sandbox.tempfile, "tempdir", str(tmp_path))
    assert "/work" in sandbox.run("import os; print(os.getcwd()); open('x', 'w').write('x')")
    assert not list(tmp_path.iterdir())


@needs_cell
def test_travo_secrets_are_not_visible_to_the_code(monkeypatch):
    monkeypatch.setenv("TRAVO_DEEPSEEK_API_KEY", "super-secret")
    out = sandbox.run("import os; print('DEEPSEEK' in str(os.environ))")
    assert "False" in out


@needs_cell
def test_a_hanging_script_is_stopped(tmp_path):
    result = sandbox.execute([sandbox.PYTHON, "-c", "import time; time.sleep(30)"], tmp_path, wall_s=0.5)
    assert result.reason == "timeout" and "ran out of time" in result.text()


def test_code_does_not_run_when_it_cannot_be_isolated(tmp_path, monkeypatch):
    marker = tmp_path / "ran"
    broken = tmp_path / "cell"
    broken.write_text("#!/bin/sh\necho no namespaces here\nexit 125\n")
    broken.chmod(0o755)
    for path in (str(broken), None):
        monkeypatch.setattr(sandbox, "cell_path", lambda path=path: path)
        with pytest.raises(sandbox.SandboxUnavailable):
            sandbox.run(f"open({str(marker)!r}, 'w')")
    assert not marker.exists()


@pytest.fixture
def switched_off(tmp_path, monkeypatch):
    """A laptop where the sandbox is off until pkexec has run; how pkexec ends is up to the test."""
    from types import SimpleNamespace
    state = SimpleNamespace(on=False, code=0, calls=[])
    built = tmp_path / ".local/share/travo/bin/cell"
    built.parent.mkdir(parents=True)
    built.write_text("")

    def fake_run(argv, **kw):
        state.calls.append(argv)
        if isinstance(state.code, Exception):
            raise state.code
        state.on = state.code == 0
        return SimpleNamespace(returncode=state.code, stdout="", stderr="")
    monkeypatch.setattr(sandbox.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(sandbox, "isolated", lambda: state.on)
    monkeypatch.setattr(sandbox.subprocess, "run", fake_run)
    monkeypatch.setattr(sandbox.sys, "platform", "linux")
    return state


def test_turning_it_on_asks_once_and_only_when_off(switched_off):
    assert "is on" in sandbox.turn_on() and "already on" in sandbox.turn_on()
    (argv,) = switched_off.calls
    assert argv[:2] == ["pkexec", "/bin/sh"] and argv[2].endswith("sandbox/install-apparmor.sh") and argv[3].endswith("bin/cell")


def test_a_closed_password_window_leaves_it_off_and_can_be_tried_again(switched_off):
    for how, says in ((126, "closed"), (127, "closed"), (FileNotFoundError(), "sudo"), (sandbox.subprocess.TimeoutExpired("pkexec", 1), "nobody"), (1, "does not work")):
        switched_off.code = how
        with pytest.raises(sandbox.SandboxUnavailable, match=says):
            sandbox.turn_on()
    switched_off.code = 0
    assert "is on" in sandbox.turn_on()


def test_a_second_window_is_not_opened(switched_off):
    with sandbox._turning_on, pytest.raises(sandbox.SandboxUnavailable, match="already open"):
        sandbox.turn_on()
    assert not switched_off.calls


def test_a_no_is_asked_again_but_a_yes_is_remembered(monkeypatch, tmp_path):
    cell = tmp_path / "cell"
    cell.write_text("#!/bin/sh\nexit 125\n")
    cell.chmod(0o755)
    monkeypatch.setattr(sandbox, "_works", False)
    monkeypatch.setattr(sandbox, "cell_path", lambda: str(cell))
    assert not sandbox.isolated()
    cell.write_text("#!/bin/sh\nexit 0\n")
    assert sandbox.isolated()
