"""Native figure text is kept, OCR'd picture text dropped (markitdown_ocr_pipeline)."""
from __future__ import annotations

from test_ocr_pass_selection import _load

m = _load()

NATIVE = "土壌汚染状況調査・報告\n汚染状態に関する基準への適合性\n要措置区域\n"
FIG = "<!-- Start of picture text -->土壌汚染状況調査・報告<br>汚染状態に関する基準への適合性<br>要措置区域<!-- End of picture text -->"
RASTER = "<!-- Start of picture text -->ーー衣ェ 1:。 公雷ブヌブ<!-- End of picture text -->"


def test_native_ratio():
    assert m.native_ratio("土壌汚染状況調査", NATIVE) == 1.0
    assert m.native_ratio("衣ェ公雷ブヌブ", NATIVE) == 0.0
    assert m.native_ratio("abc", NATIVE) == 0.0


def test_native_figure_text_survives_clean_text():
    out = m.clean_text(m.keep_native_picture_text("1.1.2\n" + FIG, NATIVE, 0.9))
    assert "汚染状態に関する基準への適合性" in out and "<br>" not in out and "picture text" not in out


def test_fig_text_replaces_row_order_once():
    md = FIG + "\n本文\n" + FIG
    out = m.keep_native_picture_text(md, NATIVE, 0.9, "要措置区域\n都道府県知事が指定")
    assert out.count("都道府県知事が指定") == 1 and "本文" in out


def test_ocr_picture_text_still_dropped():
    out = m.clean_text(m.keep_native_picture_text("本文です。\n" + RASTER, NATIVE, 0.9))
    assert "公雷" not in out and "本文です" in out


def test_collapse_cjk_spacing_keeps_newlines():
    assert m.collapse_cjk_spacing("要措置区域\n形質変更") == "要措置区域\n形質変更"
    assert m.collapse_cjk_spacing("要 措 置") == "要措置"
    assert m.collapse_cjk_spacing("要　措") == "要措"


def test_figure_text_lines_survive_clean_text():
    out = m.clean_text("要措置区域\n形質変更時要届出区域\n該当する")
    assert out.split("\n") == ["要措置区域", "形質変更時要届出区域", "該当する"]
