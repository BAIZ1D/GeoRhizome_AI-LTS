"""Stdlib-only vision spike metrics (CER, bag CER, hallucination, loops, edge P/R)."""
from __future__ import annotations

import re
import unicodedata
from collections import Counter
from typing import Iterable, List, Sequence, Tuple


def norm(text: str) -> str:
    """NFKC then drop all whitespace; punctuation kept."""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text or ""))


def _align(ref: str, hyp: str) -> Tuple[int, int]:
    """Levenshtein distance and insertion count (O(n*m))."""
    n, m = len(ref), len(hyp)
    prev = [(j, j) for j in range(m + 1)]  # (dist, insertions)
    for i in range(1, n + 1):
        cur = [(i, 0)]
        for j in range(1, m + 1):
            sub = prev[j - 1][0] + (ref[i - 1] != hyp[j - 1])
            dele = prev[j][0] + 1
            ins = cur[j - 1][0] + 1
            best = min(sub, dele, ins)
            if best == sub:
                cand = (sub, prev[j - 1][1])
            elif best == ins:
                cand = (ins, cur[j - 1][1] + 1)
            else:
                cand = (dele, prev[j][1])
            cur.append(cand)
        prev = cur
    return prev[m]


def cer(reference: str, hypothesis: str) -> float:
    r, h = norm(reference), norm(hypothesis)
    if not r:
        return 0.0 if not h else 1.0
    return _align(r, h)[0] / len(r)


def bag_cer(reference: str, hypothesis: str) -> float:
    """Order-free CER: multiset character difference over reference length."""
    r, h = Counter(norm(reference)), Counter(norm(hypothesis))
    total = sum(r.values())
    if not total:
        return 0.0 if not sum(h.values()) else 1.0
    missing = sum((r - h).values())
    extra = sum((h - r).values())
    return max(missing, extra) / total


def out_of_ref_rate(reference: str, hypothesis: str) -> float:
    """Fraction of hypothesis chars whose glyph never occurs in the reference."""
    r, h = set(norm(reference)), norm(hypothesis)
    if not h:
        return 0.0
    return sum(1 for c in h if c not in r) / len(h)


def insertion_rate(reference: str, hypothesis: str) -> float:
    r, h = norm(reference), norm(hypothesis)
    if not h:
        return 0.0
    return _align(r, h)[1] / len(h)


def has_loop(
    text: str,
    min_repeat_len: int = 2,
    max_repeat_len: int = 8,
    min_repeats: int = 5,
) -> bool:
    t = norm(text)
    for L in range(min_repeat_len, max_repeat_len + 1):
        pat = re.compile(r"(.{%d})\1{%d,}" % (L, min_repeats - 1))
        if pat.search(t):
            return True
    return False


def _edge_set(edges: Iterable[Sequence[str]]) -> set:
    return {(norm(e[0]), norm(e[1])) for e in edges}


def edge_prf(ref_edges, hyp_edges) -> Tuple[float, float, float]:
    ref, hyp = _edge_set(ref_edges), _edge_set(hyp_edges)
    tp = len(ref & hyp)
    p = tp / len(hyp) if hyp else 0.0
    r = tp / len(ref) if ref else 0.0
    f1 = 2 * p * r / (p + r) if p + r else 0.0
    return p, r, f1


def cer_cover(reference: str, hypothesis: str) -> float:
    """Coverage CER: edit distance of the reference against the best-matching substring of the hypothesis.

    For references that cover only part of a page (21-01 spread refs); extra hypothesis text outside the
    matched window is free (hallucination is tracked separately by out_of_ref_rate). Sellers algorithm.
    """
    r, h = norm(reference), norm(hypothesis)
    if not r:
        return 0.0 if not h else 1.0
    prev = [0] * (len(h) + 1)
    for i, rc in enumerate(r, 1):
        cur = [i] + [0] * len(h)
        for j, hc in enumerate(h, 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (rc != hc))
        prev = cur
    return min(prev) / len(r)
