import pytest
from pydantic import ValidationError

from core.config import Settings


def make(**kw):
    return Settings(_env_file=None, **kw)


def test_defaults_are_loopback_only():
    s = make()
    assert s.model_base_url.startswith("http://127.0.0.1")
    assert s.api_host == "127.0.0.1"


def test_non_loopback_model_url_rejected():
    with pytest.raises(ValidationError, match="not a loopback address"):
        make(model_base_url="http://192.168.1.20:8080")


def test_non_loopback_api_host_rejected():
    with pytest.raises(ValidationError):
        make(api_host="0.0.0.0")


def test_override_allows_private_server():
    s = make(model_base_url="http://10.0.0.5:8080", allow_non_loopback=True)
    assert "10.0.0.5" in s.model_base_url


def test_database_url_escapes_password_and_hides_it_in_repr():
    s = make(db_password="p@ss word/1")
    assert "p%40ss+word%2F1" in s.database_url
    assert "p@ss word/1" not in repr(s)
