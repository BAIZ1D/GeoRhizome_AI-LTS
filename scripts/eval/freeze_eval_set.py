#!/usr/bin/env python3
"""Validate / freeze / verify the eval set (D-02). Model-free, stdlib only.

FREEZE_SCHEMA (shared with plans 15-04..15-09):
  queries.json : [{qid, lang:"ja"|"en", style:"chunk_derived"|"paraphrase"|
                   "colloquial"|"multi_chunk", text}]
  labels.json  : {qid: [{chunk_key, grade:int 0-3}]}
  chunk_key    = "{sha256(NFC(chunk_text))}:{sha256(source_bytes)}:{ordinal}"
  corpus_manifest.json : {docs:[{name,bytes,sha256}], chunk_count, chunk_size,
                          chunk_overlap, nfc:true, workspace_slug}
  frozen/<hash12>/{queries,labels,corpus_manifest}.json + FREEZE.json
  FREEZE.json  : {sha256, counts:{queries,en,ja,labels}, created, schema_version}
  sha256 = sha256 of canonical JSON (sort_keys, ensure_ascii=False, UTF-8, LF)
           of {"queries":..., "labels":..., "corpus_manifest":...}

All writes must land under a path segment named `eval-data` (gitignored).
Never commit query, label or document text.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import sys
import unicodedata
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

SCHEMA_VERSION = 1
EVAL_SEGMENT = "eval-data"
LANGS = {"ja", "en"}
STYLES = {"chunk_derived", "paraphrase", "colloquial", "multi_chunk"}
QUERY_KEYS = {"qid", "lang", "style", "text"}
STRICT_TOTAL = (100, 150)
STRICT_EN = (15, 25)
STRICT_JA_SHARE = 0.75
SPOTCHECK_N = 28
SPOTCHECK_SEED = 15
LEAK_MIN_LEN = 12
TEXT_KEYS = {"text", "chunk_text", "excerpt", "content"}


class FreezeError(ValueError):
    pass


# ------------------------------------------------------------------ hashing
def chunk_key(text: str, source_bytes: bytes, ordinal: int) -> str:
    t = unicodedata.normalize("NFC", text).encode("utf-8")
    return f"{hashlib.sha256(t).hexdigest()}:{hashlib.sha256(source_bytes).hexdigest()}:{ordinal}"


def canonical_json(obj: Any) -> bytes:
    s = json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return s.encode("utf-8")


def canonical_hash(obj: Any) -> str:
    return hashlib.sha256(canonical_json(obj)).hexdigest()


def in_eval_data(path: str) -> bool:
    return EVAL_SEGMENT in os.path.normpath(os.path.abspath(path)).split(os.sep)


def _require_eval_data(path: str) -> None:
    if not in_eval_data(path):
        raise FreezeError(f"refusing path outside a '{EVAL_SEGMENT}' segment: {path}")


def load_json(path: str) -> Any:
    with open(path, "rb") as f:
        raw = f.read()
    try:
        return json.loads(raw.decode("utf-8"))
    except UnicodeDecodeError as e:
        raise FreezeError(f"{path}: not valid UTF-8") from e


# ------------------------------------------------------------------ validate
def validate_queries(queries: Any, strict_count: bool = False) -> List[str]:
    """Return a list of problems (empty = ok)."""
    errs: List[str] = []
    if not isinstance(queries, list):
        return ["queries must be a list"]
    seen = set()
    for i, q in enumerate(queries):
        if not isinstance(q, dict):
            errs.append(f"[{i}] not an object")
            continue
        extra = set(q) - QUERY_KEYS
        missing = QUERY_KEYS - set(q)
        if extra:
            errs.append(f"[{i}] unknown keys {sorted(extra)}")
        if missing:
            errs.append(f"[{i}] missing keys {sorted(missing)}")
            continue
        if not isinstance(q["qid"], str) or not q["qid"]:
            errs.append(f"[{i}] bad qid")
        elif q["qid"] in seen:
            errs.append(f"[{i}] duplicate qid {q['qid']}")
        seen.add(q["qid"])
        if q["lang"] not in LANGS:
            errs.append(f"[{i}] lang not in ja/en")
        if q["style"] not in STYLES:
            errs.append(f"[{i}] bad style")
        if not isinstance(q["text"], str) or not q["text"].strip():
            errs.append(f"[{i}] empty text")
    if strict_count and not errs:
        n = len(queries)
        en = sum(1 for q in queries if q["lang"] == "en")
        if not STRICT_TOTAL[0] <= n <= STRICT_TOTAL[1]:
            errs.append(f"query count {n} outside {STRICT_TOTAL}")
        if not STRICT_EN[0] <= en <= STRICT_EN[1]:
            errs.append(f"en count {en} outside {STRICT_EN}")
        if n and (n - en) / n < STRICT_JA_SHARE:
            errs.append(f"ja share {(n - en) / n:.2f} < {STRICT_JA_SHARE}")
    return errs


def validate_labels(labels: Any, queries: List[Dict[str, Any]]) -> List[str]:
    errs: List[str] = []
    if not isinstance(labels, dict):
        return ["labels must be an object"]
    qids = {q["qid"] for q in queries}
    for qid, entries in labels.items():
        if qid not in qids:
            errs.append(f"unknown qid {qid}")
            continue
        if not isinstance(entries, list):
            errs.append(f"{qid}: entries must be a list")
            continue
        for j, e in enumerate(entries):
            if not isinstance(e, dict) or set(e) != {"chunk_key", "grade"}:
                errs.append(f"{qid}[{j}]: bad entry shape")
                continue
            if not isinstance(e["chunk_key"], str) or not e["chunk_key"]:
                errs.append(f"{qid}[{j}]: chunk_key must be non-empty string")
            g = e["grade"]
            if isinstance(g, bool) or not isinstance(g, int) or not 0 <= g <= 3:
                errs.append(f"{qid}[{j}]: grade must be int 0-3")
    for qid in sorted(qids):
        ents = labels.get(qid, [])
        if not any(isinstance(e, dict) and isinstance(e.get("grade"), int) and e["grade"] >= 1 for e in ents):
            errs.append(f"{qid}: no label with grade>=1")
    return errs


# ------------------------------------------------------------------ freeze / verify
def _bundle(queries: Any, labels: Any, manifest: Any) -> Dict[str, Any]:
    return {"queries": queries, "labels": labels, "corpus_manifest": manifest}


def freeze(queries: List[Dict[str, Any]], labels: Dict[str, Any], manifest: Dict[str, Any],
           out_dir: str, strict_count: bool = False) -> str:
    _require_eval_data(out_dir)
    errs = validate_queries(queries, strict_count)
    if not errs:
        errs = validate_labels(labels, queries)
    if errs:
        raise FreezeError("; ".join(errs[:10]))
    sha = canonical_hash(_bundle(queries, labels, manifest))
    dest = os.path.join(out_dir, "frozen", sha[:12])
    os.makedirs(dest, exist_ok=True)
    for name, obj in (("queries.json", queries), ("labels.json", labels), ("corpus_manifest.json", manifest)):
        with open(os.path.join(dest, name), "w", encoding="utf-8", newline="\n") as f:
            json.dump(obj, f, ensure_ascii=False, sort_keys=True, indent=1)
            f.write("\n")
    en = sum(1 for q in queries if q["lang"] == "en")
    meta_path = os.path.join(dest, "FREEZE.json")
    if os.path.exists(meta_path):
        return dest  # idempotent: same content, same dir, keep original timestamp
    meta = {
        "sha256": sha,
        "counts": {
            "queries": len(queries),
            "en": en,
            "ja": len(queries) - en,
            "labels": sum(len(v) for v in labels.values()),
        },
        "created": datetime.now(timezone.utc).isoformat(),
        "schema_version": SCHEMA_VERSION,
    }
    with open(meta_path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(meta, f, indent=1)
        f.write("\n")
    return dest


def verify(frozen_dir: str) -> Tuple[bool, str]:
    try:
        meta = load_json(os.path.join(frozen_dir, "FREEZE.json"))
        b = _bundle(*(load_json(os.path.join(frozen_dir, n)) for n in
                      ("queries.json", "labels.json", "corpus_manifest.json")))
    except (OSError, FreezeError, ValueError) as e:
        return False, f"unreadable: {e}"
    got = canonical_hash(b)
    if got != meta.get("sha256"):
        return False, f"hash mismatch: {got} != {meta.get('sha256')}"
    return True, got


def latest_frozen(eval_dir: str) -> str:
    root = os.path.join(eval_dir, "frozen")
    cands = [os.path.join(root, d) for d in os.listdir(root) if os.path.exists(os.path.join(root, d, "FREEZE.json"))]
    if not cands:
        raise FreezeError("no frozen set found")
    return max(cands, key=lambda p: load_json(os.path.join(p, "FREEZE.json")).get("created", ""))


# ------------------------------------------------------------------ spot-check
def merge_spotcheck(labels: Dict[str, List[Dict[str, Any]]], spot: Dict[str, List[Dict[str, Any]]],
                    queries: List[Dict[str, Any]]) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """User grades override Claude grades. Agreement over user-graded pairs
    (a pair absent from Claude labels counts as Claude grade 0)."""
    merged = {q: [dict(e) for e in ents] for q, ents in labels.items()}
    meta = {q["qid"]: q for q in queries}
    tot = {"all": [0, 0, 0]}  # n, exact, within1

    def bump(key: str, exact: bool, w1: bool) -> None:
        r = tot.setdefault(key, [0, 0, 0])
        r[0] += 1
        r[1] += exact
        r[2] += w1

    for qid, ents in spot.items():
        idx = {e["chunk_key"]: e for e in merged.setdefault(qid, [])}
        for e in ents:
            cg = idx[e["chunk_key"]]["grade"] if e["chunk_key"] in idx else 0
            ug = e["grade"]
            exact, w1 = cg == ug, abs(cg - ug) <= 1
            bump("all", exact, w1)
            if qid in meta:
                bump("lang:" + meta[qid]["lang"], exact, w1)
                bump("style:" + meta[qid]["style"], exact, w1)
            if e["chunk_key"] in idx:
                idx[e["chunk_key"]]["grade"] = ug
            else:
                merged[qid].append({"chunk_key": e["chunk_key"], "grade": ug})
    agree = {k: {"n": n, "exact": ex / n, "within1": w / n} for k, (n, ex, w) in tot.items() if n}
    return merged, agree


def spotcheck_sample(queries: List[Dict[str, Any]], labels: Dict[str, List[Dict[str, Any]]],
                     n: int = SPOTCHECK_N, seed: int = SPOTCHECK_SEED) -> List[Dict[str, Any]]:
    rng = random.Random(seed)
    strata: Dict[Tuple[str, str], List[str]] = {}
    for q in sorted(queries, key=lambda x: x["qid"]):
        strata.setdefault((q["lang"], q["style"]), []).append(q["qid"])
    for k in strata:
        rng.shuffle(strata[k])
    picked: List[str] = []
    keys = sorted(strata)
    while len(picked) < n and any(strata[k] for k in keys):
        for k in keys:
            if strata[k] and len(picked) < n:
                picked.append(strata[k].pop())
    out = []
    for qid in sorted(picked):
        ents = sorted(labels.get(qid, []), key=lambda e: (-e["grade"], e["chunk_key"]))[:5]
        out.append({"qid": qid, "chunk_keys": [e["chunk_key"] for e in ents]})
    return out


# ------------------------------------------------------------------ leak check
def _collect(obj: Any, texts: set, keys: set) -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k == "chunk_key" and isinstance(v, str):
                keys.add(v)
            elif k in TEXT_KEYS and isinstance(v, str):
                texts.add(unicodedata.normalize("NFC", v))
            else:
                _collect(v, texts, keys)
    elif isinstance(obj, list):
        for v in obj:
            _collect(v, texts, keys)


def leakcheck(tracked_file: str, eval_dir: str) -> List[str]:
    """Return leaked fragments (empty = clean)."""
    with open(tracked_file, "rb") as f:
        body = unicodedata.normalize("NFC", f.read().decode("utf-8", "replace"))
    texts: set = set()
    keys: set = set()
    for root, _d, files in os.walk(eval_dir):
        for fn in files:
            if fn.endswith(".json"):
                try:
                    _collect(load_json(os.path.join(root, fn)), texts, keys)
                except (FreezeError, ValueError):
                    continue
    hits: List[str] = []
    for k in keys:
        if len(k) >= LEAK_MIN_LEN and k in body:
            hits.append("chunk_key")
    for t in texts:
        t = t.strip()
        if len(t) < LEAK_MIN_LEN:
            continue
        for i in range(0, len(t) - LEAK_MIN_LEN + 1):
            if t[i:i + LEAK_MIN_LEN] in body:
                hits.append(f"text-fragment@{i}")
                break
    return hits


# ------------------------------------------------------------------ CLI
def _write_json(path: str, obj: Any) -> None:
    _require_eval_data(path)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1, sort_keys=True)
        f.write("\n")


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sp = ap.add_subparsers(dest="cmd", required=True)
    v = sp.add_parser("validate")
    v.add_argument("--queries", required=True)
    v.add_argument("--labels")
    v.add_argument("--strict-count", action="store_true")
    f = sp.add_parser("freeze")
    f.add_argument("--queries", required=True)
    f.add_argument("--labels", required=True)
    f.add_argument("--manifest", required=True)
    f.add_argument("--out-dir", required=True)
    f.add_argument("--strict-count", action="store_true")
    ve = sp.add_parser("verify")
    ve.add_argument("frozen_dir", nargs="?")
    ve.add_argument("--latest", action="store_true")
    ve.add_argument("--eval-dir")
    m = sp.add_parser("merge-spotcheck")
    m.add_argument("--queries", required=True)
    m.add_argument("--labels", required=True)
    m.add_argument("--spot", required=True, help="{qid:[{chunk_key,grade}]} user grades")
    m.add_argument("--out", required=True)
    m.add_argument("--agreement", required=True)
    lc = sp.add_parser("leakcheck")
    lc.add_argument("tracked_file")
    lc.add_argument("--eval-dir", required=True)
    s = sp.add_parser("spotcheck-sample")
    s.add_argument("--queries", required=True)
    s.add_argument("--labels", required=True)
    s.add_argument("--out", required=True)
    s.add_argument("--n", type=int, default=SPOTCHECK_N)
    s.add_argument("--seed", type=int, default=SPOTCHECK_SEED)
    a = ap.parse_args(argv)

    try:
        if a.cmd == "validate":
            q = load_json(a.queries)
            errs = validate_queries(q, a.strict_count)
            if a.labels and not errs:
                errs = validate_labels(load_json(a.labels), q)
            for e in errs:
                print("ERR", e, file=sys.stderr)
            print("ok" if not errs else f"{len(errs)} problems")
            return 1 if errs else 0
        if a.cmd == "freeze":
            dest = freeze(load_json(a.queries), load_json(a.labels), load_json(a.manifest),
                          a.out_dir, a.strict_count)
            print(dest)
            return 0
        if a.cmd == "verify":
            d = latest_frozen(a.eval_dir) if a.latest else a.frozen_dir
            if not d:
                print("need frozen_dir or --latest --eval-dir", file=sys.stderr)
                return 2
            ok, msg = verify(d)
            print(("OK " if ok else "FAIL ") + msg)
            return 0 if ok else 1
        if a.cmd == "merge-spotcheck":
            merged, agree = merge_spotcheck(load_json(a.labels), load_json(a.spot), load_json(a.queries))
            _write_json(a.out, merged)
            _write_json(a.agreement, agree)
            print(json.dumps(agree.get("all"), ensure_ascii=False))
            return 0
        if a.cmd == "leakcheck":
            hits = leakcheck(a.tracked_file, a.eval_dir)
            for h in hits[:10]:
                print("LEAK", h, file=sys.stderr)
            return 1 if hits else 0
        if a.cmd == "spotcheck-sample":
            _write_json(a.out, spotcheck_sample(load_json(a.queries), load_json(a.labels), a.n, a.seed))
            return 0
    except FreezeError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 2
    return 2


if __name__ == "__main__":
    sys.exit(main())
