"""Evaluate the agent, replay old runs, and compare two sets of results (ADR 031).

    python -m evals.agent.run check                     prove the tasks are fair (no model needed)
    python -m evals.agent.run run --label 4b            run all 38 tasks with the model from the settings
    python -m evals.agent.run compare 4b 2b             what improved, what broke, and could it be luck?
    python -m evals.agent.run replay recorded           rerun recordings without a model: did the loop change?

Coding tasks are graded by hidden tests, everyday ones by a rule for each. No model judges another.
"""
from __future__ import annotations

import argparse
import asyncio
import gzip
import json
import os
import shutil
import sys
import tempfile
import time
from datetime import date, datetime
from math import comb
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from brain.providers import ModelProvider, local_provider
from core import agent, sandbox
from core.config import get_settings
from core.trace import Replay, Trace, summary
from evals.agent import code_tasks, everyday_tasks, fresh_tasks
from evals.run import seed_db
from memory.schema.models import Base

RESULTS = Path(__file__).parent / "results"
MAX_STEPS = 16
SHOWN = "test_shown.py"
TASKS = {t.id: t for t in [*code_tasks.TASKS, *everyday_tasks.TASKS, *fresh_tasks.TASKS]}


def write_files(folder: Path, files: dict[str, str]) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for name, text in files.items():
        (folder / name).write_text(text, encoding="utf-8")


def passes(files: dict[str, str], test: str) -> tuple[bool, str]:
    with tempfile.TemporaryDirectory(prefix="travo-grade-") as folder:
        write_files(Path(folder), files | {"grade.py": test})
        out = sandbox.execute([sandbox.PYTHON, "grade.py"], Path(folder), wall_s=20)
        return out.ok, out.text()[-300:]


def grade_code(task: code_tasks.CodeTask, tools: agent.Coding) -> tuple[bool, str]:
    files = {n: (tools.root / n).read_text(encoding="utf-8", errors="replace") for n in task.files if (tools.root / n).is_file()}
    if not passes(files, task.shown)[0]:
        return False, "shown test still fails"
    ok, _ = passes(files, task.hidden)
    return ok, "solved" if ok else "passes the shown test only"


class Setup:
    """One task ready to run: its folders, database and tools."""

    def __init__(self, task, folder: Path, today: date | None = None) -> None:
        self.task, self.is_code = task, isinstance(task, code_tasks.CodeTask)
        os.environ["TRAVO_DATA_DIR"] = str(folder / "data")
        get_settings.cache_clear()
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        self.session = Session(engine)
        self.job = agent.Job(goal=task.goal + (f" Run the test with: python3 {SHOWN}" if self.is_code else ""), id="eval")
        if self.is_code:
            write_files(folder / "project", task.files | {SHOWN: task.shown})
            self.tools = agent.Coding(folder / "project", folder / "copy")
        else:
            write_files(agent.workspace(), task.files)
            seed_db(self.session, task.records)
            self.tools = agent.Everyday(self.job, self.session, None, today)

    async def run(self, provider: ModelProvider | None, trace: Trace, seed: int | None = None) -> agent.Job:
        with self.session:
            return await agent.run(self.job, provider, self.session, MAX_STEPS, tools=self.tools, trace=trace, seed=seed)

    def grade(self) -> tuple[bool, str]:
        if self.job.status != "done":
            return False, f"{self.job.status}: {self.job.result[:120]}"
        if self.is_code:
            return grade_code(self.task, self.tools)
        files = {p.name: p.read_text(encoding="utf-8", errors="replace") for p in agent.workspace().iterdir() if p.is_file()}
        ok = self.task.grade(everyday_tasks.Outcome(self.job.result, files, [(s["action"], s["input"]) for s in self.job.steps]))
        return bool(ok), "solved" if ok else f"wrong: {self.job.result[:160]}"


def check_tasks() -> int:
    """Every task must fail as given and pass with its reference fix, or its grade means nothing."""
    bad = 0
    for t in [*code_tasks.TASKS, *fresh_tasks.TASKS]:
        name, old, new = t.fix
        fixed = t.files | {name: t.files[name].replace(old, new, 1)}
        found = {"already passes": passes(t.files, t.shown)[0], "bug hidden tests miss": passes(t.files, t.hidden)[0],
                 "fix does not apply": fixed == t.files, "fix fails shown": not passes(fixed, t.shown)[0],
                 "fix fails hidden": not passes(fixed, t.hidden)[0]}
        problems = [k for k, v in found.items() if v]
        bad += bool(problems)
        print(f"{'BAD ' if problems else 'fair'}  {t.id}  {'; '.join(problems)}")
    return bad


async def run_all(label: str, only: list[str], repeat: int) -> None:
    s = get_settings()
    provider = local_provider(s)
    if not await provider.health():
        raise SystemExit(f"no model at {s.model_base_url}")
    if not sandbox.isolated():
        raise SystemExit("the sandbox cannot run here: see sandbox/README.md")
    out = RESULTS / label
    rows = []
    if only and (out / "report.json").is_file():  # repeat some tasks, keep the rest of the report
        rows = [r for r in json.loads((out / "report.json").read_text(encoding="utf-8"))["rows"] if r["task"] not in only]
    else:
        shutil.rmtree(out, ignore_errors=True)
    (out / "traces").mkdir(parents=True, exist_ok=True)
    for seed in range(1, repeat + 1):
        for task in (TASKS[i] for i in only or TASKS):
            with tempfile.TemporaryDirectory(prefix="travo-eval-") as folder:
                setup, trace, start = Setup(task, Path(folder)), Trace(), time.perf_counter()
                trace.add(kind="start", task=task.id, seed=seed, today=date.today().isoformat())
                await setup.run(provider, trace, seed)
                seconds = time.perf_counter() - start
                ok, why = setup.grade()
            with gzip.open(out / "traces" / f"{task.id}-{seed}.jsonl.gz", "wt", encoding="utf-8") as f:
                f.writelines(json.dumps(e, ensure_ascii=False) + "\n" for e in trace.events)
            rows.append({"task": task.id, "kind": "fresh" if task in fresh_tasks.TASKS else "code" if setup.is_code else "everyday", "seed": seed, "pass": ok, "why": why,
                         "status": setup.job.status, "seconds": round(seconds, 1)} | summary(trace.events))
            print(f"{'pass' if ok else 'FAIL'}  {task.id:22} {seconds:5.1f}s {rows[-1]['tool_calls']:2} tools  {'' if ok else why}", flush=True)
            report = {"when": datetime.now().isoformat(timespec="seconds"), "model": s.model_name, "label": label, "rows": rows}
            (out / "report.json").write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
    await provider.aclose()
    print_report(label, rows)


ANSWER_ONLY = {"big-sum", "weekday", "file-total", "file-best"}  # graded by the final answer alone, which the recording holds


def regrade(label: str) -> None:
    """After a grader is corrected: apply it to runs already made, instead of only to the ones that would gain."""
    path = RESULTS / label / "report.json"
    report = json.loads(path.read_text(encoding="utf-8"))
    for row in report["rows"]:
        recording = RESULTS / label / "traces" / f"{row['task']}-{row['seed']}.jsonl.gz"
        if row["task"] not in ANSWER_ONLY or row["status"] != "done" or not recording.is_file():
            continue
        with gzip.open(recording, "rt", encoding="utf-8") as f:
            last = json.loads([e for e in map(json.loads, f) if e["kind"] == "model"][-1]["output"])
        ok = bool(TASKS[row["task"]].grade(everyday_tasks.Outcome(last.get("content") or last["input"], {}, [])))
        if ok != row["pass"]:
            print(f"{label}: {row['task']} is now {'pass' if ok else 'fail'}")
            row["pass"], row["why"] = ok, "solved" if ok else "wrong"
    path.write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
    print_report(label, report["rows"])


def interval(k: int, n: int) -> tuple[float, float]:
    """95% Wilson interval: with 30 tasks a score is a range, not a number."""
    if not n:
        return 0.0, 0.0
    z, p = 1.96, k / n
    middle, half = (p + z * z / (2 * n)) / (1 + z * z / n), z * ((p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5) / (1 + z * z / n)
    return middle - half, middle + half


def percentile(values: list[float], q: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(q * len(ordered)))] if ordered else 0


def print_report(label: str, rows: list[dict]) -> None:
    for kind in ("code", "fresh", "everyday", None):
        group = [r for r in rows if kind in (None, r["kind"])]
        if group:
            k, (low, high) = sum(r["pass"] for r in group), interval(sum(r["pass"] for r in group), len(group))
            print(f"{label} {kind or 'all':9} {k}/{len(group)} = {k / len(group):.0%} (95%: {low:.0%} to {high:.0%})   "
                  f"median {percentile([r['seconds'] for r in group], .5):.0f}s, p95 {percentile([r['seconds'] for r in group], .95):.0f}s   "
                  f"{sum(r['tokens_out'] for r in group) // len(group)} tokens written per task")


def chance(better: int, worse: int) -> float:
    """Exact McNemar test: how often would a coin give a split at least this uneven?"""
    n, k = better + worse, min(better, worse)
    return min(1.0, 2 * sum(comb(n, i) for i in range(k + 1)) / 2 ** n) if n else 1.0


def compare(a: str, b: str) -> None:
    def load(label: str) -> dict:
        rows = json.loads((RESULTS / label / "report.json").read_text(encoding="utf-8"))["rows"]
        print_report(label, rows)
        return {(r["task"], r["seed"]): r for r in rows}

    first, second = load(a), load(b)
    shared = first.keys() & second.keys()
    better = sorted(k for k in shared if second[k]["pass"] and not first[k]["pass"])
    worse = sorted(k for k in shared if first[k]["pass"] and not second[k]["pass"])
    print(f"\n{b} against {a}, on {len(shared)} shared runs: {len(better)} fixed, {len(worse)} broke")
    for word, keys, rows in (("fixed", better, first), ("broke", worse, second)):
        for key in keys:
            print(f"  {word}  {key[0]} (seed {key[1]})  was: {rows[key]['why']}" if word == "fixed" else f"  {word}  {key[0]} (seed {key[1]})  {rows[key]['why']}")
    p = chance(len(better), len(worse))
    print(f"p = {p:.3f}: " + ("a real difference" if p < 0.05 else "this could be luck; run more seeds before believing it"))


async def replay(label: str) -> int:
    broken, paths = 0, sorted((RESULTS / label / "traces").glob("*.gz"))
    if not paths:
        raise SystemExit(f"no recordings in {RESULTS / label}")
    for path in paths:
        with gzip.open(path, "rt", encoding="utf-8") as f:
            events = [json.loads(line) for line in f]
        start = events[0]
        with tempfile.TemporaryDirectory(prefix="travo-replay-") as folder:
            player = Replay(events)
            job = await Setup(TASKS[start["task"]], Path(folder), date.fromisoformat(start["today"])).run(None, player)
        problem = player.problem or ("" if player.finished() else f"stopped early: {job.result}")
        broken += bool(problem)
        if problem:
            print(f"DIFFERS  {path.name}  {problem}")
    print(f"{len(paths) - broken} of {len(paths)} recordings replay exactly")
    return broken


def main() -> int:
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check")
    p = commands.add_parser("run")
    p.add_argument("--label", required=True)
    p.add_argument("--only", nargs="*", default=[])
    p.add_argument("--repeat", type=int, default=1)
    p = commands.add_parser("compare")
    p.add_argument("first")
    p.add_argument("second")
    commands.add_parser("replay").add_argument("label")
    commands.add_parser("regrade").add_argument("label")
    a = parser.parse_args()
    if a.command == "check":
        return check_tasks()
    if a.command == "run":
        return asyncio.run(run_all(a.label, a.only, a.repeat)) or 0
    if a.command == "regrade":
        return regrade(a.label) or 0
    if a.command == "compare":
        return compare(a.first, a.second) or 0
    return asyncio.run(replay(a.label))


if __name__ == "__main__":
    sys.exit(main())
