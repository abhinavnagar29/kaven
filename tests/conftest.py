import json

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from brain.providers import Completion
from memory.schema.models import Base


@pytest.fixture(autouse=True)
def own_data_folder(tmp_path, monkeypatch):
    """No test may read or write the real TRAVO_DATA_DIR."""
    from core.config import get_settings

    monkeypatch.setenv("TRAVO_DATA_DIR", str(tmp_path))
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def session_factory():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)


@pytest.fixture
def session(session_factory) -> Session:
    with session_factory() as s:
        yield s


class ScriptedProvider:
    """Fake ModelProvider: returns queued replies in order and records the prompts it saw."""

    def __init__(self, replies=None, healthy=True):
        self.replies = list(replies or [])
        self.healthy = healthy
        self.calls = []

    def queue(self, reply):
        self.replies.append(reply if isinstance(reply, str) else json.dumps(reply))

    async def generate(self, messages, params=None):
        self.calls.append((messages, params))
        return Completion(text=self.replies.pop(0) if self.replies else "")

    async def stream(self, messages, params=None):
        self.calls.append((messages, params))
        for piece in ["Hi ", "Asha"]:
            yield piece

    async def health(self):
        return self.healthy

    async def aclose(self):
        pass


@pytest.fixture
def provider():
    return ScriptedProvider()
