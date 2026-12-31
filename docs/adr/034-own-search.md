# ADR 034: Our own BM25 index with spelling correction for recall

Status: accepted, 2026-12-31.

## Decision

- `core/search.py` is an inverted index with BM25 scores worked out in advance. A word that is in no document is matched to the closest known words.
- It is used for recall, the command table, playbooks, code explanation and research passages.

## Why

Measured on 84,577 real package descriptions (`evals/search`): correction brings recall@1 on mistyped questions from 29.5% to 38.3%, where perfectly typed ones reach 40.1%, with a median of 3 ms.

## Limits

It matches words, not meaning: "car" does not find "vehicle". Embeddings would, at the price of another model in 4 GB of graphics memory.
