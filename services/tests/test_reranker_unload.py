from __future__ import annotations

import json
import os
import time

import pytest
import torch  # noqa: F401  (reranker_runtime imports it)
from fastapi.testclient import TestClient

import reranker_runtime as rr
from core import vision_busy


@pytest.fixture
def srv(tmp_config_dir, fake_ce, monkeypatch):
    import local_reranker_server as s
    import reranker_state

    reranker_state.seed_active_models(tmp_config_dir)
    from core import ram_profile

    monkeypatch.setattr(ram_profile, "detect_ram_gb", lambda: 8.0)
    monkeypatch.setattr(rr, "_DETECT_CACHE", (8.0, False, False))
    monkeypatch.setattr(s, "CE_FACTORY", fake_ce)
    monkeypatch.delenv("RERANKER_MODEL_PREF", raising=False)
    s.engine = s.Engine()
    yield s
    s.engine = s.Engine()


def _req():
    return {"query": "質問", "candidates": [{"id": "0", "text": "x"}, {"id": "1", "text": "xx"}]}


def _set_marker(cfg_dir, marker, stale=60):
    p = os.path.join(cfg_dir, "app_config.json")
    cfg = json.load(open(p, encoding="utf-8"))
    cfg.setdefault("vision", {}).update({"busy_marker_path": str(marker), "busy_marker_stale_seconds": stale})
    json.dump(cfg, open(p, "w", encoding="utf-8"))


def test_unload_noop_then_release_then_lazy_reload(srv, fake_ce):
    with TestClient(srv.app) as c:
        assert c.post("/unload").json() == {"unloaded": False}
        assert c.post("/rerank", json=_req()).status_code == 200
        assert c.post("/unload").json() == {"unloaded": True}
        assert c.get("/health").json()["state"] == "unloaded"
        assert c.post("/rerank", json=_req()).status_code == 200
    assert len(fake_ce.instances) == 2


def test_vision_busy_503_when_unloaded(srv, fake_ce, tmp_config_dir, tmp_path):
    marker = tmp_path / "vision.busy"
    _set_marker(tmp_config_dir, marker)
    vision_busy.mark_busy(str(marker))
    with TestClient(srv.app) as c:
        r = c.post("/rerank", json=_req())
        assert r.status_code == 503 and r.json() == {"error": "vision_busy"}
        assert "retry-after" in {k.lower() for k in r.headers}
        assert fake_ce.instances == []
        old = time.time() - 600
        os.utime(marker, (old, old))  # stale: ignored
        assert c.post("/rerank", json=_req()).status_code == 200


def test_normal_load_without_marker(srv, fake_ce, tmp_config_dir, tmp_path):
    _set_marker(tmp_config_dir, tmp_path / "absent.busy")
    with TestClient(srv.app) as c:
        assert c.post("/rerank", json=_req()).status_code == 200
    assert len(fake_ce.instances) == 1
