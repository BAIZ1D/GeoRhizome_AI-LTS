"""Extract the frozen 7-page vision spike set and emit an image manifest.

Usage: extract_pages.py --soil SOIL.pdf --doro DORO.pdf [--out DIR] [--render DIR]
Run with ~/.georhizome/source/.venv python (PyMuPDF). No model is loaded.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Dict, List

import pymupdf as fitz

SOIL_PAGES = [14, 15, 17, 20]
DORO_PAGES = [13, 14, 15]
MIN_SIDE_PX = 150
MIN_AREA_RATIO = 0.02


def build(soil: Path, doro: Path, out: Path, render: Path | None, dpi: int) -> List[Dict[str, Any]]:
    out.mkdir(parents=True, exist_ok=True)
    dst = fitz.open()
    sdoc, ddoc = fitz.open(soil), fitz.open(doro)
    for p in SOIL_PAGES:
        dst.insert_pdf(sdoc, from_page=p - 1, to_page=p - 1)
    for p in DORO_PAGES:
        dst.insert_pdf(ddoc, from_page=p - 1, to_page=p - 1)
    dst.save(str(out / "pages_7.pdf"))
    items: List[Dict[str, Any]] = []
    for idx, (src, pg) in enumerate([("soil", p) for p in SOIL_PAGES] + [("doro", p) for p in DORO_PAGES]):
        page = dst[idx]
        parea = page.rect.width * page.rect.height
        if render:
            render.mkdir(parents=True, exist_ok=True)
            page.get_pixmap(dpi=dpi).save(str(render / f"page{idx}_{src}{pg}.png"))
        if src != "soil" or pg not in (15, 17):
            continue
        n = 0
        for info in page.get_image_info():
            bbox = info["bbox"]
            w, h = bbox[2] - bbox[0], bbox[3] - bbox[1]
            # Record every raster image; the config-style filter is reported, not applied,
            # because p15/p17 images are small heading strips that the filter would all drop.
            passes = min(info.get("width", 0), info.get("height", 0)) >= MIN_SIDE_PX and w * h / parea >= MIN_AREA_RATIO
            items.append({"id": f"{src}{pg}_img{n}", "page_index": idx, "page": pg, "bbox": [round(v, 1) for v in bbox],
                          "px": [info.get("width"), info.get("height")], "passes_size_filter": passes})
            if render:
                clip = fitz.Rect(*bbox)
                page.get_pixmap(dpi=dpi, clip=clip).save(str(render / f"{src}{pg}_img{n}.png"))
            n += 1
    (out / "manifest.json").write_text(json.dumps(items, ensure_ascii=False, indent=1))
    return items


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--soil", required=True)
    ap.add_argument("--doro", required=True)
    ap.add_argument("--out", default=str(Path(__file__).parent / "eval-data"))
    ap.add_argument("--render", default=None)
    ap.add_argument("--dpi", type=int, default=100)
    a = ap.parse_args()
    items = build(Path(a.soil), Path(a.doro), Path(a.out), Path(a.render) if a.render else None, a.dpi)
    print(f"{len(items)} raster items")
    for i in items:
        print(i["id"], i["bbox"], i["px"], i["passes_size_filter"])


if __name__ == "__main__":
    main()
