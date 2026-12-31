"""World model tables (Milestone 1 subset).

Rules from the architecture plan:
- every record carries created_at, updated_at, a source and a soft-delete flag;
- every change is written to the append-only `changes` table;
- the LLM never writes here directly: it proposes, validated code applies.
Embedding columns are added in a later migration, once the embedding model is chosen.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import (
    JSON,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    Uuid,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class RecordMixin:
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    # Where this record came from, e.g. "chat:2026-12-21T09:14:03Z" or "file:notes/atlasbench.md"
    source: Mapped[str] = mapped_column(String(500))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Goal(RecordMixin, Base):
    __tablename__ = "goals"
    __table_args__ = (
        CheckConstraint("horizon IN ('year', 'five_year', 'life')", name="goal_horizon"),
        CheckConstraint("status IN ('active', 'paused', 'achieved', 'dropped')", name="goal_status"),
    )
    title: Mapped[str] = mapped_column(String(300))
    why: Mapped[str | None] = mapped_column(Text)
    horizon: Mapped[str] = mapped_column(String(20), default="year")
    status: Mapped[str] = mapped_column(String(20), default="active")
    parent_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("goals.id"))


class Project(RecordMixin, Base):
    __tablename__ = "projects"
    __table_args__ = (
        CheckConstraint("status IN ('active', 'paused', 'done', 'dropped')", name="project_status"),
    )
    name: Mapped[str] = mapped_column(String(200), unique=True)
    purpose: Mapped[str | None] = mapped_column(Text)
    area: Mapped[str] = mapped_column(String(40), default="personal")  # thesis, career, health, finance, personal
    status: Mapped[str] = mapped_column(String(20), default="active")
    deadline: Mapped[date | None] = mapped_column(Date)
    goal_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("goals.id"))


class Person(RecordMixin, Base):
    __tablename__ = "people"
    name: Mapped[str] = mapped_column(String(200))
    relationship: Mapped[str | None] = mapped_column(String(200))
    organization: Mapped[str | None] = mapped_column(String(200))
    notes: Mapped[str | None] = mapped_column(Text)


class Task(RecordMixin, Base):
    __tablename__ = "tasks"
    __table_args__ = (
        CheckConstraint("status IN ('todo', 'doing', 'done', 'dropped')", name="task_status"),
        CheckConstraint("priority BETWEEN 1 AND 4", name="task_priority"),
    )
    title: Mapped[str] = mapped_column(String(300))
    notes: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="todo")
    priority: Mapped[int] = mapped_column(Integer, default=3)
    due: Mapped[date | None] = mapped_column(Date)
    project_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("projects.id"))
    person_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("people.id"))


class Memory(RecordMixin, Base):
    __tablename__ = "memories"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('semantic', 'episodic', 'procedural', 'preference')", name="memory_kind"
        ),
        CheckConstraint("importance BETWEEN 1 AND 5", name="memory_importance"),
        CheckConstraint("confidence >= 0 AND confidence <= 1", name="memory_confidence"),
        CheckConstraint("status IN ('proposed', 'confirmed', 'superseded')", name="memory_status"),
    )
    content: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(String(20), default="semantic")
    importance: Mapped[int] = mapped_column(Integer, default=3)
    confidence: Mapped[float] = mapped_column(Float, default=1.0)
    status: Mapped[str] = mapped_column(String(20), default="proposed")
    superseded_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("memories.id"))
    project_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("projects.id"))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Change(Base):
    """Append-only log of every write, so any edit can be inspected and undone."""

    __tablename__ = "changes"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    table_name: Mapped[str] = mapped_column(String(60))
    record_id: Mapped[str] = mapped_column(String(64))
    action: Mapped[str] = mapped_column(String(20))  # create, update, delete, restore
    before: Mapped[dict | None] = mapped_column(JSON)
    after: Mapped[dict | None] = mapped_column(JSON)
    actor: Mapped[str] = mapped_column(String(40))  # "owner" or "travo:<component>"
    source: Mapped[str] = mapped_column(String(500))


class Proposal(Base):
    """Inbox item: a change TRAVO proposed with low confidence, waiting for the owner to confirm or reject."""

    __tablename__ = "proposals"
    __table_args__ = (
        CheckConstraint("status IN ('pending', 'applied', 'rejected')", name="proposal_status"),
        CheckConstraint("confidence >= 0 AND confidence <= 1", name="proposal_confidence"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    source: Mapped[str] = mapped_column(String(500))
    input_text: Mapped[str] = mapped_column(Text)
    item: Mapped[dict] = mapped_column(JSON)
    confidence: Mapped[float] = mapped_column(Float)
    status: Mapped[str] = mapped_column(String(20), default="pending")
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
