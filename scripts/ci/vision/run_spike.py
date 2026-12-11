#!/usr/bin/env python3
"""Phase 21 VLM spike runner (CI only; never run the model on the dev Mac).

Decrypts the 7-page bundle (key from env PAGES_KEY only), fetches pinned llama.cpp + Qwen3-VL-2B
GGUFs (sha256 verified), runs the staged variant search from spike_config.json, scores against the
hand references and the Tesseract dual-PSM baseline, and writes NUMERIC jsonl only (no transcripts).

  run_spike.py --workdir DIR --out-dir DIR --runner windows-2025 [--dry-run]
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import threading
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1].parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "scripts" / "eval" / "vision"))
sys.path.insert(0, str(REPO / "georhizome-ai-source" / "collector" / "utils"))

import metrics  # noqa: E402
import pymupdf as fitz  # noqa: E402
from PIL import Image  # noqa: E402

from services.core.platform_compat import IS_WINDOWS, detached_popen_kwargs, kill_process_tree  # noqa: E402

CFG: Dict[str, Any] = json.loads((HERE / "spike_config.json").read_text(encoding="utf-8"))
SOIL_PAGE_INDEX = {14: 0, 15: 1, 17: 2, 20: 3}
TESSDATA_BASE = "https://raw.githubusercontent.com/tesseract-ocr/tessdata_best/e12c65a915945e4c28e237a9b52bc4a8f39a0cec"
TESSDATA_SHA = {
    "jpn.traineddata": "36bdf9ac823f5911e624c30d0553e890b8abc7c31a65b3ef14da943658c40b79",
    "jpn_vert.traineddata": "1258be6eb2a9851f18043234ad18cca13ed32690bfff62b335c898bbea371548",
}
T0 = time.monotonic()


def log(msg: str) -> None:
    print(f"[spike +{(time.monotonic() - T0) / 60:5.1f}m] {msg}", flush=True)


# ---------------------------------------------------------------- downloads / pins
def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def download(url: str, dest: Path, sha256: str, retries: int = 3) -> Path:
    if dest.exists() and sha256_file(dest) == sha256:
        return dest
    last: Optional[Exception] = None
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(url, timeout=120) as r, open(dest, "wb") as fh:
                while True:
                    chunk = r.read(1 << 20)
                    if not chunk:
                        break
                    fh.write(chunk)
            got = sha256_file(dest)
            if got != sha256:
                dest.unlink(missing_ok=True)
                raise RuntimeError(f"sha256 mismatch for {dest.name}: {got}")
            return dest
        except RuntimeError:
            raise  # mismatch is never retried (T-21-05)
        except Exception as exc:  # noqa: BLE001 network errors
            last = exc
            time.sleep(5 * (attempt + 1))
    raise RuntimeError(f"download failed {url}: {last}")


def asset_key() -> str:
    if IS_WINDOWS:
        return "win-cpu-x64"
    return "macos-arm64" if sys.platform == "darwin" else "ubuntu-x64"


def install_llama_cpp(work: Path) -> Path:
    asset = CFG["llama_cpp_assets"][asset_key()]
    url = CFG["llama_cpp_url"].format(tag=CFG["llama_cpp_tag"], name=asset["name"])
    arc = download(url, work / asset["name"], asset["sha256"])  # verified BEFORE extraction
    dest = work / "llama.cpp"
    dest.mkdir(exist_ok=True)
    if arc.suffix == ".zip":
        with zipfile.ZipFile(arc) as z:
            z.extractall(dest)
    else:
        with tarfile.open(arc) as t:
            t.extractall(dest)  # noqa: S202 sha256-verified pinned archive
    name = "llama-server.exe" if IS_WINDOWS else "llama-server"
    found = sorted(dest.rglob(name))
    if not found:
        raise RuntimeError("llama-server not found in archive")
    if not IS_WINDOWS:
        found[0].chmod(0o755)
    return found[0]


def fetch_models(work: Path) -> Dict[str, Path]:
    from huggingface_hub import hf_hub_download

    out: Dict[str, Path] = {}
    hf = CFG["hf"]
    for key, meta in hf["files"].items():
        last: Optional[Exception] = None
        for attempt in range(3):
            try:
                p = Path(hf_hub_download(hf["repo"], meta["name"], revision=hf["revision"], local_dir=str(work / "models"),
                                         etag_timeout=60))
                break
            except Exception as exc:  # noqa: BLE001
                last = exc
                time.sleep(10 * (attempt + 1))
        else:
            raise RuntimeError(f"hf download failed {meta['name']}: {last}")
        got = sha256_file(p)
        if got != meta["sha256"]:
            raise RuntimeError(f"sha256 mismatch {meta['name']}: {got}")
        out[key] = p
    return out


def ensure_tessdata(work: Path) -> None:
    d = work / "tessdata"
    d.mkdir(exist_ok=True)
    for name, sha in TESSDATA_SHA.items():
        download(f"{TESSDATA_BASE}/{name}", d / name, sha)
    os.environ["TESSDATA_PREFIX"] = str(d)


def decrypt_bundle(work: Path) -> Path:
    import pack_bundle  # key from env PAGES_KEY; sha256 of plaintext verified inside decrypt()

    tar = pack_bundle.decrypt()
    dest = work / "bundle"
    dest.mkdir(parents=True, exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(tar)) as tf:
        for m in tf.getmembers():
            if m.name not in (CFG["pdf_member"], CFG["refs_member"]) or not m.isfile():
                raise RuntimeError(f"unexpected bundle member {m.name!r}")
            (dest / m.name).write_bytes(tf.extractfile(m).read())  # type: ignore[union-attr]
    return dest


# ---------------------------------------------------------------- memory sampling
def _win_peak_ws_mb(pid: int) -> float:
    import ctypes
    from ctypes import wintypes

    class PMC(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD)] + [
            (n, ctypes.c_size_t) for n in ("PeakWorkingSetSize", "WorkingSetSize", "QuotaPeakPagedPoolUsage",
                                           "QuotaPagedPoolUsage", "QuotaPeakNonPagedPoolUsage",
                                           "QuotaNonPagedPoolUsage", "PagefileUsage", "PeakPagefileUsage")]

    k32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
    k32.OpenProcess.restype = wintypes.HANDLE
    h = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return 0.0
    try:
        pmc = PMC()
        pmc.cb = ctypes.sizeof(PMC)
        k32.K32GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(PMC), wintypes.DWORD]
        if k32.K32GetProcessMemoryInfo(h, ctypes.byref(pmc), pmc.cb):
            return pmc.PeakWorkingSetSize / (1024 * 1024)
        return 0.0
    finally:
        k32.CloseHandle(h)


def rss_mb(pid: int) -> float:
    try:
        if IS_WINDOWS:
            return _win_peak_ws_mb(pid)
        if sys.platform.startswith("linux"):
            for line in Path(f"/proc/{pid}/status").read_text().splitlines():
                if line.startswith("VmHWM:"):
                    return int(line.split()[1]) / 1024.0
            return 0.0
        out = subprocess.run(["ps", "-o", "rss=", "-p", str(pid)], capture_output=True, text=True, timeout=5).stdout
        return int(out.strip() or 0) / 1024.0
    except Exception:  # noqa: BLE001 sampling must never kill the run
        return 0.0


class RssSampler(threading.Thread):
    def __init__(self, pid: int, every: float = 0.5) -> None:
        super().__init__(daemon=True)
        self.pid, self.every, self.peak, self._stop_evt = pid, every, 0.0, threading.Event()

    def run(self) -> None:
        while not self._stop_evt.is_set():
            self.peak = max(self.peak, rss_mb(self.pid))
            self._stop_evt.wait(self.every)

    def stop(self) -> float:
        self._stop_evt.set()
        self.peak = max(self.peak, rss_mb(self.pid))
        return self.peak


# ---------------------------------------------------------------- llama-server
def server_flags(exe: Path) -> Dict[str, bool]:
    r = subprocess.run([str(exe), "--help"], capture_output=True, text=True, timeout=120)
    text = (r.stdout or "") + (r.stderr or "")
    names = ["--mmproj", "--image-min-tokens", "--image-max-tokens", "--no-webui", "-np", "-t", "-c",
             "--repeat-penalty", "--presence-penalty", "--top-k", "--jinja", "--no-mmproj-offload", "--cache-ram"]
    return {n: (n in text) for n in names}


class Server:
    def __init__(self, exe: Path, llm: Path, mmproj: Path, image_min: int, image_max: int, flags: Dict[str, bool],
                 logdir: Path) -> None:
        s = CFG["server"]
        self.base = f"http://{s['host']}:{s['port']}"
        args = [str(exe), "-m", str(llm), "--mmproj", str(mmproj), "--host", s["host"], "--port", str(s["port"]),
                "-c", str(s["ctx"]), "-np", str(s["parallel"]), "-t", str(s["threads"])]
        if flags.get("--image-min-tokens"):
            args += ["--image-min-tokens", str(min(image_min, image_max))]
        if flags.get("--image-max-tokens"):
            args += ["--image-max-tokens", str(image_max)]
        if flags.get("--no-webui"):
            args += ["--no-webui"]
        if flags.get("--cache-ram"):
            args += ["--cache-ram", "0"]  # one-shot OCR: the host prompt cache only inflates RSS (measured 3.3 -> 6.6 GB)
        self._wait_port_free(s["host"], s["port"])
        self.log = open(logdir / "llama-server.log", "wb")
        t = time.monotonic()
        self.proc = subprocess.Popen(args, stdout=self.log, stderr=subprocess.STDOUT, **detached_popen_kwargs())
        self.sampler = RssSampler(self.proc.pid)
        self.sampler.start()
        self.load_ms = 0.0
        self._wait_health(t, logdir)

    @staticmethod
    def _wait_port_free(host: str, port: int, timeout: float = 90.0) -> None:
        import socket

        end = time.monotonic() + timeout
        while time.monotonic() < end:
            with socket.socket() as sk:
                sk.settimeout(1)
                if sk.connect_ex((host, port)) != 0:
                    return
            time.sleep(1)
        raise RuntimeError(f"port {port} still in use after {timeout}s")

    def _wait_health(self, t: float, logdir: Path) -> None:
        deadline = time.monotonic() + CFG["server"]["health_timeout_s"]
        while time.monotonic() < deadline:
            if self.proc.poll() is not None:
                # startup only: no request was served yet, log holds no document content
                tail = (logdir / "llama-server.log").read_text(errors="replace").splitlines()[-30:]
                raise RuntimeError(f"llama-server exited {self.proc.returncode}: " + " | ".join(tail))
            try:
                with urllib.request.urlopen(self.base + "/health", timeout=5) as r:
                    if r.status == 200:
                        self.load_ms = (time.monotonic() - t) * 1000
                        return
            except Exception:  # noqa: BLE001
                pass
            time.sleep(1)
        raise RuntimeError("llama-server health timeout")

    def alive(self) -> bool:
        return self.proc.poll() is None

    def chat(self, png: bytes, prompt: str, sampling: Dict[str, Any], max_tokens: int, timeout: float) -> Dict[str, Any]:
        body = {
            "messages": [{"role": "user", "content": [
                {"type": "image_url", "image_url": {"url": "data:image/png;base64," + base64.b64encode(png).decode()}},
                {"type": "text", "text": prompt}]}],
            "max_tokens": max_tokens, "stream": False, "cache_prompt": False, **sampling,
        }
        req = urllib.request.Request(self.base + "/v1/chat/completions", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
        t = time.monotonic()
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read())
        wall = (time.monotonic() - t) * 1000
        tm = data.get("timings") or {}
        enc = float(tm.get("prompt_ms", 0)) or wall * 0.3
        dec = float(tm.get("predicted_ms", 0)) or max(wall - enc, 0.0)
        return {"text": data["choices"][0]["message"].get("content") or "",
                "tokens": int((data.get("usage") or {}).get("prompt_tokens", 0)),
                "encode_ms": enc, "decode_ms": dec, "wall_ms": wall}

    def close(self) -> None:
        self.sampler.stop()
        try:
            kill_process_tree(self.proc.pid)
            try:
                self.proc.wait(timeout=30)
            except subprocess.TimeoutExpired:
                self.proc.kill()  # SIGTERM was ignored (slow unload): force
                self.proc.wait(timeout=30)
        finally:
            self.log.close()


# ---------------------------------------------------------------- items
def render(page: Any, dpi: int, clip: Optional[Any] = None) -> Image.Image:
    pix = page.get_pixmap(dpi=dpi, clip=clip)
    return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)


def png_bytes(img: Image.Image) -> bytes:
    b = io.BytesIO()
    img.save(b, format="PNG")
    return b.getvalue()


def prepare_small(img: Image.Image) -> Optional[Image.Image]:
    """Plan carry-over: images <150 px short side are upscaled, glyph-sized ones (<=64 px) skipped."""
    pol = CFG["small_image"]
    if max(img.size) <= pol["skip_max_side_px"]:
        return None
    short = min(img.size)
    if short < pol["upscale_min_side_px"]:
        f = pol["upscale_min_side_px"] / short
        img = img.resize((round(img.width * f), round(img.height * f)), Image.LANCZOS)
    return img


def build_items(doc: Any, refs: Dict[str, Any], bands: int = 1) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    dpi = CFG["dpi"]
    tiling = CFG["tiling"]
    for it in refs["items"]:
        iid = it["id"]
        if iid.startswith("soil") and "_img" in iid:
            page = doc[SOIL_PAGE_INDEX[it["page"]]]
            img = render(page, dpi, fitz.Rect(*it["bbox"]))
            prep = prepare_small(img)
            items.append({"id": iid, "cls": "picture_text" if prep is not None else "marker_skipped",
                          "kind": "picture_text", "ref": it["reference_text"], "images": [prep] if prep is not None else [],
                          "area_px": img.width * img.height})
        elif it.get("kind") == "spread":
            page = doc[it["page_index"]]
            full = render(page, dpi)
            n = tiling["spread_columns"]
            ov = int(full.width * tiling["overlap_pct"] / 100)
            w = full.width // n
            tiles = []
            oy = int(full.height * tiling["overlap_pct"] / 100) if bands > 1 else 0
            bh = full.height // bands
            for k in range(n - 1, -1, -1):  # right page first, then left; bands top to bottom
                x0, x1 = max(0, k * w - ov), min(full.width, (k + 1) * w + ov)
                for b in range(bands):
                    y0, y1 = max(0, b * bh - oy), min(full.height, (b + 1) * bh + oy) if b < bands - 1 else full.height
                    tiles.append(full.crop((x0, y0, x1, y1)))
            items.append({"id": iid, "cls": "scanned", "kind": "scanned_tile", "ref": it["reference_text"],
                          "images": tiles, "area_px": full.width * full.height, "page_index": it["page_index"]})
        elif iid == "soil20_table":
            items.append({"id": iid, "cls": "native", "ref": it["reference_text"], "images": [],
                          "page_index": it["page_index"]})
    p14 = refs["p14"]
    items.append({"id": "p14_flowchart", "cls": "flowchart", "kind": "flowchart", "ref": "", "images": [render(doc[0], dpi)],
                  "area_px": 0, "edges": p14["edges"]})
    items.append({"id": "p14_native", "cls": "native", "ref": p14["native_text"], "images": [], "page_index": 0})
    return items


# ---------------------------------------------------------------- baseline (existing Tesseract dual-PSM)
def tess_dual(img: Image.Image, mop: Any) -> str:
    from PIL import ImageEnhance

    cfg = mop.load_ocr_config()
    enh = ImageEnhance.Contrast(img.convert("L")).enhance(cfg.get("contrast_enhancement", 1.8))
    th, ch = mop.ocr_text_and_confidence(enh, cfg.get("lang_horizontal", "jpn"), cfg.get("horizontal_psm", "--psm 6"))
    tv, cv = mop.ocr_text_and_confidence(enh, cfg.get("lang_vertical", "jpn_vert+jpn"), cfg.get("vertical_psm", "--psm 5"))
    th, tv = mop.clean_text(th.strip()), mop.format_vertical_to_horizontal(mop.clean_text(tv.strip()))
    return mop.select_ocr_pass(th, tv, ch, cv, float(cfg.get("pass_confidence_margin", 5.0)))


def pipeline_pages(pdf: Path, mop: Any) -> Dict[int, str]:
    text = mop.process_pdf(str(pdf))
    out: Dict[int, str] = {}
    for m in re.finditer(r"<!-- Page (\d+) -->\n(.*?)(?=\n\n<!-- Page \d+ -->|\Z)", text, re.S):
        out[int(m.group(1)) - 1] = m.group(2)
    return out


def score(ref: str, hyp: str, cls: str = "picture_text") -> Dict[str, float]:
    """Scanned spreads use coverage CER: the 21-01 spread references transcribe only part of each page
    (measured: hypothesis 2-3x longer than ref), so full-page CER would penalise correct extra text.
    Applied identically to the VLM and to the Tesseract baseline; full CER is kept as cer_full."""
    full = metrics.cer(ref, hyp)
    cer = metrics.cer_cover(ref, hyp) if cls == "scanned" else full
    return {"cer": cer, "cer_full": full, "bag_cer": metrics.bag_cer(ref, hyp),
            "out_ref_rate": metrics.out_of_ref_rate(ref, hyp)}


# ---------------------------------------------------------------- flowchart edge helpers
def is_loop(text: str) -> bool:
    return any(metrics.has_loop(text, g["min_repeat_len"], g["max_repeat_len"], g["min_repeats"]) for g in CFG["loop_guard"])


def parse_vlm_edges(text: str) -> List[Tuple[str, str]]:
    nodes = {m.group(1): m.group(2).strip() for m in re.finditer(r"ノード[:：]\s*(\S+)\s+(.+)", text)}
    return [(nodes[a], nodes[b]) for a, b in re.findall(r"エッジ[:：]\s*(\S+)\s*(?:->|→)\s*(\S+)", text)
            if a in nodes and b in nodes]


def edge_prf_lenient(ref: List[List[str]], hyp: List[Tuple[str, str]]) -> Tuple[float, float, float]:
    def hit(a: str, b: str) -> bool:
        a, b = metrics.norm(a), metrics.norm(b)
        return bool(a) and bool(b) and (a in b or b in a)

    tp_ref = sum(1 for r in ref if any(hit(r[0], h[0]) and hit(r[1], h[1]) for h in hyp))
    tp_hyp = sum(1 for h in hyp if any(hit(r[0], h[0]) and hit(r[1], h[1]) for r in ref))
    p = tp_hyp / len(hyp) if hyp else 0.0
    r_ = tp_ref / len(ref) if ref else 0.0
    return p, r_, (2 * p * r_ / (p + r_) if p + r_ else 0.0)


# ---------------------------------------------------------------- calibration (numeric only)
JP_OK = re.compile(r"[　-ヿ㐀-䶿一-鿿＀-￯0-9A-Za-z\s.,:;()\[\]\-/%・、。「」『』（）]")


def calib_row(item: Dict[str, Any], hyp: str, base_len: int, sc: Dict[str, float], base_cer: float) -> Dict[str, Any]:
    t = metrics.norm(hyp)
    off = sum(1 for ch in t if not JP_OK.match(ch)) / len(t) if t else 1.0
    area = max(item.get("area_px", 1), 1)
    return {"item": item["id"], "cls": item["cls"], "off_charset_ratio": round(off, 4),
            "chars_per_100px2": round(len(t) / (area / 100.0), 5), "hyp_len": len(t),
            "ref_len": len(metrics.norm(item["ref"])), "base_len": base_len,
            "len_ratio_vs_tess": round(len(t) / max(base_len, 1), 3),
            "accepted": bool(sc["out_ref_rate"] <= 0.05 and sc["cer"] <= base_cer)}


# ---------------------------------------------------------------- timing probe / budget
TILE_WEIGHT = 6.0  # a 1536-token tile decodes roughly this many probe-strips long
FLOW_WEIGHT = 4.0


def timing_probe(first_item_s: float, items: List[Dict[str, Any]], budget: Dict[str, Any]) -> Dict[str, float]:
    """Re-derive per-variant minutes from the first timed stage-A item; max_minutes stays <= 270."""
    weight = 0.0
    for it in items:
        if it["cls"] == "picture_text":
            weight += 1
        elif it["cls"] == "scanned":
            weight += TILE_WEIGHT * len(it["images"])
        elif it["cls"] == "flowchart":
            weight += FLOW_WEIGHT
    per_variant = max(first_item_s, 1.0) * weight / 60.0 + 1.5  # + server load
    return {"per_variant_min": per_variant, "max_minutes": float(min(budget["max_minutes"], 270))}


# ---------------------------------------------------------------- variant execution
def variant_name(llm: str, imax: int, samp: str, bands: int = 1) -> str:
    return f"{llm}_i{imax}_{samp}" + (f"_b{bands}" if bands > 1 else "")


def run_variant(srv: Server, name: str, items: List[Dict[str, Any]], samp_name: str, base: Dict[str, Dict[str, Any]],
                refs: Dict[str, Any], doc: Any, runner: str, out, calib, deadline_min: float,
                state: Dict[str, Any], on_probe: Any = None) -> Tuple[bool, List[Dict[str, Any]]]:
    sampling = CFG["sampling_sets"][samp_name]
    rows: List[Dict[str, Any]] = []
    srv_timeout = CFG["server"]["request_timeout_s"]
    for it in items:
        if it["cls"] == "marker_skipped":
            continue
        if (time.monotonic() - T0) / 60 > deadline_min:
            return False, rows
        if it["cls"] == "native":
            b = base[it["id"]]
            rows.append({"item": it["id"], "cls": "native", "variant": name, "runner": runner,
                         "cer": b["cer"], "base_cer": b["cer"]})  # D7: VLM output is additive, native text untouched
            continue
        prompt = CFG["prompts"]["flowchart" if it["cls"] == "flowchart" else "text"]
        maxtok = CFG["max_tokens"][it["kind"]]
        hyps: List[str] = []
        for ti, img in enumerate(it["images"]):
            png = png_bytes(img)
            fail, text, tokens, enc, dec, loop = False, "", 0, 0.0, 0.0, False
            for attempt in (0, 1):
                try:
                    r = srv.chat(png, prompt, sampling if attempt == 0 else {**sampling, "temperature": 0.3,
                                 "repeat_penalty": 1.15}, maxtok, srv_timeout)
                    enc += r["encode_ms"]; dec += r["decode_ms"]; tokens = r["tokens"]; text = r["text"]
                except Exception as exc:  # noqa: BLE001 timeout / server error counts as failure at full timeout
                    detail = ""
                    if isinstance(exc, urllib.error.HTTPError):
                        try:
                            detail = f" http={exc.code} body={exc.read()[:200]!r}"  # server error text, no document content
                        except Exception:  # noqa: BLE001
                            detail = f" http={exc.code}"
                    log(f"{name} {it['id']} tile{ti} failed: {type(exc).__name__}{detail}")
                    enc, dec, fail = srv_timeout * 1000.0, 0.0, True
                    break
                loop = is_loop(text)
                if not loop:
                    break
            hyps.append(text if not fail else "")
            row = {"item": f"{it['id']}#t{ti}" if len(it["images"]) > 1 else it["id"], "cls": it["cls"],
                   "variant": name, "runner": runner, "w": img.width, "h": img.height, "tokens": tokens,
                   "load_ms": round(srv.load_ms), "encode_ms": round(enc), "decode_ms": round(dec),
                   "rss_mb": round(srv.sampler.peak), "loop": loop, "fallback": fail or loop}
            if len(it["images"]) == 1 and it["cls"] == "picture_text":
                sc = score(it["ref"], text)
                row.update({k: round(v, 5) for k, v in sc.items()})
                calib.write(json.dumps({**calib_row(it, text, base[it["id"]]["hyp_len"], sc, base[it["id"]]["cer"]),
                                        "variant": name, "runner": runner}) + "\n")
            elif it["cls"] == "scanned":
                row["cls"] = "scanned_tile"
            rows.append(row)
            out.write(json.dumps(row) + "\n"); out.flush()
        if it["cls"] == "scanned":
            joined = "".join(hyps)
            sc = score(it["ref"], joined, "scanned")
            srow = {"item": it["id"], "cls": "scanned", "variant": name, "runner": runner,
                    **{k: round(v, 5) for k, v in sc.items()}}
            rows.append(srow)
            out.write(json.dumps(srow) + "\n"); out.flush()
            calib.write(json.dumps({**calib_row(it, joined, base[it["id"]]["hyp_len"], sc, base[it["id"]]["cer"]),
                                    "variant": name, "runner": runner}) + "\n")
        if it["cls"] == "flowchart":
            vedges = parse_vlm_edges(hyps[0])
            ref_e = it["edges"]
            p, r_, f1 = metrics.edge_prf(ref_e, vedges)
            lp, lr, lf = edge_prf_lenient(ref_e, vedges)
            rows[-1].update({"vlm_edge_p": round(p, 3), "vlm_edge_r": round(r_, 3), "vlm_edge_f1": round(f1, 3),
                             "vlm_edge_lenient_f1": round(lf, 3), "vlm_edges": len(vedges)})
            out.write(json.dumps({"item": "p14_flowchart", "cls": "flowchart_edges", "variant": name, "runner": runner,
                                  **{k: rows[-1][k] for k in rows[-1] if k.startswith("vlm_edge")}}) + "\n")
            out.flush()
        if state.get("probe") is None and it["cls"] == "picture_text" and rows:
            state["probe"] = (rows[-1]["encode_ms"] + rows[-1]["decode_ms"]) / 1000.0
            if on_probe:
                on_probe(state["probe"])
    return True, rows


def compute_baseline(work: Path, bundle: Path, items: List[Dict[str, Any]], outd: Path, runner: str) -> Dict[str, Dict[str, Any]]:
    """Run the shipped Tesseract dual-PSM pipeline once; write numeric-only results (no page text)."""
    ensure_tessdata(work)
    import markitdown_ocr_pipeline as mop  # noqa: E402

    base: Dict[str, Dict[str, Any]] = {}
    pages = pipeline_pages(bundle / CFG["pdf_member"], mop)
    out_items: Dict[str, Any] = {}
    for it in items:
        if it["cls"] == "picture_text":
            hyp = tess_dual(it["images"][0], mop)
            if not metrics.norm(hyp):
                raise RuntimeError(f"baseline OCR returned nothing for {it['id']}: tesseract/jpn data not working")
        elif it["cls"] in ("scanned", "native"):
            hyp = pages.get(it["page_index"], "")
        else:
            continue
        sc = score(it["ref"], hyp, it["cls"])
        cer = sc["cer_full"] if it["cls"] == "native" else sc["cer"]
        base[it["id"]] = {"cer": cer, "hyp_len": len(metrics.norm(hyp))}
        out_items[it["id"]] = {"cls": it["cls"], "cer": round(cer, 5), "cer_full": round(sc["cer_full"], 5),
                               "out_ref_rate": round(sc["out_ref_rate"], 5), "hyp_len": len(metrics.norm(hyp)),
                               "ref_len": len(metrics.norm(it["ref"]))}
    ver = subprocess.run(["tesseract", "--version"], capture_output=True, text=True).stdout.splitlines()[:1]
    (outd / "baseline_metrics.json").write_text(json.dumps({
        "note": "numeric only; shipped pipeline (markitdown_ocr_pipeline) on the frozen 7-page set; scanned = coverage CER",
        "tesseract": ver, "tessdata_sha256": TESSDATA_SHA, "platform": sys.platform, "items": out_items},
        ensure_ascii=False, indent=1))
    log("baseline computed")
    return base


def load_committed_baseline(items: List[Dict[str, Any]], outd: Path, runner: str) -> Dict[str, Dict[str, Any]]:
    """Baseline numbers computed once and committed (scripts/ci/vision/baseline_metrics.json); not recomputed per run."""
    data = json.loads((HERE / "baseline_metrics.json").read_text(encoding="utf-8"))
    base: Dict[str, Dict[str, Any]] = {}
    with open(outd / "baseline.jsonl", "w", encoding="utf-8") as bf:
        for it in items:
            rec = data["items"].get(it["id"])
            if rec is None:
                if it["cls"] in ("picture_text", "scanned", "native"):
                    raise RuntimeError(f"baseline_metrics.json lacks {it['id']}")
                continue
            base[it["id"]] = {"cer": rec["cer"], "hyp_len": rec["hyp_len"]}
            bf.write(json.dumps({"item": it["id"], "cls": rec["cls"], "variant": "baseline", "runner": runner,
                                 "cer": rec["cer"], "cer_full": rec["cer_full"], "out_ref_rate": rec["out_ref_rate"],
                                 "source": "committed"}) + "\n")
    return base


def mean_cer(rows: List[Dict[str, Any]]) -> float:
    v = [r["cer"] for r in rows if r.get("cls") in ("picture_text", "scanned") and "cer" in r]
    return sum(v) / len(v) if v else 9.9


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workdir", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--runner", required=True)
    ap.add_argument("--dry-run", action="store_true", help="decrypt + build items only; no download, no model")
    ap.add_argument("--baseline", choices=["skip", "compute"], default="skip",
                    help="skip (default) reads committed baseline_metrics.json; compute reruns Tesseract")
    ap.add_argument("--baseline-only", action="store_true", help="compute baseline_metrics.json and exit (no model)")
    ap.add_argument("--stub-exe", default=None, help="TEST ONLY: use this stub llama-server, skip downloads")
    a = ap.parse_args()
    work, outd = Path(a.workdir), Path(a.out_dir)
    work.mkdir(parents=True, exist_ok=True)
    outd.mkdir(parents=True, exist_ok=True)

    bundle = decrypt_bundle(work)
    refs = json.loads((bundle / CFG["refs_member"]).read_text(encoding="utf-8"))
    doc = fitz.open(str(bundle / CFG["pdf_member"]))
    items = build_items(doc, refs)
    items_by_bands: Dict[int, List[Dict[str, Any]]] = {1: items}
    log("items: " + ", ".join(f"{i['id']}:{i['cls']}" for i in items))
    skipped = [i["id"] for i in items if i["cls"] == "marker_skipped"]
    (outd / "item_policy.json").write_text(json.dumps({"skipped_by_policy": skipped, "n_items": len(items),
                                                       "policy": CFG["small_image"]}, indent=1))
    if a.dry_run:
        return 0

    if a.baseline_only or a.baseline == "compute":
        base = compute_baseline(work, bundle, items, outd, a.runner)
        if a.baseline_only:
            return 0
    else:
        base = load_committed_baseline(items, outd, a.runner)
    log("baseline ready (%s)" % ("computed" if a.baseline == "compute" else "committed numeric file"))

    # ----- p14 geometry edges (21-06; no re-implementation)
    import flowchart_edges  # noqa: E402

    gedges = flowchart_edges.extract_edges(doc[0])
    p14 = refs["p14"]["edges"]
    gp, gr, gf = metrics.edge_prf(p14, gedges)
    glp, glr, glf = edge_prf_lenient(p14, gedges)
    (outd / "geometry_edges.json").write_text(json.dumps({"n_edges": len(gedges), "strict_p": gp, "strict_r": gr,
                                                          "strict_f1": gf, "lenient_p": glp, "lenient_r": glr,
                                                          "lenient_f1": glf}, indent=1))

    if a.stub_exe:
        exe = Path(a.stub_exe)
    else:
        exe = install_llama_cpp(work)
    flags = server_flags(exe)
    (outd / "server_flags.json").write_text(json.dumps({"tag": CFG["llama_cpp_tag"], "flags": flags,
                                                        "chat_endpoint": "/v1/chat/completions"}, indent=1))
    if a.stub_exe:
        dummy = work / "dummy.gguf"
        dummy.write_bytes(b"stub")
        models = {k: dummy for k in CFG["hf"]["files"]}
    else:
        models = fetch_models(work)
    log(f"setup done, flags={flags}")

    budget = CFG["wall_budget"]
    state: Dict[str, Any] = {"probe": None}
    derived = {"per_variant_min": float(budget["estimate_per_variant_min"]), "max_minutes": float(budget["max_minutes"])}
    results: Dict[str, float] = {}
    plan: List[Tuple[str, str, int, str]] = []
    base_variants_done = set()
    stage_a, stage_b = CFG["stages"]
    for llm in stage_a["grid"]["llm"]:
        for imax in stage_a["grid"]["image_max_tokens"]:
            for samp in stage_a["grid"]["sampling"]:
                plan.append(("A", llm, imax, samp))

    def execute(stage: str, llm: str, imax: int, samp: str, mmproj_key: str, out, calib, bands: int = 1) -> None:
        name = variant_name(llm, imax, samp, bands)
        if bands not in items_by_bands:
            items_by_bands[bands] = build_items(doc, refs, bands)
        est = derived["per_variant_min"]
        elapsed = (time.monotonic() - T0) / 60
        if elapsed + est * 1.1 > derived["max_minutes"]:
            row = {"variant": name, "runner": a.runner, "stage": stage, "item": "*", "not_evaluated": True,
                   "reason": f"budget: elapsed {elapsed:.0f}m + est {est:.0f}m > max {derived['max_minutes']:.0f}m"}
            out.write(json.dumps(row) + "\n"); out.flush()
            log(f"{name} not_evaluated ({row['reason']})")
            return
        t_start = time.monotonic()
        try:
            srv = Server(exe, models[f"llm_{llm}"], models[mmproj_key], CFG["image_min_tokens"], imax, flags, work)
        except Exception as exc:  # noqa: BLE001
            log(f"{name} server start failed: {str(exc)[:300]}")
            out.write(json.dumps({"variant": name, "runner": a.runner, "stage": stage, "item": "*",
                                  "not_evaluated": True, "reason": "server_start_failed"}) + "\n")
            out.flush()
            return
        try:
            def on_probe(sec: float, name: str = name) -> None:
                derived.update(timing_probe(sec, items, budget))
                log(f"timing_probe: first item {sec:.1f}s -> per_variant {derived['per_variant_min']:.1f}m "
                    f"(max {derived['max_minutes']:.0f}m, elapsed {(time.monotonic() - T0) / 60:.1f}m)")

            ok, rows = run_variant(srv, name, items_by_bands[bands], samp, base, refs, doc, a.runner, out, calib,
                                   derived["max_minutes"], state, on_probe)
        finally:
            srv.close()
        timed = [r for r in rows if "encode_ms" in r]
        if ok and timed and all(r.get("fallback") and r["encode_ms"] >= CFG["server"]["request_timeout_s"] * 1000 for r in timed):
            ok = False  # every request failed: not a measurement
        if not ok:
            out.write(json.dumps({"variant": name, "runner": a.runner, "stage": stage, "item": "*",
                                  "not_evaluated": True, "reason": "aborted mid-variant at wall budget"}) + "\n")
            out.flush()
            return
        derived["per_variant_min"] = max((time.monotonic() - t_start) / 60 * 1.0, 1.0)  # measured beats probe
        results[name] = mean_cer(rows)

    with open(outd / "metrics.jsonl", "w", encoding="utf-8") as out, open(outd / "calibration.jsonl", "w", encoding="utf-8") as calib:
        for stage, llm, imax, samp in plan:
            execute(stage, llm, imax, samp, stage_a["mmproj"], out, calib)
        a_scores = {k: v for k, v in results.items()}
        if not a_scores:
            log("no stage-A variant completed")
            return 1
        winner = min(a_scores, key=lambda k: (a_scores[k], 0 if "Q4_K_M" in k else 1))
        win_llm = winner.split("_i")[0]
        log(f"stage A winner: {winner}")
        for imax in stage_b["grid"]["image_max_tokens"]:
            for samp in stage_b["grid"]["sampling"]:
                if variant_name(win_llm, imax, samp) in results:
                    continue  # stage-A duplicate
                execute("B", win_llm, imax, samp, stage_b["mmproj"], out, calib)
        for ex in stage_b.get("extra", []):  # W8 mitigation: column/band tiling (last: lowest priority under budget)
            execute("B", win_llm, ex["image_max_tokens"], ex["sampling"], stage_b["mmproj"], out, calib, ex["bands"])
    (outd / "summary.json").write_text(json.dumps({"stage_a_winner": winner, "variant_cer": results,
                                                   "derived": derived, "elapsed_min": (time.monotonic() - T0) / 60}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
