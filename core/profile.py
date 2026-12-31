"""The owner's core profile: a short always-in-context summary, kept outside the repo in TRAVO_DATA_DIR/profile/core.md.

Read on every request so edits to the file apply without a restart. Detailed facts live in the database as
memories (ops/scripts/load_profile.py) and reach the model through retrieval.
"""
from __future__ import annotations

from pathlib import Path

from core.config import get_settings

SELF_WORDS = ("my ", "me ", "i ", "i'm", "am i", "myself", "mine", "about me", "who am")


def core_profile(data_dir: Path | None = None) -> str:
    path = Path(data_dir or get_settings().data_dir) / "profile" / "core.md"
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def is_about_me(question: str) -> bool:
    q = f" {question.lower()} "
    return any(f" {w}" in q or q.startswith(w) for w in SELF_WORDS)
