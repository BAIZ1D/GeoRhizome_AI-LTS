from __future__ import annotations

import json
import os
import time

from core import vision_busy as vb


def test_mark_is_busy_clear(tmp_path):
    p = str(tmp_path / "sub" / "vision.busy")
    assert vb.is_busy(p, 60) is False
    vb.mark_busy(p)
    assert vb.is_busy(p, 60) is True
    assert json.load(open(p))["pid"] == os.getpid()
    vb.clear_busy(p)
    assert vb.is_busy(p, 60) is False
    vb.clear_busy(p)  # idempotent


def test_stale_marker_ignored(tmp_path):
    p = str(tmp_path / "vision.busy")
    vb.mark_busy(p)
    old = time.time() - 600
    os.utime(p, (old, old))
    assert vb.is_busy(p, 60) is False
    vb.mark_busy(p)  # heartbeat refresh revives
    assert vb.is_busy(p, 60) is True


def test_settings_from_config_dir(tmp_path, monkeypatch):
    (tmp_path / "app_config.json").write_text(
        json.dumps({"vision": {"busy_marker_path": str(tmp_path / "m"), "busy_marker_stale_seconds": 7}}))
    monkeypatch.setenv("GEORHIZOME_CONFIG_DIR", str(tmp_path))
    assert vb.settings() == (str(tmp_path / "m"), 7.0)
    vb.mark_busy()
    assert vb.is_busy() is True
    assert vb.is_busy(now=time.time() + 100) is False


def test_settings_fallbacks_when_missing(tmp_path, monkeypatch):
    monkeypatch.setenv("GEORHIZOME_CONFIG_DIR", str(tmp_path))
    path, stale = vb.settings()
    assert path.endswith("vision.busy") and stale == vb.FALLBACK_STALE_S
