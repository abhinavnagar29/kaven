"""The only place that writes world-model records.

Every write records a row in `changes` (append-only audit log). Callers pass an actor
("owner" or "travo:<component>") and a source string so each record can be traced back.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from memory.schema.models import Change, Memory, Person, Project, Task


def _jsonable(v: Any) -> Any:
    if isinstance(v, (date, datetime)):
        return v.isoformat()
    if isinstance(v, uuid.UUID):
        return str(v)
    return v


def snapshot(obj: Any) -> dict[str, Any]:
    return {c.key: _jsonable(getattr(obj, c.key)) for c in obj.__table__.columns}


def log_change(session: Session, obj: Any, action: str, before: dict | None, actor: str, source: str) -> None:
    session.add(Change(
        table_name=obj.__tablename__, record_id=str(obj.id), action=action,
        before=before, after=snapshot(obj) if action != "delete" else None, actor=actor, source=source,
    ))


def create(session: Session, obj: Any, actor: str) -> Any:
    session.add(obj)
    session.flush()  # assigns id and defaults
    log_change(session, obj, "create", None, actor, obj.source)
    return obj


def update(session: Session, obj: Any, changes: dict[str, Any], actor: str, source: str) -> Any:
    before = snapshot(obj)
    for k, v in changes.items():
        setattr(obj, k, v)
    session.flush()
    log_change(session, obj, "update", before, actor, source)
    return obj


def find_project(session: Session, name: str) -> Project | None:
    return session.scalar(select(Project).where(
        func.lower(Project.name) == name.strip().lower(), Project.deleted_at.is_(None)))


def find_person(session: Session, name: str) -> Person | None:
    return session.scalar(select(Person).where(
        func.lower(Person.name) == name.strip().lower(), Person.deleted_at.is_(None)))


def get_or_create_project(session: Session, name: str, actor: str, source: str) -> Project:
    return find_project(session, name) or create(session, Project(name=name.strip()[:200], source=source), actor)


def get_or_create_person(session: Session, name: str, actor: str, source: str, relationship: str | None = None) -> Person:
    return find_person(session, name) or create(
        session, Person(name=name.strip()[:200], relationship=relationship, source=source), actor)


__all__ = ["create", "update", "find_project", "find_person", "get_or_create_project", "get_or_create_person",
           "snapshot", "Memory", "Task"]
