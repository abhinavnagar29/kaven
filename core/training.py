"""Training examples: chat exchanges the owner has reviewed and approved for fine-tuning (Phase 4 groundwork).

Nothing becomes training data unless he presses "Train on this" (or edits the reply first) in the Control Centre.
Examples are appended to TRAVO_DATA_DIR/training/approved.jsonl, outside the repo. Each line:
    {"messages": [{"role": "user", "content": ...}, {"role": "assistant", "content": ...}, ...],
     "saved_at": "...", "source": "chat", "edited": false}
lab/finetune/build_dataset.py turns this file into train/validation splits.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path

from core.config import get_settings

MAX_TURNS = 8
SECRET = re.compile(r"(sk-[A-Za-z0-9]{16,}|ghp_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY-----"
                    r"|(?i:password|passwd|api[_-]?key|secret)\s*[:=]\s*\S{6,})")


class ExampleError(ValueError):
    pass


def examples_path(data_dir: Path | None = None) -> Path:
    return Path(data_dir or get_settings().data_dir) / "training" / "approved.jsonl"


def validate(messages: list[dict]) -> list[dict]:
    """Return a cleaned copy: user/assistant turns only, alternating, starting with user, ending with assistant."""
    turns = [{"role": m["role"], "content": str(m["content"]).strip()} for m in messages
             if m.get("role") in ("user", "assistant") and str(m.get("content", "")).strip()]
    while turns and turns[0]["role"] != "user":
        turns.pop(0)
    turns = turns[-MAX_TURNS:]
    while turns and turns[0]["role"] != "user":
        turns.pop(0)
    if len(turns) < 2 or turns[-1]["role"] != "assistant":
        raise ExampleError("An example needs at least one message from you and TRAVO's reply after it.")
    for a, b in zip(turns, turns[1:]):
        if a["role"] == b["role"]:
            raise ExampleError("Turns must alternate between you and TRAVO.")
    for t in turns:
        if SECRET.search(t["content"]):
            raise ExampleError("This exchange looks like it contains a password or API key, so it was not saved.")
    return turns


def save(messages: list[dict], edited: bool = False, data_dir: Path | None = None) -> int:
    turns = validate(messages)
    path = examples_path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    line = {"messages": turns, "saved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "source": "chat", "edited": edited}
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(line, ensure_ascii=False) + "\n")
    return count(data_dir)


def count(data_dir: Path | None = None) -> int:
    path = examples_path(data_dir)
    if not path.exists():
        return 0
    with path.open(encoding="utf-8") as f:
        return sum(1 for line in f if line.strip())
