"""Plan 21-10: helper logic of scripts/ci/vision/run_pipeline_check.py (no model, no network)."""
from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts" / "ci" / "vision"))
sys.path.insert(0, str(REPO))

import run_pipeline_check as rpc  # noqa: E402
import vision_client  # noqa: E402


def test_strip_additive_removes_figures_and_edges():
    text = f"A\n\n{rpc.mop.VLM_FIGURE_OPEN}\nfig\n{rpc.mop.VLM_FIGURE_CLOSE}\n\nB\n\n{rpc.mop.EDGES_OPEN}\nx -> y\n{rpc.mop.EDGES_CLOSE}"
    out = rpc.strip_additive(text)
    assert "fig" not in out and "->" not in out and "A" in out and "B" in out


def test_covered_ratio_detects_loss():
    assert rpc.covered_ratio("あいうえお", "xあいxうえおy") == 1.0
    assert rpc.covered_ratio("あいうえお", "あい") < 1.0


def test_generated_photos_classify_as_photo():
    cfg = vision_client.load_vision_config()
    for seed in (11, 23, 37, 41):
        assert vision_client.classify_kind(rpc.make_photo(seed), 0.0, cfg) == "photo"


def test_photo_pdf_has_text_layer_and_picture(tmp_path):
    pdf = rpc.build_photo_pdf(tmp_path / "p.pdf", [rpc.make_photo(1)])
    doc = rpc.rs.fitz.open(str(pdf))
    assert len(doc[0].get_text()) > 50 and len(doc[0].get_image_info()) == 1


def test_split_pages_handles_windows_crlf_stdout():
    lf = "<!-- Page 1 -->\nあ\nい\n\n<!-- Page 3 -->\nう"
    assert rpc.split_pages(lf) == {1: "あ\nい", 3: "う"}
    assert rpc.split_pages(lf.replace("\n", "\r\n")) == {1: "あ\nい", 3: "う"}
