"""Coding tools for the agent (ADR 030): search, read, edit and run, on a copy of a project.

The agent never touches the real folder. It edits a copy and runs tests inside the sandbox, which has no
network and cannot see anything else, so nothing it does needs a click. What the owner approves is the
result: one diff, applied only if the real files have not changed in the meantime.
"""
from __future__ import annotations

import ast
import difflib
import hashlib
import re
import shlex
import shutil
from pathlib import Path

from core import sandbox

SKIP = {".git", "node_modules", ".venv", "venv", "__pycache__", ".pytest_cache", "dist", "build", ".next", ".idea"}
SECRET = re.compile(r"^\.env|\.(pem|key|p12|gguf)$|^id_(rsa|ed25519)", re.IGNORECASE)
MAX_FILE, MAX_TOTAL, MAX_FILES = 300_000, 20_000_000, 2000
SHOWN_LINES, MATCHES = 120, 30
RUN_SECONDS = 60

SCHEMA = {
    "type": "object",
    "properties": {
        "why": {"type": "string", "maxLength": 300},
        "action": {"type": "string", "enum": ["search", "read", "edit", "run", "finish"]},
        "input": {"type": "string"},
        "old": {"type": "string"},
        "new": {"type": "string"},
    },
    "required": ["why", "action", "input", "old", "new"],
}

INSTRUCTIONS = """You are TRAVO, fixing code on your own. You have a private copy of the project; nothing you do can harm
the real one. Reply with ONE JSON step.

- search: input = text or a regular expression. Shows matching lines as file:line.
- read: input = a file, or file:first-last for some lines.
- edit: input = a file, old = lines exactly as they are now (without line numbers), new = what replaces them.
  old must appear exactly once in the file: include a neighbouring line if it does not. Empty old creates a new file.
- run: input = a command such as "python3 -m unittest". It runs in the project folder, without network.
- finish: input = what was wrong and what you changed.
Leave unused fields empty. In why, say in one sentence what you expect to learn or change.

How to work: run the tests to see the failure, read the test and the code it points at, find the cause, make the
smallest edit that fixes it. After each edit your last command is run again and you see the result. Fix the cause for
every input, not only for the values in the test: special cases that copy the test are wrong. Change the code, not the
tests, unless asked to. Finish once the tests pass and you have thought about empty, repeated and unusual input.

Files in the project:
{files}"""


class Workspace:
    schema = SCHEMA

    def __init__(self, source: Path, copy: Path) -> None:
        self.source, self.root = source.resolve(), copy.resolve()
        self.original: dict[str, bytes] = {}
        self.edited = self.passed = False  # passed: the last command after the last edit succeeded
        self.check = ""  # the last command he ran, repeated by us after every edit
        self.failed: set[str] = set()  # versions of the project that did not pass it
        self._copy()

    @property
    def state(self) -> list[bool]:
        return [self.edited, self.passed]

    @state.setter
    def state(self, value: list[bool]) -> None:
        self.edited, self.passed = value

    def _copy(self) -> None:
        if not self.source.is_dir():
            raise ValueError(f"there is no folder {self.source}")
        total = 0
        for path in sorted(self.source.rglob("*")):
            name = path.relative_to(self.source)
            if SKIP & set(name.parts) or path.is_symlink() or not path.is_file() or SECRET.search(path.name):
                continue
            size = path.stat().st_size
            if size > MAX_FILE:
                continue
            total += size
            if total > MAX_TOTAL or len(self.original) >= MAX_FILES:
                raise ValueError("this project is too large for the agent: point it at a smaller folder")
            self.original[name.as_posix()] = data = path.read_bytes()
            (self.root / name).parent.mkdir(parents=True, exist_ok=True)
            (self.root / name).write_bytes(data)

    def instructions(self) -> str:
        names = list(self.original)
        shown = "\n".join(names[:80]) + (f"\n... and {len(names) - 80} more (use search)" if len(names) > 80 else "")
        return INSTRUCTIONS.replace("{files}", shown or "(empty)")

    def _path(self, name: str) -> Path:
        path = (self.root / name.strip().removeprefix("./").removeprefix("/work/")).resolve()
        if not path.is_relative_to(self.root) or path == self.root:
            raise ValueError(f"'{name}' is outside the project")
        return path

    def _files(self) -> list[Path]:
        return sorted(p for p in self.root.rglob("*") if p.is_file() and not SKIP & set(p.relative_to(self.root).parts))

    def search(self, query: str) -> str:
        if not query.strip():
            raise ValueError("say what to search for")
        try:
            pattern = re.compile(query)
        except re.error:
            pattern = re.compile(re.escape(query))
        found = []
        for path in self._files():
            text = path.read_text(encoding="utf-8", errors="replace")
            for n, line in enumerate(text.splitlines(), 1):
                if pattern.search(line[:1000]):
                    found.append(f"{path.relative_to(self.root).as_posix()}:{n}: {line.strip()[:160]}")
                    if len(found) == MATCHES:
                        return "\n".join(found) + "\n(more matches exist: be more specific)"
        return "\n".join(found) or "no matches"

    def read(self, where: str) -> str:
        match = re.fullmatch(r"(.+?):(\d+)(?:-(\d+))?", where.strip())
        name, first, last = (match[1], int(match[2]), int(match[3] or match[2])) if match else (where, 1, SHOWN_LINES)
        path = self._path(name)
        if not path.is_file():
            raise ValueError(f"there is no file '{name}'")
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        if match and not match[3]:
            first, last = max(1, first - 20), last + 20
        last = min(last, first + SHOWN_LINES - 1, len(lines))
        note = f"\n({len(lines)} lines in all: read {name}:{last + 1}-{last + SHOWN_LINES} for more)" if last < len(lines) else ""
        return "\n".join(f"{n:4} {lines[n - 1]}" for n in range(first, last + 1)) + note

    def edit(self, name: str, old: str, new: str) -> str:
        path = self._path(name)
        if not old:
            if path.exists():
                raise ValueError(f"'{name}' already exists: put the lines to replace in old")
            before, after, at = "", new if new.endswith("\n") else new + "\n", 0
        else:
            if not path.is_file():
                raise ValueError(f"there is no file '{name}'")
            before = path.read_text(encoding="utf-8")
            if old == new:
                raise ValueError("old and new are the same")
            if not before.count(old):
                raise ValueError(f"old was not found in {name}. Copy it exactly, spaces included, without line numbers." + self._nearest(before, old))
            if before.count(old) > 1:
                raise ValueError(f"old appears {before.count(old)} times in {name}: include a neighbouring line to make it unique")
            at = before[:before.index(old)].count("\n") + 1
            after = before.replace(old, new)
        if path.suffix == ".py":  # caught here, a broken edit costs one step instead of three
            try:
                ast.parse(after)
            except SyntaxError as exc:
                raise ValueError(f"not saved: that would be a syntax error on line {exc.lineno}: {exc.msg}") from exc
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(after, encoding="utf-8")
        self.edited, self.passed = True, False
        shown = f"saved {name}" + (f"\n{self.read(f'{name}:{max(1, at - 2)}-{at + new.count(chr(10)) + 3}')}" if old else "")
        if not self.check:
            return shown
        # Small models edit again and again without looking. So the result of an edit is what the test now says.
        if (version := self._version()) in self.failed:
            path.write_text(before, encoding="utf-8")
            raise ValueError("not saved: this is a version you already tried, and the test failed with it. The cause is somewhere "
                             "else: read the failing test and the code again, and change a different line.")
        result = self.run(self.check)
        if not self.passed:
            self.failed.add(version)
        return f"{shown}\n\nThen I ran: {self.check}\n{result}"

    @staticmethod
    def _nearest(text: str, old: str) -> str:
        lines, first = text.splitlines(), next((x for x in old.splitlines() if x.strip()), "")
        close = difflib.get_close_matches(first, lines, n=1, cutoff=0.6)
        return f" The closest line is: {close[0]!r}" if close else ""

    def run(self, command: str) -> str:
        if not command.strip():
            raise ValueError("say which command to run")
        try:
            shlex.split(command)
        except ValueError as exc:
            raise ValueError(f"that command does not parse: {exc}") from exc
        command = re.sub(r"^(python|pip)\b", r"\g<1>3", command.strip())
        result = sandbox.execute(["/bin/sh", "-c", command], self.root, wall_s=RUN_SECONDS, memory_mb=1024, pids=128)
        self.passed = result.ok
        if not result.ok and result.code == 127:
            return result.text()  # no such command: not worth repeating
        self.check = command
        if not result.ok:
            self.failed.add(self._version())
        return result.text()

    async def perform(self, step: dict) -> str:
        import asyncio
        action, arg = step["action"], step["input"]
        calls = {"search": lambda: self.search(arg), "read": lambda: self.read(arg),
                 "edit": lambda: self.edit(arg, step["old"], step["new"]), "run": lambda: self.run(arg)}
        if action not in calls:
            raise ValueError(f"unknown action '{action}'")
        return await asyncio.to_thread(calls[action])

    def _version(self) -> str:
        return hashlib.sha256(b"\0".join(n.encode() + b"\0" + d for n, d in sorted(self.changes().items()))).hexdigest()

    def objection(self) -> str | None:
        """Why the job cannot be finished yet, checked by code and not by asking the model."""
        if self.edited and not self.passed:
            return "You changed the code, but no command has succeeded since. Run the tests and read the result."
        return None

    def changes(self) -> dict[str, bytes]:
        now = {p.relative_to(self.root).as_posix(): p.read_bytes() for p in self._files()}
        return {name: data for name, data in now.items() if self.original.get(name) != data}

    def diff(self) -> str:
        parts = []
        for name, data in self.changes().items():
            old = self.original.get(name, b"").decode(errors="replace").splitlines(keepends=True)
            parts += difflib.unified_diff(old, data.decode(errors="replace").splitlines(keepends=True),
                                          f"a/{name}" if name in self.original else "/dev/null", f"b/{name}")
        return "".join(line if line.endswith("\n") else line + "\n" for line in parts)

    def apply(self) -> list[str]:
        """Copy the changed files into the real project. Refuses if any of them changed since the job began."""
        changed = self.changes()
        for name in changed:
            real = self.source / name
            if not real.resolve().is_relative_to(self.source):
                raise ValueError(f"{name} leads outside the project: nothing was applied")
            if (real.read_bytes() if real.is_file() else None) != self.original.get(name):
                raise ValueError(f"{name} changed since this job started: nothing was applied")
        for name, data in changed.items():
            (self.source / name).parent.mkdir(parents=True, exist_ok=True)
            (self.source / name).write_bytes(data)
        return list(changed)

    def discard(self) -> None:
        shutil.rmtree(self.root, ignore_errors=True)
