#!/usr/bin/env python3
"""Machine-check QA ground truth (D5): every all_of group must have >= 1 alternative that occurs
(normalised) in the extracted text of its source file; refuse questions may list `absent` strings
that must NOT occur. Text extraction = PyMuPDF only (no models). Prints ids only, never text.

Usage: verify_qa_keys.py [--data DIR]   (default: scripts/eval/qa/eval-data)
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Dict, List, Optional

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "ci" / "qa"))
from score_qa import norm  # noqa: E402

TYPES = {"fact", "flow", "refuse"}


def extract(pdf: Path) -> str:
    import pymupdf  # PyMuPDF; no model involved

    with pymupdf.open(str(pdf)) as d:
        return "\n".join(p.get_text() for p in d)


def check(qa: List[dict], texts: Dict[str, str]) -> List[str]:
    errs: List[str] = []
    for q in qa:
        qid = q.get("id", "?")
        if q.get("type") not in TYPES or q.get("path") not in ("attach", "embed") or q.get("lang") not in ("ja", "en"):
            errs.append(f"{qid}: bad schema fields")
            continue
        src = texts.get(q.get("file", ""))
        if src is None:
            errs.append(f"{qid}: unknown file")
            continue
        n = norm(src)
        if q["type"] == "refuse":
            if not q.get("absent"):
                errs.append(f"{qid}: refuse question needs `absent`")
            for s in q.get("absent", []):
                if norm(s) in n:
                    errs.append(f"{qid}: absent string occurs in source")
            continue
        if not q.get("all_of"):
            errs.append(f"{qid}: empty all_of")
        for gi, grp in enumerate(q.get("all_of", [])):
            if not any(norm(s) in n for s in grp):
                errs.append(f"{qid}: all_of group {gi} has no alternative in source")
    ids = [q.get("id") for q in qa]
    if len(ids) != len(set(ids)):
        errs.append("duplicate ids")
    return errs


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=str(HERE / "eval-data"))
    a = ap.parse_args(argv)
    data = Path(a.data)
    qa = json.loads((data / "qa.json").read_text(encoding="utf-8"))
    texts = {f: extract(data / f) for f in sorted({q.get("file") for q in qa}) if f and (data / f).is_file()}
    errs = check(qa, texts)
    for e in errs:
        print("FAIL", e)
    by = {}
    for q in qa:
        k = (q["path"], q["file"], q["type"])
        by[k] = by.get(k, 0) + 1
    print(f"{len(qa)} questions, {len(errs)} errors")
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main())
