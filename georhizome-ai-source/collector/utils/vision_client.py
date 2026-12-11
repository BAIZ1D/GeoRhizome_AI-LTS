"""Client for the local vision service (llama-server supervisor, POST /ocr).

Used by ``markitdown_ocr_pipeline.py`` to read text and short descriptions from
embedded raster pictures only (phase 21, D18). Every failure (timeout,
unreachable service, malformed or looping output, rejected verification)
resolves to ``None`` so the caller keeps today's output (D7).

Configuration (zero hardcoding): ``config/app_config.json`` -> ``vision``
(also ``/config/app_config.json`` inside the container). Documented fallbacks
live in ``FALLBACKS``. Base URL precedence: env ``VISION_BASE_PATH``, then
``vision.base_url``, then the documented default host.docker.internal on the
configured port (container -> host).
"""
from __future__ import annotations

import base64
import io
import json
import os
import re
import unicodedata
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional, Tuple

FALLBACKS: Dict[str, Any] = {
    "port": 8005,
    "base_url": "",
    "timeout_ms": 110000,
    "cold_timeout_ms": 300000,
    "dpi": 200,
    "max_pixels": 50000000,
    "max_images_per_page": 50,
    "max_consecutive_failures": 2,
    "unload_timeout_ms": 10000,
    "small_raster": {"skip_max_side_px": 64, "upscale_min_short_side_px": 150},
    "loop_guard": [
        {"min_repeat_len": 2, "max_repeat_len": 8, "min_repeats": 5},
        {"min_repeat_len": 9, "max_repeat_len": 80, "min_repeats": 3},
    ],
    "verification": {
        "off_charset_max": 0.02,
        "max_chars_per_100px2": 0.20,
        "photo_max_chars": 400,
    },
    "kind_classification": {
        "photo_max_text_overlap": 0.1,
        "min_text_overlap_for_text": 0.5,
        "photo_min_color_variance": 200.0,
    },
    "flowchart_edge_source": "geometry",
}

_CONFIG_PATHS = (
    "/config/app_config.json",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "config", "app_config.json"),
)

# Characters a Japanese document legitimately contains: ASCII, Latin, general
# punctuation, arrows/math/enclosed/geometric symbols, kana, CJK, fullwidth forms.
_ALLOWED = re.compile(
    "[\\x09\\x0a\\x0d\\x20-\\x7e\\u00a0-\\u024f\\u2000-\\u206f\\u2190-\\u22ff\\u2460-\\u25ff"
    "\\u2600-\\u26ff\\u3000-\\u30ff\\u3300-\\u33ff\\u3400-\\u4dbf\\u4e00-\\u9fff\\uff00-\\uffef]"
)


def _merge(base: Dict[str, Any], over: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def load_vision_config() -> Dict[str, Any]:
    """app_config.json ``vision`` block merged over FALLBACKS (missing file/key -> fallbacks)."""
    cfg = dict(FALLBACKS)
    for path in _CONFIG_PATHS:
        path = os.path.abspath(path)
        if not os.path.isfile(path):
            continue
        try:
            with open(path, "r", encoding="utf-8") as fh:
                block = json.load(fh).get("vision")
            if isinstance(block, dict):
                cfg = _merge(FALLBACKS, block)
                break
        except Exception:
            continue
    return cfg


def base_url(cfg: Dict[str, Any]) -> str:
    env = os.environ.get("VISION_BASE_PATH", "").strip()
    if env:
        return env.rstrip("/")
    if cfg.get("base_url"):
        return str(cfg["base_url"]).rstrip("/")
    return "http://host.docker.internal:%d" % int(cfg.get("port", 8005))


def raster_policy(width: int, height: int, cfg: Optional[Dict[str, Any]] = None) -> Tuple[str, float]:
    """("skip", 1.0) for glyph markers (longest side <= skip_max_side_px);
    ("upscale", f) when the short side is below upscale_min_short_side_px (text strips are
    upscaled, not dropped); else ("ok", 1.0). No tiling exists (D18)."""
    pol = (cfg or FALLBACKS)["small_raster"]
    longest, shortest = max(width, height), min(width, height)
    if shortest <= 0 or longest <= int(pol["skip_max_side_px"]):
        return "skip", 1.0
    floor = int(pol["upscale_min_short_side_px"])
    if shortest < floor:
        return "upscale", floor / float(shortest)
    return "ok", 1.0


def loop_guard(text: str, guards: Optional[List[Dict[str, Any]]] = None) -> bool:
    """True when the text repeats a short unit several times (decoder loop)."""
    t = re.sub(r"\s+", "", unicodedata.normalize("NFKC", text or ""))
    for g in guards or FALLBACKS["loop_guard"]:
        lo, hi, n = int(g["min_repeat_len"]), int(g["max_repeat_len"]), int(g["min_repeats"])
        for length in range(lo, hi + 1):
            if re.search(r"(.{%d})\1{%d,}" % (length, n - 1), t):
                return True
    return False


def off_charset_ratio(text: str) -> float:
    if not text:
        return 0.0
    return sum(1 for c in text if not _ALLOWED.match(c)) / len(text)


def verify_picture(
    vlm_text: str, kind: str, area_px: float, cfg: Optional[Dict[str, Any]] = None
) -> Tuple[bool, str]:
    """D7 verification for a picture result: (accepted, reason). The VLM text is
    additive and never replaces native text. ``area_px`` is the pixel area of the
    image that was sent."""
    cfg = cfg or FALLBACKS
    ver = cfg["verification"]
    text = unicodedata.normalize("NFKC", vlm_text or "").strip()
    if not text:
        return False, "empty"
    if loop_guard(text, cfg.get("loop_guard")):
        return False, "loop"
    if off_charset_ratio(text) > float(ver["off_charset_max"]):
        return False, "off_charset"
    if kind == "text":
        if area_px > 0:
            density = len(re.sub(r"\s+", "", text)) / (area_px / 100.0)
            if density > float(ver["max_chars_per_100px2"]):
                return False, "density"
    elif kind == "photo":
        if len(text) > int(ver["photo_max_chars"]):
            return False, "photo_too_long"
    else:
        return False, "kind"
    return True, "ok"


def color_variance(image: Any) -> float:
    """Variance of per-pixel chroma (max-min over RGB) on a 64x64 thumbnail:
    0 for grayscale text strips, large for coloured photos."""
    im = image.convert("RGB")
    im.thumbnail((64, 64))
    raw = im.tobytes()
    chroma = [max(raw[i : i + 3]) - min(raw[i : i + 3]) for i in range(0, len(raw) - 2, 3)]
    if not chroma:
        return 0.0
    mean = sum(chroma) / len(chroma)
    return sum((c - mean) ** 2 for c in chroma) / len(chroma)


def covered_by_native(text_overlap: float, cfg: Optional[Dict[str, Any]] = None) -> bool:
    """The picture's area is mostly covered by the page's own text layer: nothing to add."""
    return text_overlap >= float((cfg or FALLBACKS)["kind_classification"]["min_text_overlap_for_text"])


def classify_kind(image: Any, text_overlap: float = 0.0, cfg: Optional[Dict[str, Any]] = None) -> str:
    """"photo" when little native text overlaps the picture and it is colourful
    (chroma variance >= photo_min_color_variance); otherwise "text". Thresholds from
    ``vision.kind_classification`` (uncalibrated on photos until plan 21-10)."""
    kc = (cfg or FALLBACKS)["kind_classification"]
    if text_overlap <= float(kc["photo_max_text_overlap"]) and color_variance(image) >= float(
        kc["photo_min_color_variance"]
    ):
        return "photo"
    return "text"


def png_bytes(image: Any) -> bytes:
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return buf.getvalue()


class VisionClient:
    """One image at a time. ``disabled`` becomes True (with ``reason``) when the service is
    unreachable/overloaded or fails repeatedly, so the rest of the run skips VLM calls."""

    def __init__(self, cfg: Optional[Dict[str, Any]] = None) -> None:
        self.cfg = cfg or load_vision_config()
        self.url = base_url(self.cfg)
        self.disabled = False
        self.reason = ""
        self.calls = 0
        self.ok_calls = 0
        self._failures = 0

    def _disable(self, reason: str) -> None:
        self.disabled = True
        self.reason = reason

    def _post(self, path: str, body: Dict[str, Any], timeout_s: float) -> Tuple[int, Any]:
        req = urllib.request.Request(
            self.url + path,
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout_s) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            return e.code, None

    def call(self, png: bytes, kind: str) -> Optional[str]:
        """Raw VLM text for one image, or None (never raises)."""
        if self.disabled:
            return None
        timeout_ms = self.cfg["cold_timeout_ms"] if self.calls == 0 else self.cfg["timeout_ms"]
        self.calls += 1
        try:
            status, data = self._post(
                "/ocr",
                {"image_b64": base64.b64encode(png).decode("ascii"), "kind": kind},
                float(timeout_ms) / 1000.0,
            )
        except (urllib.error.URLError, ConnectionError, OSError, ValueError) as e:
            reason = "timeout" if "timed out" in str(e) else "unreachable"
            if reason == "unreachable":
                self._disable(reason)
            else:
                self._note_failure(reason)
            return None
        if status != 200 or not isinstance(data, dict):
            if status in (502, 503):
                self._disable("unavailable")
            else:
                self._note_failure("http_%s" % status)
            return None
        text = data.get("text")
        if data.get("failed") or not isinstance(text, str) or not text.strip():
            self._note_failure(str(data.get("failed") or "empty"))
            return None
        self._failures = 0
        self.ok_calls += 1
        return text

    def _note_failure(self, reason: str) -> None:
        self._failures += 1
        self.reason = reason
        if self._failures >= int(self.cfg["max_consecutive_failures"]):
            self._disable(reason)

    def read(self, png: bytes, kind: str, area_px: float) -> Optional[str]:
        """call + loop guard + D7 verification. Returns accepted text or None."""
        text = self.call(png, kind)
        if text is None:
            return None
        ok, _reason = verify_picture(text, kind, area_px, self.cfg)
        if not ok:
            self.reason = "rejected_" + _reason
            return None
        return unicodedata.normalize("NFKC", text).strip()

    def unload(self) -> bool:
        """Best-effort POST /unload after a run (D6)."""
        try:
            status, _ = self._post("/unload", {}, float(self.cfg["unload_timeout_ms"]) / 1000.0)
            return status == 200
        except Exception:
            return False


def call_vision(png: bytes, kind: str, client: Optional[VisionClient] = None) -> Optional[str]:
    """Module-level convenience: raw text or None, never raises."""
    return (client or VisionClient()).call(png, kind)
