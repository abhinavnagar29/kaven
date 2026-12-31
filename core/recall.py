"""Recall: answer questions about the owner's world from stored records only.

Retrieval is deterministic: date windows, then BM25 with spelling correction (core/search.py). If retrieval finds nothing, TRAVO says so without
calling the model at all, so it cannot invent an answer (Qwen3.5 4B hallucinates heavily
on recall from its own weights).
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from brain.providers import GenerationParams, Message, ModelProvider
from core.profile import core_profile, is_about_me
from core.search import HybridIndex
from memory.schema.models import Memory, Person, Project, Task

_LABELS = re.compile(r"^(task|project|person|memory): |; (status \w+|priority \d|due (?=\d)|project (?=\S)|with |notes: |purpose: |deadline )")
NO_ANSWER = "I don't have anything stored about that yet."
MAX_RECORDS = 25

STOPWORDS = set("""a an the and or but if of to in on at for from by with about as is are was were be been being do does did
have has had i me my mine we our you your he she it they them his her its their what which who whom when where why how
this that these those there here any some all can could should would will shall may might must not no yes please tell
show list give know need want get got due anything something stored remember remind week today tomorrow""".split())

DUE_WORDS = ("due", "deadline", "today", "tomorrow", "this week", "next week", "overdue", "pending", "to do", "todo")


@dataclass
class Record:
    ref: str
    table: str
    id: str
    text: str


def keywords(question: str) -> list[str]:
    words = re.findall(r"[A-Za-z0-9][A-Za-z0-9.\-']+", question.lower())
    return [w.strip(".'") for w in words if len(w) > 2 and w.strip(".'") not in STOPWORDS][:8]


def date_window(question: str, today: date) -> tuple[date, date] | None:
    q = question.lower()
    if "overdue" in q:
        return (date.min, today - timedelta(days=1))
    if "tomorrow" in q:
        return (today + timedelta(days=1), today + timedelta(days=1))
    if "today" in q:
        return (date.min, today)  # include overdue
    if "next week" in q:
        start = today + timedelta(days=7 - today.weekday())
        return (start, start + timedelta(days=6))
    if any(w in q for w in DUE_WORDS):
        return (date.min, today + timedelta(days=7))  # this week, including overdue
    return None


def _task_text(t: Task, projects: dict, people: dict) -> str:
    bits = [f"task: {t.title}", f"status {t.status}", f"priority {t.priority}"]
    if t.due:
        bits.append(f"due {t.due.isoformat()}")
    if t.project_id in projects:
        bits.append(f"project {projects[t.project_id]}")
    if t.person_id in people:
        bits.append(f"with {people[t.person_id]}")
    if t.notes:
        bits.append(f"notes: {t.notes}")
    return "; ".join(bits)


def retrieve(session: Session, question: str, today: date | None = None) -> list[Record]:
    """Tasks due in the time he asks about, then every stored record that matches his words, best match first."""
    today = today or date.today()
    window = date_window(question, today)
    projects = {p.id: p.name for p in session.scalars(select(Project).where(Project.deleted_at.is_(None)))}
    people = {p.id: p.name for p in session.scalars(select(Person).where(Person.deleted_at.is_(None)))}

    everything: list[tuple[str, str, str, str]] = []  # (letter, table, id, text)
    due: list[int] = []
    for t in session.scalars(select(Task).where(Task.deleted_at.is_(None)).order_by(Task.due.is_(None), Task.due)):
        if window and t.due and t.status in ("todo", "doing") and window[0] <= t.due <= window[1]:
            due.append(len(everything))
        everything.append(("T", "tasks", str(t.id), _task_text(t, projects, people)))
    for p in session.scalars(select(Project).where(Project.deleted_at.is_(None))):
        everything.append(("P", "projects", str(p.id), f"project: {p.name}; status {p.status}" + (f"; purpose: {p.purpose}" if p.purpose else "")
                           + (f"; deadline {p.deadline.isoformat()}" if p.deadline else "")))
    for p in session.scalars(select(Person).where(Person.deleted_at.is_(None))):
        everything.append(("H", "people", str(p.id), f"person: {p.name}" + (f"; {p.relationship}" if p.relationship else "")
                           + (f"; {p.notes}" if p.notes else "")))
    for m in session.scalars(select(Memory).where(Memory.deleted_at.is_(None), Memory.status == "confirmed").order_by(Memory.importance.desc())):
        everything.append(("M", "memories", str(m.id), f"memory: {m.content}" + (f" (project {projects[m.project_id]})" if m.project_id in projects else "")))

    # Labels such as "status" and "priority" are ours, not his words, so they are not searched.
    index = HybridIndex(_LABELS.sub(" ", text) for _, _, _, text in everything)
    matches = [n for n, _ in index.search(" ".join(keywords(question)), MAX_RECORDS, semantic_query=question)]
    records, count = [], Counter()
    for n in list(dict.fromkeys(due + matches))[:MAX_RECORDS]:
        letter, table, key, text = everything[n]
        count[letter] += 1
        records.append(Record(f"{letter}{count[letter]}", table, key, text))
    return records


RECALL_INSTRUCTIONS = """You are TRAVO, the owner's own AI. Today is {today} ({weekday}).
Answer his question using ONLY his profile and the records below. Cite what you use with its tag, like [T1], or [ME]
for the profile. Address him as "you".
If the records do not contain the answer, say you don't have that stored. Never add facts that are not in the records.
Be brief and natural.

[ME] Profile:
{profile}

Records:
{records}"""


async def answer(provider: ModelProvider, session: Session, question: str, today: date | None = None,
                 profile: str | None = None) -> dict:
    today = today or date.today()
    profile = core_profile() if profile is None else profile
    records = retrieve(session, question, today)
    # Nothing retrieved: answer without the model, unless the question is about him and his profile may hold it.
    if not records and not (profile and is_about_me(question)):
        return {"answer": NO_ANSWER, "sources": []}
    block = "\n".join(f"[{r.ref}] {r.text}" for r in records) or "(none)"
    system = RECALL_INSTRUCTIONS.format(today=today.isoformat(), weekday=today.strftime("%A"), records=block,
                                        profile=profile or "(no profile yet)")
    out = await provider.generate([Message("system", system), Message("user", question)],
                                  GenerationParams(temperature=0.2, max_tokens=512, thinking=False))
    cited = set(re.findall(r"\[([TPHM]\d+)\]", out.text))
    sources = [r.__dict__ | {"cited": r.ref in cited} for r in records]
    return {"answer": out.text.strip(), "sources": sources}
