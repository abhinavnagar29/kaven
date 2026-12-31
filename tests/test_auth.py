import pytest

from core import auth
from core.config import get_settings


@pytest.fixture(autouse=True)
def _clear(monkeypatch):
    monkeypatch.setenv("TRAVO_AUTH_PASSWORD", "")  # a real .env password must not leak into tests
    get_settings.cache_clear()
    auth._sessions.clear()
    auth._failures.clear()
    yield
    get_settings.cache_clear()
    auth._sessions.clear()
    auth._failures.clear()


def test_not_required_when_no_password_is_set():
    assert auth.required() is False


def test_required_once_a_password_is_set(monkeypatch):
    monkeypatch.setenv("TRAVO_AUTH_PASSWORD", "hunter2hunter2")
    get_settings.cache_clear()
    assert auth.required() is True


def test_check_password(monkeypatch):
    monkeypatch.setenv("TRAVO_AUTH_PASSWORD", "hunter2hunter2")
    get_settings.cache_clear()
    assert auth.check_password("hunter2hunter2") is True
    assert auth.check_password("wrong") is False
    assert auth.check_password("") is False


def test_session_lifecycle():
    token = auth.create_session()
    assert auth.verify_session(token) is True
    assert auth.verify_session("made-up-token") is False
    assert auth.verify_session(None) is False
    auth.end_session(token)
    assert auth.verify_session(token) is False


def test_lockout_after_too_many_failures():
    for _ in range(auth.MAX_ATTEMPTS):
        assert auth.locked_out("1.2.3.4") is False
        auth.record_failure("1.2.3.4")
    assert auth.locked_out("1.2.3.4") is True
    assert auth.locked_out("5.6.7.8") is False  # a different client is unaffected
