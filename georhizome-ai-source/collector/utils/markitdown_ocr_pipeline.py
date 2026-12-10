#!/usr/bin/env python3
"""
MarkItDown + Multi-PSM Tesseract Japanese OCR Pipeline for AnythingLLM Collector.
Converts PDFs to clean Markdown using MarkItDown, automatically performing Tesseract OCR with
Dual-PSM (Horizontal + Vertical PSM 5) on scanned pages, diagrams, or vertical Japanese text,
NFKC Unicode normalization, and CJK whitespace collapsing.
Enforces Zero-Hardcoding Architecture: dynamically loads operational parameters from config/app_config.json.
"""

from __future__ import annotations

import sys
import os
import re
import io
import json
import unicodedata
from typing import Any, Dict, List, Optional, Tuple
import fitz  # PyMuPDF
import pymupdf4llm
import pytesseract
from PIL import Image, ImageEnhance

CID_PATTERN = re.compile(r"\(cid:\d+\)")
JP_CHAR_PATTERN = r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\u3000-\u303f\uff00-\uffef]"

def load_ocr_config():
    """Dynamically load OCR parameters from config/app_config.json with safe fallbacks (Zero-Hardcoding)."""
    config_path = os.path.join(os.path.dirname(__file__), "..", "..", "..", "config", "app_config.json")
    config_path = os.path.abspath(config_path)
    
    defaults = {
        "dpi": 300,
        "contrast_enhancement": 1.8,
        "min_readable_chars": 50,
        "cid_threshold": 3,
        "vertical_psm": "--psm 5",
        "horizontal_psm": "--psm 6",
        "lang_horizontal": "jpn",
        "lang_vertical": "jpn_vert+jpn",
        "pass_confidence_margin": 5.0,
        "picture_text_min_native_ratio": 0.9,
        "tessdata_dirs": []
    }
    
    if os.path.exists(config_path):
        try:
            with open(config_path, "r", encoding="utf-8") as f:
                app_cfg = json.load(f)
                if isinstance(app_cfg, dict) and "ocr" in app_cfg:
                    defaults.update(app_cfg["ocr"])
        except Exception as e:
            sys.stderr.write(f"[markitdown_ocr] Warning: Failed to read {config_path}: {e}\n")
            
    return defaults

def collapse_cjk_spacing(text: str) -> str:
    """Collapse whitespace between CJK/Kana characters incorrectly inserted by Tesseract word segmentation."""
    if not text:
        return ""
    return re.sub(r'(?<=[\u4E00-\u9FFF\u3040-\u30FF])\s+(?=[\u4E00-\u9FFF\u3040-\u30FF])', '', text)

def clean_text(text: str) -> str:
    """Remove garbled CID font artifacts, parser status lines, perform NFKC normalization, CJK whitespace collapsing, and space cleanup."""
    if not text:
        return ""
    normalized = unicodedata.normalize('NFKC', text)
    cleaned = CID_PATTERN.sub("", normalized)
    cleaned = cleaned.replace('\x00', '')
    cleaned = cleaned.replace('\0', '')
    import re
    cleaned = re.sub(r"=== Document parser messages ===[\s\S]*?=== Document parser messages ===", "", cleaned)
    cleaned = re.sub(r"Using Tesseract for OCR processing\.?\n*", "", cleaned)
    cleaned = re.sub(r"=== Document parser messages ===.*", "", cleaned)
    cleaned = re.sub(r"Using Tesseract for OCR processing.*", "", cleaned)
    cleaned = re.sub(r"OCR on page\.number=.*", "", cleaned)
    cleaned = re.sub(r"<!-- Start of picture text -->[\s\S]*?<!-- End of picture text -->", "", cleaned)
    cleaned = re.sub(r"<!-- Start of picture text -->", "", cleaned)
    cleaned = re.sub(r"<!-- End of picture text -->", "", cleaned)
    cleaned = re.sub(r"[ \t]+", " ", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    cleaned = collapse_cjk_spacing(cleaned)
    return cleaned.strip()

PICTURE_BLOCK = re.compile(r"<!-- Start of picture text -->([\s\S]*?)<!-- End of picture text -->")
_CJK = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff]")


def _cjk_bigrams(text: str) -> List[str]:
    chars = _CJK.findall(unicodedata.normalize("NFKC", text))
    return [a + b for a, b in zip(chars, chars[1:])]


def native_ratio(block: str, native_text: str) -> float:
    """Share of the block's CJK bigrams found in the page's native text layer."""
    grams = _cjk_bigrams(block)
    if not grams:
        return 0.0
    native = set(_cjk_bigrams(native_text))
    return sum(g in native for g in grams) / len(grams)


def figure_text(page: Any, min_area_ratio: float = 0.05) -> str:
    """Native text of the page's figures, one text box per line, in content
    order. Figures = vector drawing clusters (flowcharts are lines + boxes,
    not images) covering at least ``min_area_ratio`` of the page."""
    try:
        page_area = abs(page.rect)
        rects = [r for r in page.cluster_drawings() if page_area and abs(r) / page_area >= min_area_ratio]
        if not rects:
            return ""
        lines = []
        for b in page.get_text("blocks"):
            if len(b) > 6 and b[6] != 0:  # image block
                continue
            cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
            if any(r.x0 <= cx <= r.x1 and r.y0 <= cy <= r.y1 for r in rects):
                t = re.sub(r"\s*\n\s*", "", b[4]).strip()
                if t:
                    lines.append(t)
        return "\n".join(lines)
    except Exception:
        return ""


def keep_native_picture_text(md: str, native_text: str, min_ratio: float, fig_text: str = "") -> str:
    """pymupdf4llm wraps text inside figures (flowcharts, vector diagrams) in
    "picture text" markers. When that text comes from the PDF's own text layer
    it is exact and must be kept (dropping it sent page 14 of the soil guideline
    to Tesseract, which garbled the flowchart). pymupdf4llm reads it row by row
    across columns, so ``fig_text`` (one line per text box) replaces it when
    available. Blocks not backed by the text layer (OCR of raster images) are
    left for clean_text to drop."""
    used = False

    def repl(m: "re.Match[str]") -> str:
        nonlocal used
        body = m.group(1)
        if native_ratio(body, native_text) < min_ratio:
            return m.group(0)
        if fig_text:
            if used:
                return ""
            used = True
            return "\n" + fig_text + "\n"
        return "\n" + re.sub(r"<br\s*/?>", "\n", body).strip() + "\n"
    return PICTURE_BLOCK.sub(repl, md or "")


def format_vertical_to_horizontal(text: str) -> str:
    """
    Post-process OCR output from vertical Japanese text recognition (jpn_vert).
    Converts vertical line-broken characters into natural, continuous horizontal Japanese sentences
    so LLMs can read and understand the Markdown context effortlessly.
    """
    if not text:
        return ""
    
    # 1. Clean HTML <br> tags between text
    cleaned = re.sub(r"<br\s*/?>", "", text)
    
    # 2. Join lines where vertical characters are broken line-by-line into horizontal sentences
    for _ in range(6):
        cleaned = re.sub(f"({JP_CHAR_PATTERN})\n({JP_CHAR_PATTERN})", r"\1\2", cleaned)
        
    # 3. Clean remaining table borders or artifacts and collapse CJK spacing
    cleaned = re.sub(r"\|[ \t]*\|", "", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    cleaned = collapse_cjk_spacing(cleaned)
    return cleaned.strip()

def route_parser_messages_to_stderr() -> None:
    """Send pymupdf/pymupdf4llm parser messages to stderr; stdout is the document text."""
    fitz.set_messages(stream=sys.stderr)


def select_ocr_pass(
    text_horiz: str,
    text_vert: str,
    conf_horiz: Optional[float] = None,
    conf_vert: Optional[float] = None,
    conf_margin: float = 5.0,
) -> str:
    """Pick the better Dual-PSM pass; ties go to horizontal.

    When both mean word confidences are known and differ by at least conf_margin, the more
    confident pass wins: tessdata_best's PSM 5 pass on a horizontal page emits more (noise)
    Japanese glyphs at ~70 confidence vs ~90 for the correct pass. Otherwise the pass that
    recognized more Japanese characters wins (raw length is noise-prone).
    """
    if conf_horiz is not None and conf_vert is not None and abs(conf_horiz - conf_vert) >= conf_margin:
        return text_vert if conf_vert > conf_horiz else text_horiz
    jp_vert_count = len(re.findall(JP_CHAR_PATTERN, text_vert))
    jp_horiz_count = len(re.findall(JP_CHAR_PATTERN, text_horiz))
    return text_vert if jp_vert_count > jp_horiz_count else text_horiz


def ocr_text_and_confidence(img, lang: str, config: str) -> Tuple[str, Optional[float]]:
    """One Tesseract run: text rebuilt line by line from image_to_data, plus mean word confidence."""
    data = pytesseract.image_to_data(img, lang=lang, config=config, output_type=pytesseract.Output.DICT)
    lines: Dict[Tuple[int, int, int], List[str]] = {}
    confs: List[float] = []
    for i, word in enumerate(data.get("text", [])):
        word = (word or "").strip()
        try:
            conf = float(data["conf"][i])
        except (KeyError, TypeError, ValueError):
            conf = -1.0
        if not word or conf < 0:
            continue
        confs.append(conf)
        key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
        lines.setdefault(key, []).append(word)
    paragraphs: Dict[Tuple[int, int], List[str]] = {}
    for (block, par, _line), words in sorted(lines.items()):
        paragraphs.setdefault((block, par), []).append(" ".join(words))
    text = "\n\n".join("\n".join(ls) for _k, ls in sorted(paragraphs.items()))
    return text, (sum(confs) / len(confs) if confs else None)


def resolve_tessdata_dir(cfg: Dict[str, Any]) -> Optional[str]:
    """TESSDATA_PREFIX wins; else first configured dir (~ expanded) holding jpn.traineddata.

    Processes started before install.ps1 set the User-scope TESSDATA_PREFIX (or by a launcher
    with a stale environment) otherwise fall back to Tesseract's built-in dir, which lacks jpn.
    """
    if os.environ.get("TESSDATA_PREFIX"):
        return None
    for cand in cfg.get("tessdata_dirs") or []:
        d = os.path.expanduser(str(cand))
        if os.path.isfile(os.path.join(d, "jpn.traineddata")):
            return d
    return None


def apply_tessdata_dir(cfg: Dict[str, Any]) -> None:
    """Export the resolved dir as TESSDATA_PREFIX for the tesseract subprocesses (no CLI quoting)."""
    tessdata_dir = resolve_tessdata_dir(cfg)
    if tessdata_dir:
        os.environ["TESSDATA_PREFIX"] = tessdata_dir
        sys.stderr.write(f"[markitdown_ocr] TESSDATA_PREFIX unset; using {tessdata_dir}\n")


def ocr_pdf_page(page, page_num: int) -> str:
    """Render a PDF page to image and perform Dual-PSM (Horizontal + Vertical) Tesseract OCR."""
    cfg = load_ocr_config()
    try:
        # Render page at configured DPI for high-accuracy OCR
        dpi_val = cfg.get("dpi", 300)
        pix = page.get_pixmap(dpi=dpi_val)
        img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)

        # Image enhancement for contrast
        gray = img.convert("L")
        enhancer = ImageEnhance.Contrast(gray)
        enhanced_img = enhancer.enhance(cfg.get("contrast_enhancement", 1.8))

        # Pass A: Horizontal / Block Layout
        lang_h = cfg.get("lang_horizontal", "jpn")
        psm_h = cfg.get("horizontal_psm", "--psm 6")
        text_horiz, conf_h = ocr_text_and_confidence(enhanced_img, lang_h, psm_h)
        text_horiz = clean_text(text_horiz.strip())

        # Pass B: Vertical Japanese Layout
        lang_v = cfg.get("lang_vertical", "jpn_vert+jpn")
        psm_v = cfg.get("vertical_psm", "--psm 5")
        text_vert_raw, conf_v = ocr_text_and_confidence(enhanced_img, lang_v, psm_v)
        text_vert_raw = clean_text(text_vert_raw.strip())
        
        # Convert vertical OCR text into natural horizontal Japanese format
        text_vert = format_vertical_to_horizontal(text_vert_raw)

        margin = float(cfg.get("pass_confidence_margin", 5.0))
        sys.stderr.write(
            f"[markitdown_ocr] Page {page_num} pass confidence horiz={conf_h} vert={conf_v} margin={margin}\n"
        )
        return select_ocr_pass(text_horiz, text_vert, conf_h, conf_v, margin)

    except Exception as e:
        sys.stderr.write(f"[markitdown_ocr] Page {page_num} OCR error: {e}\n")
        return ""

def process_pdf(pdf_path: str) -> str:
    """Process a PDF file through MarkItDown + Multi-PSM Tesseract OCR pipeline in page sequence."""
    if not os.path.exists(pdf_path):
        sys.stderr.write(f"[markitdown_ocr] File not found: {pdf_path}\n")
        sys.exit(1)

    cfg = load_ocr_config()
    doc = fitz.open(pdf_path)
    total_pages = len(doc)
    page_outputs = []

    cid_thresh = cfg.get("cid_threshold", 3)
    min_chars = cfg.get("min_readable_chars", 50)

    for i in range(total_pages):
        page = doc[i]
        page_num = i + 1
        
        # Write progress to file
        progress_path = pdf_path + ".progress"
        try:
            with open(progress_path, "w") as f:
                json.dump({"current": page_num, "total": total_pages, "message": f"Parsing page {page_num} of {total_pages}... (Tesseract OCR)"}, f)
        except Exception:
            pass
        
        # Suppress PyMuPDF4LLM stdout logging messages
        old_stdout = sys.stdout
        sys.stdout = io.StringIO()
        try:
            page_md = pymupdf4llm.to_markdown(pdf_path, pages=[i], write_images=False, embed_images=False)
        except Exception:
            page_md = ""
        finally:
            sys.stdout = old_stdout

        try:
            native_text = page.get_text()
        except Exception:
            native_text = ""
        if PICTURE_BLOCK.search(page_md or ""):
            page_md = keep_native_picture_text(
                page_md, native_text, float(cfg.get("picture_text_min_native_ratio", 0.9)), figure_text(page))

        # Check if page text is heavily garbled with (cid:xxxx) or contains minimal Japanese text
        cid_count = len(CID_PATTERN.findall(page_md))
        cleaned_md = clean_text(page_md)
        jp_count = len(re.findall(JP_CHAR_PATTERN, cleaned_md))

        # If page has CID garble or < min_chars Japanese characters, run Dual-PSM Tesseract OCR
        if cid_count > cid_thresh or jp_count < min_chars:
            ocr_text = ocr_pdf_page(page, page_num)
            ocr_text_clean = clean_text(ocr_text)
            ocr_jp_count = len(re.findall(JP_CHAR_PATTERN, ocr_text_clean))
            if ocr_jp_count > jp_count:
                cleaned_md = ocr_text_clean

        # Ensure all Markdown outputs are formatted as clean horizontal text
        cleaned_md = format_vertical_to_horizontal(cleaned_md)

        if cleaned_md:
            page_outputs.append(f"<!-- Page {page_num} -->\n{cleaned_md}")

    doc.close()
    return "\n\n".join(page_outputs)

def main():
    if len(sys.argv) < 2:
        sys.argv.append("/Users/baizid_alhamid/Downloads/GeoRhizome/GeoRhizome PDF/b_dourokeikan_reikisyu.pdf")

    pdf_path = sys.argv[1]
    route_parser_messages_to_stderr()
    apply_tessdata_dir(load_ocr_config())
    result_md = process_pdf(pdf_path)
    print(result_md)

if __name__ == "__main__":
    main()
