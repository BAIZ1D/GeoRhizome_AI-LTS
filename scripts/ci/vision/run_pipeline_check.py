#!/usr/bin/env python3
"""Phase 21 plan 10: end-to-end check of the SHIPPED integration (CI only, CPU, metrics only).

Runs the real collector pipeline (markitdown_ocr_pipeline.py --vision on|off) against the real
services/local_vision_server.py supervisor and a real llama-server on the encrypted 7-page set.
Checks (numeric rows only, never transcripts; the repo is public):
  b2        GET :8005/health is 200 with state "unloaded" right after launch, before any request
  scanned   scanned pages with vision on: supervisor never loads (zero /ocr) and output == vision off (D18)
  native    p14/p20 vision-on output keeps all vision-off text (additive sections only)
  edges     p14 output carries the geometry flowchart-edges section
  pictures  embedded picture strips: coverage CER vision on vs off, relative reduction >= D12 gate
  photos    generated photos: raw output length / accept-reject, proposed photo_max_chars
  fallback  supervisor stopped: output equals vision off
  docker    (ubuntu, informational) container -> host.docker.internal:8005 reachability
Exit 1 when a gating check fails. gates.json is only read (hash verified), never edited.

  run_pipeline_check.py --workdir DIR --out-dir DIR --runner windows-2025
TEST ONLY: --stub-exe STUB --bundle-dir DIR (plaintext pages_7.pdf + refs.json) skip downloads/decrypt.
"""
from __future__ import annotations

import argparse
import base64
import difflib
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import check_vision_gate as cvg  # noqa: E402
import run_spike as rs  # noqa: E402

import markitdown_ocr_pipeline as mop  # noqa: E402
import metrics  # noqa: E402
import vision_client  # noqa: E402

REPO = rs.REPO
MOP_PATH = REPO / "georhizome-ai-source" / "collector" / "utils" / "markitdown_ocr_pipeline.py"
SUP_PATH = REPO / "services" / "local_vision_server.py"
PORT = 8005
BASE = f"http://127.0.0.1:{PORT}"
PHOTO_TEXT = "これは画像理解の動作確認用に生成した文書です。" * 4  # native text layer so the page is not scanned
FIGURE_RE = re.compile(re.escape(mop.VLM_FIGURE_OPEN) + r"\n(.*?)\n" + re.escape(mop.VLM_FIGURE_CLOSE), re.S)
EDGES_RE = re.compile(re.escape(mop.EDGES_OPEN) + r".*?" + re.escape(mop.EDGES_CLOSE), re.S)


def log(msg: str) -> None:
    print(f"[pipeline +{(time.monotonic() - rs.T0) / 60:5.1f}m] {msg}", flush=True)


# ---------------------------------------------------------------- http / supervisor
def http_json(method: str, url: str, body: Optional[Dict[str, Any]] = None, timeout: float = 10.0) -> Tuple[int, Any]:
    req = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None, method=method,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read().decode("utf-8") or "null")
    except urllib.error.HTTPError as e:
        return e.code, None


class Supervisor:
    def __init__(self, cfg_dir: Path, log_path: Path) -> None:
        self.cfg_dir, self.log_path = cfg_dir, log_path
        self.proc: Optional[subprocess.Popen] = None
        self.rss_max = 0.0
        self._stop = threading.Event()

    def start(self) -> None:
        env = dict(os.environ, GEORHIZOME_CONFIG_DIR=str(self.cfg_dir), PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
        self.proc = subprocess.Popen([sys.executable, str(SUP_PATH)], cwd=str(REPO), env=env,
                                     stdout=open(self.log_path, "wb"), stderr=subprocess.STDOUT, **rs.detached_popen_kwargs())
        threading.Thread(target=self._poll, daemon=True).start()

    def _poll(self) -> None:
        while not self._stop.wait(2.0):
            try:
                _s, h = http_json("GET", BASE + "/health", None, 3.0)
                if isinstance(h, dict) and h.get("rss_mb"):
                    self.rss_max = max(self.rss_max, float(h["rss_mb"]))
            except Exception:  # noqa: BLE001
                pass

    def health(self) -> Tuple[int, Dict[str, Any]]:
        s, h = http_json("GET", BASE + "/health", None, 5.0)
        return s, h if isinstance(h, dict) else {}

    def wait_first_health(self, timeout: float = 90.0) -> Tuple[int, Dict[str, Any]]:
        end = time.time() + timeout
        while time.time() < end:
            try:
                return self.health()
            except Exception:  # noqa: BLE001
                if self.proc is not None and self.proc.poll() is not None:
                    break
                time.sleep(1.0)
        return 0, {}

    def stop(self) -> None:
        self._stop.set()
        try:
            http_json("POST", BASE + "/unload", {}, 30.0)  # llama-server child is detached; unload it first
        except Exception:  # noqa: BLE001
            pass
        if self.proc is not None:
            rs.kill_process_tree(self.proc.pid)
            try:
                self.proc.wait(timeout=20)
            except Exception:  # noqa: BLE001
                pass


# ---------------------------------------------------------------- pipeline helpers
def run_pipeline(pdf: Path, vision: bool, base_url: str = BASE) -> Tuple[Dict[int, str], float, int]:
    """(page_no -> markdown, wall seconds, stderr 'VLM picture dropped' count). stderr text is never logged."""
    env = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8", VISION_BASE_PATH=base_url)
    t0 = time.monotonic()
    r = subprocess.run([sys.executable, str(MOP_PATH), str(pdf), "--vision", "on" if vision else "off"], capture_output=True,
                       env=env, cwd=str(REPO), timeout=5400)
    wall = time.monotonic() - t0
    if r.returncode != 0:
        last = (r.stderr.decode("utf-8", "replace").strip().splitlines() or ["?"])[-1]
        raise RuntimeError(f"pipeline rc={r.returncode} ({last.split(':')[0][:60]})")
    text = r.stdout.decode("utf-8", "replace")
    return split_pages(text), wall, r.stderr.decode("utf-8", "replace").count("VLM picture dropped")


def split_pages(text: str) -> Dict[int, str]:
    """page_no -> markdown. Windows text-mode stdout turns \\n into \\r\\n, so normalise first."""
    text = text.replace("\r\n", "\n")
    return {int(m.group(1)): m.group(2) for m in re.finditer(r"<!-- Page (\d+) -->\n(.*?)(?=\n\n<!-- Page \d+ -->|\Z)", text, re.S)}


def subset(src: Any, indices: List[int], dest: Path) -> Path:
    d = rs.fitz.open()
    for i in indices:
        d.insert_pdf(src, from_page=i, to_page=i)
    d.save(str(dest))
    d.close()
    return dest


def strip_additive(text: str) -> str:
    return EDGES_RE.sub("", FIGURE_RE.sub("", text))


def covered_ratio(ref_text: str, hyp_text: str) -> float:
    """Fraction of ref characters (normalised) matched in order inside hyp."""
    a, b = metrics.norm(ref_text), metrics.norm(hyp_text)
    if not a:
        return 1.0
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    return sum(m.size for m in sm.get_matching_blocks()) / len(a)


def make_photo(seed: int, w: int = 640, h: int = 420) -> Any:
    """Synthetic coloured picture without text (generated in CI: no third-party content, nothing committed)."""
    import random

    from PIL import Image, ImageDraw, ImageFilter

    rnd = random.Random(seed)
    img = Image.new("RGB", (w, h))
    d = ImageDraw.Draw(img)
    c1 = tuple(rnd.randrange(20, 235) for _ in range(3))
    c2 = tuple(rnd.randrange(20, 235) for _ in range(3))
    for y in range(h):
        t = y / (h - 1)
        d.line([(0, y), (w, y)], fill=tuple(round(a + (b - a) * t) for a, b in zip(c1, c2)))
    for _ in range(9):
        x0, y0 = rnd.randrange(0, w - 80), rnd.randrange(0, h - 80)
        box = [x0, y0, x0 + rnd.randrange(60, 260), y0 + rnd.randrange(50, 200)]
        col = tuple(rnd.randrange(0, 256) for _ in range(3))
        (d.ellipse if rnd.random() < 0.5 else d.rectangle)(box, fill=col)
    img = img.filter(ImageFilter.GaussianBlur(2.0))
    noise = Image.effect_noise((w, h), 18).convert("RGB")
    return Image.blend(img, noise, 0.08)


def build_photo_pdf(path: Path, photos: List[Any]) -> Path:
    import io

    doc = rs.fitz.open()
    for img in photos:
        page = doc.new_page(width=595, height=842)
        page.insert_textbox(rs.fitz.Rect(40, 40, 555, 240), PHOTO_TEXT, fontsize=12, fontname="japan")
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        page.insert_image(rs.fitz.Rect(60, 280, 535, 600), stream=buf.getvalue())
    doc.save(str(path))
    doc.close()
    return path


# ---------------------------------------------------------------- main
class Report:
    def __init__(self, path: Path, runner: str) -> None:
        self.fh = open(path, "w", encoding="utf-8")
        self.runner = runner
        self.failed: List[str] = []

    def row(self, check: str, ok: Optional[bool], gating: bool = True, **vals: Any) -> None:
        rec = {"check": check, "runner": self.runner, "pass": ok, "gating": gating, **vals}
        self.fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        self.fh.flush()
        log(f"{check}: {'pass' if ok else ('INFO' if ok is None else 'FAIL')} " +
            " ".join(f"{k}={v}" for k, v in vals.items() if isinstance(v, (int, float, bool, str))))
        if ok is False and gating:
            self.failed.append(check)


def write_cfg(work: Path, bin_dir: Path, models_dir: Path) -> Path:
    cfg = json.loads((REPO / "config" / "app_config.json").read_text(encoding="utf-8"))
    v = cfg.setdefault("vision", {})
    v["binary_dir"], v["models_dir"] = str(bin_dir), str(models_dir)
    v["busy_marker_path"] = str(work / "vision.busy")
    d = work / "cfg"
    d.mkdir(exist_ok=True)
    (d / "app_config.json").write_text(json.dumps(cfg), encoding="utf-8")
    return d


def docker_probe(rep: Report) -> None:
    if sys.platform != "linux":
        return
    try:
        r = subprocess.run(["docker", "run", "--rm", "--add-host", "host.docker.internal:host-gateway", "curlimages/curl:8.10.1",
                            "-s", "-o", "/dev/null", "-m", "8", "-w", "%{http_code}", f"http://host.docker.internal:{PORT}/health"],
                           capture_output=True, text=True, timeout=300)
        code = r.stdout.strip() or "0"
    except Exception:  # noqa: BLE001
        code = "docker_unavailable"
    # supervisor binds 127.0.0.1 exactly like the other peers (:8000-:8003); on Linux hosts a container cannot
    # reach host loopback through host-gateway, on Docker Desktop (Windows target) it can. Informational.
    rep.row("docker_host_reach", None, gating=False, http_code=code, bind="127.0.0.1", mirrors_peers=True)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workdir", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--runner", required=True)
    ap.add_argument("--stub-exe", default=None, help="TEST ONLY: stub llama-server, dummy models")
    ap.add_argument("--bundle-dir", default=None, help="TEST ONLY: plaintext pages_7.pdf + refs.json")
    ap.add_argument("--skip-photos", action="store_true")
    a = ap.parse_args()
    work, outd = Path(a.workdir), Path(a.out_dir)
    work.mkdir(parents=True, exist_ok=True)
    outd.mkdir(parents=True, exist_ok=True)
    rep = Report(outd / "pipeline_metrics.jsonl", a.runner)
    gates = cvg.load_gates()

    bundle = Path(a.bundle_dir) if a.bundle_dir else rs.decrypt_bundle(work)
    refs = json.loads((bundle / rs.CFG["refs_member"]).read_text(encoding="utf-8"))
    src = rs.fitz.open(str(bundle / rs.CFG["pdf_member"]))
    items = rs.build_items(src, refs)
    if not a.stub_exe:
        rs.ensure_tessdata(work)

    models_dir = work / "models"
    models_dir.mkdir(exist_ok=True)
    vcfg_file = vision_client.load_vision_config()
    if a.stub_exe:
        bin_dir = work / "stubbin"
        bin_dir.mkdir(exist_ok=True)
        wrapper = bin_dir / "llama-server"
        wrapper.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{a.stub_exe}" "$@"\n')
        wrapper.chmod(0o755)
        for k in ("llm_file", "mmproj_file"):
            (models_dir / vcfg_file[k]).write_bytes(b"stub")
    else:
        exe = rs.install_llama_cpp(work)
        bin_dir = exe.parent
        keep = {"llm_Q8_0", "mmproj_Q8_0"}
        rs.CFG["hf"]["files"] = {k: v for k, v in rs.CFG["hf"]["files"].items() if k in keep}  # only the shipped pair
        rs.fetch_models(work)
    cfg_dir = write_cfg(work, bin_dir, models_dir)
    log("setup done")

    sup = Supervisor(cfg_dir, work / "supervisor.log")
    sup.start()
    try:
        # ---- (d/B2) health before any request
        status, h = sup.wait_first_health()
        rep.row("b2_health_before_request", status == 200 and h.get("state") == "unloaded", http_status=status,
                state=str(h.get("state")))
        docker_probe(rep)

        all_pages = {i: src[i] for i in range(len(src))}
        scanned_idx = sorted({i["page_index"] for i in items if i["cls"] == "scanned"})
        native_idx = sorted({i["page_index"] for i in items if i["cls"] == "native"})
        pict_pages = sorted({rs.SOIL_PAGE_INDEX[it["page"]] for it in refs["items"] if it["id"].startswith("soil") and "_img" in it["id"]})

        # ---- (b2) scanned: Tesseract path, zero VLM requests, output equal to vision off
        sc_pdf = subset(src, scanned_idx, work / "scanned.pdf")
        off_sc, wall_off, _ = run_pipeline(sc_pdf, False)
        on_sc, wall_on, _ = run_pipeline(sc_pdf, True)
        _s, h2 = sup.health()
        same = {k: metrics.norm(v) for k, v in off_sc.items()} == {k: metrics.norm(v) for k, v in on_sc.items()}
        rep.row("scanned_tesseract_only", same and bool(off_sc) and h2.get("state") == "unloaded" and not h2.get("rss_mb"), gating=True,
                n_pages=len(scanned_idx), n_out_pages=len(off_sc), output_equal=same, supervisor_state=str(h2.get("state")),
                wall_on_s=round(wall_on, 1), wall_off_s=round(wall_off, 1))

        # ---- (a/b3) native pages p14/p20: no loss, edges section on the vector flowchart page
        nat_pdf = subset(src, native_idx, work / "native.pdf")
        off_n, _w0, _d0 = run_pipeline(nat_pdf, False)
        on_n, wall_n, _d1 = run_pipeline(nat_pdf, True)
        ratios = {}
        for k, off_text in off_n.items():
            # edges are geometry-derived and also emitted with vision off: compare the text layer only
            ratios[k] = covered_ratio(strip_additive(off_text), strip_additive(on_n.get(k, "")))
        rep.row("native_no_loss", all(r >= 0.999 for r in ratios.values()) and bool(ratios), n_pages=len(ratios),
                min_covered=round(min(ratios.values()) if ratios else 0.0, 5), wall_s=round(wall_n, 1))
        p14_pos = native_idx.index(0) + 1 if 0 in native_idx else 1
        n_edges = (on_n.get(p14_pos, "").count(" -> "))
        rep.row("flowchart_edges_section", mop.EDGES_OPEN in on_n.get(p14_pos, ""), n_edges=n_edges,
                off_has_section=mop.EDGES_OPEN in off_n.get(p14_pos, ""))

        # ---- (b) picture strips vs refs
        pic_pdf = subset(src, pict_pages, work / "pictures.pdf")
        pos = {p: n + 1 for n, p in enumerate(pict_pages)}
        off_p, _w, _d = run_pipeline(pic_pdf, False)
        on_p, wall_p, dropped = run_pipeline(pic_pdf, True)
        sum_on = sum_off = 0.0
        n_items = 0
        for it in refs["items"]:
            if not (it["id"].startswith("soil") and "_img" in it["id"]):
                continue
            built = next((b for b in items if b["id"] == it["id"]), None)
            if built is None or built["cls"] != "picture_text":
                continue  # glyph marker skipped by policy
            pg = pos[rs.SOIL_PAGE_INDEX[it["page"]]]
            sum_on += metrics.cer_cover(it["reference_text"], on_p.get(pg, ""))
            sum_off += metrics.cer_cover(it["reference_text"], off_p.get(pg, ""))
            n_items += 1
        reduction = (sum_off - sum_on) / sum_off if sum_off > 0 else 0.0
        n_fig = sum(len(FIGURE_RE.findall(t)) for t in on_p.values())
        rep.row("picture_cer_reduction", reduction >= float(gates["cer_reduction_min"]) and n_fig > 0, n_items=n_items,
                mean_cer_on=round(sum_on / max(n_items, 1), 5), mean_cer_off=round(sum_off / max(n_items, 1), 5),
                reduction=round(reduction, 4), gate_min=gates["cer_reduction_min"], vlm_accepted=n_fig,
                vlm_dropped=dropped, wall_s=round(wall_p, 1), rss_max_mb=sup.rss_max)

        # ---- (b4) photo calibration (generated photos, metrics only)
        if not a.skip_photos:
            photos = [make_photo(s) for s in (11, 23, 37, 41)]
            kinds = [vision_client.classify_kind(p, 0.0, vcfg_file) for p in photos]
            lens: List[int] = []
            raw_ok = 0
            relaxed = dict(vcfg_file)
            relaxed["verification"] = dict(vcfg_file["verification"], photo_max_chars=10**6)
            for p in photos:
                s, d = http_json("POST", BASE + "/ocr", {"image_b64": base64.b64encode(vision_client.png_bytes(p)).decode(),
                                                          "kind": "photo"}, timeout=float(vcfg_file["cold_timeout_ms"]) / 1000)
                text = (d or {}).get("text") if isinstance(d, dict) else None
                if s == 200 and isinstance(text, str) and text.strip():
                    lens.append(len(text.strip()))
                    raw_ok += int(vision_client.verify_picture(text, "photo", p.width * p.height, relaxed)[0])
            ph_pdf = build_photo_pdf(work / "photos.pdf", photos)
            _off, _w, _d = run_pipeline(ph_pdf, False)
            on_ph, wall_ph, ph_dropped = run_pipeline(ph_pdf, True)
            fig_lens = [len(t.strip()) for pg in on_ph.values() for t in FIGURE_RE.findall(pg)]
            observed = max(lens) if lens else 0
            proposed = int(-(-observed * 1.5 // 50) * 50) if observed else 0  # ceil to 50
            rep.row("photo_calibration", bool(lens), gating=False, n_photos=len(photos), classified_photo=kinds.count("photo"),
                    raw_outputs=len(lens), raw_verified=raw_ok, observed_max_chars=observed, proposed_photo_max_chars=proposed,
                    pipeline_accepted=len(fig_lens), pipeline_rejected=ph_dropped, per_photo_chars=lens,
                    per_photo_accepted_chars=fig_lens, wall_s=round(wall_ph, 1))

        # ---- (c) fallback drill: supervisor stopped
        sup.stop()
        off_f, _w, _d = run_pipeline(pic_pdf, False)
        on_f, wall_f, _d = run_pipeline(pic_pdf, True)
        eq = {k: metrics.norm(v) for k, v in off_f.items()} == {k: metrics.norm(strip_additive(v)) for k, v in on_f.items()}
        rep.row("fallback_supervisor_stopped", eq and not any(FIGURE_RE.findall(t) for t in on_f.values()), output_equal=eq,
                wall_s=round(wall_f, 1))
    finally:
        sup.stop()
        rep.fh.close()
    summary = {"failed": rep.failed, "rss_max_mb": sup.rss_max, "elapsed_min": round((time.monotonic() - rs.T0) / 60, 1)}
    (outd / "pipeline_summary.json").write_text(json.dumps(summary, indent=1))
    log("failed checks: " + (", ".join(rep.failed) or "none"))
    return 1 if rep.failed else 0


if __name__ == "__main__":
    sys.exit(main())
