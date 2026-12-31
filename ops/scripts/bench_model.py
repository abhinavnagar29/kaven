"""Milestone 1, step 2: measure a running llama-server.

Usage (with llama-server already started):
    uv run python ops/scripts/bench_model.py --runs 3
Prints tokens/second per run. Run once per model (4B, 2B) and record results in docs/progress.md.
"""
from __future__ import annotations

import argparse
import asyncio
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # run from anywhere without PYTHONPATH

from brain.providers import GenerationParams, local_provider, Message
from core.config import get_settings

PROMPT = (
    "Summarise in five bullet points how a graduate student could plan a thesis semester: "
    "experiments, writing, meetings with the guide, and buffers for delays."
)


async def main(runs: int, max_tokens: int) -> None:
    s = get_settings()
    p = local_provider(s)
    if not await p.health():
        raise SystemExit(f"llama-server not reachable at {s.model_base_url}")
    for i in range(1, runs + 1):
        t0 = time.perf_counter()
        out = await p.generate([Message("user", PROMPT)], GenerationParams(max_tokens=max_tokens, temperature=0.2))
        dt = time.perf_counter() - t0
        n = out.completion_tokens or 0
        print(f"run {i}: {n} tokens in {dt:.1f}s -> {n / dt:.1f} tok/s (end-to-end, includes prompt processing)")
    await p.aclose()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--max-tokens", type=int, default=256)
    a = ap.parse_args()
    asyncio.run(main(a.runs, a.max_tokens))
