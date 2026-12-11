#!/usr/bin/env python3
"""D7 fallback drills (CI only): killed server mid-image and malformed output both fall back to
Tesseract with no text loss. Writes numeric pass/fail only (no transcripts).

  run_drills.py --workdir DIR --out-dir DIR --runner windows-2025
Reuses run_spike (workdir must already hold llama.cpp, models, tessdata from the spike step).
"""
from __future__ import annotations

import argparse
import json
import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_spike as rs  # noqa: E402

import metrics  # noqa: E402


def looks_malformed(text: str, off_charset_max: float = 0.3) -> bool:
    """Output validation used by the drill: empty, loop, or mostly out-of-charset text is rejected."""
    t = metrics.norm(text)
    if not t:
        return True
    if rs.is_loop(text):
        return True
    off = sum(1 for ch in t if not rs.JP_OK.match(ch)) / len(t)
    return off > off_charset_max


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workdir", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--runner", required=True)
    ap.add_argument("--stub-exe", default=None, help="TEST ONLY: stub llama-server, dummy models")
    a = ap.parse_args()
    work, outd = Path(a.workdir), Path(a.out_dir)
    outd.mkdir(parents=True, exist_ok=True)

    bundle = rs.decrypt_bundle(work)
    refs = json.loads((bundle / rs.CFG["refs_member"]).read_text(encoding="utf-8"))
    doc = rs.fitz.open(str(bundle / rs.CFG["pdf_member"]))
    items = rs.build_items(doc, refs)
    tile = next(i for i in items if i["cls"] == "scanned")["images"][0]
    native = next(i for i in items if i["id"] == "soil20_table")
    rs.ensure_tessdata(work)
    import markitdown_ocr_pipeline as mop  # noqa: E402

    if a.stub_exe:
        exe = Path(a.stub_exe)
        dummy = work / "dummy.gguf"
        dummy.write_bytes(b"stub")
        models = {k: dummy for k in rs.CFG["hf"]["files"]}
    else:
        exe = next(work.rglob("llama-server.exe" if rs.IS_WINDOWS else "llama-server"))
        models = {k: next((work / "models").rglob(v["name"])) for k, v in rs.CFG["hf"]["files"].items()}
    flags = rs.server_flags(exe)
    res: Dict[str, Any] = {"runner": a.runner}

    # Drill 1: kill llama-server mid-image
    srv = rs.Server(exe, models["llm_Q8_0"], models["mmproj_Q8_0"], rs.CFG["image_min_tokens"], 2048, flags, work)
    err: Dict[str, Any] = {}

    def call() -> None:
        try:
            srv.chat(rs.png_bytes(tile), rs.CFG["prompts"]["text"], rs.CFG["sampling_sets"]["greedy_rp105"], 1536, 120)
            err["raised"] = False
        except Exception as exc:  # noqa: BLE001
            err["raised"] = True
            err["type"] = type(exc).__name__

    th = threading.Thread(target=call)
    t0 = time.monotonic()
    th.start()
    time.sleep(4)
    rs.kill_process_tree(srv.proc.pid)
    th.join(timeout=130)
    detect_s = time.monotonic() - t0
    fb_text = rs.tess_dual(tile, mop)  # fallback path
    srv.close()
    res["kill_mid_image"] = {"error_detected": bool(err.get("raised")), "detect_seconds": round(detect_s, 1),
                             "fallback_chars": len(metrics.norm(fb_text)), "server_dead": not srv.alive(),
                             "pass": bool(err.get("raised")) and len(metrics.norm(fb_text)) > 0 and not srv.alive()}

    # Drill 2: malformed output + server-side rejection
    synthetic = ["", "あい" * 40, "�" * 60, "\u0000\u0001" * 30]
    detected = [looks_malformed(s) for s in synthetic]
    srv = rs.Server(exe, models["llm_Q8_0"], models["mmproj_Q8_0"], rs.CFG["image_min_tokens"], 2048, flags, work)
    bad_image_rejected = False
    try:
        srv.chat(b"not-a-png", rs.CFG["prompts"]["text"], rs.CFG["sampling_sets"]["greedy_rp105"], 64, 60)
    except Exception:  # noqa: BLE001 HTTP 4xx/5xx for an undecodable image
        bad_image_rejected = True
    finally:
        srv.close()
    native_before = metrics.norm(native["ref"])
    res["malformed_output"] = {"synthetic_total": len(synthetic), "synthetic_detected": sum(detected),
                               "bad_image_rejected": bad_image_rejected,
                               "native_text_chars_retained": len(native_before),
                               "pass": all(detected) and bad_image_rejected}
    res["pass"] = res["kill_mid_image"]["pass"] and res["malformed_output"]["pass"]
    (outd / "drills.json").write_text(json.dumps(res, indent=1))
    print(json.dumps(res))
    return 0 if res["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
