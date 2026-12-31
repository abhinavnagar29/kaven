"""Optional semantic embeddings for hybrid search (ADR 051).

Uses fastembed (an ONNX model, bge-small, 384-dim) that runs locally on the CPU -- no API, no GPU, no torch.
It is optional on purpose (ADR 034 chose BM25 alone so TRAVO needs no extra model to run): if fastembed or
its model is not present, `available()` is False and search falls back to BM25 only.
"""
from __future__ import annotations

import threading

MODEL = "BAAI/bge-small-en-v1.5"  # 384-dim, ~130 MB ONNX, CPU
_lock = threading.Lock()
_model = None
_tried = False


def _get():  # noqa: ANN202
    global _model, _tried
    if _model is None and not _tried:
        with _lock:
            if _model is None and not _tried:
                _tried = True
                try:
                    import os
                    os.environ.setdefault("HF_HUB_DISABLE_IMPLICIT_TOKEN", "1")  # the model is public; never send a stored (maybe expired) token
                    os.environ.pop("HF_TOKEN", None)
                    from fastembed import TextEmbedding
                    _model = TextEmbedding(model_name=MODEL)
                except Exception:  # noqa: BLE001 - not installed, no model, no network on first use
                    _model = None
    return _model


def available() -> bool:
    """Hybrid search is opt-in: on only when TRAVO_HYBRID is set and the model actually loads. BM25 is the
    default because, measured, mixing in semantics does not help a lexical query and adds latency (ADR 051)."""
    import os
    if not os.environ.get("TRAVO_HYBRID"):
        return False
    return _get() is not None


def embed(texts: list[str]) -> list[list[float]] | None:
    """One vector per text, or None if embeddings are not available here."""
    model = _get()
    if model is None or not texts:
        return None if model is None else []
    return [v.tolist() for v in model.embed(list(texts))]
