"""Full-text search from scratch (ADR 034): an inverted index scored with BM25, forgiving of typing mistakes.

BM25 scores a document by the query words it contains. A rare word counts for more than a common one, a
word repeated ten times counts for only a little more than twice, and long documents get no free advantage.

He types fast, so a query word that is in no document is matched to the closest words that are: first by
shared three-letter pieces (quick, finds candidates), then by edit distance (exact, decides).
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Iterable

import numpy as np

K1, B = 1.2, 0.75
WORD = re.compile(r"[a-z0-9]+(?:[.'+#-][a-z0-9+#]+)*[+#]*")
FUZZY_WEIGHT = 0.6  # a corrected word is a guess, so it counts for less than one he typed


def stem(word: str) -> str:
    """Light, on purpose: endings that change grammar but not meaning."""
    if len(word) > 4 and word.isalpha():
        for group in ((("ies", "y"), ("sses", "ss"), ("es", "e"), ("s", "")), (("ing", ""), ("ed", ""))):  # meetings, meeting, meet
            for end, new in group:
                if word.endswith(end) and len(word) - len(end) >= 3 and not (end == "s" and word.endswith(("ss", "us", "is"))):
                    word = word[: len(word) - len(end)] + new
                    break
        if len(word) > 3 and word[-1] == word[-2] and word[-1] not in "lsz":  # running -> runn -> run
            word = word[:-1]
        if len(word) > 4 and word.endswith("e"):  # scheduling and schedule both become schedul
            word = word[:-1]
    return word


def terms(text: str) -> list[str]:
    found = []
    for word in WORD.findall(text.lower()):
        found.append(stem(word))
        parts = re.split(r"[.'-]", word)
        if len(parts) > 1:  # "text-to-speech" is also text, speech
            found += [stem(p) for p in parts if len(p) > 1]
    return found


def pieces(word: str) -> set[str]:
    padded = f"^{word}$"
    return {padded[i:i + 3] for i in range(len(padded) - 2)}


def distance(a: str, b: str, limit: int) -> int:
    """Edits to turn a into b, counting swapped neighbours as one. Anything above limit is reported as limit + 1."""
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    before, row = [], list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        older, before, row = before, row, [i] + [0] * len(b)
        for j, y in enumerate(b, 1):
            row[j] = min(before[j] + 1, row[j - 1] + 1, before[j - 1] + (x != y))
            if i > 1 and j > 1 and x == b[j - 2] and a[i - 2] == y:
                row[j] = min(row[j], older[j - 2] + 1)
        if min(row) > limit:
            return limit + 1
    return min(row[-1], limit + 1)


class Index:
    def __init__(self, documents: Iterable[str]) -> None:
        lists: dict[str, tuple[list[int], list[int]]] = defaultdict(lambda: ([], []))
        lengths = []
        for number, text in enumerate(documents):
            words = terms(text)
            lengths.append(len(words))
            for word, count in Counter(words).items():
                ids, counts = lists[word]
                ids.append(number)
                counts.append(count)
        self.size = len(lengths)
        length = np.array(lengths or [0], dtype=np.float32)
        slow = K1 * (1 - B + B * length / max(float(length.mean()), 1e-9))
        # The score a word adds to a document never changes, so it is worked out once, here.
        self._lists: dict[str, tuple[np.ndarray, np.ndarray]] = {}
        for word, (ids, counts) in lists.items():
            i, c = np.array(ids, dtype=np.int32), np.array(counts, dtype=np.float32)
            rarity = np.log(1 + (self.size - len(ids) + 0.5) / (len(ids) + 0.5))
            self._lists[word] = i, (rarity * c * (K1 + 1) / (c + slow[i])).astype(np.float32)
        self._words = list(self._lists)
        by_piece: dict[str, list[int]] = defaultdict(list)
        for n, word in enumerate(self._words):
            for piece in pieces(word):
                by_piece[piece].append(n)
        self._by_piece = {p: np.array(ns, dtype=np.int32) for p, ns in by_piece.items()}

    def closest(self, word: str) -> list[str]:
        """Known words that this one is probably a mistyping of."""
        if len(word) < 4 or any(c.isdigit() for c in word):
            return []  # short words and numbers have too many neighbours
        limit = 1 if len(word) < 7 else 2
        lists = [self._by_piece[p] for p in pieces(word) if p in self._by_piece]
        if not lists:
            return []
        near, shared = np.unique(np.concatenate(lists), return_counts=True)
        likely = near[np.argsort(-shared, kind="stable")[:200]]
        found = [(distance(word, self._words[n], limit), -len(self._lists[self._words[n]][0]), self._words[n]) for n in likely]
        best = min((d for d, _, _ in found), default=limit + 1)
        return [w for d, _, w in sorted(found) if d == best <= limit][:3]

    def search(self, query: str, top: int = 10, fuzzy: bool = True) -> list[tuple[int, float]]:
        """(document number, score), best first. Empty if no word of the query matches anything."""
        if not self.size:
            return []
        scores = np.zeros(self.size, dtype=np.float32)
        for word in dict.fromkeys(terms(query)):
            if word in self._lists:
                ids, gains = self._lists[word]
                scores[ids] += gains
            elif fuzzy:
                for close in self.closest(word):
                    ids, gains = self._lists[close]
                    np.maximum.at(guess := np.zeros(self.size, dtype=np.float32), ids, FUZZY_WEIGHT * gains)
                    scores += guess
        top = min(top, self.size)
        best = np.argpartition(-scores, top - 1)[:top]
        best = best[np.lexsort((best, -scores[best]))]
        return [(int(n), float(scores[n])) for n in best if scores[n] > 0]


def rrf(rankings: list[list[int]], k: int = 60) -> list[int]:
    """Reciprocal-rank fusion: combine several ranked lists of document numbers into one, best first.
    A document ranked near the top of any list rises; one near the top of several rises most."""
    from collections import defaultdict
    score: dict[int, float] = defaultdict(float)
    for ranked in rankings:
        for rank, doc in enumerate(ranked):
            score[doc] += 1.0 / (k + rank + 1)
    return sorted(score, key=lambda d: -score[d])


class HybridIndex:
    """BM25 (words) fused with semantic similarity (meaning) via RRF. Semantic is optional (core/embed):
    if embeddings are not available, this behaves exactly like a plain BM25 Index (ADR 051)."""

    def __init__(self, documents: Iterable[str]) -> None:
        self.docs = list(documents)
        self.index = Index(self.docs)
        self._vecs: np.ndarray | None | bool = None  # None = not tried, False = unavailable, else the matrix

    @property
    def size(self) -> int:
        return self.index.size

    def _vectors(self) -> "np.ndarray | bool":
        if self._vecs is None:
            from core import embed
            vs = embed.embed(self.docs) if embed.available() else None
            if not vs:
                self._vecs = False
            else:
                m = np.asarray(vs, dtype=np.float32)
                self._vecs = m / (np.linalg.norm(m, axis=1, keepdims=True) + 1e-9)
        return self._vecs

    def search(self, query: str, top: int = 10, fuzzy: bool = True, semantic_query: str | None = None) -> list[tuple[int, float]]:
        pool = max(top * 5, 50)
        bm = self.index.search(query, top=pool, fuzzy=fuzzy)
        vecs = self._vectors()
        from core import embed
        qv = embed.embed([semantic_query or query]) if vecs is not False else None
        if vecs is False or not qv:
            return bm[:top]
        q = np.asarray(qv[0], dtype=np.float32)
        sims = vecs @ (q / (np.linalg.norm(q) + 1e-9))
        sem = [int(i) for i in np.argsort(-sims)[:pool] if sims[i] > 0.3]
        fused = rrf([[d for d, _ in bm], sem])
        return [(d, float(len(fused) - r)) for r, d in enumerate(fused[:top])]
