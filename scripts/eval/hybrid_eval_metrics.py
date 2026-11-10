#!/usr/bin/env python3
"""Offline retrieval-eval metrics, paired bootstrap, D-05 decision rule, report.

Model-free: stdlib + numpy (bootstrap only). Never loads an ML model.

PER_QUERY_SCHEMA (shared with scripts/eval/hybrid_eval_driver.js, plan 15-04):
  queries.json : [{qid:str, lang:"ja"|"en",
                   style:"chunk_derived"|"paraphrase"|"colloquial"|"multi_chunk",
                   text:str}]
  labels.json  : {qid: [{chunk_key:str, grade:int 0-3}]}
                 chunk_key = "{sha256_text_nfc}:{sha256_source_bytes}:{ordinal}"
  corpus_manifest.json : {docs:[{name,bytes,sha256}], chunk_count, chunk_size,
                          chunk_overlap, nfc:true, workspace_slug}
  arm-<name>.json (driver output; list of records, or {"records": [...]}):
                 {qid, arm, ranked:[chunk_key...], scores:[...], pool_size,
                  ms:{embed,sparse,retrieve,rerank,total}, path, reason,
                  fallback:bool}
  stage-<name>.json (stage_sampler.py): {name, wall_s, exit_code, peak_rss_mb,
                  eval_proc_peak_rss_mb, swap_start_mb, swap_peak_mb, swap_end_mb}
  run-manifest.json: {decisional:bool, config_sha256, pool_size, ...}

Relevance for Recall/MRR: grade >= 1. nDCG gain = 2^grade - 1.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
from typing import Any, Dict, List, Optional, Sequence, Tuple

BOOTSTRAP_B = 10000
BOOTSTRAP_SEED = 15
CI_PERCENTILES = (2.5, 97.5)
REL_MIN_GRADE = 1
ARMS_ORDER = ["dense", "sparse", "rrf", "dense_rerank", "rrf_rerank"]
BASELINE_ARM = "dense_rerank"
CANDIDATE_ARM = "rrf_rerank"
RERANK_ARMS = {"dense_rerank", "rrf_rerank"}
TIER_NOTE = (
    "Decision applies to the 8 GB low tier, rerank pool = "
    "reranker.effective_candidate_count (15); medium-tier pool 30 not measured."
)
MULTIPLICITY_NOTE = "Two metrics at 95% each, no multiplicity correction, per D-05."
RSS_NOTE = (
    "RSS is a per-stage figure (each rerank arm is its own stage invocation); "
    "non-rerank arms report eval-process RSS only."
)
POOL_LIMITED_NOTE = (
    "pool_limited: reranked arms can return at most pool_size results, so "
    "Recall@k with k > pool_size is a lower bound."
)


# ---------------------------------------------------------------- metrics
def _relevant(grades: Dict[str, int]) -> set:
    return {k for k, g in grades.items() if g >= REL_MIN_GRADE}


def recall_at_k(ranked: Sequence[str], grades: Dict[str, int], k: int) -> float:
    rel = _relevant(grades)
    if not rel:
        raise ValueError("no relevant chunks for query")
    hits = len(rel.intersection(ranked[:k]))
    return hits / len(rel)


def _dcg(gs: Sequence[int]) -> float:
    return sum((2 ** g - 1) / math.log2(i + 2) for i, g in enumerate(gs))


def ndcg_at_k(ranked: Sequence[str], grades: Dict[str, int], k: int) -> float:
    gains = [grades.get(c, 0) for c in ranked[:k]]
    ideal = sorted(grades.values(), reverse=True)[:k]
    idcg = _dcg(ideal)
    if idcg == 0:
        raise ValueError("no graded-relevant chunks for query")
    return _dcg(gains) / idcg


def mrr_at_k(ranked: Sequence[str], grades: Dict[str, int], k: int = 10) -> float:
    rel = _relevant(grades)
    for i, c in enumerate(ranked[:k]):
        if c in rel:
            return 1.0 / (i + 1)
    return 0.0


def judged_coverage(ranked: Sequence[str], labeled_keys: Any, k: int) -> float:
    top = list(ranked[:k])
    if not top:
        return 0.0
    ks = set(labeled_keys)
    return sum(1 for c in top if c in ks) / len(top)


def pctl_nearest_rank(values: Sequence[float], q: float) -> Optional[float]:
    """Nearest-rank percentile, q in (0,1]; same convention as p95 in
    scripts/measure_memory_footprint.py."""
    if not values:
        return None
    s = sorted(values)
    return s[min(len(s) - 1, math.ceil(q * len(s)) - 1)]


def paired_bootstrap_ci(
    a: Sequence[float],
    b: Sequence[float],
    B: int = BOOTSTRAP_B,
    seed: int = BOOTSTRAP_SEED,
) -> Tuple[float, float, float]:
    """Paired bootstrap of mean(b - a). Returns (mean_delta, lo, hi)."""
    import numpy as np

    if len(a) != len(b) or len(a) == 0:
        raise ValueError("paired arrays must be equal-length and non-empty")
    d = np.asarray(b, dtype=float) - np.asarray(a, dtype=float)
    mean = float(d.mean())
    if np.all(d == d[0]):
        v = float(d[0])
        return v, v, v
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(d), size=(B, len(d)))
    means = d[idx].mean(axis=1)
    lo, hi = np.percentile(means, CI_PERCENTILES)
    return mean, float(lo), float(hi)


def decide(ndcg_ci: Tuple[float, float, float], recall_ci: Tuple[float, float, float]) -> Dict[str, Any]:
    """D-05: default-on only if BOTH paired-bootstrap lower bounds > 0 (strict)."""
    n_lo, r_lo = ndcg_ci[1], recall_ci[1]
    on = bool(n_lo > 0 and r_lo > 0)
    if on:
        reason = f"nDCG@10 lower bound {n_lo:.4f} > 0 and Recall@30 lower bound {r_lo:.4f} > 0"
    else:
        reason = (
            f"nDCG@10 lower bound {n_lo:.4f}, Recall@30 lower bound {r_lo:.4f}; "
            "both must be strictly > 0"
        )
    return {"default_on": on, "reason": reason}


# ---------------------------------------------------------------- aggregation
def _grades_for(labels: Dict[str, List[Dict[str, Any]]], qid: str) -> Dict[str, int]:
    return {e["chunk_key"]: int(e["grade"]) for e in labels.get(qid, [])}


def per_query_metrics(rec: Dict[str, Any], grades: Dict[str, int]) -> Dict[str, float]:
    r = rec.get("ranked", [])
    return {
        "recall@10": recall_at_k(r, grades, 10),
        "recall@30": recall_at_k(r, grades, 30),
        "recall@50": recall_at_k(r, grades, 50),
        "ndcg@5": ndcg_at_k(r, grades, 5),
        "ndcg@10": ndcg_at_k(r, grades, 10),
        "mrr@10": mrr_at_k(r, grades, 10),
    }


def summarize_arm(
    records: List[Dict[str, Any]],
    labels: Dict[str, List[Dict[str, Any]]],
    stage: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Aggregate one arm. Queries without any relevant label are skipped."""
    arm = records[0].get("arm") if records else None
    rows: List[Dict[str, float]] = []
    pools: List[int] = []
    totals: List[float] = []
    cov: List[float] = []
    reasons: Dict[str, int] = {}
    fb = 0
    for rec in records:
        g = _grades_for(labels, rec["qid"])
        if not _relevant(g):
            continue
        rows.append(per_query_metrics(rec, g))
        pools.append(int(rec.get("pool_size") or 0))
        t = (rec.get("ms") or {}).get("total")
        if t is not None:
            totals.append(float(t))
        cov.append(judged_coverage(rec.get("ranked", []), g.keys(), 10))
        if rec.get("fallback"):
            fb += 1
            rs = str(rec.get("reason") or "unknown")
            reasons[rs] = reasons.get(rs, 0) + 1
    n = len(rows)
    out: Dict[str, Any] = {"arm": arm, "n": n}
    for m in ("recall@10", "recall@30", "recall@50", "ndcg@5", "ndcg@10", "mrr@10"):
        out[m] = (sum(r[m] for r in rows) / n) if n else None
    pool = max(pools) if pools else 0
    out["pool_size"] = pool
    out["pool_limited"] = bool(arm in RERANK_ARMS and pool < 50)
    out["pool_limited_at"] = [k for k in (30, 50) if arm in RERANK_ARMS and pool < k]
    out["p50_ms"] = pctl_nearest_rank(totals, 0.50)
    out["p95_ms"] = pctl_nearest_rank(totals, 0.95)
    out["fallback_rate"] = (fb / len(records)) if records else 0.0
    out["fallback_reasons"] = reasons
    out["judged_coverage@10"] = (sum(cov) / len(cov)) if cov else None
    if stage:
        peaks = stage.get("peak_rss_mb") or {}
        out["peak_rss_mb"] = max([v for v in peaks.values() if v is not None] or [None]) if peaks else None
        out["eval_proc_peak_rss_mb"] = stage.get("eval_proc_peak_rss_mb")
    else:
        out["peak_rss_mb"] = None
        out["eval_proc_peak_rss_mb"] = None
    return out


def paired_vectors(
    base: List[Dict[str, Any]],
    cand: List[Dict[str, Any]],
    labels: Dict[str, List[Dict[str, Any]]],
    metric: str,
) -> Tuple[List[float], List[float]]:
    bm = {r["qid"]: r for r in base}
    a: List[float] = []
    b: List[float] = []
    for rec in sorted(cand, key=lambda r: r["qid"]):
        q = rec["qid"]
        g = _grades_for(labels, q)
        if q not in bm or not _relevant(g):
            continue
        a.append(per_query_metrics(bm[q], g)[metric])
        b.append(per_query_metrics(rec, g)[metric])
    return a, b


# ---------------------------------------------------------------- report
def _fmt(v: Any, nd: int = 4) -> str:
    if v is None:
        return "n/a"
    if isinstance(v, float):
        return f"{v:.{nd}f}"
    return str(v)


def render_report(
    arms: Dict[str, Dict[str, Any]],
    deltas: Dict[str, Tuple[float, float, float]],
    decision: Dict[str, Any],
    meta: Dict[str, Any],
) -> str:
    """Metrics-only markdown. Takes no query/chunk text: only qids-free
    aggregates, hashes and counts."""
    L: List[str] = ["# Hybrid retrieval eval report (metrics only)", ""]
    L += [
        f"- config sha256: {meta.get('config_sha256', 'n/a')}",
        f"- freeze sha256: {meta.get('freeze_sha256', 'n/a')}",
        f"- queries evaluated: {meta.get('n_queries', 'n/a')}",
        f"- bootstrap: B={meta.get('B', BOOTSTRAP_B)}, seed={meta.get('seed', BOOTSTRAP_SEED)}, "
        "percentile 2.5/97.5",
        f"- {TIER_NOTE}",
        f"- {meta.get('pilot_note', 'Pilot (first 20 qids) is for SD/CI projection and harness bugs only; final numbers come from the full run.')}",
        "",
        "## Arms",
        "",
        "| arm | n | R@10 | R@30 | R@50 | nDCG@5 | nDCG@10 | MRR@10 | pool | judged@10 | p50 ms | p95 ms | fallback | peak RSS MB |",
        "|:--|" + "---:|" * 13,  # aligned: plain |---|---| collides with corpus tables (leakcheck)
    ]
    for name in ARMS_ORDER:
        s = arms.get(name)
        if not s:
            continue
        flag = lambda m, k: _fmt(s[m]) + ("*" if k in s.get("pool_limited_at", []) else "")  # noqa: E731
        rss = s.get("peak_rss_mb")
        if rss is None:
            rss = s.get("eval_proc_peak_rss_mb")
        L.append(
            f"| {name} | {s['n']} | {_fmt(s['recall@10'])} | {flag('recall@30', 30)} | "
            f"{flag('recall@50', 50)} | {_fmt(s['ndcg@5'])} | {_fmt(s['ndcg@10'])} | "
            f"{_fmt(s['mrr@10'])} | {s['pool_size']} | {_fmt(s['judged_coverage@10'])} | "
            f"{_fmt(s['p50_ms'], 1)} | {_fmt(s['p95_ms'], 1)} | "
            f"{_fmt(s['fallback_rate'])} {json.dumps(s['fallback_reasons'], ensure_ascii=False)} | "
            f"{_fmt(rss, 0)} |"
        )
    L += ["", f"* {POOL_LIMITED_NOTE} Recall@30/50 are also lower bounds because only the top-10 per arm were labeled.", "", RSS_NOTE, ""]
    L += [
        f"## Paired deltas ({CANDIDATE_ARM} - {BASELINE_ARM})",
        "",
        "| metric | mean delta | CI low | CI high |",
        "|:--|" + "---:|" * 3,
    ]
    for m, (mean, lo, hi) in deltas.items():
        L.append(f"| {m} | {mean:.4f} | {lo:.4f} | {hi:.4f} |")
    L += ["", MULTIPLICITY_NOTE, "", "## Decision", ""]
    if not meta.get("decisional", True):
        L += ["NON-DECISIONAL: run was not under Node 18.18.0; default_on forced false.", "", "default_on: false"]
    else:
        L += [f"default_on: {'true' if decision['default_on'] else 'false'}", "", f"Reason: {decision['reason']}"]
    L.append("")
    return "\n".join(L)


# ---------------------------------------------------------------- check-decision
def parse_report_decision(text: str) -> Tuple[Optional[bool], bool]:
    """Return (default_on, non_decisional) parsed from a report."""
    non_dec = "NON-DECISIONAL" in text
    on: Optional[bool] = None
    for line in text.splitlines():
        s = line.strip().lower()
        if s.startswith("default_on:"):
            val = s.split(":", 1)[1].strip()
            if val in ("true", "false"):
                on = val == "true"
    return on, non_dec


def check_decision(report_text: str, configs: List[Dict[str, Any]]) -> Tuple[bool, str]:
    on, non_dec = parse_report_decision(report_text)
    if non_dec:
        return False, "report is NON-DECISIONAL"
    if on is None:
        return False, "report has no default_on line"
    for i, cfg in enumerate(configs):
        h = bool((cfg.get("hybrid") or {}).get("enabled"))
        if h != on:
            return False, f"config[{i}] hybrid.enabled={h} != report default_on={on}"
        if on and not bool((cfg.get("sparse") or {}).get("enabled")):
            return False, f"config[{i}] hybrid on but sparse.enabled is not true"
    return True, "ok"


# ---------------------------------------------------------------- CLI
def _load(path: str) -> Any:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _load_arm_records(runs: str) -> Dict[str, List[Dict[str, Any]]]:
    out: Dict[str, List[Dict[str, Any]]] = {}
    for fn in sorted(os.listdir(runs)):
        if fn.startswith("arm-") and fn.endswith(".json"):
            d = _load(os.path.join(runs, fn))
            recs = d["records"] if isinstance(d, dict) else d
            out[fn[4:-5]] = recs
    return out


def _load_stages(runs: str) -> Dict[str, Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}
    for fn in sorted(os.listdir(runs)):
        if fn.startswith("stage-") and fn.endswith(".json"):
            d = _load(os.path.join(runs, fn))
            out[d.get("name") or fn[6:-5]] = d
    return out


def _stage_for_arm(stages: Dict[str, Dict[str, Any]], arm: str) -> Optional[Dict[str, Any]]:
    for k, v in stages.items():
        if arm in k:
            return v
    return None


def cmd_report(args: argparse.Namespace) -> int:
    labels = _load(args.labels)
    manifest = _load(args.manifest) if args.manifest else {}
    rm_path = args.run_manifest or os.path.join(args.runs, "run-manifest.json")
    rm = _load(rm_path) if os.path.exists(rm_path) else {}
    recs = _load_arm_records(args.runs)
    stages = _load_stages(args.runs)
    arms = {a: summarize_arm(r, labels, _stage_for_arm(stages, a)) for a, r in recs.items()}
    deltas: Dict[str, Tuple[float, float, float]] = {}
    decision = {"default_on": False, "reason": "baseline or candidate arm missing"}
    if BASELINE_ARM in recs and CANDIDATE_ARM in recs:
        for m in ("ndcg@10", "recall@30"):
            a, b = paired_vectors(recs[BASELINE_ARM], recs[CANDIDATE_ARM], labels, m)
            deltas[m] = paired_bootstrap_ci(a, b, args.B, args.seed)
        decision = decide(deltas["ndcg@10"], deltas["recall@30"])
    decisional = bool(rm.get("decisional", False))
    if not decisional:
        decision = {"default_on": False, "reason": "NON-DECISIONAL run"}
    freeze_sha = None
    if args.freeze and os.path.exists(args.freeze):
        freeze_sha = _load(args.freeze).get("sha256")
    meta = {
        "config_sha256": rm.get("config_sha256"),
        "freeze_sha256": freeze_sha,
        "n_queries": max((s["n"] for s in arms.values()), default=0),
        "B": args.B,
        "seed": args.seed,
        "decisional": decisional,
        "chunk_count": manifest.get("chunk_count"),
    }
    text = render_report(arms, deltas, decision, meta)
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        f.write(text)
    print(f"wrote {args.out}; default_on={decision['default_on']}")
    return 0


def cmd_pilot(args: argparse.Namespace) -> int:
    labels = _load(args.labels)
    recs = _load_arm_records(args.runs)
    out: Dict[str, Any] = {}
    import numpy as np

    for m in ("ndcg@10", "recall@30"):
        a, b = paired_vectors(recs[BASELINE_ARM], recs[CANDIDATE_ARM], labels, m)
        d = np.asarray(b) - np.asarray(a)
        sd = float(d.std(ddof=1)) if len(d) > 1 else 0.0
        out[m] = {
            "n_pilot": len(d),
            "mean_delta": float(d.mean()),
            "sd": sd,
            "projected_halfwidth": {str(n): 1.96 * sd / math.sqrt(n) for n in args.n},
        }
    print(json.dumps(out, indent=2))
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    with open(args.report, encoding="utf-8") as f:
        text = f.read()
    ok, why = check_decision(text, [_load(c) for c in args.config])
    print(("OK: " if ok else "FAIL: ") + why)
    return 0 if ok else 1


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sp = ap.add_subparsers(dest="cmd", required=True)
    c = sp.add_parser("check-decision")
    c.add_argument("--report", required=True)
    c.add_argument("--config", action="append", required=True)
    c.set_defaults(fn=cmd_check)
    r = sp.add_parser("report")
    r.add_argument("--runs", required=True, help="dir with arm-*.json, stage-*.json, run-manifest.json")
    r.add_argument("--labels", required=True)
    r.add_argument("--manifest")
    r.add_argument("--run-manifest")
    r.add_argument("--freeze", help="FREEZE.json path")
    r.add_argument("--out", required=True)
    r.add_argument("--B", type=int, default=BOOTSTRAP_B)
    r.add_argument("--seed", type=int, default=BOOTSTRAP_SEED)
    r.set_defaults(fn=cmd_report)
    p = sp.add_parser("pilot")
    p.add_argument("--runs", required=True)
    p.add_argument("--labels", required=True)
    p.add_argument("--n", type=int, nargs="+", default=[100, 120, 150])
    p.set_defaults(fn=cmd_pilot)
    args = ap.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
