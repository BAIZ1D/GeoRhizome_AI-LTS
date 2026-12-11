#!/usr/bin/env python3
"""D12 gate evaluator for the Phase 21 VLM spike (stdlib only; exit 1 on any failure).

Usage: check_vision_gate.py --metrics m.jsonl [m2.jsonl ...] [--baseline b.jsonl] [--gates gates.json]

Row fields (numeric/ids only, never transcripts): item, cls, variant, runner, w, h, tokens,
load_ms, encode_ms, decode_ms, rss_mb, cer, bag_cer, out_ref_rate, loop, fallback,
not_evaluated, base_cer (native rows). cls in picture_text | scanned | flowchart | native.
Baseline rows (variant "baseline") may be inside the metrics files or the --baseline file.
Per-image wall time = encode_ms + decode_ms (load_ms is the one-off server start, reported apart).
Only rows whose runner equals gates["runner"] count toward gating.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

HERE = Path(__file__).resolve().parent
GATES_PATH = HERE / "gates.json"
GATES_SHA256 = "8f1e22aba9159c562ba02dc7a1159272f16bba0f6607d0074664a83a3296b996"


def load_gates(path: Path = GATES_PATH, expected: str = GATES_SHA256) -> Dict[str, Any]:
    # normalise CRLF (Windows autocrlf checkout) so the hash is line-ending independent
    raw = Path(path).read_bytes().replace(b"\r\n", b"\n")
    got = hashlib.sha256(raw).hexdigest()
    if got != expected:
        raise SystemExit(f"gates.json tampered (D12 locked): sha256 {got} != {expected}")
    return json.loads(raw)


def read_jsonl(paths: List[str]) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for p in paths:
        for line in Path(p).read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def percentile(values: List[float], q: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    return s[max(0, math.ceil(q * len(s)) - 1)]


def _mean(v: List[float]) -> float:
    return sum(v) / len(v) if v else 0.0


def _wall_s(r: Dict[str, Any]) -> float:
    return (float(r.get("encode_ms", 0)) + float(r.get("decode_ms", 0))) / 1000.0


def evaluate(rows: List[Dict[str, Any]], gates: Dict[str, Any]) -> Dict[str, Any]:
    gated = [r for r in rows if r.get("runner") == gates["runner"]]
    base = [r for r in gated if r.get("variant") == "baseline" and r.get("cls") in gates["gated_classes"]]
    base_items = {r["item"]: float(r["cer"]) for r in base}
    variants = sorted({r["variant"] for r in gated if r.get("variant") != "baseline"})
    out: Dict[str, Any] = {"variants": {}, "best": None}
    for v in variants:
        vr = [r for r in gated if r["variant"] == v]
        skipped = [r for r in vr if r.get("not_evaluated")]
        done = [r for r in vr if not r.get("not_evaluated")]
        cer_rows = [r for r in done if r.get("cls") in gates["gated_classes"]]
        covered = {r["item"] for r in cer_rows}
        full = not skipped and bool(base_items) and set(base_items) <= covered
        b = _mean([base_items[i] for i in covered if i in base_items])
        c = _mean([float(r["cer"]) for r in cer_rows if r["item"] in base_items])
        red = (b - c) / b if b > 0 else 0.0
        # timed rows = one per llama-server call (a tile counts as an image); item-level score rows carry no timing
        vlm = [r for r in done if r.get("cls") in gates["gated_classes"] and "encode_ms" in r]
        scored = [r for r in done if r.get("cls") in gates["gated_classes"]]
        native = [r for r in done if r.get("cls") == "native"]
        res = {
            "fully_evaluated": full,
            "cer_reduction": red,
            "baseline_cer": b,
            "variant_cer": c,
            "out_of_ref": _mean([float(r.get("out_ref_rate", 0)) for r in cer_rows]),
            "p95_seconds": percentile([_wall_s(r) for r in vlm], 0.95),
            "peak_rss_gb": max([float(r.get("rss_mb", 0)) for r in vlm] or [0.0]) / 1024.0,
            "loops": sum(1 for r in scored if r.get("loop")),
            "native_regressions": sum(
                1 for r in native if float(r.get("cer", 0)) > float(r.get("base_cer", 0)) + 1e-9
            ),
        }
        res["gates"] = {
            "cer_reduction": res["cer_reduction"] >= gates["cer_reduction_min"],
            "out_of_ref": res["out_of_ref"] <= gates["out_of_ref_max"],
            "p95_seconds": res["p95_seconds"] <= gates["p95_seconds_max"],
            # an unmeasured (0) peak must never pass: sampler errors are swallowed in the runner
            "peak_rss_gb": 0.0 < res["peak_rss_gb"] <= gates["peak_rss_gb_max"],
            "loops": res["loops"] <= gates["loop_flagged_max"],
            "native_regression": res["native_regressions"] <= gates["native_text_regression"],
        }
        res["pass"] = full and all(res["gates"].values())
        res["not_evaluated"] = len(skipped)
        out["variants"][v] = res
    passing = [(r["variant_cer"], r["p95_seconds"], v) for v, r in out["variants"].items() if r["pass"]]
    if passing:
        out["best"] = min(passing)[2]
    return out


def render(result: Dict[str, Any], gates: Dict[str, Any]) -> str:
    lines = [
        f"| variant | full | cer_red (>= {gates['cer_reduction_min']}) | out_ref (<= {gates['out_of_ref_max']}) "
        f"| p95 s (<= {gates['p95_seconds_max']}) | rss GB (<= {gates['peak_rss_gb_max']}) | loops | native_reg | PASS |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for v, r in result["variants"].items():
        lines.append(
            f"| {v} | {r['fully_evaluated']} | {r['cer_reduction']:.3f} | {r['out_of_ref']:.3f} | "
            f"{r['p95_seconds']:.1f} | {r['peak_rss_gb']:.2f} | {r['loops']} | {r['native_regressions']} | {r['pass']} |"
        )
    lines.append(f"best passing variant: {result['best']}")
    return "\n".join(lines)


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--metrics", nargs="+", required=True)
    ap.add_argument("--baseline", nargs="*", default=[])
    ap.add_argument("--gates", default=str(GATES_PATH))
    a = ap.parse_args(argv)
    gates = load_gates(Path(a.gates))
    rows = read_jsonl(a.metrics) + read_jsonl(a.baseline)
    result = evaluate(rows, gates)
    print(render(result, gates))
    if not result["variants"]:
        print("FAIL: no gated (%s) rows" % gates["runner"])
        return 1
    if result["best"] is None:
        for v, r in result["variants"].items():
            failed = [g for g, ok in r["gates"].items() if not ok]
            if not r["fully_evaluated"]:
                failed.append("not_fully_evaluated")
            print(f"FAIL {v}: {', '.join(failed)}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
