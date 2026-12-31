"""Run any project (ADR 037): work out from its own files and README how, then do it.

Reading is done by rules, not by the model: package.json, requirements.txt, Cargo.toml and the like say
exactly what to install and start, and the README's commands are quoted next to them for whatever the rules
miss. He sees every command once, before the first one runs. Servers keep running until he stops them.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import tempfile
import time
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from core import terminal

WINDOWS = os.name == "nt"
SKIP = {"node_modules", ".git", ".venv", "venv", "env", "dist", "build", "target", "__pycache__", "vendor", ".next", "tests", "test", "docs", "examples"}
INSTALL_SECONDS, START_SECONDS, QUIET_SECONDS = 1800, 45, 6
URL = re.compile(r"https?://(?:localhost|127\.0\.0\.1|0\.0\.0\.0|\[::1?\])(?::\d+)?[^\s'\"\x1b)]*")
COLOUR = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
USEFUL_HEADING = re.compile(r"install|setup|set up|start|run|usage|quick|require|prerequisite|getting|build|develop|how to|config|environment", re.IGNORECASE)


@dataclass
class Part:
    """One runnable piece: a project may have a backend and a frontend."""
    folder: Path
    kind: str
    install: list[str] = field(default_factory=list)
    start: str = ""
    test: str = ""
    needs: list[str] = field(default_factory=list)


def _read(path: Path, limit: int = 200_000) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")[:limit]
    except OSError:
        return ""


def _tool(name: str, wanted: str = "") -> str:
    if not (path := shutil.which(name)):
        return f"{name}{f' {wanted}' if wanted else ''}: NOT INSTALLED (use install_app)"
    done = subprocess.run([path, "version" if name == "go" else "--version"], capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=20)
    version = re.search(r"\d+(\.\d+)+", done.stdout + done.stderr)
    return f"{name}{f' {wanted}' if wanted else ''}: have {version[0] if version else 'it'}"


def _node(folder: Path) -> Part:
    try:
        package = json.loads(_read(folder / "package.json"))
    except ValueError:
        package = {}
    scripts = package.get("scripts", {})
    manager = "pnpm" if (folder / "pnpm-lock.yaml").exists() else "yarn" if (folder / "yarn.lock").exists() else "bun" if (folder / "bun.lockb").exists() else "npm"
    install = "npm ci" if manager == "npm" and (folder / "package-lock.json").exists() else f"{manager} install"
    script = next((s for s in ("dev", "start", "serve", "preview") if s in scripts), "")
    start = f"{manager} run {script}" if script else f"node {shlex.quote(package['main'])}" if (folder / str(package.get("main"))).is_file() else ""
    has_test = "test" in scripts and "no test specified" not in scripts["test"]
    part = Part(folder, "Node.js", [install], start, f"{manager} test" if has_test else "", [_tool("node", package.get("engines", {}).get("node", ""))])
    if manager != "npm":
        part.needs.append(_tool(manager))
    return part


def _python(folder: Path) -> Part:
    python, uv = (".venv\\Scripts\\python" if WINDOWS else ".venv/bin/python"), shutil.which("uv")
    make = "uv venv" if uv else "py -m venv .venv" if WINDOWS else "python3 -m venv .venv"
    pip = f"uv pip install --python {python}" if uv else f"{python} -m pip install"
    install, wanted = [] if (folder / ".venv").exists() else [make], ""
    if (folder / "pyproject.toml").exists():
        try:
            project = tomllib.loads(_read(folder / "pyproject.toml"))
        except tomllib.TOMLDecodeError:
            project = {}
        wanted = project.get("project", {}).get("requires-python", "")
        if uv and (folder / "uv.lock").exists():
            install = ["uv sync"]
        elif "build-system" in project:
            install.append(f"{pip} -e .")
        elif packages := project.get("project", {}).get("dependencies"):
            install.append(f"{pip} " + " ".join(f'"{p}"' for p in packages))
    for name in sorted(p.name for p in folder.glob("requirements*.txt") if "dev" not in p.name and "test" not in p.name)[:1]:
        install.append(f"{pip} -r {name}")

    start, sources = "", []
    for root, names, files in os.walk(folder):
        names[:] = sorted(n for n in names if n not in SKIP and not n.startswith("."))
        sources += [Path(root) / f for f in sorted(files) if f.endswith(".py") and not f.startswith("test")]
        if len(sources) > 300:
            break
    sources.sort(key=lambda p: (len(p.parts), p.stem not in ("main", "app", "server", "run", "manage"), p.name))
    for path in sources:
        text, name = _read(path, 60_000), path.relative_to(folder)
        module = ".".join(name.with_suffix("").parts)
        if path.name == "manage.py":
            start = f"{python} {name} runserver"
        elif app := re.search(r"^(\w+)\s*(?::[^=\n]+)?=\s*(?:fastapi\.)?FastAPI\(", text, re.M):
            start = f"{python} -m uvicorn {module}:{app[1]} --port 8010"
        elif re.search(r"^\s*(import streamlit|from streamlit)", text, re.M):
            start = f"{python} -m streamlit run {name} --server.headless true"
        elif app := re.search(r"^(\w+)\s*=\s*(?:flask\.)?Flask\(", text, re.M):
            start = f"{python} -m flask --app {module}:{app[1]} run --port 5010"
        if start:
            break
    if not start:
        main = next((p for p in sources if len(p.relative_to(folder).parts) <= 2 and (p.stem in ("main", "app", "run") or '__name__ == "__main__"' in _read(p, 60_000).replace("'", '"'))), None)
        start = f"{python} {shlex.quote(str(main.relative_to(folder)))}" if main else ""
    tests = "pytest" in _read(folder / "pyproject.toml") + _read(folder / "requirements.txt") or any(folder.glob("tests/test_*.py"))
    return Part(folder, "Python", install, start, f"{python} -m pytest -q" if tests else "", [_tool("py" if WINDOWS else "python3", wanted)])


def _make(folder: Path) -> Part:
    targets = re.findall(r"^([A-Za-z][\w-]*)\s*:(?!=)", _read(folder / "Makefile") or _read(folder / "makefile"), re.M)
    return Part(folder, f"Makefile with targets {', '.join(targets[:12]) or '(none)'}", ["make"] if targets else [], "make run" if "run" in targets else "",
                "make test" if "test" in targets else "", [_tool("make")])


def _cmake(folder: Path) -> Part:
    program = re.search(r"add_executable\(\s*([\w.-]+)", _read(folder / "CMakeLists.txt"))
    return Part(folder, "C or C++ with CMake", ["cmake -S . -B build -DCMAKE_BUILD_TYPE=Release", "cmake --build build -j4"],
                f"build{os.sep}{program[1]}" if program else "", "ctest --test-dir build" if "enable_testing" in _read(folder / "CMakeLists.txt") else "", [_tool("cmake")])


KINDS = [
    ("package.json", _node), ("pyproject.toml", _python), ("requirements.txt", _python), ("manage.py", _python),
    ("Cargo.toml", lambda f: Part(f, "Rust", ["cargo build --release"], "cargo run --release", "cargo test", [_tool("cargo")])),
    ("go.mod", lambda f: Part(f, "Go", ["go mod download"], "go run .", "go test ./...", [_tool("go", next(iter(re.findall(r"^go (\S+)", _read(f / "go.mod"), re.M)), ""))])),
    ("pom.xml", lambda f: Part(f, "Java with Maven", ["mvn -q package -DskipTests"], "mvn -q spring-boot:run" if "spring-boot" in _read(f / "pom.xml") else "", "mvn -q test", [_tool("mvn")])),
    ("gradlew", lambda f: Part(f, "Java with Gradle", ["./gradlew build -x test"], "./gradlew bootRun" if "springframework.boot" in _read(f / "build.gradle") + _read(f / "build.gradle.kts") else "./gradlew run", "./gradlew test", [_tool("java")])),
    ("CMakeLists.txt", _cmake), ("Makefile", _make), ("makefile", _make),
]
COMPOSE = ("docker-compose.yml", "docker-compose.yaml", "compose.yml", "compose.yaml")


def parts(folder: Path) -> list[Part]:
    """The top folder, or the folders just below it when the top one has nothing to run."""
    def here(place: Path) -> Part | None:
        for name, make in KINDS:
            if (place / name).is_file():
                return make(place)
        if any(place.glob("*.py")):
            return _python(place)
        if (place / "index.html").is_file():
            return Part(place, "a plain web page", [], f"{'py' if WINDOWS else 'python3'} -m http.server 8020", "", [])
        return None

    top = here(folder)
    if top and top.start:
        return [top]
    below = [p for d in sorted(folder.iterdir()) if d.is_dir() and d.name not in SKIP and not d.name.startswith(".") and (p := here(d)) and p.start]
    order = ("backend", "server", "api")
    below.sort(key=lambda p: not any(w in p.folder.name.lower() for w in order))
    if len(list(folder.iterdir())) == 1 and not below and (only := next(iter(folder.iterdir()))).is_dir():
        return parts(only)  # an unpacked "project-main/project-main"
    return below or ([top] if top else [])


def readme_commands(folder: Path) -> str:
    """The README's commands, with the heading each belongs to."""
    path = next((p for p in sorted(folder.iterdir()) if p.name.lower().startswith("readme") and p.is_file()), None)
    if not path:
        return ""
    heading, out, block = "", [], None
    for line in _read(path).splitlines():
        if line.lstrip().startswith("```"):
            if block is None:
                block = [] if not re.search(r"```\s*(json|mermaid|text|sql|html|css|diff)", line) else None
                skip = block is None
                if skip:
                    block = [None]
            else:
                if block and block[0] is not None and USEFUL_HEADING.search(heading):
                    out.append(f"[{heading}]\n" + "\n".join(block[:12]))
                block = None
        elif block is not None:
            block.append(line.strip())
        elif match := re.match(r"#+\s*(.+)", line):
            heading = match[1].strip(" #*`")
    return "\n".join(out)[:2500]


def settings_needed(folder: Path) -> str:
    example = next((folder / n for n in (".env.example", ".env.sample", ".env.template", "env.example") if (folder / n).is_file()), None)
    if not example or (folder / ".env").exists():
        return ""
    names = re.findall(r"^([A-Z][A-Z0-9_]*)=", _read(example), re.M)
    return f"needs a .env file: copy {example.name} to .env and fill in {', '.join(names[:15])}"


def inspect(folder: Path) -> str:
    if not folder.is_dir():
        raise ValueError(f"{folder} is not a folder")
    found, lines = parts(folder), []
    for p in found:
        name = "this folder" if p.folder == folder else str(p.folder.relative_to(folder))
        lines += [f"{name}: {p.kind}", f"  install: {' && '.join(p.install) or 'nothing'}", f"  start: {p.start or 'not clear: see the README'}"]
        lines += [f"  test: {p.test}"] if p.test else []
        lines += [f"  needs {n}" for n in p.needs] + ([f"  {s}"] if (s := settings_needed(p.folder)) else [])
    if compose := next((c for c in COMPOSE if (folder / c).is_file()), None):
        services = re.findall(r"^  ([\w-]+):\s*$", _read(folder / compose).split("services:")[-1].split("\nvolumes:")[0], re.M)
        lines.append(f"{compose}: docker compose up starts {', '.join(services) or 'its services'}. Needs {_tool('docker')}")
    if not lines:
        lines.append("no project file that I know. Files: " + ", ".join(sorted(p.name for p in folder.iterdir())[:40]))
    if commands := readme_commands(folder):
        lines.append(f"Its README says:\n{commands}")
    return "\n".join(lines)


# ---------- running ----------

@dataclass
class Running:
    name: str
    command: str
    folder: Path
    process: subprocess.Popen
    log: Path
    url: str = ""


_running: dict[str, Running] = {}


def _clean(text: str) -> str:
    return COLOUR.sub("", text).replace("\r\n", "\n").replace("\r", "\n")


def _tail(text: str, limit: int = 2500) -> str:
    text = _clean(text).strip()
    return text if len(text) <= limit else "[...]\n" + text[-limit:]


def _spawn(command: str, folder: Path, log) -> subprocess.Popen:
    env = {k: v for k, v in terminal._environment().items() if k not in ("VIRTUAL_ENV", "UV_PROJECT_ENVIRONMENT", "PYTHONDONTWRITEBYTECODE")}
    return subprocess.Popen([*terminal._COMMAND, command], cwd=folder, env=env | {"PYTHONUNBUFFERED": "1", "CI": "", "BROWSER": "none", "NO_COLOR": "1"},
                            stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, start_new_session=not WINDOWS,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def run(command: str, folder: Path, timeout: float = INSTALL_SECONDS) -> tuple[int, str]:
    """A command that ends by itself."""
    with tempfile.TemporaryFile("w+", encoding="utf-8", errors="replace") as log:
        process = _spawn(command, folder, log)
        try:
            code = process.wait(timeout)
        except subprocess.TimeoutExpired:
            terminal._kill(process.pid)
            process.wait()
            code = -1
        finally:
            if process.poll() is None:
                terminal._kill(process.pid)
        log.seek(0)
        text = _tail(log.read())
        return code, f"stopped after {timeout:.0f} seconds\n{text}" if code == -1 else text


def start(command: str, folder: Path) -> str:
    """A command that may go on for ever. Returns once it says where it is, ends, or has gone quiet."""
    name = folder.name
    if old := _running.get(name):
        if old.process.poll() is None:
            raise ValueError(f"{name} is already running{f' at {old.url}' if old.url else ''}. Use stop_project first")
    path = Path(tempfile.mkstemp(prefix=f"travo-{re.sub(r'[^A-Za-z0-9]', '-', name)}-", suffix=".log")[1])
    with path.open("w") as log:
        process = _spawn(command, folder, log)
    begun = changed = time.monotonic()
    size = 0
    while time.monotonic() - begun < START_SECONDS:
        time.sleep(0.2)
        text = _clean(path.read_text(encoding="utf-8", errors="replace"))
        if len(text) != size:
            size, changed = len(text), time.monotonic()
        url, code = URL.search(text), process.poll()
        if code is not None:
            path.unlink(missing_ok=True)
            return f"it ended with exit code {code}\n{_tail(text)}"
        if url or (size and time.monotonic() - changed > QUIET_SECONDS):
            time.sleep(1.0)  # some print an address and then fail because the port is taken
            if process.poll() is None:
                break
    text = _clean(path.read_text(encoding="utf-8", errors="replace"))
    if process.poll() is not None:
        path.unlink(missing_ok=True)
        return f"it ended with exit code {process.returncode}\n{_tail(text)}"
    address = match[0].replace("0.0.0.0", "localhost").rstrip(".,/") if (match := URL.search(text)) else ""
    _running[name] = Running(name, command, folder, process, path, address)
    return f"{name} is running{f' at {address}' if address else ''}. It keeps running until stop_project {name}.\n{_tail(text, 1200)}"


def stop(name: str) -> str:
    alive = {n: r for n, r in _running.items() if r.process.poll() is None}
    chosen = [n for n in alive if name.strip().lower() in ("", "all", n.lower(), str(alive[n].folder).lower())]
    if not chosen:
        raise ValueError(f"nothing called '{name}' is running. Running: {', '.join(alive) or 'nothing'}")
    for n in chosen:
        terminal._kill(alive[n].process.pid)
        alive[n].process.wait()
        _running.pop(n).log.unlink(missing_ok=True)
    return f"stopped {', '.join(chosen)}"


def stop_all() -> None:
    if any(r.process.poll() is None for r in _running.values()):
        stop("all")


@dataclass(frozen=True)
class Plan:
    description: str
    steps: list[tuple[Path, str, bool]]  # folder, command, keeps running

    def do(self) -> str:
        done = []
        for folder, command, stays in self.steps:
            if stays:
                result = start(command, folder)
                done.append(f"$ {command}\n{result}")
                if result.startswith("it ended with exit code") and not result.startswith("it ended with exit code 0"):
                    break
                continue
            code, text = run(command, folder)
            done.append(f"$ {command}\n" + ("ok" if code == 0 else f"FAILED with exit code {code}\n{text}"))
            if code:
                break
        return "\n\n".join(done)


def plan(folder: Path, commands: str = "") -> Plan:
    """commands: his or the model's own, one a line; the last may keep running. Empty: what the project's files say."""
    if not folder.is_dir():
        raise ValueError(f"{folder} is not a folder")
    lines = [re.sub(r"^\$\s*", "", x.strip()) for x in commands.splitlines() if x.strip() and not x.strip().startswith(("#", "```"))]
    if lines:
        if any(not c.isprintable() for x in lines for c in x) or sum(map(len, lines)) > 1500:
            raise ValueError("the commands are too long, or contain hidden characters")
        steps = [(folder, x, n == len(lines) - 1) for n, x in enumerate(lines)]
    else:
        found = [p for p in parts(folder) if p.start or p.install]
        if not found:
            raise ValueError("its files do not say how to run it. Read inspect_project and give the commands yourself, one a line")
        if missing := [n for p in found for n in p.needs if "NOT INSTALLED" in n]:
            raise ValueError(f"first install: {'; '.join(missing)}")
        steps = [(p.folder, c, False) for p in found for c in p.install] + [(p.folder, p.start, True) for p in found if p.start]
    shown = "\n".join(f"  {c}" + (f"   (in {f.relative_to(folder)})" if f != folder else "") for f, c, _ in steps)
    return Plan(f"Run the project in {folder}. It runs with your permissions, so only do this if you trust it:\n{shown}", steps)
