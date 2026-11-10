#!/usr/bin/env python3
"""Labeling toolchain for the phase-15 eval set (D-01).

Subcommands (all paths must contain an `eval-data` segment; stdout = counts only):
  split    pool.json + chunks.json + query_sources.json + queries -> label_batches/batch-NNN.json, status.json
  status   counts of pending/done batches and remaining judgments
  merge    label_batches/labels-NNN.json -> labels.draft.json, dropped.json (qids), queries.pruned.json
  coverage pool_by_arm.json + labels.draft.json -> coverage.json

There is deliberately no reword or re-pool facility (W12): bad queries are dropped only.
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import sys
import unicodedata
from typing import Any, Dict, List, Optional

EXCERPT_CHARS = 300
DEFAULT_TOKEN_BUDGET = 16000
MAX_QUERIES_PER_BATCH = 3
POOL_DEPTH = 10
COVERAGE_DEPTHS = (10, 30, 50)
MIN_PRUNED = 100
EN_RANGE = (15, 25)
EVAL_SEGMENT = "eval-data"


class LabelError(Exception):
    pass


def _require_eval_data(path: str) -> None:
    if EVAL_SEGMENT not in os.path.normpath(os.path.abspath(path)).split(os.sep):
        raise LabelError(f"refusing path outside a '{EVAL_SEGMENT}' segment")


def _load(path: str) -> Any:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _write(path: str, obj: Any) -> None:
    _require_eval_data(path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1, sort_keys=True)
    os.replace(tmp, path)


_META_RE = re.compile(r"^\s*<document_metadata>.*?</document_metadata>\s*", re.S)


def excerpt(text: str) -> str:
    """First EXCERPT_CHARS of the NFC chunk body; the shared ingest metadata
    header carries no relevance signal and is stripped first."""
    return _META_RE.sub("", unicodedata.normalize("NFC", text or ""), count=1)[:EXCERPT_CHARS]


def est_tokens(ex: str) -> float:
    return len(ex) / 1.5 + 20


def _chunk_text(chunks: Dict[str, Any], key: str) -> str:
    v = chunks.get(key)
    if isinstance(v, dict):
        return str(v.get("text", ""))
    return str(v or "")


def split(pool: Dict[str, List[str]], chunks: Dict[str, Any], query_sources: Dict[str, List[str]],
          queries: List[Dict[str, Any]], token_budget: int = DEFAULT_TOKEN_BUDGET,
          max_queries: int = MAX_QUERIES_PER_BATCH) -> List[Dict[str, Any]]:
    items = []
    for q in sorted(queries, key=lambda x: x["qid"]):
        qid = q["qid"]
        keys = sorted(set(pool.get(qid, [])) | set(query_sources.get(qid, [])))
        missing = [k for k in keys if k not in chunks]
        if missing:
            raise LabelError(f"{qid}: {len(missing)} pooled chunk_keys not in chunks.json")
        ch = [{"chunk_key": k, "excerpt": excerpt(_chunk_text(chunks, k))} for k in keys]
        cost = sum(est_tokens(c["excerpt"]) for c in ch) + est_tokens(q["text"])
        items.append(({"qid": qid, "lang": q.get("lang"), "text": q["text"], "chunks": ch}, cost))
    batches: List[Dict[str, Any]] = []
    cur: List[Dict[str, Any]] = []
    cur_cost = 0.0
    for item, cost in items:
        if cur and (len(cur) >= max_queries or cur_cost + cost > token_budget):
            batches.append({"queries": cur, "est_tokens": round(cur_cost)})
            cur, cur_cost = [], 0.0
        cur.append(item)
        cur_cost += cost
    if cur:
        batches.append({"queries": cur, "est_tokens": round(cur_cost)})
    for i, b in enumerate(batches, 1):
        b["batch"] = f"{i:03d}"
    return batches


def batch_keys(batch: Dict[str, Any]) -> Dict[str, List[str]]:
    return {q["qid"]: sorted(c["chunk_key"] for c in q["chunks"]) for q in batch["queries"]}


def check_labels(batch: Dict[str, Any], labels: Dict[str, Any]) -> None:
    name = batch["batch"]
    want = batch_keys(batch)
    got_q = {k for k in labels if k != "truncated_judgments"}
    if got_q != set(want):
        raise LabelError(f"batch {name}: qid set mismatch")
    for qid, keys in want.items():
        ents = labels[qid]
        got = sorted(e["chunk_key"] for e in ents)
        if got != keys:
            raise LabelError(f"batch {name}: {qid} chunk_key set mismatch (extra or missing)")
        for e in ents:
            g = e.get("grade")
            if not isinstance(g, int) or isinstance(g, bool) or not 0 <= g <= 3:
                raise LabelError(f"batch {name}: {qid} invalid grade")


def merge(batches: List[Dict[str, Any]], labels_files: Dict[str, Dict[str, Any]],
          queries: List[Dict[str, Any]]) -> Dict[str, Any]:
    merged: Dict[str, List[Dict[str, Any]]] = {}
    truncated = 0
    for b in batches:
        lab = labels_files.get(b["batch"])
        if lab is None:
            raise LabelError(f"batch {b['batch']}: labels file missing")
        check_labels(b, lab)
        truncated += int(lab.get("truncated_judgments", 0) or 0)
        for qid in batch_keys(b):
            merged[qid] = sorted(({"chunk_key": e["chunk_key"], "grade": e["grade"]} for e in lab[qid]),
                                 key=lambda e: e["chunk_key"])
    dropped = sorted(q for q, ents in merged.items() if not any(e["grade"] >= 1 for e in ents))
    dropped += sorted(q["qid"] for q in queries if q["qid"] not in merged)
    pruned = [q for q in queries if q["qid"] not in set(dropped)]
    labels = {q["qid"]: merged[q["qid"]] for q in pruned}
    en = sum(1 for q in pruned if q.get("lang") == "en")
    if len(pruned) < MIN_PRUNED:
        raise LabelError(f"pruned count {len(pruned)} < {MIN_PRUNED}")
    if not EN_RANGE[0] <= en <= EN_RANGE[1]:
        raise LabelError(f"en count {en} outside {EN_RANGE}")
    return {"labels": labels, "dropped": dropped, "pruned": pruned, "truncated_judgments": truncated}


def coverage(pool_by_arm: Dict[str, Dict[str, List[str]]], labels: Dict[str, List[Dict[str, Any]]],
             arm_outputs: Optional[Dict[str, Dict[str, List[str]]]] = None) -> Dict[str, Any]:
    ranked = arm_outputs or pool_by_arm
    out: Dict[str, Any] = {"arms": {}, "grade_histogram": {str(g): 0 for g in range(4)}}
    for ents in labels.values():
        for e in ents:
            out["grade_histogram"][str(e["grade"])] += 1
    for arm, per_q in ranked.items():
        res = {}
        for k in COVERAGE_DEPTHS:
            tot = hit = 0
            for qid, keys in per_q.items():
                if qid not in labels:
                    continue
                judged = {e["chunk_key"] for e in labels[qid]}
                top = keys[:k]
                tot += len(top)
                hit += sum(1 for c in top if c in judged)
            res[str(k)] = (hit / tot) if tot else 1.0
        out["arms"][arm] = res
    bad = [a for a, r in out["arms"].items() if r["10"] != 1.0]
    if bad:
        raise LabelError(f"depth-10 coverage != 1.0 for arms {sorted(bad)}")
    out["note"] = "Recall@30/50 treat unjudged chunks beyond depth 10 as non-relevant: lower bounds."
    return out


def _status_path(ev: str) -> str:
    return os.path.join(ev, "label_batches", "status.json")


def _load_batches(ev: str) -> List[Dict[str, Any]]:
    return [_load(p) for p in sorted(glob.glob(os.path.join(ev, "label_batches", "batch-*.json")))]


def _queries(path: str) -> List[Dict[str, Any]]:
    q = _load(path)
    return q["queries"] if isinstance(q, dict) else q


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["split", "status", "merge", "coverage"])
    ap.add_argument("--eval-dir", required=True)
    ap.add_argument("--queries", default=None)
    ap.add_argument("--token-budget", type=int, default=DEFAULT_TOKEN_BUDGET)
    ap.add_argument("--arm-outputs", default=None, help="optional {arm:{qid:[chunk_key]}} for depth 30/50")
    a = ap.parse_args(argv)
    ev = a.eval_dir
    try:
        _require_eval_data(ev)
        qpath = a.queries or os.path.join(ev, "queries.draft.json")
        if a.cmd == "split":
            batches = split(_load(os.path.join(ev, "pool.json")), _load(os.path.join(ev, "chunks.json")),
                            _load(os.path.join(ev, "query_sources.json")), _queries(qpath), a.token_budget)
            status = {}
            for b in batches:
                _write(os.path.join(ev, "label_batches", f"batch-{b['batch']}.json"), b)
                status[b["batch"]] = "pending"
            _write(_status_path(ev), status)
            print(json.dumps({"batches": len(batches),
                              "judgments": sum(len(q["chunks"]) for b in batches for q in b["queries"])}))
        elif a.cmd == "status":
            st = _load(_status_path(ev))
            for p in glob.glob(os.path.join(ev, "label_batches", "labels-*.json")):
                m = re.search(r"labels-(\d+)\.json$", p)
                if m and m.group(1) in st:
                    n = m.group(1)
                    st[n] = "done"
            _write(_status_path(ev), st)
            pend = [b for b, s in st.items() if s != "done"]
            rem = sum(len(q["chunks"]) for b in _load_batches(ev) if b["batch"] in pend for q in b["queries"])
            print(json.dumps({"pending": len(pend), "done": len(st) - len(pend), "total": len(st),
                              "judgments_remaining": rem}))
        elif a.cmd == "merge":
            batches = _load_batches(ev)
            lf = {}
            for p in glob.glob(os.path.join(ev, "label_batches", "labels-*.json")):
                m = re.search(r"labels-(\d+)\.json$", p)
                if m:
                    lf[m.group(1)] = _load(p)
            r = merge(batches, lf, _queries(qpath))
            _write(os.path.join(ev, "labels.draft.json"), r["labels"])
            _write(os.path.join(ev, "dropped.json"), r["dropped"])
            _write(os.path.join(ev, "queries.pruned.json"), r["pruned"])
            print(json.dumps({"retained": len(r["pruned"]), "dropped": len(r["dropped"]),
                              "truncated_judgments": r["truncated_judgments"]}))
        else:
            labels = _load(os.path.join(ev, "labels.draft.json"))
            arm_out = _load(a.arm_outputs) if a.arm_outputs else None
            cov = coverage(_load(os.path.join(ev, "pool_by_arm.json")), labels, arm_out)
            tj = 0
            for p in glob.glob(os.path.join(ev, "label_batches", "labels-*.json")):
                tj += int(_load(p).get("truncated_judgments", 0) or 0)
            cov["truncated_judgments"] = tj
            _write(os.path.join(ev, "coverage.json"), cov)
            print(json.dumps({"arms": len(cov["arms"]), "histogram": cov["grade_histogram"]}))
    except LabelError as e:
        print(f"[label_batches] {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
