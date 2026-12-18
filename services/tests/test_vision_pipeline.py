"""Pictures-only VLM integration in collector/utils/markitdown_ocr_pipeline.py (phase 21, D18).

A stub HTTP server plays :8005; PDFs are generated with PyMuPDF in tmp (no real documents, no model).
"""
from __future__ import annotations

import importlib.util
import io
import json
import os
import subprocess
import sys
import threading
import warnings
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

warnings.filterwarnings("ignore")

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
PIPE = os.path.join(ROOT, "georhizome-ai-source", "collector", "utils", "markitdown_ocr_pipeline.py")
PRE_PHASE_REF = "9d8f10f"  # last commit before plan 21-05 touched the pipeline


def _real_modules():
    """test_ocr_pass_selection leaves empty stub modules in sys.modules; drop them."""
    for name in ("fitz", "pymupdf4llm", "pytesseract", "PIL"):
        mod = sys.modules.get(name)
        if mod is not None and not hasattr(mod, "__file__"):
            for k in [k for k in sys.modules if k == name or k.startswith(name + ".")]:
                del sys.modules[k]
    pytest.importorskip("fitz")
    pytest.importorskip("pymupdf4llm")
    pytest.importorskip("pytesseract")
    pytest.importorskip("PIL.Image")


_real_modules()
import fitz  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402


def _load(path=PIPE, name="pipe_under_test"):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def pipe():
    return _load()


class Stub:
    def __init__(self, text="図面の凡例"):
        self.text = text
        self.requests = []
        stub = self

        class H(BaseHTTPRequestHandler):
            def do_POST(self):
                n = int(self.headers.get("Content-Length", 0))
                body = json.loads(self.rfile.read(n) or b"{}")
                stub.requests.append((self.path, body))
                data = json.dumps({"text": stub.text, "tokens": 5, "ms": 1}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *a):
                pass

        self.srv = HTTPServer(("127.0.0.1", 0), H)
        self.url = "http://127.0.0.1:%d" % self.srv.server_port
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def ocr_calls(self):
        return [r for r in self.requests if r[0] == "/ocr"]

    def close(self):
        self.srv.shutdown()


@pytest.fixture
def stub(monkeypatch):
    s = Stub()
    monkeypatch.setenv("VISION_BASE_PATH", s.url)
    yield s
    s.close()


PARA1 = "電線共同溝の施工に関する基準を定める。掘削の深度は一・二メートルとし、管路の砂厚は十センチメートルとする。"
PARA2 = "埋戻しには良質な砂を使用する。舗装の復旧は翌日までに完了させ、台風の接近時は工事を中止する。"


def _png(w, h, color=(255, 255, 255)):
    im = Image.new("RGB", (w, h), color)
    ImageDraw.Draw(im).rectangle([2, 2, w - 3, h // 2], outline=(0, 0, 0))
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()


def _jp(page, y, text, size=11):
    page.insert_textbox(fitz.Rect(50, y, 545, y + 60), text, fontname="japan", fontsize=size)


def picture_pdf(path):
    doc = fitz.open()
    page = doc.new_page()
    _jp(page, 60, PARA1)
    page.insert_image(fitz.Rect(100, 200, 100 + 108, 200 + 14.4), stream=_png(300, 40))  # text strip
    page.insert_image(fitz.Rect(300, 200, 310, 210), stream=_png(30, 30))  # glyph marker
    _jp(page, 400, PARA2)
    doc.save(path)
    return path


def scanned_pdf(path):
    doc = fitz.open()
    page = doc.new_page()
    page.insert_image(fitz.Rect(40, 40, 555, 800), stream=_png(1200, 1700))
    doc.save(path)
    return path


def flowchart_pdf(path):
    doc = fitz.open()
    page = doc.new_page()
    _jp(page, 40, PARA1)
    boxes = {"A": fitz.Rect(100, 150, 300, 230), "B": fitz.Rect(100, 300, 300, 380), "C": fitz.Rect(100, 450, 300, 530)}
    heads = {"A": "調査開始", "B": "土壌調査", "C": "措置の実施"}
    sh = page.new_shape()
    for k, r in boxes.items():
        sh.draw_rect(r)
        sh.finish(color=(0, 0, 0))
    for src, dst in (("A", "B"), ("B", "C")):
        x, y0, y1 = 200, boxes[src].y1, boxes[dst].y0
        sh.draw_polyline([(x, y0), (x, y1)])
        sh.finish(color=(0, 0, 0), closePath=False)
        sh.draw_polyline([(x - 3, y1 - 6), (x, y1), (x + 3, y1 - 6)])
        sh.finish(color=(0, 0, 0), closePath=False)
    sh.commit()
    for k, r in boxes.items():
        page.insert_text((r.x0 + 8, r.y0 + 16), heads[k], fontname="japan", fontsize=11)
        page.insert_text((r.x0 + 8, r.y0 + 60), "詳細な内容を記載する", fontname="japan", fontsize=9)
    doc.save(path)
    return path


def _run(pipe, path, **kw):
    return pipe.process_pdf(path, **kw)


# --- vision off / unreachable / scanned -----------------------------------------------
def test_vision_off_equals_pre_phase_pipeline(pipe, tmp_path):
    try:
        old_src = subprocess.run(
            ["git", "-C", ROOT, "show", f"{PRE_PHASE_REF}:georhizome-ai-source/collector/utils/markitdown_ocr_pipeline.py"],
            capture_output=True, text=True, check=True,
        ).stdout
    except Exception:
        pytest.skip("pre-phase pipeline not available from git")
    old_path = tmp_path / "old_pipeline.py"
    old_path.write_text(old_src, encoding="utf-8")
    old = _load(str(old_path), "old_pipe")
    pdf = picture_pdf(str(tmp_path / "pic.pdf"))
    assert _run(pipe, pdf, vision=False) == old.process_pdf(pdf)


def test_unreachable_service_equals_vision_off(pipe, tmp_path, monkeypatch):
    monkeypatch.setenv("VISION_BASE_PATH", "http://127.0.0.1:1")
    pdf = picture_pdf(str(tmp_path / "pic.pdf"))
    assert _run(pipe, pdf, vision=True) == _run(pipe, pdf, vision=False)


def test_scanned_page_zero_vlm_requests_and_same_output(pipe, stub, tmp_path, monkeypatch):
    monkeypatch.setattr(pipe, "ocr_pdf_page", lambda page, n: "電線共同溝工事の施工基準" * 8)
    pdf = scanned_pdf(str(tmp_path / "scan.pdf"))
    on = _run(pipe, pdf, vision=True)
    off = _run(pipe, pdf, vision=False)
    assert stub.requests == []
    assert on == off and "電線共同溝" in on


# --- pictures ------------------------------------------------------------------------
def test_picture_text_inserted_at_reading_position_and_small_policy(pipe, stub, tmp_path):
    pdf = picture_pdf(str(tmp_path / "pic.pdf"))
    out = _run(pipe, pdf, vision=True)
    calls = stub.ocr_calls()
    assert len(calls) == 1  # glyph marker (30x30) skipped
    assert pipe.VLM_FIGURE_OPEN in out and "図面の凡例" in out
    assert out.index("電線共同溝") < out.index(pipe.VLM_FIGURE_OPEN) < out.index("埋戻し")
    # the 300x40 strip was upscaled so its short side is >= 150 px
    import base64

    im = Image.open(io.BytesIO(base64.b64decode(calls[0][1]["image_b64"])))
    assert min(im.size) >= 150
    # native text stays verbatim
    assert out.replace("\n", "").count("掘削の深度は一・二メートル") == 1
    # one image at a time; unload at the end
    assert stub.requests[-1][0] == "/unload"


def test_picture_dropped_when_verification_rejects(pipe, stub, tmp_path):
    stub.text = "あ" * 3 + "ああああああああああ"  # decoder loop
    pdf = picture_pdf(str(tmp_path / "pic.pdf"))
    assert _run(pipe, pdf, vision=True) == _run(pipe, pdf, vision=False)


def test_repeated_failures_stop_calling(pipe, tmp_path, monkeypatch):
    s = Stub("")  # empty text -> failure each time
    monkeypatch.setenv("VISION_BASE_PATH", s.url)
    try:
        doc = fitz.open()
        for _ in range(4):
            p = doc.new_page()
            _jp(p, 60, PARA1)
            p.insert_image(fitz.Rect(100, 200, 208, 214.4), stream=_png(300, 40))
        pdf = str(tmp_path / "many.pdf")
        doc.save(pdf)
        _run(pipe, pdf, vision=True)
        assert len(s.ocr_calls()) == 2  # max_consecutive_failures
    finally:
        s.close()


# --- vector flowchart edges (live pipeline, independent of the VLM) -------------------
@pytest.mark.parametrize("mode", ["off", "on", "unreachable"])
def test_geometry_edges_land_in_markdown(pipe, tmp_path, monkeypatch, mode):
    s = Stub()
    monkeypatch.setenv("VISION_BASE_PATH", "http://127.0.0.1:1" if mode == "unreachable" else s.url)
    try:
        pdf = flowchart_pdf(str(tmp_path / "flow.pdf"))
        out = _run(pipe, pdf, vision=(mode != "off"))
        assert pipe.EDGES_OPEN in out
        assert "調査開始 -> 土壌調査" in out
        assert "土壌調査 -> 措置の実施" in out
        assert s.ocr_calls() == []  # vector drawings never go to the VLM
    finally:
        s.close()


def test_flowchart_native_text_untouched(pipe, tmp_path):
    out = _run(pipe, flowchart_pdf(str(tmp_path / "flow.pdf")), vision=False)
    body = out.split(pipe.EDGES_OPEN)[0]
    for t in ("調査開始", "土壌調査", "措置の実施", "掘削の深度"):
        assert t in body


def test_edges_equal_baseline_apart_from_section(pipe, tmp_path):
    pdf = flowchart_pdf(str(tmp_path / "flow.pdf"))
    full = _run(pipe, pdf, vision=False)
    stripped = full.split("\n\n" + pipe.EDGES_OPEN)[0]
    assert pipe.EDGES_OPEN not in stripped and len(stripped) < len(full)


# --- progress --------------------------------------------------------------------------
def test_progress_templates_japanese_and_structured(pipe, stub, tmp_path):
    for step in pipe.PROGRESS_TEMPLATES:
        msg = pipe.progress_message(step, 2, 5, 1, 3)
        assert msg.strip() and any("぀" <= c <= "鿿" for c in msg)
    assert pipe.progress_message("vlm", 2, 5, 1, 3) == "ページ 2/5 を解析中（図・画像の理解 1/3）"
    pdf = picture_pdf(str(tmp_path / "pic.pdf"))
    _run(pipe, pdf, vision=True)
    prog = json.load(open(pdf + ".progress", encoding="utf-8"))
    assert prog["step"] == "vlm_unload" and prog["stage"] == "convert"
    assert {"current", "total", "message", "vlm_k", "vlm_n"} <= set(prog)
    assert "Parsing" not in prog["message"]


# --- 22-07: pre-filter (D8) + heading strips (D11) -------------------------------------
def _cand_pdf(path, rects, text_rect=None):
    doc = fitz.open()
    page = doc.new_page()
    if text_rect is not None:
        page.insert_textbox(text_rect, "あ" * 400, fontname="japan", fontsize=11)
    for r in rects:
        page.insert_image(fitz.Rect(*r), stream=_png(600, 60), keep_proportion=False)
    doc.save(path)
    return fitz.open(path)[0]


def test_prefilter_thresholds(pipe, tmp_path):
    vcfg = pipe.vision_client.load_vision_config()
    page = _cand_pdf(str(tmp_path / "c.pdf"), [
        (50, 100, 215, 110),    # 165x10 strip: kept, heading
        (50, 150, 350, 152),    # 300x2 hairline: dropped
        (50, 200, 550, 210),    # 500x10 aspect 50: dropped
        (50, 300, 200, 360),    # ordinary figure: kept, not heading
    ])
    cands = pipe.picture_candidates(page, vcfg)
    got = [(round(c["bbox"][1]), c["heading"]) for c in cands]
    assert got == [(100, True), (300, False)]


def test_prefilter_native_covered_and_area(pipe, tmp_path):
    vcfg = pipe.vision_client.load_vision_config()
    page = _cand_pdf(str(tmp_path / "c.pdf"), [(50, 50, 500, 150)], text_rect=fitz.Rect(40, 40, 520, 200))
    assert pipe.picture_candidates(page, vcfg) == []
    vcfg = dict(vcfg, prefilter=dict(vcfg["prefilter"], min_area_ratio=0.5))
    page = _cand_pdf(str(tmp_path / "d.pdf"), [(50, 300, 200, 360)])
    assert pipe.picture_candidates(page, vcfg) == []


def test_prefilter_thresholds_from_config_and_disable(pipe, tmp_path):
    vcfg = pipe.vision_client.load_vision_config()
    page = _cand_pdf(str(tmp_path / "c.pdf"), [(50, 150, 350, 152)])
    assert pipe.picture_candidates(page, vcfg) == []
    off = dict(vcfg, prefilter=dict(vcfg["prefilter"], enabled=False))
    assert len(pipe.picture_candidates(page, off)) == 1
    # missing block -> documented fallbacks apply
    bare = {k: v for k, v in vcfg.items() if k != "prefilter"}
    assert pipe.picture_candidates(page, bare) == []


def test_heading_strip_emitted_as_heading_not_figure(pipe, stub, tmp_path):
    stub.text = "第二章 施工基準"
    doc = fitz.open()
    page = doc.new_page()
    _jp(page, 60, PARA1)
    page.insert_image(fitz.Rect(100, 200, 265, 210), stream=_png(660, 40), keep_proportion=False)
    _jp(page, 400, PARA2)
    pdf = str(tmp_path / "h.pdf")
    doc.save(pdf)
    out = _run(pipe, pdf, vision=True)
    assert "\n## 第二章 施工基準" in out
    assert pipe.VLM_FIGURE_OPEN not in out


def decision_pdf(path):
    """A fans out to B and C by two unlabeled arrows (no native label text)."""
    doc = fitz.open()
    page = doc.new_page()
    _jp(page, 40, PARA1)
    boxes = {"A": fitz.Rect(200, 150, 400, 200), "B": fitz.Rect(100, 330, 300, 380), "C": fitz.Rect(320, 400, 520, 450)}
    heads = {"A": "判定", "B": "調査開始", "C": "措置の実施"}
    sh = page.new_shape()
    for r in boxes.values():
        sh.draw_rect(r)
        sh.finish(color=(0, 0, 0))
    for x0, x1, y1 in ((250, 200, 330), (350, 420, 400)):
        sh.draw_polyline([(x0, 200), (x0, 260), (x1, 260), (x1, y1)])
        sh.finish(color=(0, 0, 0), closePath=False)
        sh.draw_polyline([(x1 - 3, y1 - 6), (x1, y1), (x1 + 3, y1 - 6)])
        sh.finish(color=(0, 0, 0), closePath=False)
    sh.commit()
    for k, r in boxes.items():
        page.insert_text((r.x0 + 8, r.y0 + 20), heads[k], fontname="japan", fontsize=11)
    doc.save(path)
    return path


def test_vlm_label_fallback_for_missing_decision_labels(pipe, stub, tmp_path):
    stub.text = "はい"
    pdf = decision_pdf(str(tmp_path / "d.pdf"))
    out = _run(pipe, pdf, vision=True)
    calls = stub.ocr_calls()
    assert 1 <= len(calls) <= 3  # vlm_max_calls_per_page
    assert all(c[1]["kind"] == "text" for c in calls)
    assert "--[はい]-->" in out


def test_vlm_label_fallback_off_when_vision_off_or_failing(pipe, tmp_path, monkeypatch):
    pdf = decision_pdf(str(tmp_path / "d.pdf"))
    monkeypatch.setenv("VISION_BASE_PATH", "http://127.0.0.1:9")  # unreachable
    off = _run(pipe, pdf, vision=False)
    on = _run(pipe, pdf, vision=True)
    assert on == off and "--[" not in on and "判定 -> 調査開始" in on


# runs last: main() reroutes parser messages globally, which disturbs later pymupdf4llm calls
def test_main_vision_flag_parsing(pipe, tmp_path, monkeypatch, capsys):
    seen = {}
    monkeypatch.setattr(pipe, "process_pdf", lambda p, vision=False, client=None: seen.setdefault("v", vision) or "x")
    monkeypatch.setattr(pipe, "apply_tessdata_dir", lambda c: None)
    for argv, want in ((["x.py", "a.pdf"], False), (["x.py", "a.pdf", "--vision", "off"], False), (["x.py", "a.pdf", "--vision", "on"], True)):
        seen.clear()
        monkeypatch.setattr(sys, "argv", argv)
        pipe.main()
        assert seen["v"] is want
