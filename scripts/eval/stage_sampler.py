#!/usr/bin/env python3
"""Per-stage RSS/swap capture around an arbitrary command (measurement only).

Usage: stage_sampler.py --name <stage> --ports 8000,8001 \
         --out <...>/eval-data/stage-<name>.json -- <command argv...>

Measurement only: samples RSS of port listeners and swap every
1 s while the child runs, then writes one JSON file.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import subprocess
import sys
import threading
import time
from typing import Any, Dict, List, Optional

HERE = os.path.dirname(os.path.abspath(__file__))
_MEM_PATH = os.path.join(HERE, "..", "measure_memory_footprint.py")
_mem_mod: Any = None


def load_mem_module() -> Any:
    global _mem_mod
    if _mem_mod is None:
        spec = importlib.util.spec_from_file_location("measure_memory_footprint", _MEM_PATH)
        mod = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
        spec.loader.exec_module(mod)  # type: ignore[union-attr]
        _mem_mod = mod
    return _mem_mod


def out_path_ok(path: str) -> bool:
    return "eval-data" in os.path.normpath(os.path.abspath(path)).split(os.sep)


def _child_peak(pid: int, state: Dict[str, float], stop: threading.Event, interval: float) -> None:
    import psutil

    try:
        proc = psutil.Process(pid)
    except psutil.Error:
        return
    while not stop.is_set():
        try:
            total = proc.memory_info().rss
            for c in proc.children(recursive=True):
                try:
                    total += c.memory_info().rss
                except psutil.Error:
                    pass
            state["peak"] = max(state["peak"], total / 2**20)
        except psutil.Error:
            return
        stop.wait(interval)


def run_stage(name: str, ports: List[int], out: str, argv: List[str], interval: float = 1.0) -> Dict[str, Any]:
    if not out_path_ok(out):
        raise ValueError("--out must be under a path segment named eval-data")
    if not argv:
        raise ValueError("no command given")
    mem = load_mem_module()
    sampler = mem.Sampler({f"port{p}": p for p in ports}, interval=interval)
    sampler.start()
    t0 = time.monotonic()
    proc = subprocess.Popen(argv)  # argv list, never a shell
    state = {"peak": 0.0}
    stop = threading.Event()
    th = threading.Thread(target=_child_peak, args=(proc.pid, state, stop, interval), daemon=True)
    th.start()
    code = proc.wait()
    wall = time.monotonic() - t0
    stop.set()
    th.join(timeout=5)
    sampler.stop()
    sampler.join(timeout=5)
    summ = mem.summarize(sampler.samples)
    result: Dict[str, Any] = {
        "name": name,
        "wall_s": round(wall, 3),
        "exit_code": code,
        "peak_rss_mb": summ["peak_rss_mb"],
        "eval_proc_peak_rss_mb": round(state["peak"], 1),
        "swap_start_mb": summ["swap_start_mb"],
        "swap_peak_mb": summ["swap_peak_mb"],
        "swap_end_mb": summ["swap_end_mb"],
    }
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    return result


def main(argv: Optional[List[str]] = None) -> int:
    raw = list(sys.argv[1:] if argv is None else argv)
    if "--" not in raw:
        print("usage: stage_sampler.py --name N --ports P,.. --out F -- cmd...", file=sys.stderr)
        return 2
    i = raw.index("--")
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--name", required=True)
    ap.add_argument("--ports", default="")
    ap.add_argument("--out", required=True)
    args = ap.parse_args(raw[:i])
    ports = [int(p) for p in args.ports.split(",") if p.strip()]
    try:
        res = run_stage(args.name, ports, args.out, raw[i + 1:])
    except ValueError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 2
    return res["exit_code"]


if __name__ == "__main__":
    sys.exit(main())
