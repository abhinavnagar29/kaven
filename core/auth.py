"""A single password for TRAVO (ADR 020). No password set: no login, same as before -- this
exists for the day TRAVO is reachable from more than 127.0.0.1 (a phone on the home Wi-Fi), where
anyone on that network would otherwise control the whole agent with no check at all.
"""
from __future__ import annotations

import hmac
import secrets
from datetime import datetime, timedelta, timezone

from core.config import get_settings

COOKIE = "travo_session"
SESSION_DAYS = 30
MAX_ATTEMPTS = 8
LOCKOUT_MINUTES = 15

_sessions: dict[str, datetime] = {}  # token -> expiry
_failures: dict[str, list[datetime]] = {}  # client ip -> recent failed attempts


def required() -> bool:
    password = get_settings().auth_password
    return bool(password and password.get_secret_value())


def locked_out(client: str) -> bool:
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=LOCKOUT_MINUTES)
    _failures[client] = [t for t in _failures.get(client, []) if t > cutoff]
    return len(_failures[client]) >= MAX_ATTEMPTS


def record_failure(client: str) -> None:
    _failures.setdefault(client, []).append(datetime.now(timezone.utc))


def check_password(password: str) -> bool:
    password_set = get_settings().auth_password
    if not password_set:
        return False
    return hmac.compare_digest(password.encode(), password_set.get_secret_value().encode())


def create_session() -> str:
    token = secrets.token_urlsafe(32)
    _sessions[token] = datetime.now(timezone.utc) + timedelta(days=SESSION_DAYS)
    return token


def verify_session(token: str | None) -> bool:
    if not token:
        return False
    expiry = _sessions.get(token)
    if expiry is None:
        return False
    if expiry < datetime.now(timezone.utc):
        _sessions.pop(token, None)
        return False
    return True


def end_session(token: str | None) -> None:
    if token:
        _sessions.pop(token, None)
