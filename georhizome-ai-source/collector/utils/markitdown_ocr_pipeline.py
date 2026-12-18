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

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:  # phase 21: optional, the pipeline must keep working without them
    import vision_client
except Exception:  # pragma: no cover
    vision_client = None
try:
    import flowchart_edges
except Exception:  # pragma: no cover
    flowchart_edges = None

# Markers of additive (phase 21) content. clean_text() does not touch them: they are
# inserted after cleaning, and must stay out of its comment-stripping regexes.
HEADING_MARK = "\x00H"  # internal: VLM text of a heading strip (D11), emitted as a markdown heading
VLM_FIGURE_OPEN = "<!-- VLM figure -->"
VLM_FIGURE_CLOSE = "<!-- /VLM figure -->"
EDGES_OPEN = "<!-- Flowchart edges -->"
EDGES_CLOSE = "<!-- /Flowchart edges -->"

# D8: Japanese progress. Structured fields (stage/step/vlm_k/vlm_n) are what the UI reads;
# "message" stays for backward compatibility.
PROGRESS_TEMPLATES = {
    "page": "ページ {current}/{total} を解析中",
    "ocr": "ページ {current}/{total} を解析中（文字認識）",
    "vlm": "ページ {current}/{total} を解析中（図・画像の理解 {vlm_k}/{vlm_n}）",
    "vlm_load": "画像理解モデルを読み込み中…（初回は時間がかかります）",
    "vlm_unload": "画像理解を終了し、メモリを解放しています…",
    "fallback": "画像理解を使用できないため、通常の文字認識で続行します",
}


def progress_message(step: str, current: int = 0, total: int = 0, vlm_k: int = 0, vlm_n: int = 0) -> str:
    return PROGRESS_TEMPLATES[step].format(current=current, total=total, vlm_k=vlm_k, vlm_n=vlm_n)


def write_progress(pdf_path: str, current: int, total: int, step: str, vlm_k: int = 0, vlm_n: int = 0) -> None:
    try:
        with open(pdf_path + ".progress", "w") as f:
            json.dump(
                {
                    "current": current,
                    "total": total,
                    "message": progress_message(step, current, total, vlm_k, vlm_n),
                    "stage": "convert",
                    "step": step,
                    "vlm_k": vlm_k,
                    "vlm_n": vlm_n,
                },
                f,
                ensure_ascii=False,
            )
    except Exception:
        pass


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
    # Horizontal whitespace only: newlines (one figure text box per line) must survive.
    return re.sub(r'(?<=[\u4E00-\u9FFF\u3040-\u30FF])[^\S\r\n]+(?=[\u4E00-\u9FFF\u3040-\u30FF])', '', text)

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


FIGURE_Y_BAND_PT = 10.0


def figure_text(page: Any, min_area_ratio: float = 0.05) -> str:
    """Native text of the page's figures, one text box per line, in reading
    order (y band, then x). Figures = vector drawing clusters (flowcharts are lines + boxes,
    not images) covering at least ``min_area_ratio`` of the page."""
    try:
        page_area = abs(page.rect)
        rects = [r for r in page.cluster_drawings() if page_area and abs(r) / page_area >= min_area_ratio]
        if not rects:
            return ""
        found = []
        for b in page.get_text("blocks"):
            if len(b) > 6 and b[6] != 0:  # image block
                continue
            cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
            if any(r.x0 <= cx <= r.x1 and r.y0 <= cy <= r.y1 for r in rects):
                t = re.sub(r"\s*\n\s*", "", b[4]).strip()
                if t:
                    found.append((int(cy // FIGURE_Y_BAND_PT), b[0], t))
        found.sort(key=lambda f: (f[0], f[1]))  # (y band, x), not content-stream order
        return "\n".join(t for _, _, t in found)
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

_MD_NOISE = re.compile(r"[\s*_`#>|\-]+")


def _strip_map(md: str) -> Tuple[str, List[int]]:
    """md without whitespace/markdown punctuation, plus index map back into md."""
    chars: List[str] = []
    idx: List[int] = []
    for i, c in enumerate(md):
        if _MD_NOISE.match(c):
            continue
        chars.append(c)
        idx.append(i)
    return "".join(chars), idx


def insert_figures(md: str, figures: List[Tuple[Tuple[float, float, float, float], str]],
                   blocks: List[Tuple[float, float, str]]) -> str:
    """Place each figure's VLM text after the markdown line holding the last native text
    block that ends above the figure (reading order); figures that cannot be located go at
    the end. ``blocks`` = (y0, y1, text) of native text blocks sorted in reading order."""
    if not figures:
        return md
    flat, imap = _strip_map(md)
    placed: List[Tuple[int, int, str]] = []
    for order, (bbox, text) in enumerate(figures):
        pos = len(md)
        prev = [b for b in blocks if b[1] <= bbox[1] + 2]
        if not prev:
            pos = 0
        else:
            needle = _MD_NOISE.sub("", unicodedata.normalize("NFKC", prev[-1][2]))[-12:]
            at = flat.find(needle) if needle else -1
            if at >= 0:
                end = imap[at + len(needle) - 1] + 1
                nl = md.find("\n", end)
                pos = len(md) if nl < 0 else nl
        placed.append((pos, order, text))
    out = md
    for pos, _order, text in sorted(placed, key=lambda t: (t[0], t[1]), reverse=True):
        if text.startswith(HEADING_MARK):
            block = "## " + text[len(HEADING_MARK):]
        else:
            block = f"{VLM_FIGURE_OPEN}\n{text}\n{VLM_FIGURE_CLOSE}"
        out = out[:pos] + f"\n\n{block}\n\n" + out[pos:]
    return re.sub(r"\n{3,}", "\n\n", out).strip()


def _overlap(bbox: Tuple[float, float, float, float], blocks_xy: List[Tuple[float, float, float, float]]) -> float:
    area = max((bbox[2] - bbox[0]) * (bbox[3] - bbox[1]), 1e-6)
    covered = 0.0
    for x0, y0, x1, y1 in blocks_xy:
        w = min(bbox[2], x1) - max(bbox[0], x0)
        h = min(bbox[3], y1) - max(bbox[1], y0)
        if w > 0 and h > 0:
            covered += w * h
    return min(covered / area, 1.0)


PREFILTER_FALLBACKS: Dict[str, Any] = {
    "enabled": True,
    "min_short_side_pt": 6.0,  # hairline rules / underlines
    "max_aspect_ratio": 40.0,  # extreme strips (page borders, separators)
    "min_area_ratio": 0.0005,  # of page area; glyph markers / bullets
    "max_native_overlap": 0.5,  # covered by the page's own text layer
    "heading_min_aspect": 8.0,  # heading strips ~10 pt tall, 14-26:1 (D11)
    "heading_max_short_side_pt": 16.0,
}


def prefilter_config(vcfg: Dict[str, Any]) -> Dict[str, Any]:
    cfg = dict(PREFILTER_FALLBACKS)
    over = (vcfg or {}).get("prefilter")
    if isinstance(over, dict):
        for k, default in PREFILTER_FALLBACKS.items():
            v = over.get(k)
            if isinstance(default, bool):
                if isinstance(v, bool):
                    cfg[k] = v
            elif isinstance(v, (int, float)) and not isinstance(v, bool):
                cfg[k] = float(v)
    return cfg


def prefilter_picture(bbox: Tuple[float, float, float, float], overlap: float, page_area: float,
                      pcfg: Dict[str, Any]) -> Tuple[bool, bool]:
    """(keep, is_heading_strip) from the display geometry of an embedded picture (D8/D11)."""
    if not pcfg["enabled"]:
        return True, False
    w, h = bbox[2] - bbox[0], bbox[3] - bbox[1]
    short, long_ = min(w, h), max(w, h)
    if short < float(pcfg["min_short_side_pt"]):
        return False, False
    aspect = long_ / short
    if aspect > float(pcfg["max_aspect_ratio"]):
        return False, False
    if page_area and (w * h) / page_area < float(pcfg["min_area_ratio"]):
        return False, False
    if overlap >= float(pcfg["max_native_overlap"]):
        return False, False
    heading = aspect >= float(pcfg["heading_min_aspect"]) and short <= float(pcfg["heading_max_short_side_pt"])
    return True, heading


def picture_candidates(page: Any, vcfg: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Embedded raster pictures eligible for the VLM, in reading order (top to bottom).
    Glyph markers (longest source side <= small_raster.skip_max_side_px) and pictures
    mostly covered by native text are dropped; oversize crops are skipped (max_pixels)."""
    out: List[Dict[str, Any]] = []
    seen = set()
    try:
        infos = page.get_image_info(xrefs=True)
        text_boxes = [tuple(b[:4]) for b in page.get_text("blocks") if len(b) > 6 and b[6] == 0]
    except Exception:
        return out
    dpi = float(vcfg["dpi"])
    pcfg = prefilter_config(vcfg)
    page_area = float(page.rect.width * page.rect.height)
    for info in infos:
        bbox = tuple(float(v) for v in info.get("bbox", ()))
        if len(bbox) != 4 or bbox[2] <= bbox[0] or bbox[3] <= bbox[1]:
            continue
        key = (info.get("xref"), tuple(round(v) for v in bbox))
        if key in seen:
            continue
        seen.add(key)
        if vision_client.raster_policy(int(info.get("width", 0)), int(info.get("height", 0)), vcfg)[0] == "skip":
            continue
        px = (bbox[2] - bbox[0]) * dpi / 72.0 * (bbox[3] - bbox[1]) * dpi / 72.0
        if px > float(vcfg["max_pixels"]):
            continue
        overlap = _overlap(bbox, text_boxes)
        if vision_client.covered_by_native(overlap, vcfg):
            continue
        keep, heading = prefilter_picture(bbox, overlap, page_area, pcfg)
        if not keep:
            continue
        out.append({"bbox": bbox, "overlap": overlap, "heading": heading})
    out.sort(key=lambda c: (c["bbox"][1], c["bbox"][0]))
    return out[: int(vcfg["max_images_per_page"])]


def render_picture(page: Any, bbox: Tuple[float, float, float, float], vcfg: Dict[str, Any]):
    """Crop of the picture at vision.dpi, upscaled so its short side reaches
    small_raster.upscale_min_short_side_px (text strips are read, not dropped)."""
    pix = page.get_pixmap(dpi=int(vcfg["dpi"]), clip=fitz.Rect(*bbox))
    img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
    action, factor = vision_client.raster_policy(img.width, img.height, vcfg)
    if action == "upscale":
        img = img.resize((max(1, round(img.width * factor)), max(1, round(img.height * factor))), Image.LANCZOS)
    return img


def vlm_figures(page: Any, vcfg: Dict[str, Any], client: Any, cands: List[Dict[str, Any]],
                on_image: Any = None) -> List[Tuple[Tuple[float, float, float, float], str]]:
    """One picture at a time through the VLM; failures simply yield nothing (D7)."""
    found = []
    for k, cand in enumerate(cands, 1):
        if client.disabled:
            break
        if on_image:
            on_image(k, len(cands))
        try:
            img = render_picture(page, cand["bbox"], vcfg)
            kind = vision_client.classify_kind(img, cand["overlap"], vcfg)
            text = client.read(vision_client.png_bytes(img), kind, img.width * img.height)
        except Exception as e:
            sys.stderr.write(f"[markitdown_ocr] VLM picture error: {e}\n")
            continue
        if text:
            if cand.get("heading"):
                text = HEADING_MARK + " ".join(text.split())
            found.append((cand["bbox"], text))
        else:
            sys.stderr.write(f"[markitdown_ocr] VLM picture dropped ({client.reason})\n")
    return found


def vlm_label_reader(page: Any, vcfg: Dict[str, Any], client: Any):
    """Closure for flowchart_edges.extract_labeled_edges(label_reader=...): one VisionClient.read
    (kind="text", existing verification guards) on a small crop. None when the VLM is off (D7)."""
    if client is None or getattr(client, "disabled", True):
        return None

    def read(rect: Tuple[float, float, float, float]) -> Any:
        if client.disabled:
            return None
        clip = fitz.Rect(*rect) & page.rect
        if clip.is_empty:
            return None
        img = render_picture(page, (clip.x0, clip.y0, clip.x1, clip.y1), vcfg)
        return client.read(vision_client.png_bytes(img), "text", img.width * img.height)

    return read


def flowchart_edges_section(page: Any, vcfg: Dict[str, Any], client: Any = None) -> str:
    """Geometry-recovered flowchart edges ("heading -> heading" or "heading --[label]--> heading" per line); model-free, so it
    never depends on the VLM flag or service (flowchart_edge_source == "geometry")."""
    if flowchart_edges is None or vcfg.get("flowchart_edge_source") != "geometry":
        return ""
    try:
        nodes = flowchart_edges.find_nodes(page, heading=True)
        edges = flowchart_edges.extract_labeled_edges(
            page, nodes=nodes, label_reader=vlm_label_reader(page, vcfg, client))
    except Exception:
        return ""
    if not edges:
        return ""
    body = "\n".join(f"{a} --[{lab}]--> {b}" if lab else f"{a} -> {b}" for a, b, lab in edges)
    return EDGES_OPEN + "\n" + body + "\n" + EDGES_CLOSE


def process_pdf(pdf_path: str, vision: bool = False, client: Any = None) -> str:
    """Process a PDF file through MarkItDown + Multi-PSM Tesseract OCR pipeline in page sequence."""
    if not os.path.exists(pdf_path):
        sys.stderr.write(f"[markitdown_ocr] File not found: {pdf_path}\n")
        sys.exit(1)

    cfg = load_ocr_config()
    doc = fitz.open(pdf_path)
    total_pages = len(doc)
    page_outputs = []

    vcfg = vision_client.load_vision_config() if vision_client else {}
    if vision and vision_client is not None:
        client = client or vision_client.VisionClient(vcfg)
    else:
        client = None
    fallback_noted = False
    vlm_started = False

    cid_thresh = cfg.get("cid_threshold", 3)
    min_chars = cfg.get("min_readable_chars", 50)

    for i in range(total_pages):
        page = doc[i]
        page_num = i + 1
        
        write_progress(pdf_path, page_num, total_pages, "page")

        # Suppress PyMuPDF4LLM stdout logging messages
        old_stdout = sys.stdout
        sys.stdout = io.StringIO()
        try:
            page_md = pymupdf4llm.to_markdown(pdf_path, pages=[i], write_images=False, embed_images=False)
        except Exception:
            # pymupdf4llm's built-in OCR needs eng tessdata (installers ship jpn/jpn_vert only); retry
            # without it so a text-layer page is not mistaken for a scanned one (VLM would be skipped).
            try:
                page_md = pymupdf4llm.to_markdown(
                    pdf_path, pages=[i], write_images=False, embed_images=False, use_ocr=False)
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
        scanned = cid_count > cid_thresh or jp_count < min_chars
        if scanned:
            write_progress(pdf_path, page_num, total_pages, "ocr")
            ocr_text = ocr_pdf_page(page, page_num)
            ocr_text_clean = clean_text(ocr_text)
            ocr_jp_count = len(re.findall(JP_CHAR_PATTERN, ocr_text_clean))
            if ocr_jp_count > jp_count:
                cleaned_md = ocr_text_clean

        # Ensure all Markdown outputs are formatted as clean horizontal text
        cleaned_md = format_vertical_to_horizontal(cleaned_md)

        # Phase 21 (D18): additive content on pages with a text layer only; scanned pages stay
        # on Tesseract. VLM text goes in AFTER clean/format so nothing strips it.
        if not scanned and vision_client is not None:
            if client is not None and not client.disabled:
                cands = picture_candidates(page, vcfg)
                if cands:
                    if not vlm_started:
                        write_progress(pdf_path, page_num, total_pages, "vlm_load")
                        vlm_started = True
                    figs = vlm_figures(
                        page, vcfg, client, cands,
                        on_image=lambda k, n: write_progress(pdf_path, page_num, total_pages, "vlm", k, n),
                    )
                    if figs:
                        try:
                            blocks = sorted(
                                (b[1], b[3], b[4]) for b in page.get_text("blocks") if len(b) > 6 and b[6] == 0
                            )
                        except Exception:
                            blocks = []
                        cleaned_md = insert_figures(cleaned_md, figs, blocks)
            if client is not None and client.disabled and not fallback_noted:
                fallback_noted = True
                sys.stderr.write(f"[markitdown_ocr] VLM disabled ({client.reason}); continuing without it\n")
                write_progress(pdf_path, page_num, total_pages, "fallback")
            edges_md = flowchart_edges_section(page, vcfg, client)
            if edges_md:
                cleaned_md = (cleaned_md + "\n\n" + edges_md).strip()

        if cleaned_md:
            page_outputs.append(f"<!-- Page {page_num} -->\n{cleaned_md}")

    doc.close()
    if client is not None and client.ok_calls:
        write_progress(pdf_path, total_pages, total_pages, "vlm_unload")
        client.unload()
    return "\n\n".join(page_outputs)

def main():
    if len(sys.argv) < 2:
        sys.argv.append("/Users/baizid_alhamid/Downloads/GeoRhizome/GeoRhizome PDF/b_dourokeikan_reikisyu.pdf")

    pdf_path = sys.argv[1]
    vision = False
    if "--vision" in sys.argv:  # --vision on|off (absent = off, today's behaviour)
        i = sys.argv.index("--vision")
        vision = i + 1 < len(sys.argv) and sys.argv[i + 1].lower() == "on"
    route_parser_messages_to_stderr()
    apply_tessdata_dir(load_ocr_config())
    result_md = process_pdf(pdf_path, vision=vision)
    print(result_md)

if __name__ == "__main__":
    main()
