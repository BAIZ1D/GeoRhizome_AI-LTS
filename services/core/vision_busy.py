"""Vision-busy marker (W1): a tiny atomic file the vision supervisor keeps fresh while
the VLM owns memory. Embed (:8000) and rerank (:8001) servers consult ``is_busy`` and
refuse a lazy model reload with 503 ``vision_busy`` while a fresh marker exists.

A crashed supervisor leaves a stale marker; it is ignored once its mtime is older than
``vision.busy_marker_stale_seconds``. Stdlib only. Path and stale cutoff come from the
app_config.json ``vision`` block (fallbacks below mirror vision_state.DEFAULTS).
"""

from __future__ import annotations

import json
import os
import tempfile
import time
from typing import Optional, Tuple

FALLBACK_PATH = "~/.georhizome/storage/vision.busy"
FALLBACK_STALE_S = 60.0


def _config_dir() -> str:
    env = os.environ.get("GEORHIZOME_CONFIG_DIR")
    if env:
        return env
    return os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "config"))


def settings(config_dir: Optional[str] = None) -> Tuple[str, float]:
    """(marker path, stale seconds) from app_config.json vision block, with fallbacks."""
    block = {}
    try:
        with open(os.path.join(config_dir or _config_dir(), "app_config.json"), "r", encoding="utf-8") as f:
            block = (json.load(f) or {}).get("vision") or {}
    except (OSError, ValueError):
        block = {}
    path = os.path.expanduser(str(block.get("busy_marker_path") or FALLBACK_PATH))
    try:
        stale = float(block.get("busy_marker_stale_seconds", FALLBACK_STALE_S))
    except (TypeError, ValueError):
        stale = FALLBACK_STALE_S
    return path, stale


def mark_busy(path: Optional[str] = None) -> None:
    """Create or refresh the marker atomically (temp + os.replace)."""
    path = path or settings()[0]
    d = os.path.dirname(os.path.abspath(path))
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".tmp-busy-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(json.dumps({"pid": os.getpid(), "ts": time.time()}))
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def clear_busy(path: Optional[str] = None) -> None:
    path = path or settings()[0]
    try:
        os.remove(path)
    except FileNotFoundError:
        pass
    except OSError:
        pass


def is_busy(path: Optional[str] = None, stale_seconds: Optional[float] = None, now: Optional[float] = None) -> bool:
    """True when the marker exists and its mtime is newer than the stale cutoff."""
    if path is None or stale_seconds is None:
        p, s = settings()
        path = path or p
        stale_seconds = s if stale_seconds is None else stale_seconds
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        return False
    return ((time.time() if now is None else now) - mtime) <= float(stale_seconds)
