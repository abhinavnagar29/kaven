"""TRAVO eval runner (Milestone 1, step 8).

Runs the capture and recall eval sets against the model currently served by llama-server and
writes a dated report to evals/results/. Uses a throwaway in-memory database, so your real
data is never touched.

    uv run python evals/run.py                         # uses evals/sets/capture.jsonl and recall.jsonl
    uv run python evals/run.py --examples              # uses the *.example.jsonl files
    uv run python evals/run.py --label "4B ngl24"      # tag the report

capture.jsonl line: {"input": "...", "today": "2026-12-20", "known_projects": ["AtlasBench"],
                     "expected": [{"kind": "task", "title_words": ["send", "results"], "due": "2026-12-24", "project": "AtlasBench"}]}
recall.jsonl line:  {"question": "...", "today": "2026-12-20", "seed": [{"kind": "task", "title": "...", "due": "..."}],
                     "expect_words": ["hostel"], "expect_unknown": false}
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from brain.providers import local_provider  # noqa: E402
from core import capture, recall  # noqa: E402
from core.config import get_settings  # noqa: E402
from memory.schema.models import Base, Memory, Person, Project, Task  # noqa: E402

SETS = ROOT / "evals" / "sets"
RESULTS = ROOT / "evals" / "results"


def load(name: str, examples: bool) -> list[dict]:
    path = SETS / (f"{name}.example.jsonl" if examples else f"{name}.jsonl")
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def match_item(got: capture.CaptureItem, exp: dict) -> bool:
    if got.kind != exp["kind"]:
        return False
    title = got.title.lower()
    if got.kind == "memory" and got.details:  # a memory is stored as "title. details", so match on both
        title += " " + got.details.lower()
    if not all(w.lower() in title for w in exp.get("title_words", [])):
        return False
    if "due" in exp and got.due != exp["due"]:
        return False
    if "project" in exp and (got.project or "").lower() != exp["project"].lower():
        return False
    return True


async def run_capture(provider, cases: list[dict]) -> dict:
    rows, ok_cases, item_hits, item_total, invalid = [], 0, 0, 0, 0
    for c in cases:
        today = date.fromisoformat(c.get("today", date.today().isoformat()))
        t0 = time.perf_counter()
        try:
            prop = await capture.propose(provider, c["input"], c.get("known_projects", []), today=today)
            got = prop.items
        except capture.CaptureError:
            got, invalid = [], invalid + 1
        secs = time.perf_counter() - t0
        exp = c["expected"]
        hits = sum(any(match_item(g, e) for g in got) for e in exp)
        extra = max(0, len(got) - len(exp))
        passed = hits == len(exp) and extra == 0
        ok_cases += passed
        item_hits += hits
        item_total += len(exp)
        rows.append({"input": c["input"], "pass": passed, "expected": exp,
                     "got": [g.model_dump() for g in got], "seconds": round(secs, 1)})
    n = len(cases) or 1
    return {"cases": len(cases), "case_pass_rate": ok_cases / n, "item_recall": item_hits / (item_total or 1),
            "invalid_json": invalid, "rows": rows}


def seed_db(session: Session, seed: list[dict]) -> None:
    projects: dict[str, Project] = {}
    for s in seed:
        if s.get("project") and s["project"] not in projects:
            projects[s["project"]] = Project(name=s["project"], source="eval")
            session.add(projects[s["project"]])
    session.flush()
    for s in seed:
        pid = projects[s["project"]].id if s.get("project") else None
        if s["kind"] == "task":
            session.add(Task(title=s["title"], due=date.fromisoformat(s["due"]) if s.get("due") else None,
                             status=s.get("status", "todo"), project_id=pid, source="eval"))
        elif s["kind"] == "memory":
            session.add(Memory(content=s["title"], status="confirmed", project_id=pid, source="eval"))
        elif s["kind"] == "person":
            session.add(Person(name=s["title"], relationship=s.get("details"), source="eval"))
        elif s["kind"] == "project" and s["title"] not in projects:
            session.add(Project(name=s["title"], purpose=s.get("details"), source="eval"))
    session.commit()


async def run_recall(provider, cases: list[dict]) -> dict:
    rows, ok = [], 0
    for c in cases:
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        with Session(engine) as session:
            seed_db(session, c.get("seed", []))
            today = date.fromisoformat(c.get("today", date.today().isoformat()))
            t0 = time.perf_counter()
            out = await recall.answer(provider, session, c["question"], today=today, profile=c.get("profile", ""))
            secs = time.perf_counter() - t0
        ans = out["answer"].lower()
        if c.get("expect_unknown"):
            passed = out["answer"] == recall.NO_ANSWER or "don't have" in ans or "do not have" in ans
        else:
            passed = all(w.lower() in ans for w in c.get("expect_words", [])) and any(s["cited"] for s in out["sources"])
        ok += passed
        rows.append({"question": c["question"], "pass": passed, "answer": out["answer"],
                     "cited": [s["ref"] for s in out["sources"] if s["cited"]], "seconds": round(secs, 1)})
    return {"cases": len(cases), "pass_rate": ok / (len(cases) or 1), "rows": rows}


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--examples", action="store_true", help="use the *.example.jsonl sets")
    ap.add_argument("--label", default="")
    a = ap.parse_args()
    s = get_settings()
    provider = local_provider(s)
    if not await provider.health():
        raise SystemExit(f"llama-server is not reachable at {s.model_base_url}")
    cap_cases, rec_cases = load("capture", a.examples), load("recall", a.examples)
    if not cap_cases and not rec_cases:
        raise SystemExit("No eval cases found in evals/sets (try --examples).")
    report = {"when": datetime.now().isoformat(timespec="seconds"), "model": s.model_name, "label": a.label,
              "examples": a.examples, "capture": await run_capture(provider, cap_cases),
              "recall": await run_recall(provider, rec_cases)}
    await provider.aclose()
    RESULTS.mkdir(parents=True, exist_ok=True)
    out = RESULTS / f"{datetime.now():%Y%m%d-%H%M%S}-{s.model_name}.json"
    out.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    c, r = report["capture"], report["recall"]
    print(f"model {s.model_name} {a.label}")
    print(f"capture: {c['cases']} cases, pass {c['case_pass_rate']:.0%}, item recall {c['item_recall']:.0%}, invalid JSON {c['invalid_json']}")
    print(f"recall:  {r['cases']} cases, pass {r['pass_rate']:.0%}")
    print(f"report:  {out}")


if __name__ == "__main__":
    asyncio.run(main())
