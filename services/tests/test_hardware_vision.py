"""Hardware hub `vision` category: catalog, pinned two-file download, serve/offload, status (no model run)."""
from __future__ import annotations

import hashlib
import importlib
import json
import os
import sys
import types

import pytest
from fastapi import BackgroundTasks, HTTPException


def _j(d, n):
    return json.load(open(os.path.join(d, n), encoding="utf-8"))


@pytest.fixture
def hs(tmp_config_dir, tmp_path, monkeypatch):
    import hardware_server

    mod = importlib.reload(hardware_server)
    monkeypatch.setattr(mod, "SERVER_ENV_PATH", str(tmp_path / "server.env"))
    mod.VISION_PROC.clear()
    return mod


def _cfg(d):
    return _j(d, "app_config.json")["vision"]


class _Proc:
    pid = 616161


def test_vision_in_valid_categories_and_catalog_entry(hs, tmp_config_dir, monkeypatch):
    monkeypatch.setattr(hs, "detect_system", lambda: {})
    out = hs.get_catalog(category="vision")
    items = out["catalog"]["vision"]
    cat = _j(tmp_config_dir, "model_catalog.json")["vision"][0]
    assert len(items) == 1 and items[0]["repo_id"] == cat["repo_id"] and items[0]["revision"] == cat["revision"]
    assert items[0]["use_case"] == "vision" and items[0]["license"] == "apache-2.0"
    assert items[0]["files_present"] is False or items[0]["files_present"] is True
    assert "vision" in hs.get_catalog()["catalog"]


def test_catalog_invalid_category_still_falls_back_to_all(hs, monkeypatch):
    monkeypatch.setattr(hs, "detect_system", lambda: {})
    out = hs.get_catalog(category="nonsense")
    assert "vision" in out["catalog"] and "sparse" in out["catalog"]


def _fake_hub(monkeypatch, payloads, calls):
    fake = types.ModuleType("huggingface_hub")

    def dl(**kw):
        calls.append(kw)
        open(os.path.join(kw["local_dir"], kw["filename"]), "wb").write(payloads[kw["filename"]])

    fake.hf_hub_download = dl
    monkeypatch.setitem(sys.modules, "huggingface_hub", fake)


def _pin(hs, tmp_config_dir, tmp_path, monkeypatch, payloads):
    """Point models_dir at tmp and pin catalog sha256 to the fake payloads."""
    app = _j(tmp_config_dir, "app_config.json")
    app["vision"]["models_dir"] = str(tmp_path / "models")
    json.dump(app, open(os.path.join(tmp_config_dir, "app_config.json"), "w"))
    cat = _j(tmp_config_dir, "model_catalog.json")
    cat["vision"][0]["files"]["llm"]["sha256"] = hashlib.sha256(payloads[app["vision"]["llm_file"]]).hexdigest()
    cat["vision"][0]["files"]["mmproj"]["sha256"] = hashlib.sha256(payloads[app["vision"]["mmproj_file"]]).hexdigest()
    json.dump(cat, open(os.path.join(tmp_config_dir, "model_catalog.json"), "w"))
    return app["vision"]


def test_download_fetches_both_files_with_revision_and_verifies_sha(hs, tmp_config_dir, tmp_path, monkeypatch):
    app = _cfg(tmp_config_dir)
    payloads = {app["llm_file"]: b"llm-bytes", app["mmproj_file"]: b"mmproj-bytes"}
    v = _pin(hs, tmp_config_dir, tmp_path, monkeypatch, payloads)
    calls = []
    _fake_hub(monkeypatch, payloads, calls)
    hs.DOWNLOAD_JOBS.clear()
    bt = BackgroundTasks()
    r = hs.download_model(hs.DownloadRequest(repo_id=v["model_name"], category="vision"), bt)
    assert r["status"] == "started"
    for t in bt.tasks:
        t.func(*t.args, **t.kwargs)
    assert [c["filename"] for c in calls] == [v["llm_file"], v["mmproj_file"]]
    assert all(c["revision"] == v["revision"] and c["repo_id"] == v["model_name"] for c in calls)
    assert hs.DOWNLOAD_JOBS[r["job_id"]]["status"] == "complete"
    assert os.path.isfile(tmp_path / "models" / v["llm_file"])


def test_download_sha_mismatch_errors_and_removes_file(hs, tmp_config_dir, tmp_path, monkeypatch):
    app = _cfg(tmp_config_dir)
    good = {app["llm_file"]: b"llm-bytes", app["mmproj_file"]: b"mmproj-bytes"}
    v = _pin(hs, tmp_config_dir, tmp_path, monkeypatch, good)
    bad = dict(good)
    bad[v["mmproj_file"]] = b"tampered"
    _fake_hub(monkeypatch, bad, [])
    hs.DOWNLOAD_JOBS.clear()
    bt = BackgroundTasks()
    r = hs.download_model(hs.DownloadRequest(repo_id=v["model_name"], category="vision"), bt)
    for t in bt.tasks:
        t.func(*t.args, **t.kwargs)
    job = hs.DOWNLOAD_JOBS[r["job_id"]]
    assert job["status"] == "error" and "sha256 mismatch" in job["message"]
    assert not os.path.exists(tmp_path / "models" / v["mmproj_file"])


def test_download_and_serve_reject_other_ids(hs):
    with pytest.raises(HTTPException) as e:
        hs.download_model(hs.DownloadRequest(repo_id="evil/model", category="vision"), BackgroundTasks())
    assert e.value.status_code == 400
    with pytest.raises(HTTPException) as e:
        hs.serve_model(hs.ServeRequest(category="vision", model_id="evil/model"), BackgroundTasks())
    assert e.value.status_code == 400


def test_serve_orders_kill_sync_popen_and_never_persists_pid(hs, tmp_config_dir, monkeypatch):
    order = []
    port = _cfg(tmp_config_dir)["port"]
    monkeypatch.setattr(hs, "kill_port_listeners", lambda p: order.append(("kill", p)) or [])
    real = hs.vision_state.sync_vision_state

    def spy(d, e, m=""):
        order.append(("sync",))
        return real(d, e, m)

    monkeypatch.setattr(hs.vision_state, "sync_vision_state", spy)
    seen = {}

    def popen(argv, **kw):
        order.append(("popen",))
        seen["argv"] = argv
        return _Proc()

    monkeypatch.setattr(hs.subprocess, "Popen", popen)
    r = hs.serve_model(hs.ServeRequest(category="vision"), BackgroundTasks())
    assert order == [("kill", port), ("sync",), ("popen",)]
    assert seen["argv"][0] == sys.executable and seen["argv"][1].endswith("local_vision_server.py")
    assert r["status"] == "ok" and r["pid"] == _Proc.pid
    assert "pid" not in hs.ACTIVE_PROCESSES["vision"]
    persisted = _j(tmp_config_dir, "active_models.json")["vision"]
    assert not {"pid", "alive", "start_time"} & set(persisted)
    assert persisted["port"] == port


def test_popen_failure_is_500(hs, monkeypatch):
    monkeypatch.setattr(hs, "kill_port_listeners", lambda p: [])

    def boom(*a, **k):
        raise OSError("nope")

    monkeypatch.setattr(hs.subprocess, "Popen", boom)
    with pytest.raises(HTTPException) as e:
        hs.serve_model(hs.ServeRequest(category="vision"), BackgroundTasks())
    assert e.value.status_code == 500


def test_offload_stops_supervisor_and_child_keeps_enabled(hs, tmp_config_dir, monkeypatch):
    killed = []
    monkeypatch.setattr(hs, "kill_port_listeners", lambda p: killed.append(p) or [])
    monkeypatch.setattr(hs.subprocess, "Popen", lambda *a, **k: _Proc())
    hs.serve_model(hs.ServeRequest(category="vision"), BackgroundTasks())
    cfg = _cfg(tmp_config_dir)
    before = cfg["enabled"]
    killed.clear()
    r = hs.offload_model(hs.OffloadRequest(category="vision"))
    assert r["status"] == "ok"
    assert killed == [cfg["port"], cfg["port"] + cfg["internal_port_offset"]]
    assert _cfg(tmp_config_dir)["enabled"] is before
    assert hs.VISION_PROC == {}
    a = _j(tmp_config_dir, "active_models.json")["vision"]
    assert "pid" not in a and a["model_id"] == cfg["model_name"]
    assert "Offloaded" not in open(os.path.join(tmp_config_dir, "active_models.json")).read()


def test_status_includes_vision_without_pid(hs, tmp_config_dir, monkeypatch):
    monkeypatch.setattr(hs, "is_port_active", lambda p: False)
    s = hs.hardware_status()["active_processes"]["vision"]
    cfg = _cfg(tmp_config_dir)
    assert s["port"] == cfg["port"] and s["alive"] is False
    assert {"enabled", "binary_present", "files_present", "state", "busy"} <= set(s)
    assert s["model_id"] == cfg["model_name"]


def test_status_alive_uses_in_memory_pid(hs, monkeypatch):
    monkeypatch.setattr(hs, "is_port_active", lambda p: False)
    monkeypatch.setattr(hs, "pid_alive", lambda pid: pid == 777)
    monkeypatch.setattr(hs, "_vision_service_health", lambda c: {"state": "unloaded", "busy": False})
    hs.hardware_status()  # seeds entry
    hs.VISION_PROC["pid"] = 777
    s = hs.hardware_status()["active_processes"]["vision"]
    assert s["alive"] is True and s["state"] == "unloaded"


def test_no_literal_vision_port_in_hub():
    src = open(os.path.join(os.path.dirname(__file__), "..", "hardware_server.py"), encoding="utf-8").read()
    assert "8005" not in src
