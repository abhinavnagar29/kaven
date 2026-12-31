"""Tools TRAVO writes for itself (ADR 043). When nothing it has can do a job, it builds what is missing.

A tool is one Python function, run(text) -> str, with at least one example that must come out right before
the tool is kept. It then stays, and is offered again when a later job looks like it.

An offline tool runs in the sandbox, so it needs no click: it can compute, and nothing else. A tool that needs
the internet cannot run there. He sees its whole code once and approves that exact code; if one character
changes, he is asked again. It is never used in a job that has read his private data.
"""
from __future__ import annotations

import ast
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path

from core import sandbox
from core.config import get_settings
from core.search import Index

NAME = re.compile(r"^[a-z][a-z0-9_]{2,39}$")
RUNNER = "\n\nif __name__ == '__main__':\n    import json as _j, sys as _s\n    print(run(_j.loads(open(_s.argv[1], encoding='utf-8').read())))\n"
OFFLINE_ONLY = re.compile(r"\b(requests|httpx|urllib|socket|http\.client|aiohttp|smtplib|ftplib)\b")


@dataclass
class Skill:
    name: str
    about: str
    code: str
    example: str
    expected: str
    online: bool = False
    approved: str = ""  # the hash of the code he approved
    used: int = 0

    @property
    def hash(self) -> str:
        return hashlib.sha256(self.code.encode()).hexdigest()


def _folder() -> Path:
    path = Path(get_settings().data_dir).resolve() / "skills"
    path.mkdir(parents=True, exist_ok=True)
    return path


def load() -> dict[str, Skill]:
    out = {}
    for path in sorted(_folder().glob("*.json")):
        try:
            skill = Skill(**json.loads(path.read_text(encoding="utf-8")))
            out[skill.name] = skill
        except (ValueError, TypeError):
            continue  # a damaged file is only a lost tool
    return out


def save(skill: Skill) -> None:
    part = _folder() / f"{skill.name}.part"
    part.write_text(json.dumps(asdict(skill), ensure_ascii=False, indent=1), encoding="utf-8")
    part.replace(_folder() / f"{skill.name}.json")


def parse(name: str, content: str) -> Skill:
    """content: the code, then lines "about:", "example:", "expected:" (and "online: yes"), in any order."""
    name = re.sub(r"\W+", "_", name.strip().lower()).strip("_")
    if not NAME.match(name):
        raise ValueError("input must be a short name for the tool, like roman_to_number")
    fields = {k.lower(): v.strip() for k, v in re.findall(r"^#?\s*(about|example|expected|online)\s*:\s*(.*)$", content, re.M | re.I)}
    code = re.sub(r"^#?\s*(about|example|expected|online)\s*:.*$\n?", "", content, flags=re.M | re.I)
    code = re.sub(r"^```\w*\s*$", "", code, flags=re.M).strip() + "\n"
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        raise ValueError(f"the code has a syntax error on line {exc.lineno}: {exc.msg}") from exc
    if not any(isinstance(n, ast.FunctionDef) and n.name == "run" and len(n.args.args) == 1 for n in tree.body):
        raise ValueError("the code must define run(text), taking one text and returning one text")
    if missing := [k for k in ("about", "example", "expected") if not fields.get(k)]:
        raise ValueError(f"after the code, add lines for: {', '.join(k + ':' for k in missing)}")
    online = fields.get("online", "").lower().startswith("y")
    if OFFLINE_ONLY.search(code) and not online:
        raise ValueError("this code uses the internet: add the line online: yes, and he will be asked to approve it")
    return Skill(name, fields["about"][:200], code, fields["example"], fields["expected"], online)


def _run(skill: Skill, text: str) -> tuple[bool, str]:
    with tempfile.TemporaryDirectory(prefix="travo-skill-") as folder:
        (Path(folder) / "tool.py").write_text(skill.code + RUNNER, encoding="utf-8")
        (Path(folder) / "input.json").write_text(json.dumps(text), encoding="utf-8")
        if not skill.online:
            result = sandbox.execute([sandbox.PYTHON, "tool.py", "input.json"], Path(folder), wall_s=60)
            return result.ok, result.output if result.ok else result.text()
        if skill.approved != skill.hash:
            raise ValueError("he has not approved this code")
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith("TRAVO_")}
        try:
            done = subprocess.run([sys.executable, "-I", "tool.py", "input.json"], cwd=folder, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace", timeout=60)
        except subprocess.TimeoutExpired:
            return False, "stopped after 60 seconds"
        return done.returncode == 0, (done.stdout if done.returncode == 0 else done.stdout + done.stderr).strip()[-4000:]


def build(skill: Skill) -> str:
    """Try the tool on its own example. Only a tool that gives the expected answer is kept."""
    ok, out = _run(skill, skill.example)
    if not ok:
        raise ValueError(f"the tool failed on its own example:\n{out[-1500:]}")
    if skill.expected.strip().lower() not in out.strip().lower():
        raise ValueError(f"for the example {skill.example!r} it gave {out[:300]!r}, but you expected {skill.expected!r}. Find out which of the two is wrong, then make the tool again")
    save(skill)
    return f"built and tested: {skill.name}. Now use it with use_tool"


def use(skill: Skill, text: str) -> str:
    ok, out = _run(skill, text)
    if not ok:
        raise ValueError(f"{skill.name} failed:\n{out[-1500:]}\nRepair it with make_tool, using the same name")
    skill.used += 1
    save(skill)
    return out or "(it returned nothing)"


def fitting(goal: str, limit: int = 6) -> str:
    """Tools built earlier that may help with this job."""
    have = list(load().values())
    found = [have[n] for n, _ in Index(f"{s.name.replace('_', ' ')} {s.about}" for s in have).search(goal, limit)]
    return "\n\nTools you built earlier that may fit:\n" + "\n".join(f"- {s.name}: {s.about}" for s in found) if found else ""
