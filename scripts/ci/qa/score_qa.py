#!/usr/bin/env python3
"""Deterministic QA scorer (D5/D6/D14). Stdlib only, metrics-only output (public repo).

Question schema: {id, path, file, type: fact|flow|refuse, lang, question, all_of: [[alt,...],...],
none_of: [...], source_page}. all_of = list of groups; every group needs >= 1 hit.
Metrics rows never contain question or answer text.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parents[3]
REFUSAL_PATH = ROOT / "config" / "refusal_phrases.json"
_THINK = re.compile(r"<think>.*?</think>", re.S | re.I)
_THINK_OPEN = re.compile(r"<think>.*\Z", re.S | re.I)
_QUOTE = re.compile(r"「([^」]{6,})」")


def load_refusals(path: Path = REFUSAL_PATH) -> Dict[str, str]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def strip_think(s: str) -> str:
    return _THINK_OPEN.sub("", _THINK.sub("", s or ""))


# CJK-radical glyphs some PDFs emit that NFKC does not fold (e.g. U+2ED1 in 警察署⻑)
_FOLD = {0x2ED1: "長"}


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKC", s or "").translate(_FOLD).lower()
    return "".join(c for c in s if unicodedata.category(c)[0] not in ("Z", "P", "C"))


def refused(answer: str, refusals: Optional[Dict[str, str]] = None) -> bool:
    refusals = refusals or load_refusals()
    a = norm(strip_think(answer))
    return any(norm(v) in a for v in refusals.values() if v)


def correct(answer: str, q: Dict[str, Any], refusals: Optional[Dict[str, str]] = None) -> bool:
    if q.get("type") == "refuse":
        return refused(answer, refusals)
    if refused(answer, refusals):
        return False  # refusing an answerable question is a miss
    a = norm(strip_think(answer))
    if not all(any(norm(s) in a for s in grp) for grp in q.get("all_of", [])):
        return False
    return not any(norm(s) in a for s in q.get("none_of", []))


def hallucination(answer: str, q: Dict[str, Any], refusals: Optional[Dict[str, str]] = None) -> bool:
    return q.get("type") == "refuse" and not refused(answer, refusals)


def quote_valid(answer: str, source_text: str) -> bool:
    src = norm(source_text)
    return all(norm(m) in src for m in _QUOTE.findall(strip_think(answer)))


def score_item(answer: str, q: Dict[str, Any], source_text: str = "", ms: float = 0.0,
               refusals: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    return {
        "id": q["id"],
        "type": q.get("type"),
        "pass": correct(answer, q, refusals),
        "refused": refused(answer, refusals),
        "hallucination": hallucination(answer, q, refusals),
        "quote_valid": quote_valid(answer, source_text) if source_text else True,
        "total_ms": ms,
        "answer_chars": len(answer or ""),
    }


def summarize(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    n = len(rows)
    ans = [r for r in rows if r.get("type") != "refuse"]
    ref = [r for r in rows if r.get("type") == "refuse"]
    ok = sum(1 for r in rows if r["pass"])
    return {
        "n": n,
        "correct_rate": ok / n if n else 0.0,
        "answerable_correct": sum(1 for r in ans if r["pass"]),
        "answerable_n": len(ans),
        "refuse_ok": sum(1 for r in ref if r["pass"]),
        "refuse_n": len(ref),
        "hallucinations": sum(1 for r in rows if r.get("hallucination")),
        # D12 bake-off slices (counts only): multi-step reasoning = flow questions,
        # long-context = attachment-path questions. "path" is added by main() from the QA set.
        "reasoning_n": sum(1 for r in rows if r.get("type") == "flow"),
        "reasoning_ok": sum(1 for r in rows if r.get("type") == "flow" and r["pass"]),
        "long_ctx_n": sum(1 for r in rows if r.get("path") == "attach"),
        "long_ctx_ok": sum(1 for r in rows if r.get("path") == "attach" and r["pass"]),
    }


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--qa", required=True)
    ap.add_argument("--answers", required=True, help="jsonl {id, answer, ms}")
    ap.add_argument("--out", required=True, help="metrics jsonl")
    ap.add_argument("--summary", required=True)
    a = ap.parse_args(argv)
    qs = {q["id"]: q for q in json.loads(Path(a.qa).read_text(encoding="utf-8"))}
    rows = []
    for line in Path(a.answers).read_text(encoding="utf-8").splitlines():
        if line.strip():
            r = json.loads(line)
            row = score_item(r.get("answer", ""), qs[r["id"]], r.get("source_text", ""), r.get("ms", 0))
            row["path"] = qs[r["id"]].get("path")
            rows.append(row)
    Path(a.out).write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    Path(a.summary).write_text(json.dumps(summarize(rows)), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
