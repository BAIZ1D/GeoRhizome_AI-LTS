#!/usr/bin/env python3
"""Phase 22-10 (D12): LLM bake-off helper. CI only; never run a model on the 8 GB dev Mac.

Subcommands
  load       --model F --out bench.json [--n-ctx 16384] [--runtime V --id ID --chat-template-mode M]
             Loads the GGUF in a child process, measures peak RSS, prefill and decode tok/s.
             Output is numeric/enum only: the error class name, never message or stack text.
             Speed prompts are synthetic Japanese filler generated here (no corpus text).
  aggregate  --legs DIR --out table.md
             Merge per-leg bench.json + QA summary.json + qa-metrics.jsonl into a markdown table.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

FILLER_UNIT = "道路の占用に関する許可の手続きと基準について、順を追って説明する。"
PREFILL_TOKENS = 8000
DECODE_TOKENS = 128
WORKER_TIMEOUT_S = 3000


def synthetic_filler(n_chars: int) -> str:
    reps = n_chars // len(FILLER_UNIT) + 1
    return (FILLER_UNIT * reps)[:n_chars]


def tok_per_s(n_tokens: int, seconds: float) -> float:
    return round(n_tokens / seconds, 3) if seconds > 0 and n_tokens > 0 else 0.0


def shape_result(*, cand_id: str, runtime: str, mode: str, load_ok: bool, error_class: Optional[str],
                 peak_rss_bytes: int, prefill_tokens: int, prefill_s: float,
                 decode_tokens: int, decode_s: float) -> Dict[str, Any]:
    return {
        "id": cand_id,
        "runtime": runtime,
        "chat_template_mode": mode,
        "load_ok": bool(load_ok),
        "error_class": error_class if not load_ok else None,
        "rss_gb": round(peak_rss_bytes / (1024 ** 3), 3) if load_ok else 0.0,
        "prefill_tps": tok_per_s(prefill_tokens, prefill_s) if load_ok else 0.0,
        "decode_tps": tok_per_s(decode_tokens, decode_s) if load_ok else 0.0,
        "prefill_tokens": prefill_tokens if load_ok else 0,
        "decode_tokens": decode_tokens if load_ok else 0,
    }


def p95(values: List[float]) -> float:
    if not values:
        return 0.0
    v = sorted(values)
    return v[min(len(v) - 1, math.ceil(0.95 * len(v)) - 1)]


def rate(ok: int, n: int) -> Optional[float]:
    return round(ok / n, 4) if n else None


def build_row(bench: Dict[str, Any], summary: Optional[Dict[str, Any]],
              timings_ms: List[float]) -> Dict[str, Any]:
    s = summary or {}
    return {
        "model": bench.get("id", "?"),
        "runtime": bench.get("runtime", "?"),
        "load_ok": bench.get("load_ok", False),
        "rss_gb": bench.get("rss_gb", 0.0),
        "prefill_tps": bench.get("prefill_tps", 0.0),
        "decode_tps": bench.get("decode_tps", 0.0),
        "qa_correct_rate": round(s["correct_rate"], 4) if "correct_rate" in s else None,
        "hallucinations": s.get("hallucinations"),
        "reasoning_rate": rate(s.get("reasoning_ok", 0), s.get("reasoning_n", 0)) if s else None,
        "long_ctx_rate": rate(s.get("long_ctx_ok", 0), s.get("long_ctx_n", 0)) if s else None,
        "p95_answer_s": round(p95(timings_ms) / 1000.0, 1) if timings_ms else None,
    }


COLUMNS = ["model", "runtime", "load_ok", "rss_gb", "prefill_tps", "decode_tps", "qa_correct_rate",
           "hallucinations", "reasoning_rate", "long_ctx_rate", "p95_answer_s"]


def render_table(rows: List[Dict[str, Any]]) -> str:
    def cell(v: Any) -> str:
        return "-" if v is None else str(v)
    out = ["| " + " | ".join(COLUMNS) + " |", "|" + "---|" * len(COLUMNS)]
    for r in rows:
        out.append("| " + " | ".join(cell(r.get(c)) for c in COLUMNS) + " |")
    return "\n".join(out) + "\n"


def _read_json(p: Path) -> Optional[Dict[str, Any]]:
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def aggregate(legs_dir: Path) -> List[Dict[str, Any]]:
    rows = []
    for d in sorted(p for p in legs_dir.iterdir() if p.is_dir()):
        bench = _read_json(d / "bench.json")
        if bench is None:
            continue
        timings: List[float] = []
        mp = d / "qa-metrics.jsonl"
        if mp.exists():
            for line in mp.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    try:
                        timings.append(float(json.loads(line).get("total_ms", 0)))
                    except (ValueError, TypeError):
                        pass
        rows.append(build_row(bench, _read_json(d / "summary.json"), timings))
    return rows


# ---------------------------------------------------------------- worker (needs llama_cpp, CI only)
def _worker(a: argparse.Namespace) -> int:
    import psutil
    from llama_cpp import Llama

    proc = psutil.Process()
    peak = [0]
    stop = threading.Event()

    def sample() -> None:
        while not stop.is_set():
            peak[0] = max(peak[0], proc.memory_info().rss)
            time.sleep(0.5)

    threading.Thread(target=sample, daemon=True).start()
    res: Dict[str, Any] = {"prefill_tokens": 0, "prefill_s": 0.0, "decode_tokens": 0, "decode_s": 0.0}
    err: Optional[str] = None
    ok = False
    try:
        llm = Llama(model_path=a.model, n_ctx=a.n_ctx, n_threads=os.cpu_count() or 4, verbose=False)
        ok = True
        ids = llm.tokenize(synthetic_filler(PREFILL_TOKENS * 3).encode("utf-8"), add_bos=False)[:PREFILL_TOKENS]
        prompt = llm.detokenize(ids).decode("utf-8", errors="ignore")
        t0 = time.perf_counter()
        for _ in llm.create_completion(prompt, max_tokens=1, temperature=0.0, stream=True):
            break
        res["prefill_s"] = time.perf_counter() - t0
        res["prefill_tokens"] = len(ids)
        llm.reset()
        n = 0
        t_first = t_last = 0.0
        for _ in llm.create_completion("数字を一から順に書き続けてください。一、二、三、", max_tokens=DECODE_TOKENS,
                                       temperature=0.0, stream=True):
            now = time.perf_counter()
            if n == 0:
                t_first = now
            t_last = now
            n += 1
        res["decode_tokens"] = max(n - 1, 0)
        res["decode_s"] = t_last - t_first
    except Exception as e:  # noqa: BLE001 - class name only, no message/stack text
        err = type(e).__name__
    stop.set()
    peak[0] = max(peak[0], proc.memory_info().rss)
    Path(a.out).write_text(json.dumps({"load_ok": ok and err is None, "error_class": err,
                                       "peak_rss_bytes": peak[0], **res}), encoding="utf-8")
    return 0


def _load(a: argparse.Namespace) -> int:
    tmp = Path(a.out).with_suffix(".worker.json")
    cmd = [sys.executable, os.path.abspath(__file__), "worker", "--model", a.model, "--out", str(tmp),
           "--n-ctx", str(a.n_ctx)]
    raw: Dict[str, Any] = {}
    try:
        p = subprocess.run(cmd, timeout=WORKER_TIMEOUT_S, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        raw = _read_json(tmp) or {"load_ok": False, "error_class": f"WorkerExit{p.returncode}"}
    except subprocess.TimeoutExpired:
        raw = {"load_ok": False, "error_class": "WorkerTimeout"}
    finally:
        tmp.unlink(missing_ok=True)
    out = shape_result(
        cand_id=a.id, runtime=a.runtime, mode=a.chat_template_mode,
        load_ok=raw.get("load_ok", False), error_class=raw.get("error_class"),
        peak_rss_bytes=raw.get("peak_rss_bytes", 0), prefill_tokens=raw.get("prefill_tokens", 0),
        prefill_s=raw.get("prefill_s", 0.0), decode_tokens=raw.get("decode_tokens", 0),
        decode_s=raw.get("decode_s", 0.0))
    Path(a.out).write_text(json.dumps(out), encoding="utf-8")
    print(f"load_ok={out['load_ok']} error_class={out['error_class']} rss_gb={out['rss_gb']} "
          f"prefill_tps={out['prefill_tps']} decode_tps={out['decode_tps']}")
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("load", "worker"):
        p = sub.add_parser(name)
        p.add_argument("--model", required=True)
        p.add_argument("--out", required=True)
        p.add_argument("--n-ctx", type=int, default=16384)
        if name == "load":
            p.add_argument("--id", default="?")
            p.add_argument("--runtime", default="?")
            p.add_argument("--chat-template-mode", default="gguf")
    ag = sub.add_parser("aggregate")
    ag.add_argument("--legs", required=True)
    ag.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    if a.cmd == "worker":
        return _worker(a)
    if a.cmd == "load":
        return _load(a)
    Path(a.out).write_text(render_table(aggregate(Path(a.legs))), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
