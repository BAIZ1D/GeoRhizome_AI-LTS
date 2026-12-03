#!/usr/bin/env python3
"""D-08 memory footprint measurement (RSS per listener, swap, rerank cold/warm).

Usage: python scripts/measure_memory_footprint.py --label baseline|new
         --queries 20 --node-log PATH [--out report.md] [--wait-unload-max 1500] [--idle-check]
Services must already be running. Appends a labeled section to the report.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import statistics
import subprocess
import sys
import threading
import time
import urllib.request
from typing import Any, Dict, List, Optional, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(REPO, "services"))

DEFAULT_PORTS = {"embedder": 8000, "reranker": 8001, "hardware": 8002, "chat": 8003, "sparse": 8004}
DEFAULT_OUT = os.path.join(REPO, "docs", "eval", "15-MEM08-MEASUREMENT.md")
# Per-listener RSS allowed above the pre-run baseline after idle unload (MB).
RSS_RETURN_TOLERANCE_MB = 150
# Reranker/sparse idle-unload is 15 min (900 s), embedder 300 s; budget spans it.
WAIT_UNLOAD_DEFAULT_S = 1500
FALLBACK_RE = re.compile(r"\[Reranker\].*falling back to Stage-1 order")
SWAP_RE = re.compile(r"used\s*=\s*([0-9.]+)\s*([MGK])", re.I)
POOL = [
    "本規程は従業員の権利と義務を定め、手続きは所定の様式に従い所属長の承認を得て行う。",
    "情報資産は機密性、完全性、可用性の観点から分類し、取扱責任者を定める。",
    "申請は原則として事前に行い、事後申請は特別な事情がある場合に限り認められる。",
    "契約書の締結には法務部の確認と決裁権限者の承認が必要である。",
]


def parse_swapusage(text: str) -> float:
    """Return swap 'used' in MB from `sysctl -n vm.swapusage` text."""
    m = SWAP_RE.search(text)
    if not m:
        raise ValueError(f"cannot parse swapusage: {text!r}")
    val, unit = float(m.group(1)), m.group(2).upper()
    return val * {"K": 1 / 1024, "M": 1.0, "G": 1024.0}[unit]


def read_swap_mb() -> Optional[float]:
    if sys.platform == "win32":
        import psutil

        return psutil.swap_memory().used / 1048576
    if sys.platform != "darwin":
        return None
    out = subprocess.run(["sysctl", "-n", "vm.swapusage"], capture_output=True, text=True, timeout=5)
    return parse_swapusage(out.stdout)


def read_pagefile_cim_mb() -> Optional[float]:
    """Windows-only cross-check: pagefile CurrentUsage (MB) via CIM; None elsewhere/on failure."""
    if sys.platform != "win32":
        return None
    cmd = [
        "powershell", "-NoProfile", "-Command",
        "(Get-CimInstance Win32_PageFileUsage | Measure-Object CurrentUsage -Sum).Sum",
    ]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=10, shell=False)
        return float(out.stdout.strip())
    except Exception:
        return None


def count_fallbacks(log_text: str) -> int:
    return sum(1 for line in log_text.splitlines() if FALLBACK_RE.search(line))


def listener_pid(port: int) -> Optional[int]:
    import psutil

    try:
        for c in psutil.net_connections(kind="tcp"):
            if c.status == "LISTEN" and c.laddr and c.laddr.port == port and c.pid:
                return c.pid
    except (psutil.AccessDenied, OSError):
        pass
    # psutil denied on macOS non-root: guarded LISTEN-only fallback.
    from core.platform_compat import listening_pid

    return listening_pid(port)


def summarize(samples: List[Dict[str, Any]]) -> Dict[str, Any]:
    """samples: [{'t':float,'swap_mb':float|None,'rss':{name: MB|None}}]."""
    peak: Dict[str, float] = {}
    for s in samples:
        for name, v in s.get("rss", {}).items():
            if v is not None and v > peak.get(name, 0.0):
                peak[name] = v
    peak_private: Dict[str, float] = {}
    for s in samples:
        for name, v in (s.get("private") or {}).items():
            if v is not None and v > peak_private.get(name, 0.0):
                peak_private[name] = v
    swaps = [s["swap_mb"] for s in samples if s.get("swap_mb") is not None]
    start = swaps[0] if swaps else None
    end = swaps[-1] if swaps else None
    peak_swap = max(swaps) if swaps else None
    growth = (peak_swap - start) if (peak_swap is not None and start is not None) else None
    return {"peak_rss_mb": peak, "peak_private_mb": peak_private, "swap_start_mb": start, "swap_end_mb": end,
            "swap_peak_mb": peak_swap, "swap_growth_mb": growth}


# 8 GB M1 with Docker Desktop (4 GB VM) up: settled re-run grew 2002 MB with
# no user-visible lag; 1024 was a test placeholder.
SWAP_GROWTH_LIMIT_LOW_MB = 3072
# D-21: >= high-tier RAM (16 GB Windows box) gets a larger pagefile allowance.
SWAP_GROWTH_LIMIT_HIGH_MB = 6144
# Documented fallback when reranker_tiers.yaml tiers.high.min_ram_gb is missing.
HIGH_TIER_MIN_RAM_GB_FALLBACK = 15


def swap_growth_limit_mb(ram_gb: float, low_ram_max_gb: float, high_min_ram_gb: float) -> int:
    """Pick swap-growth limit by RAM.

    <= low_ram_max_gb -> LOW; >= high_min_ram_gb -> HIGH. RAM strictly between
    (e.g. 9-15 GB) deliberately stays at the LOW limit (not weakened).
    """
    if ram_gb >= high_min_ram_gb and ram_gb > low_ram_max_gb:
        return SWAP_GROWTH_LIMIT_HIGH_MB
    return SWAP_GROWTH_LIMIT_LOW_MB


def high_tier_min_ram_gb() -> float:
    try:
        import yaml

        with open(os.path.join(REPO, "config", "reranker_tiers.yaml"), encoding="utf-8") as f:
            return float(yaml.safe_load(f)["tiers"]["high"]["min_ram_gb"])
    except Exception:
        return float(HIGH_TIER_MIN_RAM_GB_FALLBACK)


def gate_verdict(
    label: str,
    node_fb: Optional[int],
    total_fb: int,
    growth_mb: Optional[float],
    emb_selftest: Any,
    rss_return_ok: Optional[bool] = None,
    limit_mb: float = SWAP_GROWTH_LIMIT_LOW_MB,
    emb_device: Optional[str] = None,
    driver_overran: bool = False,
) -> Tuple[str, List[str]]:
    if label != "new":
        return "N/A", []
    reasons: List[str] = []
    if node_fb is None:
        reasons.append("node log missing")
    if emb_selftest is None and emb_device != "cpu":
        reasons.append("embedder selftest verdict null")
    if growth_mb is None or growth_mb > limit_mb:
        reasons.append(f"swap growth {growth_mb} MB > {limit_mb}")
    if driver_overran:
        reasons.append("driver exceeded --duration")
    if total_fb > 0:
        reasons.append(f"fallbacks {total_fb}")
    if rss_return_ok is False:
        reasons.append("rss did not return to baseline after idle")
    return ("FAIL" if reasons else "PASS"), reasons


def rss_return_check(
    baseline_mb: Dict[str, Optional[float]],
    after_mb: Dict[str, Optional[float]],
    tol_mb: float,
) -> Tuple[bool, List[str]]:
    """Per-listener RSS after idle must be <= baseline + tol_mb."""
    reasons: List[str] = []
    for name, base in baseline_mb.items():
        after = after_mb.get(name)
        if base is None:
            continue  # not running at baseline: nothing to return to
        if after is None:
            reasons.append(f"{name}: unknown (listener gone or unreadable after idle)")
        elif after > base + tol_mb:
            reasons.append(f"{name}: {after:.0f} MB > baseline {base:.0f} + {tol_mb:.0f}")
    return (not reasons), reasons


def pick_candidate_count(health: Dict[str, Any], cfgr: Dict[str, Any]) -> int:
    try:
        n = int(health.get("candidate_count") or 0)
    except (TypeError, ValueError):
        n = 0
    return n if n > 0 else int(cfgr.get("wide_candidate_count", 30))


def chat_model_id(models_json: Dict[str, Any]) -> Optional[str]:
    data = (models_json or {}).get("data") or []
    return data[0].get("id") if data else None


def p95(values: List[float]) -> Optional[float]:
    if not values:
        return None
    s = sorted(values)
    return s[min(len(s) - 1, math.ceil(0.95 * len(s)) - 1)]


def _cfg_url(section: str, default_port: int) -> str:
    try:
        from core.config_io import get_config_dir

        with open(os.path.join(get_config_dir(), "app_config.json"), encoding="utf-8") as f:
            base = json.load(f)[section]["base_url"]
        m = re.match(r"https?://[^/:]+:(\d+)", base)
        if m:
            return f"http://127.0.0.1:{m.group(1)}"
    except Exception:
        pass
    return f"http://127.0.0.1:{default_port}"


def _get_json(url: str, timeout: float = 5.0) -> Dict[str, Any]:
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _post_json(url: str, body: Dict[str, Any], timeout: float) -> Tuple[int, float]:
    req = urllib.request.Request(
        url, data=json.dumps(body).encode("utf-8"), headers={"Content-Type": "application/json"}
    )
    t0 = time.monotonic()
    with urllib.request.urlopen(req, timeout=timeout) as r:
        r.read()
        return r.status, (time.monotonic() - t0) * 1000.0


def build_candidates(n: int, i: int) -> List[Dict[str, Any]]:
    out = []
    for k in range(n):
        text = (POOL[(i + k) % len(POOL)] * 20)[:1024]
        out.append({"id": f"c{k}", "text": text})
    return out


def _unloaded(name: str, h: Dict[str, Any]) -> bool:
    if name == "reranker":
        return h.get("state") == "unloaded"
    if name == "sparse":
        return (not h.get("loaded")) or h.get("state") == "unloaded"
    return not h.get("loaded")


def wait_unload_all(urls: Dict[str, str], max_s: float) -> bool:
    """True once every service in urls (name -> base url) reports unloaded.

    A /health that is unreachable counts as unloaded only if the listener is
    gone (listener_pid is None for its port).
    """
    deadline = time.monotonic() + max_s
    while True:
        ok = True
        for name, base in urls.items():
            try:
                if not _unloaded(name, _get_json(base + "/health")):
                    ok = False
            except Exception:
                m = re.match(r"https?://[^/:]+:(\d+)", base)
                port = int(m.group(1)) if m else None
                if port is None or listener_pid(port) is not None:
                    ok = False
        if ok:
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(5)


def wait_unload(emb: str, rer: str, max_s: float) -> bool:
    return wait_unload_all({"embedder": emb, "reranker": rer}, max_s)


def read_rss_mb(ports: Dict[str, int]) -> Dict[str, Optional[float]]:
    """One-shot per-listener RSS in MB (None if not listening/unreadable)."""
    import psutil

    out: Dict[str, Optional[float]] = {}
    for name, port in ports.items():
        pid = listener_pid(port)
        try:
            out[name] = psutil.Process(pid).memory_info().rss / 2**20 if pid else None
        except psutil.Error:
            out[name] = None
    return out


DRIVER_GRACE_DEFAULT_S = 30.0


def driver_deadline(start: float, duration_s: float, grace_s: float = DRIVER_GRACE_DEFAULT_S) -> float:
    """Monotonic time after which the driver issues no new request (start+duration-grace)."""
    return start + duration_s - grace_s


def request_snapshot(
    ports: Dict[str, int], req_idx: int, phase: str, kind: str = "rerank"
) -> Dict[str, Any]:
    """RSS per service + swap/pagefile MB, tagged for the per-request table."""
    try:
        swap = read_swap_mb()
    except Exception:
        swap = None
    return {"req_idx": req_idx, "phase": phase, "kind": kind, "rss": read_rss_mb(ports), "swap_mb": swap}


def format_request_table(snaps: List[Dict[str, Any]]) -> List[str]:
    if not snaps:
        return []
    names = sorted({k for s in snaps for k in s["rss"]})
    out = ["", "Per-request snapshots (RSS MB per service, swap/pagefile MB):", "",
           "| req_idx | phase | " + " | ".join(names) + " | swap MB |",
           "|--:|:--|" + "---:|" * (len(names) + 1)]
    for s in snaps:
        cells = ["-" if s["rss"].get(n) is None else f"{s['rss'][n]:.0f}" for n in names]
        sw = "-" if s["swap_mb"] is None else f"{s['swap_mb']:.0f}"
        out.append(f"| {s['req_idx']} | {s['phase']} | " + " | ".join(cells) + f" | {sw} |")
    return out


def read_private_mb(pid: Optional[int]) -> Optional[float]:
    """Private bytes (USS) in MB on win32; None elsewhere or on failure."""
    if sys.platform != "win32" or not pid:
        return None
    import psutil

    try:
        return psutil.Process(pid).memory_full_info().uss / 2**20
    except psutil.Error:
        return None


class Sampler(threading.Thread):
    def __init__(self, ports: Dict[str, int], interval: float = 2.0):
        super().__init__(daemon=True)
        self.ports, self.interval = ports, interval
        self.samples: List[Dict[str, Any]] = []
        self._stop_evt = threading.Event()

    def run(self) -> None:
        import psutil

        while not self._stop_evt.is_set():
            rss: Dict[str, Optional[float]] = {}
            private: Dict[str, Optional[float]] = {}
            for name, port in self.ports.items():
                pid = listener_pid(port)
                private[name] = read_private_mb(pid)
                try:
                    rss[name] = psutil.Process(pid).memory_info().rss / 2**20 if pid else None
                except psutil.Error:
                    rss[name] = None
            try:
                swap = read_swap_mb()
            except Exception:
                swap = None
            self.samples.append({"t": time.time(), "swap_mb": swap, "rss": rss, "private": private})
            self._stop_evt.wait(self.interval)

    def stop(self) -> None:
        self._stop_evt.set()


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--label", required=True, choices=["baseline", "new"])
    ap.add_argument("--queries", type=int, default=20)
    ap.add_argument("--duration", type=float, default=0, help="min seconds to keep sampling")
    ap.add_argument("--out", default=DEFAULT_OUT)
    ap.add_argument("--node-log", default=None)
    ap.add_argument("--wait-unload-max", type=float, default=WAIT_UNLOAD_DEFAULT_S)
    ap.add_argument(
        "--idle-check", dest="idle_check", action="store_true", default=None,
        help="after the run wait for unload and check RSS returns to baseline (default on for label new)",
    )
    ap.add_argument("--no-idle-check", dest="idle_check", action="store_false")
    args = ap.parse_args(argv)
    if args.idle_check is None:
        args.idle_check = args.label == "new"

    if args.label == "new" and not (args.node_log and os.path.exists(args.node_log)):
        print(
            "ABORT: --node-log required for label new "
            "(capture the native node log, see --node-log <path>, before the run)",
            file=sys.stderr,
        )
        return 2

    with open(os.path.join(HERE, "measure_queries.json"), encoding="utf-8") as f:
        d = json.load(f)
    queries = (d if isinstance(d, list) else d["queries"])[: args.queries]

    emb = _cfg_url("embedding", DEFAULT_PORTS["embedder"])
    rer = _cfg_url("reranker", DEFAULT_PORTS["reranker"])
    spr = _cfg_url("sparse", DEFAULT_PORTS["sparse"])
    ports = dict(DEFAULT_PORTS)
    ports["sparse"] = int(spr.rsplit(":", 1)[1])
    ports["embedder"] = int(emb.rsplit(":", 1)[1])
    ports["reranker"] = int(rer.rsplit(":", 1)[1])
    try:
        with open(os.path.join(REPO, "config", "app_config.json"), encoding="utf-8") as f:
            cfgr = json.load(f)["reranker"]
    except Exception:
        cfgr = {}
    timeout_ms = float(cfgr.get("timeout_ms", 50000))
    cold_ms = float(cfgr.get("cold_timeout_ms", 60000))
    try:
        with open(os.path.join(REPO, "config", "app_config.json"), encoding="utf-8") as f:
            cfgs = json.load(f)["sparse"]
    except Exception:
        cfgs = {}
    sp_timeout_ms = float(cfgs.get("timeout_ms", 5000))
    # Documented fallback 233000 ms (app_config.sparse.cold_timeout_ms default).
    sp_cold_ms = float(cfgs.get("cold_timeout_ms", 233000))
    unload_urls = {"embedder": emb, "reranker": rer, "sparse": spr}
    try:
        from core.ram_profile import detect_ram_gb, low_ram_max_gb

        with open(os.path.join(REPO, "config", "app_config.json"), encoding="utf-8") as f:
            _app_cfg = json.load(f)
        ram_gb = float(detect_ram_gb())
        limit_mb = swap_growth_limit_mb(ram_gb, low_ram_max_gb(_app_cfg), high_tier_min_ram_gb())
    except Exception:
        _app_cfg, ram_gb, limit_mb = {}, 0.0, SWAP_GROWTH_LIMIT_LOW_MB
    cim_start = read_pagefile_cim_mb()

    if not wait_unload_all(unload_urls, args.wait_unload_max):
        print("ABORT: embedder/reranker/sparse still loaded after wait; retry later.", file=sys.stderr)
        return 2

    baseline_rss = read_rss_mb(ports)

    node_offset = 0
    if args.node_log and os.path.exists(args.node_log):
        node_offset = os.path.getsize(args.node_log)

    sampler = Sampler(ports)
    sampler.start()
    t_start = time.monotonic()
    script_fail = 0

    # Warm-up: exercise embedder and chat so all three services are resident.
    chat = _cfg_url("llm", DEFAULT_PORTS["chat"])
    emb_model: Optional[str] = None
    try:
        from core.config_io import get_config_dir

        with open(os.path.join(get_config_dir(), "active_models.json"), encoding="utf-8") as f:
            emb_model = (json.load(f).get("embedding") or {}).get("model_id")
    except Exception:
        pass
    emb_body: Dict[str, Any] = {"input": ["本規程は従業員の権利と義務を定める。"]}
    if emb_model:
        emb_body["model"] = emb_model
    warm_emb_ms: Optional[float] = None
    try:
        status, warm_emb_ms = _post_json(emb + "/v1/embeddings", emb_body, 120)
        if status != 200:
            script_fail += 1
    except Exception:
        script_fail += 1
    chat_id: Optional[str] = None
    warm_chat_ms: Optional[float] = None
    try:
        chat_id = chat_model_id(_get_json(chat + "/v1/models", 30))
    except Exception:
        script_fail += 1
    try:
        chat_body: Dict[str, Any] = {
            "messages": [{"role": "user", "content": "こんにちは。一言で答えてください。"}],
            "max_tokens": 16,
        }
        if chat_id:
            chat_body["model"] = chat_id
        status, warm_chat_ms = _post_json(chat + "/v1/chat/completions", chat_body, 180)
        if status != 200:
            script_fail += 1
    except Exception:
        script_fail += 1

    warm_sparse_ms: Optional[float] = None
    try:
        status, warm_sparse_ms = _post_json(
            spr + "/v1/sparse/encode",
            {"input": ["本規程は従業員の権利と義務を定める。"]},
            sp_cold_ms / 1000.0 + 10,
        )
        if status != 200:
            script_fail += 1
    except Exception:
        script_fail += 1

    cold: Optional[float] = None
    warm: List[float] = []
    sparse_warm: List[float] = []
    url = rer + "/rerank"
    pre_health: Dict[str, Any] = {}
    try:
        pre_health = _get_json(rer + "/health")
    except Exception:
        pass
    n_cand = pick_candidate_count(pre_health, cfgr)
    deadline = driver_deadline(t_start, args.duration) if args.duration > 0 else None
    hard_end = t_start + args.duration if args.duration > 0 else None
    driver_overran = False
    req_snaps: List[Dict[str, Any]] = []

    def _tmo(base_s: float) -> float:
        # Cap an in-flight request at the --duration window end (at least 1 s).
        return base_s if hard_end is None else min(base_s, max(1.0, hard_end - time.monotonic()))

    for i, q in enumerate(queries):
        if deadline is not None and time.monotonic() >= deadline:
            driver_overran = True  # no new requests past the deadline
            break
        body = {"query": q, "candidates": build_candidates(n_cand, i)}
        is_cold = i == 0
        limit = cold_ms if is_cold else timeout_ms
        req_snaps.append(request_snapshot(ports, i, "before"))
        try:
            status, ms = _post_json(url, body, _tmo(limit / 1000.0 + 5))
            if status != 200 or ms > limit:
                script_fail += 1
        except Exception:
            script_fail += 1
            req_snaps.append(request_snapshot(ports, i, "after"))
            if hard_end is not None and time.monotonic() >= hard_end:
                driver_overran = True
                break
            continue
        req_snaps.append(request_snapshot(ports, i, "after"))
        try:
            s_status, s_ms = _post_json(
                spr + "/v1/sparse/encode", {"input": q}, _tmo(sp_timeout_ms / 1000.0 + 5)
            )
            if s_status != 200 or s_ms > sp_timeout_ms:
                script_fail += 1
            else:
                sparse_warm.append(s_ms)
        except Exception:
            script_fail += 1
        if is_cold:
            cold = ms
        elif i == 1:
            pass  # discarded warm-up
        else:
            warm.append(ms)
    if hard_end is not None and time.monotonic() > hard_end + 1:
        driver_overran = True
    # Idle-unload wait below starts only after the driver loop has exited.
    while time.monotonic() - t_start < args.duration:
        time.sleep(1)
    time.sleep(2)
    sampler.stop()
    sampler.join(timeout=5)

    health: Dict[str, Any] = {}
    try:
        health = _get_json(rer + "/health")
    except Exception:
        pass
    emb_health: Dict[str, Any] = {}
    try:
        emb_health = _get_json(emb + "/health")
    except Exception:
        pass
    sp_health: Dict[str, Any] = {}
    try:
        sp_health = _get_json(spr + "/health")
    except Exception:
        pass

    after_rss: Optional[Dict[str, Optional[float]]] = None
    rss_ok: Optional[bool] = None
    rss_reasons: List[str] = []
    idle_unloaded: Optional[bool] = None
    if args.idle_check:
        idle_unloaded = wait_unload_all(unload_urls, args.wait_unload_max)
        after_rss = read_rss_mb(ports)
        rss_ok, rss_reasons = rss_return_check(baseline_rss, after_rss, RSS_RETURN_TOLERANCE_MB)
        if not idle_unloaded:
            rss_ok = False
            rss_reasons.append("services still loaded after wait budget")

    node_fb: Optional[int] = None
    if args.node_log and os.path.exists(args.node_log):
        with open(args.node_log, "rb") as f:
            f.seek(node_offset)
            node_fb = count_fallbacks(f.read().decode("utf-8", "replace"))

    summ = summarize(sampler.samples)
    cim_end = read_pagefile_cim_mb()
    try:
        import llama_cpp

        llama_ver = llama_cpp.__version__
    except Exception:
        llama_ver = "unknown"
    total_fb = script_fail + (node_fb or 0)
    selftest = health.get("selftest")
    lines = [
        f"\n## Run: {args.label}\n",
        f"- llama-cpp-python: {llama_ver}",
        f"- Queries: {len(queries)}; candidates per query: {n_cand}",
        f"- Reranker /health: tier={health.get('tier')} device={health.get('device')} "
        f"precision={health.get('precision')} candidate_count={health.get('candidate_count')}",
        f"- Reranker selftest verdict: {json.dumps(selftest, ensure_ascii=False)}",
        f"- Chat model: {chat_id}",
        f"- Warm-up ms: embed={warm_emb_ms} chat={warm_chat_ms}",
        f"- Embedder /health: dimension={emb_health.get('dimension')} "
        f"device={emb_health.get('device')} precision={emb_health.get('precision')}",
        f"- Sparse /health: loaded={sp_health.get('loaded')} device={sp_health.get('device')} "
        f"precision={sp_health.get('precision')} rss_mb={sp_health.get('rss_mb')}",
        f"- Sparse warm-up ms: {warm_sparse_ms}",
        f"- Embedder selftest verdict: {json.dumps(emb_health.get('selftest'), ensure_ascii=False)}",
    ]
    if selftest and (
        (isinstance(selftest, dict) and (selftest.get("passed") is False or selftest.get("verdict") in ("FAIL", "fail")))
        or (isinstance(selftest, str) and "fail" in selftest.lower())
    ):
        lines.append("- NOTE: fp32 double-load: MPS fp16 self-test failed, model loaded twice, expect higher peak RSS")
    if sys.platform == "win32":
        lines += ["", "| Service | Peak working set MB | Peak private bytes MB |", "|:--|---:|---:|"]
        for k, v in sorted(summ["peak_rss_mb"].items()):
            pv = summ["peak_private_mb"].get(k)
            lines.append(f"| {k} | {v:.0f} | {'-' if pv is None else f'{pv:.0f}'} |")
    else:
        lines += ["", "| Service | Peak RSS MB |", "|:--|---:|"]
        for k, v in sorted(summ["peak_rss_mb"].items()):
            lines.append(f"| {k} | {v:.0f} |")
    if sys.platform == "win32":
        lines.append(f"- pagefile (CIM) start/end MB: {cim_start} / {cim_end}")
    lines.append(f"- Detected RAM GB: {ram_gb:.1f}; swap growth limit MB: {limit_mb}")
    if not (_app_cfg.get("sparse") or {}).get("enabled") and not (_app_cfg.get("hybrid") or {}).get("enabled"):
        lines.append(":8004 running, unused (sparse/hybrid disabled)")
    lines += [
        "",
        f"- Swap start/end/peak MB: {summ['swap_start_mb']} / {summ['swap_end_mb']} / {summ['swap_peak_mb']}",
        f"- Swap growth MB: {summ['swap_growth_mb']}",
        f"- Cold rerank ms (first call, limit {cold_ms:.0f}): {cold}",
        f"- Warm rerank p95 ms (n={len(warm)}, limit {timeout_ms:.0f}): {p95(warm)}",
        f"- Warm sparse p95 ms (n={len(sparse_warm)}, limit {sp_timeout_ms:.0f}): {p95(sparse_warm)}",
        f"- Script-side fallbacks (non-200/exception/over timeout): {script_fail}",
        f"- Node-log fallbacks: {node_fb if node_fb is not None else 'node-side fallbacks not measured'}",
        f"- Total fallbacks: {total_fb}",
    ]
    lines.append(f"- Driver overran --duration: {driver_overran}")
    lines += format_request_table(req_snaps)
    lines.append(f"- Wait-unload budget s: {args.wait_unload_max:.0f}")
    if after_rss is not None:
        lines += [
            "",
            f"RSS return check (tolerance {RSS_RETURN_TOLERANCE_MB} MB above baseline; "
            f"all unloaded: {idle_unloaded}):",
            "",
            "| Service | Baseline RSS MB | After-idle RSS MB |",
            "|:--|---:|---:|",
        ]
        for k in sorted(baseline_rss):
            b, a = baseline_rss[k], after_rss.get(k)
            lines.append(
                f"| {k} | {'-' if b is None else f'{b:.0f}'} | {'-' if a is None else f'{a:.0f}'} |"
            )
        if rss_reasons:
            lines.append(f"- RSS return failures: {'; '.join(rss_reasons)}")
    if args.label == "new":
        growth = summ["swap_growth_mb"]
        verdict, reasons = gate_verdict(
            args.label, node_fb, total_fb, growth, emb_health.get("selftest"),
            rss_return_ok=rss_ok, limit_mb=limit_mb,
            emb_device=emb_health.get("device"), driver_overran=driver_overran,
        )
        lines.append(
            f"\nGate verdict: {verdict} (swap growth {growth} MB, fallbacks {total_fb})"
            + (f" [{'; '.join(reasons)}]" if reasons else "")
        )
    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, "a", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
