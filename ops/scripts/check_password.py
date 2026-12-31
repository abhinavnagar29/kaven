"""Checks a password (read from stdin, never argv -- argv would show up in another process's view of
the command line) against TRAVO_AUTH_PASSWORD (ADR 020), for the desktop shortcut.
Reuses the same password as the Control Centre rather than inventing a second one. Exit code 0 if
correct, 1 otherwise; prints nothing, logs nothing.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # run from anywhere without PYTHONPATH

from core import auth  # noqa: E402

if __name__ == "__main__":
    password = sys.stdin.readline().rstrip("\n")
    sys.exit(0 if auth.check_password(password) else 1)
