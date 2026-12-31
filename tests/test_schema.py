"""Schema smoke test on in-memory SQLite. Real migrations run against PostgreSQL."""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from memory.schema.models import Base, Change, Memory, Project, Task


@pytest.fixture
def session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as s:
        yield s


def test_project_task_and_change_log(session):
    p = Project(name="AtlasBench", area="thesis", source="test")
    session.add(p)
    session.flush()
    session.add(Task(title="Draft evaluation chapter", project_id=p.id, priority=1, source="test"))
    session.add(Change(table_name="projects", record_id=str(p.id), action="create", after={"name": "AtlasBench"},
                       actor="owner", source="test"))
    session.commit()
    assert session.query(Task).one().project_id == p.id


def test_memory_constraints_enforced(session):
    session.add(Memory(content="x", importance=9, source="test"))
    with pytest.raises(IntegrityError):
        session.commit()
