"""How good and how fast is core/search.py, on tens of thousands of real documents?

    python -m evals.search.run

Any Ubuntu machine has the data: its package catalogue. Each package has a one-line summary and a long
description by the same person. The summary is the question, the long description (without the summary and
the package name) is the document, and the right answer is known. Packages that share a description are one
document. The same questions are then asked again with typing mistakes in them.
"""
from __future__ import annotations

import json
import random
import re
import time
from datetime import datetime
from pathlib import Path

import sys

from core.search import HybridIndex, Index

QUESTIONS = 2000
NEAR = {"q": "wa", "w": "qes", "e": "wrd", "r": "etf", "t": "ryg", "y": "tuh", "u": "yij", "i": "uok", "o": "ipl", "p": "ol", "a": "qsz",
        "s": "adwx", "d": "sfec", "f": "dgrv", "g": "fhtb", "h": "gjyn", "j": "hkum", "k": "jli", "l": "kop", "z": "xas", "x": "zcs",
        "c": "xvd", "v": "cbf", "b": "vng", "n": "bmh", "m": "nj"}


def catalogue() -> list[tuple[str, str]]:
    """(summary, long description) for every distinct package description on this machine."""
    lists = sorted(Path("/var/lib/apt/lists").glob("*Translation-en*"))
    text = "\n\n".join(p.read_text(encoding="utf-8") for p in lists)
    found = {}
    for entry in text.split("\n\n"):
        name = re.search(r"^Package: (\S+)", entry, re.M)
        body = re.search(r"^Description(?:-en)?: (.*)\n((?: .*\n?)*)", entry, re.M)
        if not name or not body:
            continue
        long = re.sub(r"^ \.?", "", body[2], flags=re.M)
        long = re.sub(rf"\b{re.escape(name[1])}\b", " ", long.replace(body[1], " "), flags=re.I)
        if len(long.split()) >= 5 and len(body[1].split()) >= 3:
            found.setdefault(long, body[1])
    return [(summary, long) for long, summary in found.items()]


def mistype(text: str, rng: random.Random) -> str:
    """One slip in every second word of five letters or more: swapped, missing, doubled or neighbouring key."""
    out = []
    for word in text.split(" "):
        if len(word) >= 5 and word.isalpha() and rng.random() < 0.5:
            i, kind = rng.randrange(1, len(word) - 1), rng.randrange(4)
            key = rng.choice(NEAR.get(word[i].lower(), word[i]))
            word = [word[:i] + word[i + 1] + word[i] + word[i + 2:], word[:i] + word[i + 1:], word[:i] + word[i] + word[i:], word[:i] + key + word[i + 1:]][kind]
        out.append(word)
    return " ".join(out)


def measure(search, questions: list[str], answers: list[int]) -> dict:
    ranks, times = [], []
    for question, answer in zip(questions, answers):
        start = time.perf_counter()
        found = search(question)
        times.append(time.perf_counter() - start)
        ranks.append(found.index(answer) + 1 if answer in found else 0)
    n, times = len(ranks), sorted(times)
    return {"recall@1": sum(r == 1 for r in ranks) / n, "recall@10": sum(r > 0 for r in ranks) / n, "mrr@10": sum(1 / r for r in ranks if r) / n,
            "p50_ms": times[n // 2] * 1000, "p95_ms": times[int(n * .95)] * 1000}


def main() -> None:
    hybrid = "--hybrid" in sys.argv
    if hybrid:
        import os; os.environ["TRAVO_HYBRID"] = "1"
    cap = next((int(a) for a in sys.argv if a.isdigit()), 0)  # optional: cap docs for a quick hybrid run
    pairs, rng = catalogue(), random.Random(7)
    if cap:
        pairs = rng.sample(pairs, min(cap, len(pairs)))
    documents = [d for _, d in pairs]
    print(f"{len(documents):,} documents")
    answers = rng.sample(range(len(pairs)), QUESTIONS)
    clean = [pairs[n][0] for n in answers]
    typed = [mistype(q, rng) for q in clean]
    start = time.perf_counter()
    index = Index(documents)
    built = time.perf_counter() - start
    print(f"index built in {built:.1f}s\n{'':34}{'recall@1':>9}{'recall@10':>10}{'mrr@10':>8}{'p50 ms':>8}{'p95 ms':>8}")
    rows = {}
    for asked, questions in (("as written", clean), ("with typing mistakes", typed)):
        for method, fuzzy in (("BM25", False), ("BM25 + correction", True)):
            row = rows[f"{method}, {asked}"] = measure(lambda q: [n for n, _ in index.search(q, 10, fuzzy)], questions, answers)
            print(f"{method + ', ' + asked:34}{row['recall@1']:9.1%}{row['recall@10']:10.1%}{row['mrr@10']:8.3f}{row['p50_ms']:8.1f}{row['p95_ms']:8.1f}")
        if hybrid:
            hi = HybridIndex(documents)
            row = rows[f"Hybrid (BM25+semantic), {asked}"] = measure(lambda q: [n for n, _ in hi.search(q, 10, True, semantic_query=q)], questions, answers)
            print(f"{'Hybrid (BM25+semantic), ' + asked:34}{row['recall@1']:9.1%}{row['recall@10']:10.1%}{row['mrr@10']:8.3f}{row['p50_ms']:8.1f}{row['p95_ms']:8.1f}")
    out = Path(__file__).parent / "result.json"
    out.write_text(json.dumps({"when": datetime.now().isoformat(timespec="seconds"), "documents": len(documents), "questions": QUESTIONS,
                               "build_seconds": round(built, 1), "rows": rows}, indent=1))


if __name__ == "__main__":
    main()
