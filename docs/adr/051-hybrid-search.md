# ADR 051: Hybrid search — BM25 with an optional semantic layer

Status: accepted, 2027-01-01. Revisits ADR 034.

## Context

ADR 034 chose BM25 alone and noted its limit: it matches words, not meaning ("car" does not find "vehicle").
True hybrid search adds a semantic half and fuses the two.

## Decision

- `core/embed.py` adds optional embeddings: **fastembed**, an ONNX model (`bge-small`, 384-dim) that runs
  locally on the CPU — no API, no GPU, no torch. It is an optional extra (`pip install '.[hybrid]'`).
- `core/search.py` adds `HybridIndex`: BM25 and cosine similarity fused with **reciprocal-rank fusion** (RRF).
- It is **opt-in** (`TRAVO_HYBRID=1`). Default stays BM25, so TRAVO needs no extra model to run, and existing
  behaviour is unchanged.

## What the measurement showed (and why BM25 is still the default)

On the package-catalogue benchmark (a lexical task — the query and the answer share vocabulary), hybrid did
**not** beat BM25 and was much slower:

| on ~3,000 docs | recall@1 | p50 |
| --- | --- | --- |
| BM25 + correction | 68.2% | 0.1 ms |
| Hybrid (BM25 + semantic) | 65.3% | 25 ms |

Mixing semantics dilutes a strong exact-word match, so on lexical queries BM25 wins. Hybrid earns its place on
**semantic / paraphrase** queries, where the words differ from the document — e.g. "car trouble" finds "the
vehicle would not start", which BM25 returns nothing for (`tests/test_hybrid.py`).

So: BM25 is the default; hybrid is there for when the query and the notes use different words. Shipping it off
by default, after measuring, is the honest call.
