"""The shell: PowerShell on Windows, bash on Linux (ADR 017, 033).

Two ways in, and nothing else may use them:
  run()    one command from the agent, which the owner approved on screen
  Shell    the Terminal in the Control Centre, where he types the commands himself. It streams output and
           remembers the folder between commands, as a terminal does.
"""
from __future__ import annotations

import asyncio
import os
import signal
import subprocess
from collections.abc import AsyncIterator
from pathlib import Path

MAX_COMMAND = 600  # short enough to read in full before approving
TIMEOUT_S = 90
WINDOWS = os.name == "nt"
SHELL = "PowerShell" if WINDOWS else "bash"
_COMMAND = ["powershell", "-NoProfile", "-NonInteractive", "-Command"] if WINDOWS else ["bash", "--noprofile", "--norc", "-c"]
_current: subprocess.Popen | None = None  # one job at a time, so at most one command


def validate(command: str) -> str:
    """Refuse what he could not review properly: empty, very long, or containing invisible characters."""
    command = command.strip()
    if not command:
        raise ValueError("the command is empty")
    if len(command) > MAX_COMMAND:
        raise ValueError(f"the command is longer than {MAX_COMMAND} characters: use a shorter one")
    if any(not c.isprintable() and c != "\n" for c in command):
        raise ValueError("the command contains hidden characters")
    return command


def _environment() -> dict[str, str]:
    return {k: v for k, v in os.environ.items() if not k.upper().startswith("TRAVO_")}


def _kill(pid: int) -> None:
    """The process and everything it started."""
    if WINDOWS:
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)], capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
        return
    try:
        os.killpg(pid, signal.SIGKILL)  # each command leads its own group
    except ProcessLookupError:
        pass


def stop_current() -> None:
    process = _current
    if process is not None and process.poll() is None:
        _kill(process.pid)


def run(command: str, cwd: Path) -> str:
    global _current
    _current = subprocess.Popen([*_COMMAND, validate(command)], cwd=cwd, env=_environment(), stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors="replace",
                                start_new_session=not WINDOWS, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    try:
        stdout, stderr = _current.communicate(timeout=TIMEOUT_S)
    except subprocess.TimeoutExpired:
        stop_current()
        _current.communicate()
        return f"stopped after {TIMEOUT_S} seconds; it may have partly run"
    output = "\n".join(part.strip() for part in (stdout, stderr) if part.strip())
    return f"exit code {_current.returncode}\n{output}"


async def _drain(process: asyncio.subprocess.Process) -> None:
    """wait() alone never returns while unread output fills the pipe."""
    while await process.stdout.read(65536):
        pass
    await process.wait()


class Shell:
    """After each command the shell reports, behind a marker, how it ended and which folder it is in now."""

    MARK = "\x1etravo\x1e"
    MAX_OUTPUT = 2_000_000  # a runaway "cat /dev/urandom" should not take the page down with it

    def __init__(self, cwd: Path | None = None) -> None:
        self.cwd = cwd or Path.home()
        self._process: asyncio.subprocess.Process | None = None
        self._stopped = False

    def busy(self) -> bool:
        return self._process is not None and self._process.returncode is None

    def _script(self, command: str) -> str:
        if WINDOWS:
            return (f"{command}\n$c = if ($LASTEXITCODE) {{ $LASTEXITCODE }} elseif ($?) {{ 0 }} else {{ 1 }}\n"
                    "$m = [char]30 + 'travo' + [char]30; [Console]::Out.Write(\"$m$c$m$((Get-Location).Path)\")")
        # EXIT runs even after "exit 3". Aliases are what make ls and grep feel like his own terminal.
        return ("trap 'printf \"\\036travo\\036%s\\036travo\\036%s\" \"$?\" \"$PWD\"' EXIT\nshopt -s expand_aliases\n"
                f"alias ls='ls --color=never -C' ll='ls -alF' la='ls -A'\n{command}\n")

    async def run(self, command: str) -> AsyncIterator[str]:
        """Output as it appears, then one line "[exit N]" if it failed."""
        if self.busy():
            raise ValueError("a command is still running: stop it first")
        if not command.strip():
            return
        if not self.cwd.is_dir():
            self.cwd = Path.home()
        self._process = await asyncio.create_subprocess_exec(
            *_COMMAND, self._script(command), cwd=self.cwd, env=_environment() | {"TERM": "dumb", "COLUMNS": "100", "PAGER": "cat", "GIT_PAGER": "cat"},
            stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
            start_new_session=not WINDOWS, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        process, held, sent, self._stopped = self._process, b"", 0, False
        mark = self.MARK.encode()
        try:
            while chunk := await process.stdout.read(4096):
                held += chunk
                if mark in held:
                    continue  # the report has begun: keep it to the end
                # hold back a marker cut in two, or a character cut in two
                keep = next((n for n in range(min(len(mark) - 1, len(held)), 0, -1) if held.endswith(mark[:n])), 0)
                out = held[:len(held) - keep]
                for back in range(1, 4):
                    if len(out) >= back and out[-back] >= 0xC0:
                        if back < (2 if out[-back] < 0xE0 else 3 if out[-back] < 0xF0 else 4):
                            out = out[:-back]
                        break
                held = held[len(out):]
                sent += len(out)
                if out:
                    yield out.decode(errors="replace")
                if sent > self.MAX_OUTPUT:
                    yield "\n[too much output: stopped]"
                    return
            await process.wait()
            text, _, report = held.decode(errors="replace").partition(self.MARK)
            code, _, folder = report.partition(self.MARK)
            if text:
                yield text
            if folder.strip():
                self.cwd = Path(folder.strip("\r\n"))
            code = int(code) if code.strip().lstrip("-").isdigit() else process.returncode
            if code:
                yield "\n[stopped]" if code == -9 or self._stopped else f"\n[exit {code}]"
        finally:
            self.stop()
            try:
                await asyncio.wait_for(_drain(process), 2)
            except TimeoutError:
                pass  # something it started has detached and still holds the pipe

    def stop(self) -> bool:
        if not self.busy():
            return False
        self._stopped = True
        _kill(self._process.pid)
        return True
