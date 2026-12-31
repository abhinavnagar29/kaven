"""Hybrid search: BM25 fused with semantic similarity (ADR 051). Semantic is optional."""
import pytest

from core import embed
from core.search import HybridIndex, Index, rrf


def test_rrf_blends_rankings():
    assert rrf([[3, 1, 2], [1, 4]])[0] == 1  # top of both lists wins


def test_falls_back_to_bm25_when_embeddings_off():
    # conftest sets TRAVO_DISABLE_EMBED=1, so this must equal a plain BM25 search
    docs = ["alpha beta gamma", "delta epsilon zeta"]
    assert HybridIndex(docs).search("alpha") == Index(docs).search("alpha")


def test_semantic_finds_meaning_that_words_miss(monkeypatch):
    monkeypatch.setenv("TRAVO_HYBRID", "1")
    if not embed.available():
        pytest.skip("embedder (fastembed) not installed")
    docs = ["the vehicle would not start this morning", "a recipe for banana bread", "the cat sat on the mat"]
    assert not Index(docs).search("car trouble")  # BM25: no word in common
    hits = HybridIndex(docs).search("car trouble", semantic_query="car trouble")
    assert hits and hits[0][0] == 0  # hybrid: the 'vehicle' document comes first
