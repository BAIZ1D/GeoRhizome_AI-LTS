from __future__ import annotations

import json
import os

import pytest

import vision_state as vs


def _read(d, name):
    with open(os.path.join(d, name), encoding="utf-8") as f:
        return json.load(f)


def test_shipped_config_defaults_on_and_complete(tmp_config_dir):
    c = vs.load_vision_config(tmp_config_dir)
    assert c["enabled"] is True and c["port"] == 8005
    assert "host.docker.internal" in c["base_url"]
    for k in ("overall_timeout_ms", "verification", "kind_classification", "busy_marker_path",
              "small_raster", "llama_cpp_asset_sha256", "flowchart_edges"):
        assert k in c, k
    assert set(c["prompts"]["ja"]) == {"text", "photo"}  # D18: pictures only
    assert c["peers_unload"] == [8000, 8001, 8003]
    assert c["flowchart_edge_source"] == "geometry"


def test_missing_block_returns_defaults_enabled(tmp_path):
    (tmp_path / "app_config.json").write_text("{}", encoding="utf-8")
    c = vs.load_vision_config(str(tmp_path))
    assert c["enabled"] is True and c["port"] == vs.DEFAULTS["port"]
    c["sampling"]["top_k"] = 1
    assert vs.DEFAULTS["sampling"]["top_k"] == 20  # defaults are not aliased


def test_partial_block_merges_nested(tmp_path):
    (tmp_path / "app_config.json").write_text(json.dumps({"vision": {"sampling": {"top_k": 5}}}), encoding="utf-8")
    c = vs.load_vision_config(str(tmp_path))
    assert c["sampling"]["top_k"] == 5 and c["sampling"]["repeat_penalty"] == 1.05


def test_sync_writes_both_files_without_liveness(tmp_config_dir):
    ap = os.path.join(tmp_config_dir, "active_models.json")
    active = _read(tmp_config_dir, "active_models.json") if os.path.exists(ap) else {}
    active["vision"] = {"pid": 123, "alive": True, "start_time": 1}
    with open(ap, "w", encoding="utf-8") as f:
        json.dump(active, f)
    name = vs.sync_vision_state(tmp_config_dir, False)
    a = _read(tmp_config_dir, "active_models.json")["vision"]
    assert a["model_id"] == name and a["enabled"] is False and a["port"] == 8005
    assert not ({"pid", "alive", "start_time"} & set(a))
    assert _read(tmp_config_dir, "app_config.json")["vision"]["enabled"] is False
    vs.sync_vision_state(tmp_config_dir, True, name)
    assert _read(tmp_config_dir, "app_config.json")["vision"]["enabled"] is True


def test_sync_rejects_foreign_model(tmp_config_dir):
    with pytest.raises(ValueError):
        vs.sync_vision_state(tmp_config_dir, True, "someone/else")


def test_catalog_has_vision_entry():
    from conftest import REPO_CONFIG

    cat = _read(REPO_CONFIG, "model_catalog.json")["vision"][0]
    assert cat["use_case"] == "vision" and set(cat["files"]) == {"llm", "mmproj"}
    assert all(len(f["sha256"]) == 64 for f in cat["files"].values())
    assert "pid" not in cat
