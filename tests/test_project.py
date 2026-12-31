"""Understanding, running and explaining projects, on small ones made here."""
import json
import socket
import sys
import time
import urllib.request

import pytest

from brain import router
from core import agent, explain, project
from core.trace import Replay, Trace
from tests.conftest import ScriptedProvider

on_linux = pytest.mark.skipif(sys.platform != "linux", reason="bash")


def make(folder, files):
    for name, text in files.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(text)
    return folder


@pytest.mark.parametrize("files,kind,install,start", [
    ({"package.json": json.dumps({"scripts": {"dev": "vite", "start": "x"}}), "package-lock.json": "{}"}, "Node.js", "npm ci", "npm run dev"),
    ({"package.json": json.dumps({"scripts": {"start": "x"}}), "yarn.lock": ""}, "Node.js", "yarn install", "yarn run start"),
    ({"requirements.txt": "fastapi", "app/main.py": "from fastapi import FastAPI\napi: FastAPI = FastAPI(title='x')"}, "Python", "-r requirements.txt", "-m uvicorn app.main:api"),
    ({"requirements.txt": "flask", "web.py": "app = Flask(__name__)"}, "Python", "requirements.txt", "flask --app web:app run"),
    ({"requirements.txt": "x", "ui.py": "import streamlit as st"}, "Python", "requirements.txt", "streamlit run ui.py"),
    ({"manage.py": "x"}, "Python", "venv", "manage.py runserver"),
    ({"solve.py": "if __name__ == '__main__': pass"}, "Python", "venv", "python solve.py"),
    ({"CMakeLists.txt": "add_executable(server a.cpp)"}, "CMake", "cmake --build build", "build/server"),
    ({"Cargo.toml": ""}, "Rust", "cargo build", "cargo run"), ({"index.html": ""}, "web page", "nothing", "http.server"),
    ({"thing-main/go.mod": "go 1.22"}, "Go", "go mod download", "go run .")])
def test_works_out_how_to_run_common_projects(tmp_path, monkeypatch, files, kind, install, start):
    monkeypatch.setattr(project, "WINDOWS", False)
    text = project.inspect(make(tmp_path, files))
    assert kind in text and install in text.split("install: ")[1].splitlines()[0] and start in text.split("start: ")[1].splitlines()[0]


def test_finds_both_halves_of_a_web_app_backend_first(tmp_path):
    make(tmp_path, {"README.md": "# App", "frontend/package.json": '{"scripts": {"dev": "vite"}}', "backend/requirements.txt": "", "backend/main.py": "app = FastAPI()",
                    "backend/.env.example": "DB_URL=\nSECRET=x\n"})
    text = project.inspect(tmp_path)
    assert text.index("backend: Python") < text.index("frontend: Node.js") and "fill in DB_URL, SECRET" in text


def test_reads_the_commands_in_the_readme_that_are_about_running(tmp_path):
    make(tmp_path, {"README.md": "# X\n## Results\n```\nnot this\n```\n## Quick start\n```bash\nmake world\n./x --go\n```\n```json\n{\"no\": 1}\n```\n"})
    assert project.readme_commands(tmp_path) == "[Quick start]\nmake world\n./x --go"


def free_port():
    with socket.create_server(("127.0.0.1", 0)) as s:
        return s.getsockname()[1]


@on_linux
def test_starts_a_server_finds_its_address_and_stops_it_with_its_children(tmp_path):
    port = free_port()
    folder = make(tmp_path / "site", {"index.html": "hello"})
    plan = project.plan(folder, f"$ echo installing\necho 'listening on http://0.0.0.0:{port}/' && python3 -m http.server {port} | cat")
    assert "only do this if you trust it" in plan.description and f"http.server {port}" in plan.description
    try:
        text = plan.do()
        assert f"site is running at http://localhost:{port}" in text and "$ echo installing\nok" in text
        assert urllib.request.urlopen(f"http://localhost:{port}").read() == b"hello"
        with pytest.raises(ValueError, match="already running"):
            project.start("sleep 1", folder)
    finally:
        project.stop("site")
    time.sleep(0.2)
    with pytest.raises(OSError):
        urllib.request.urlopen(f"http://localhost:{port}")
    with pytest.raises(ValueError, match="nothing called"):
        project.stop("site")


@on_linux
def test_a_failing_step_stops_the_plan_and_shows_the_error(tmp_path):
    text = project.plan(tmp_path, "echo one\npython3 -c \"import nosuchmodule\"\ntouch reached").do()
    assert "FAILED with exit code 1" in text and "No module named 'nosuchmodule'" in text and not (tmp_path / "reached").exists()
    assert project.plan(tmp_path, "echo hi; exit 3").do().endswith("it ended with exit code 3\nhi")


@on_linux
def test_a_command_that_never_ends_is_stopped(tmp_path):
    code, text = project.run("echo a; sleep 60 | cat", tmp_path, timeout=0.5)
    assert code == -1 and "stopped after" in text and "a" in text


def test_says_what_is_missing_before_running_anything(tmp_path, monkeypatch):
    monkeypatch.setattr(project.shutil, "which", lambda name: None)
    with pytest.raises(ValueError, match="first install: cargo: NOT INSTALLED"):
        project.plan(make(tmp_path, {"Cargo.toml": ""}))


# ---------- explaining ----------

CODE = {"app.py": "from store import save\n\n\ndef main():\n    save('a', 1)\n\n\nif __name__ == '__main__':\n    main()\n",
        "store.py": "import json\n\nROWS = {}\n\n\n@staticmethod\ndef save(key, value):\n    ROWS[key] = value\n\n\nclass Queue:\n    def push(self, x):\n        return x\n",
        "src/ring.cpp": "#include <x>\n\nstruct Ring {\n  int n;\n};\n\nint Ring::push(int v) {\n  return v;\n}\n", ".env": "KEY=secret", "tests/test_store.py": "def test_push_queue():\n    push queue push\n"}


def test_cuts_code_into_functions_with_true_line_numbers(tmp_path):
    folder = make(tmp_path, CODE)
    for path in explain.sources(folder):
        text = path.read_text()
        parts = explain.pieces(path.name, text)
        lines = text.splitlines()
        assert all(p.text == "\n".join(lines[p.first - 1:p.last]) for p in parts)
        covered = [n for p in parts for n in range(p.first, p.last + 1)]
        assert len(covered) == len(set(covered)) and all(n in covered for n, x in enumerate(lines, 1) if x.strip())
    assert [p.name for p in explain.pieces("store.py", CODE["store.py"])] == ["", "save", "class Queue"]
    assert {"Ring", "Ring::push"} <= {p.name for p in explain.pieces("ring.cpp", CODE["src/ring.cpp"])}
    assert ".env" not in str(explain.sources(folder))


def test_a_question_finds_the_code_not_the_test_that_mentions_it(tmp_path, monkeypatch):
    folder = make(tmp_path, CODE)
    found = [x for f in explain.sources(folder) for x in explain.pieces(f.relative_to(folder).as_posix(), f.read_text())]
    monkeypatch.setattr(explain, "SHOWN", 90)
    assert explain.choose(found, "how does the queue push", "")[0].file == "store.py"


async def test_line_references_it_was_not_shown_are_removed(tmp_path):
    folder = make(tmp_path, CODE)
    provider = ScriptedProvider(["It starts at app.py:4 and saves at store.py:7-8. See also app.py:99, store.py:7–88, ghost.py:3 and src/ring.cpp:3-9."])
    answer = await explain.explain(provider, folder)
    assert answer == "It starts at app.py:4 and saves at store.py:7-8. See also app.py, store.py, ghost.py and src/ring.cpp:3-9."
    prompt = provider.calls[0][0][1].content
    assert "store.py: save, class Queue" in prompt and "   4 def main():" in prompt and "secret" not in prompt


async def test_the_agent_explains_and_the_run_can_be_replayed(tmp_path, session):
    folder = make(tmp_path / "p", CODE)
    provider = ScriptedProvider()
    for s in ({"action": "explain_code", "input": str(folder), "content": ""}, "It saves. app.py:4", {"action": "finish", "input": "", "content": "done"}, {"action": "finish", "input": "", "content": "done"}):
        provider.queue(s)
    job = await agent.run(agent.Job(goal="explain"), provider, session)
    assert job.steps[0]["result"] == "It saves. app.py:4" and job.result == "done"
    assert sum(e["kind"] == "tool" for e in Trace.read(agent.trace_path(job.id))) == 1 and Replay


@pytest.mark.parametrize("text,job", [("explain my syncpad code", True), ("explain crdt.cpp", True), ("explain recursion", False), ("run my netsim project", True), ("what is a project", False)])
def test_requests_about_projects_become_jobs(text, job):
    assert router.needs_agent(text) is job
