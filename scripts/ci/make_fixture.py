"""Generate the scanned (image-only) Japanese PDF fixture for the Windows E2E CI.

Text: Natsume Soseki, "Wagahai wa Neko de aru" opening (Aozora Bunko, author d. 1916,
public domain).
Font: Noto Sans JP, SIL Open Font License 1.1 (OFL), fetched at generation time from
https://github.com/google/fonts/raw/main/ofl/notosansjp/NotoSansJP%5Bwght%5D.ttf
The font is NOT committed. Output has no text layer (Pillow image-only PDF), so the
OCR path (min_readable_chars) is forced.

Usage:
  uv run --with pillow python scripts/ci/make_fixture.py          # generate
  uv run --with pillow python scripts/ci/make_fixture.py --check  # verify, stdlib only
"""
from __future__ import annotations

import json
import re
import sys
import tempfile
import urllib.request
from pathlib import Path
from typing import List

FONT_URL = "https://github.com/google/fonts/raw/main/ofl/notosansjp/NotoSansJP%5Bwght%5D.ttf"
OUT_DIR = Path(__file__).resolve().parent / "fixtures"
PDF_PATH = OUT_DIR / "ja_scan.pdf"
MANIFEST_PATH = OUT_DIR / "ja_scan.json"
DPI = 300
MAX_BYTES = 1_000_000

PAGES: List[str] = [
    "吾輩は猫である。名前はまだ無い。どこで生れたかとんと見当がつかぬ。"
    "何でも薄暗いじめじめした所でニャーニャー泣いていた事だけは記憶している。"
    "吾輩はここで始めて人間というものを見た。しかもあとで聞くとそれは書生という"
    "人間中で一番獰悪な種族であったそうだ。この書生というのは時々我々を捕えて"
    "煮て食うという話である。",
    "しかしその当時は何という考もなかったから別段恐しいとも思わなかった。"
    "ただ彼の掌に載せられてスーと持ち上げられた時何だかフワフワした感じがあった"
    "ばかりである。掌の上で少し落ちついて書生の顔を見たのがいわゆる人間という"
    "ものの見始であろう。この時妙なものだと思った感じが今でも残っている。"
    "第一毛をもって装飾されべきはずの顔がつるつるしてまるで薬缶だ。",
]

MANIFEST = {
    "fileName": "ja_scan.pdf",
    "question": "この文章の語り手は誰ですか？",
    "expectKeyword": "猫",
    "minJaRatio": 0.5,
    "minSources": 1,
}


def generate() -> None:
    from PIL import Image, ImageDraw, ImageFont

    w, h = int(148 / 25.4 * DPI), int(210 / 25.4 * DPI)  # A5
    margin, size = 150, 64
    with tempfile.TemporaryDirectory() as td:
        font_path = Path(td) / "NotoSansJP.ttf"
        urllib.request.urlretrieve(FONT_URL, font_path)
        font = ImageFont.truetype(str(font_path), size)
        pages = []
        for text in PAGES:
            img = Image.new("L", (w, h), 255)
            d = ImageDraw.Draw(img)
            per_line = (w - 2 * margin) // size
            lines = [text[i : i + per_line] for i in range(0, len(text), per_line)]
            y = margin
            for line in lines:
                d.text((margin, y), line, font=font, fill=0)
                y += int(size * 1.8)
            pages.append(img)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    pages[0].save(PDF_PATH, save_all=True, append_images=pages[1:], resolution=float(DPI))
    size_b = PDF_PATH.stat().st_size
    assert size_b < MAX_BYTES, f"PDF too large: {size_b}"
    MANIFEST_PATH.write_text(json.dumps(MANIFEST, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {PDF_PATH} ({size_b} bytes)")


def check() -> int:
    data = PDF_PATH.read_bytes()
    fonts = len(re.findall(rb"/Font\b", data))
    pages = len(re.findall(rb"/Type\s*/Page\b", data))
    print(f"fonts={fonts} pages={pages} bytes={len(data)}")
    if fonts or pages != 2 or len(data) >= MAX_BYTES:
        return 1
    return 0


if __name__ == "__main__":
    if "--check" in sys.argv:
        sys.exit(check())
    generate()
