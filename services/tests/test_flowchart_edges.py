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


def _decision_page(labels, extra_text=()):
    """A with two elbow connectors to B (left) and D (right); labels = [(text, x, y)]."""
    boxes = {"A": fitz.Rect(100, 50, 200, 80), "B": fitz.Rect(20, 200, 120, 230), "D": fitz.Rect(180, 260, 280, 290)}
    page = _page(
        [[(130, 80), (130, 140), (70, 140), (70, 200)], [(170, 80), (170, 140), (230, 140), (230, 260)]],
        boxes=boxes,
    )
    for text, x, y in list(labels) + list(extra_text):
        page.insert_text((x, y), text, fontsize=8)
    return page


def test_labeled_edges_one_to_one():
    page = _decision_page([("YES", 112, 110), ("NO", 175, 150)])
    got = sorted(fe.extract_labeled_edges(page), key=lambda e: e[1])
    assert got == [("A", "B", "YES"), ("A", "D", "NO")]


def test_label_too_long_or_too_far_not_attached():
    page = _decision_page([("this is a long caption", 112, 110), ("NO", 255, 200)])
    assert sorted(fe.extract_labeled_edges(page), key=lambda e: e[1]) == [("A", "B", None), ("A", "D", None)]


def test_label_outside_drawing_cluster_ignored():
    page = _decision_page([("p.3", 85, 800)])
    assert all(lab is None for _, _, lab in fe.extract_labeled_edges(page))


def test_unlabeled_connector_unchanged_and_projection():
    page = _page([[(150, 80), (150, 150)], [(150, 180), (150, 250)]])
    assert fe.extract_labeled_edges(page) == [("A", "B", None), ("B", "C", None)]
    assert fe.extract_edges(page) == [("A", "B"), ("B", "C")]


def test_labels_disabled_by_config(monkeypatch):
    page = _decision_page([("YES", 112, 110), ("NO", 175, 150)])
    monkeypatch.setattr(fe, "load_label_config", lambda: dict(fe.LABEL_FALLBACKS, enabled=False))
    assert all(lab is None for _, _, lab in fe.extract_labeled_edges(page))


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


@pytest.mark.skipif(not (os.path.exists(PDF) and os.path.exists(REFS)), reason="local eval data missing")
def test_p14_labeled_edge_f1_reported():
    refs = json.load(open(REFS, encoding="utf-8"))["p14"]
    ref = refs.get("edges_labeled")
    if not ref:
        pytest.skip("refs.json has no edges_labeled")
    page = fitz.open(PDF)[0]
    nodes = fe.find_nodes(page, heading=True)
    hyp = fe.extract_labeled_edges(page, nodes=nodes)
    triples = {(a, b, l) for a, b, l in hyp if l}
    names = refs["nodes"]

    def hit(src_key, dst_key, label):
        s, d = names[src_key], names[dst_key]
        return any(label == l and s in a and d in b for a, b, l in triples)

    found = [hit(r["src"], r["dst"], r["label"]) for r in ref]
    tp = sum(found)
    p = tp / len([t for t in triples]) if triples else 0.0
    r_ = tp / len(ref)
    f1 = 2 * p * r_ / (p + r_) if p + r_ else 0.0
    print(f"\nP14 LABELED EDGES hyp={len(triples)} ref={len(ref)} precision={p:.3f} recall={r_:.3f} f1={f1:.3f}")
    assert r_ == 1.0


# --- 22-07: label_reader (VLM fallback hook; the module itself stays model-free) -------
def test_label_reader_called_for_unlabeled_decision_connectors():
    page = _decision_page([])
    rects = []

    def reader(rect):
        rects.append(rect)
        return "はい" if rect[0] < 100 else "いいえ"

    got = sorted(fe.extract_labeled_edges(page, label_reader=reader), key=lambda e: e[1])
    assert got == [("A", "B", "はい"), ("A", "D", "いいえ")]
    assert len(rects) == 2
    for x0, y0, x1, y1 in rects:  # crop = connector midpoint +- crop_margin_pt
        assert (x1 - x0, y1 - y0) == (48.0, 48.0)


def test_label_reader_skipped_for_labeled_and_non_decision():
    calls = []
    page = _decision_page([("YES", 112, 110), ("NO", 175, 150)])
    assert fe.extract_labeled_edges(page, label_reader=lambda r: calls.append(r) or "x") == fe.extract_labeled_edges(page)
    assert calls == []
    chain = _page([[(150, 80), (150, 150)], [(150, 180), (150, 250)]])  # no node with 2 outgoing
    fe.extract_labeled_edges(chain, label_reader=lambda r: calls.append(r) or "x")
    assert calls == []


def test_label_reader_partial_only_missing(monkeypatch):
    page = _decision_page([("YES", 112, 110)])
    calls = []
    got = sorted(fe.extract_labeled_edges(page, label_reader=lambda r: calls.append(r) or "NO2"), key=lambda e: e[1])
    assert got == [("A", "B", "YES"), ("A", "D", "NO2")]
    assert len(calls) == 1


def test_label_reader_call_cap_and_config_off(monkeypatch):
    page = _decision_page([])
    calls = []
    monkeypatch.setattr(fe, "load_label_config", lambda: dict(fe.LABEL_FALLBACKS, vlm_max_calls_per_page=1))
    fe.extract_labeled_edges(page, label_reader=lambda r: calls.append(r) or "a")
    assert len(calls) == 1
    calls.clear()
    monkeypatch.setattr(fe, "load_label_config", lambda: dict(fe.LABEL_FALLBACKS, vlm_fallback=False))
    fe.extract_labeled_edges(page, label_reader=lambda r: calls.append(r) or "a")
    assert calls == []


def test_label_reader_failure_or_junk_leaves_unlabeled():
    page = _decision_page([])

    def boom(rect):
        raise RuntimeError("vlm down")

    assert all(l is None for _, _, l in fe.extract_labeled_edges(page, label_reader=boom))
    assert all(l is None for _, _, l in fe.extract_labeled_edges(page, label_reader=lambda r: None))
    assert all(l is None for _, _, l in fe.extract_labeled_edges(page, label_reader=lambda r: "x" * 40))
    assert all(l is None for _, _, l in fe.extract_labeled_edges(page, labels=False, label_reader=lambda r: "a"))
