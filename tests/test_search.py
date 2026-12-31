"""core/search.py against slow, obvious versions of the same maths."""
import math
import random

import pytest

from core.search import B, K1, Index, distance, stem, terms

DOCS = ["the cat sat on the mat", "a cat and a dog", "dogs chase cats", "scheduling meetings with the professor", "", "C++ and python3 programming"]


def plain_bm25(docs, query):
    words = [terms(d) for d in docs]
    average = sum(map(len, words)) / len(docs)
    scores = []
    for w in words:
        score = 0.0
        for q in dict.fromkeys(terms(query)):
            n = sum(q in x for x in words)
            f = w.count(q)
            score += math.log(1 + (len(docs) - n + .5) / (n + .5)) * f * (K1 + 1) / (f + K1 * (1 - B + B * len(w) / average))
        scores.append(score)
    return scores


def test_scores_equal_the_formula():
    rng = random.Random(1)
    vocabulary = ["alpha", "beta", "gamma", "delta", "omega", "sigma", "kappa"]
    docs = [" ".join(rng.choices(vocabulary, k=rng.randrange(1, 12))) for _ in range(60)]
    for _ in range(40):
        query = " ".join(rng.choices(vocabulary, k=3))
        want = plain_bm25(docs, query)
        got = Index(docs).search(query, 60)
        assert {n for n, _ in got} == {n for n, s in enumerate(want) if s > 0}
        assert all(s == pytest.approx(want[n], rel=1e-4) for n, s in got)
        assert [s for _, s in got] == sorted((s for _, s in got), reverse=True)


@pytest.mark.parametrize("a,b", [("schedule", "scheduling"), ("meeting", "meetings"), ("study", "studies"), ("run", "running"), ("file", "files"), ("plan", "planned")])
def test_forms_of_a_word_match(a, b):
    assert stem(a) == stem(b)


def test_c_plus_plus_and_hyphens_are_words():
    assert "c++" in terms("I know C++.") and {"text", "speech"} <= set(terms("text-to-speech"))


def test_distance_agrees_with_the_textbook_version():
    def slow(a, b):
        d = {(i, j): i or j for i in range(len(a) + 1) for j in range(len(b) + 1) if not i or not j}
        for i in range(1, len(a) + 1):
            for j in range(1, len(b) + 1):
                d[i, j] = min(d[i - 1, j] + 1, d[i, j - 1] + 1, d[i - 1, j - 1] + (a[i - 1] != b[j - 1]))
                if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                    d[i, j] = min(d[i, j], d[i - 2, j - 2] + 1)
        return d[len(a), len(b)]
    rng = random.Random(2)
    for _ in range(3000):
        a, b = ("".join(rng.choices("abc", k=rng.randrange(7))) for _ in range(2))
        assert distance(a, b, 2) == min(slow(a, b), 3)


def test_mistyped_words_are_corrected_but_unknown_ones_are_not():
    index = Index(DOCS)
    assert index.search("profesor")[0][0] == 3 and index.search("shceduling")[0][0] == 3
    assert index.search("blood group") == [] and index.search("profesor", fuzzy=False) == []
    assert index.search("") == [] and Index([]).search("cat") == []


def test_a_typed_word_beats_a_corrected_one():
    assert Index(["dogs bark", "docs load"]).search("docs")[0][0] == 1
