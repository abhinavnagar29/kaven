"""Load the owner's profile facts into the world model.

Reads TRAVO_DATA_DIR/profile/facts.json (personal data stays outside the repo) and writes people, projects and
memories through memory.writes, so every write lands in the audit log with actor "owner". Safe to re-run:
existing records are updated, identical memories are skipped.

    uv run python ops/scripts/load_profile.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from sqlalchemy import select  # noqa: E402

from core.config import get_settings  # noqa: E402
from memory import writes  # noqa: E402
from memory.db import _factory  # noqa: E402
from memory.schema.models import Memory, Person, Project  # noqa: E402

ACTOR = "owner"


def load(session, facts: dict) -> dict:
    source = facts["source"]
    counts = {"people": 0, "projects": 0, "memories": 0, "skipped": 0}

    for p in facts.get("people", []):
        person = writes.find_person(session, p["name"])
        for alias in p.get("aliases", []):
            person = person or writes.find_person(session, alias)
        fields = {k: p[k] for k in ("relationship", "organization", "notes") if p.get(k)} | {"name": p["name"]}
        if person:
            changes = {k: v for k, v in fields.items() if getattr(person, k) != v}
            if changes:
                writes.update(session, person, changes, ACTOR, source)
        else:
            writes.create(session, Person(source=source, **fields), ACTOR)
        counts["people"] += 1

    for p in facts.get("projects", []):
        project = writes.find_project(session, p["name"])
        fields = {k: p[k] for k in ("purpose", "area", "status") if p.get(k)}
        if project:
            changes = {k: v for k, v in fields.items() if getattr(project, k) != v}
            if changes:
                writes.update(session, project, changes, ACTOR, source)
        else:
            writes.create(session, Project(name=p["name"], source=source, **fields), ACTOR)
        counts["projects"] += 1

    existing = set(session.scalars(select(Memory.content).where(Memory.deleted_at.is_(None))))
    for m in facts.get("memories", []):
        if m["content"] in existing:
            counts["skipped"] += 1
            continue
        project = writes.find_project(session, m["project"]) if m.get("project") else None
        writes.create(session, Memory(content=m["content"], kind=m.get("kind", "semantic"),
                                      importance=m.get("importance", 3), confidence=1.0, status="confirmed",
                                      project_id=project.id if project else None, source=source), ACTOR)
        counts["memories"] += 1

    session.commit()
    return counts


def main() -> None:
    path = Path(get_settings().data_dir) / "profile" / "facts.json"
    facts = json.loads(path.read_text(encoding="utf-8"))
    with _factory()() as session:
        print(load(session, facts))


if __name__ == "__main__":
    main()
