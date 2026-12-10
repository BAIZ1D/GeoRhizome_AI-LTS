"""Geometry flowchart edge extraction (no model). Synthetic PDFs built with fitz."""
from __future__ import annotations

import importlib.util
import json
import os
import warnings

import pytest

warnings.filterwarnings("ignore")
fitz = pytest.importorskip("fitz")

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, rel))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


fe = _load("flowchart_edges", "georhizome-ai-source/collector/utils/flowchart_edges.py")

BOXES = {"A": fitz.Rect(100, 50, 200, 80), "B": fitz.Rect(100, 150, 200, 180), "C": fitz.Rect(100, 250, 200, 280)}


def _page(arrows, boxes=BOXES, heads=True):
    doc = fitz.open()
    page = doc.new_page()
    sh = page.new_shape()
    for name, r in boxes.items():
        sh.draw_rect(r)
        sh.finish(color=(0, 0, 0))
        sh.insert_textbox(r, name, fontsize=11, align=1)
    for pts in arrows:
        headless = isinstance(pts, tuple)
        pts = pts[0] if headless else pts
        sh.draw_polyline(pts)
        sh.finish(color=(0, 0, 0), closePath=False)
        if heads and not headless:
            x, y = pts[-1]
            px, py = pts[-2]
            dx, dy = (x - px), (y - py)
            n = max((dx * dx + dy * dy) ** 0.5, 1)
            ux, uy = dx / n, dy / n
            b = (x - 6 * ux, y - 6 * uy)
            sh.draw_polyline([(b[0] - 3 * uy, b[1] + 3 * ux), (x, y), (b[0] + 3 * uy, b[1] - 3 * ux)])
            sh.finish(color=(0, 0, 0), closePath=False)
    sh.commit()
    return page


def test_two_directed_edges():
    page = _page([[(150, 80), (150, 150)], [(150, 180), (150, 250)]])
    assert fe.extract_edges(page) == [("A", "B"), ("B", "C")]


def test_reverse_direction():
    page = _page([[(150, 150), (150, 80)]])
    assert fe.extract_edges(page) == [("B", "A")]


def test_snap_tolerance_gap():
    page = _page([[(150, 83), (150, 147)]])
    assert fe.extract_edges(page, snap_tolerance_pt=5) == [("A", "B")]
    assert fe.extract_edges(page, snap_tolerance_pt=0.5) == []


def test_elbow_polyline():
    page = _page([[(200, 65), (260, 65), (260, 165), (200, 165)]])
    assert fe.extract_edges(page) == [("A", "B")]


def test_no_arrowhead_is_ambiguous():
    page = _page([[(150, 80), (150, 150)]], heads=False)
    assert fe.extract_edges(page) == []


def test_junction_fan_in():
    boxes = dict(BOXES)
    boxes["D"] = fitz.Rect(300, 50, 400, 80)
    page = _page(
        [([(150, 80), (150, 110)],), ([(350, 80), (350, 110), (150, 110)],), [(150, 110), (150, 150)]],
        boxes=boxes,
    )
    assert sorted(fe.extract_edges(page)) == [("A", "B"), ("D", "B")]


def test_empty_and_small_pages():
    doc = fitz.open()
    page = doc.new_page()
    assert fe.extract_edges(page) == []
    assert fe.extract_edges(_page([], boxes={"A": BOXES["A"]})) == []


def test_drawing_cap_returns_empty(monkeypatch):
    page = _page([[(150, 80), (150, 150)]])
    monkeypatch.setattr(fe, "load_edge_config", lambda: dict(fe.FALLBACKS, max_drawings=1))
    assert fe.extract_edges(page) == []


def test_native_text_untouched():
    page = _page([[(150, 80), (150, 150)]])
    before = page.get_text()
    fe.extract_edges(page)
    assert page.get_text() == before


def test_no_model_references():
    src = open(os.path.join(ROOT, "georhizome-ai-source/collector/utils/flowchart_edges.py"), encoding="utf-8").read()
    assert "Qwen" not in src and "8005" not in src


PDF = os.path.join(ROOT, "scripts/eval/vision/eval-data/pages_7.pdf")
REFS = os.path.join(ROOT, "scripts/eval/vision/eval-data/refs.json")


@pytest.mark.skipif(not (os.path.exists(PDF) and os.path.exists(REFS)), reason="local eval data missing")
def test_p14_score_reported():
    metrics = _load("vision_metrics", "scripts/eval/vision/metrics.py")
    ref = json.load(open(REFS, encoding="utf-8"))["p14"]["edges"]
    page = fitz.open(PDF)[0]
    hyp = fe.extract_edges(page)
    p, r, f1 = metrics.edge_prf(ref, hyp)
    print(f"\nP14 EDGES hyp={len(hyp)} ref={len(ref)} precision={p:.3f} recall={r:.3f} f1={f1:.3f}")
    # Fuzzy: node text from the box may carry bullets/body text beyond the ref label.
    nodes = list(json.load(open(REFS, encoding="utf-8"))["p14"]["nodes"].values())

    def canon(t):
        t = metrics.norm(t)
        if t in [metrics.norm(n) for n in nodes]:
            return t
        hits = [n for n in nodes if metrics.norm(n) and metrics.norm(n) in t]
        return metrics.norm(max(hits, key=len)) if hits else t

    fp, fr, ff = metrics.edge_prf(ref, [(canon(a), canon(b)) for a, b in hyp])
    print(f"P14 EDGES (node-label containment) precision={fp:.3f} recall={fr:.3f} f1={ff:.3f}")
    for e in hyp:
        print("  ", e[0][:14], "->", e[1][:14])
