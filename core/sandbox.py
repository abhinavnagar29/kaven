"""Run Python the agent wrote, isolated by sandbox/cell.c (ADR 029, replacing ADR 023).

The code gets a private copy of one folder, no network, no view of the owner's files or processes, and hard
limits on time, memory, processes and output. On Linux, code that cannot be isolated does not run. Windows
has no cell; there the agent must get the owner's click for each program first (run_unisolated).
"""
from __future__ import annotations

import ast
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path

MAX_CODE = 20_000  # characters; short enough to read in full before approving
PYTHON = "/usr/bin/python3"
FOLDER = Path(__file__).resolve().parent.parent / "sandbox"
ASK = ("Turn on the sandbox, so that I can run code safely: without network, and without seeing your files.\n"
       "Ubuntu will ask for your password in a window on the laptop. You need to do this only once.")
SETUP_FAILED = 125
REASONS = {
    "timeout": "stopped: it ran out of time",
    "memory": "stopped: it used too much memory",
    "output": "stopped: it printed far too much",
    "blocked": "stopped: it used a system call the sandbox never allows",
}


class SandboxUnavailable(ValueError):
    """The code was not run, because it could not be isolated."""


@dataclass(frozen=True)
class Result:
    code: int
    reason: str  # exited | signal | timeout | memory | output | blocked
    output: str
    wall_ms: int
    peak_kb: int

    @property
    def ok(self) -> bool:
        return self.reason == "exited" and self.code == 0

    def text(self) -> str:
        hint = ""
        if self.code and "Operation not permitted" in self.output:
            hint = "\n(the sandbox has no network and allows no system changes)"
        return f"{REASONS.get(self.reason, f'exit code {self.code}')}\n{self.output}{hint}".strip()


def cell_path() -> str | None:
    """The installed copy first: only root can replace it, and Ubuntu's AppArmor rule names it."""
    places = [os.environ.get("TRAVO_CELL"), "/usr/local/bin/cell", str(Path.home() / ".local/share/travo/bin/cell")]
    return next((p for p in places if p and os.access(p, os.X_OK)), None)


_works = False
_turning_on = threading.Lock()


def isolated() -> bool:
    """Can cell really isolate a program on this machine, right now? A yes is remembered; a no is asked again,
    because he may have turned it on meanwhile."""
    global _works
    if not _works and (path := cell_path()):
        with tempfile.TemporaryDirectory() as folder:
            _works = subprocess.run([path, "--work", folder, "--", "/usr/bin/true"], capture_output=True).returncode == 0
    return _works


def turn_on() -> str:
    """Install cell and its AppArmor rule. Ubuntu asks for his password in its own window; TRAVO never sees it.
    It stays on after that, also after a restart of the laptop."""
    if sys.platform != "linux":
        raise SandboxUnavailable("the sandbox needs Linux")
    if isolated():
        return "The sandbox is already on."
    if not _turning_on.acquire(blocking=False):
        raise SandboxUnavailable("the password window is already open on the laptop")
    try:
        built = Path.home() / ".local/share/travo/bin/cell"
        if not built.is_file():
            made = subprocess.run(["make", "-s", "-C", str(FOLDER), f"BUILD={built.parent}"], capture_output=True, text=True, timeout=120)
            if made.returncode:
                raise SandboxUnavailable(f"the sandbox could not be built: {made.stderr.strip()[-300:]}")
        try:
            done = subprocess.run(["pkexec", "/bin/sh", str(FOLDER / "install-apparmor.sh"), str(built)], stdin=subprocess.DEVNULL,
                                  capture_output=True, text=True, timeout=180)
        except FileNotFoundError as exc:
            raise SandboxUnavailable("there is no password window here. In a terminal: sudo sandbox/install-apparmor.sh") from exc
        except subprocess.TimeoutExpired as exc:
            raise SandboxUnavailable("nobody typed the password, so the sandbox is still off") from exc
        if done.returncode in (126, 127):
            raise SandboxUnavailable("the password window was closed or could not open, so the sandbox is still off")
        if done.returncode or not isolated():
            raise SandboxUnavailable(f"it was installed, but does not work yet: {(done.stderr or done.stdout).strip()[-300:]}")
        return "The sandbox is on. It stays on, also after a restart."
    finally:
        _turning_on.release()


def execute(argv: list[str], work: Path, *, keep: bool = False, wall_s: float = 30, memory_mb: int = 512,
            pids: int = 64, output_kb: int = 64, file_mb: int = 64, ro: tuple[str, ...] = ()) -> Result:
    if not (path := cell_path()):
        raise SandboxUnavailable("the sandbox is not built: run make in sandbox/")
    with tempfile.NamedTemporaryFile(suffix=".json") as report:
        options = {"--wall-ms": int(wall_s * 1000), "--memory-mb": memory_mb, "--pids": pids, "--output-kb": output_kb,
                   "--file-mb": file_mb, "--report": report.name}
        command = [path, "--work", str(work), *[str(x) for pair in options.items() for x in pair],
                   *(["--keep"] if keep else []), *[x for p in ro for x in ("--ro", p)], "--", *argv]
        done = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              text=True, errors="replace", timeout=wall_s + 15)
        try:
            info = json.loads(Path(report.name).read_text())
        except ValueError:
            info = {"reason": "setup-failed"}
    if info["reason"] == "setup-failed":
        raise SandboxUnavailable(done.stdout.strip() or "the sandbox could not start")
    return Result(done.returncode, info["reason"], done.stdout.strip(), info["wall_ms"], info["peak_kb"])


def validate(code: str) -> str:
    code = code.strip("\n")
    if not code.strip():
        raise ValueError("the code is empty")
    if len(code) > MAX_CODE:
        raise ValueError(f"the code is longer than {MAX_CODE} characters: shorten it")
    return code


def show_last(code: str) -> str:
    """Print the value of a final bare expression, as Python's own prompt would. Models forget to."""
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return code  # Python will explain it better
    if tree.body and isinstance(last := tree.body[-1], ast.Expr) and not (
            isinstance(last.value, ast.Call) and getattr(last.value.func, "id", "") == "print"):
        lines = code.encode().splitlines(keepends=True)  # ast counts columns in bytes
        head = b"".join(lines[: last.lineno - 1]) + lines[last.lineno - 1][: last.col_offset]
        body = ast.get_source_segment(code, last.value)
        return f"{head.decode()}__last = ({body}\n)\nif __last is not None: print(__last)"
    return code


def run(code: str, files: Path | None = None) -> str:
    """files: a folder whose files the code gets copies of. It cannot send them anywhere, or change the originals."""
    code = show_last(validate(code))
    folder = Path(tempfile.mkdtemp(prefix="travo-sandbox-"))
    try:
        for path in files.iterdir() if files and files.is_dir() else ():
            if path.is_file() and not path.is_symlink() and path.stat().st_size < 10_000_000:
                shutil.copyfile(path, folder / path.name)
        (folder / "main.py").write_text(code, encoding="utf-8")
        return execute([PYTHON, "-I", "main.py"], folder).text()
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def run_unisolated(code: str) -> str:
    """Windows only, and only after a click: a throwaway folder and a time limit, but his full permissions."""
    if sys.platform == "linux":
        raise SandboxUnavailable("on Linux code runs in the sandbox or not at all")
    folder = Path(tempfile.mkdtemp(prefix="travo-code-"))
    try:
        (folder / "main.py").write_text(validate(code), encoding="utf-8")
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith("TRAVO_")}
        try:
            done = subprocess.run([sys.executable, "-I", "main.py"], cwd=folder, env=env, stdin=subprocess.DEVNULL, capture_output=True,
                                  text=True, errors="replace", timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except subprocess.TimeoutExpired:
            return "stopped after 30 seconds (it may have partly run)"
        return f"exit code {done.returncode}\n" + "\n".join(p.strip() for p in (done.stdout, done.stderr) if p.strip())
    finally:
        shutil.rmtree(folder, ignore_errors=True)
