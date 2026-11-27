from __future__ import annotations

import importlib.util
import inspect
import os

_p = os.path.join(os.path.dirname(__file__), "..", "..", "scripts", "measure_memory_footprint.py")
_spec = importlib.util.spec_from_file_location("measure_memory_footprint", _p)
m = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(m)


def test_parse_swapusage_mb():
    assert m.parse_swapusage("total = 1024.00M  used = 512.25M  free = 511.75M  (encrypted)") == 512.25


def test_parse_swapusage_gb():
    assert m.parse_swapusage("total = 4.00G  used = 1.50G  free = 2.50G") == 1536.0


def test_summarize():
    s = [
        {"swap_mb": 100.0, "rss": {"chat": 500.0, "embedder": None}},
        {"swap_mb": 400.0, "rss": {"chat": 900.0, "embedder": 300.0}},
        {"swap_mb": 300.0, "rss": {"chat": 700.0, "embedder": 200.0}},
    ]
    r = m.summarize(s)
    assert r["peak_rss_mb"] == {"chat": 900.0, "embedder": 300.0}
    assert r["swap_start_mb"] == 100.0 and r["swap_end_mb"] == 300.0
    assert r["swap_growth_mb"] == 300.0


def test_count_fallbacks():
    log = (
        "[Reranker] warm: falling back to Stage-1 order (timeout) url=x\n"
        "[Reranker] Could not read /config/x.json: ENOENT\n"
        "unrelated\n"
        "[Reranker] cold: falling back to Stage-1 order (http 500) url=x\n"
    )
    assert m.count_fallbacks(log) == 2


def test_p95():
    assert m.p95([1, 2, 3, 4, 5, 6, 7, 8, 9, 10]) == 10
    assert m.p95([]) is None


def test_gate_baseline_na():
    assert m.gate_verdict("baseline", None, 0, None, None) == ("N/A", [])


def test_gate_pass():
    v, r = m.gate_verdict("new", 0, 0, float(m.SWAP_GROWTH_LIMIT_LOW_MB), {"passed": True})
    assert v == "PASS" and r == []


def test_gate_growth_boundary_fail():
    v, r = m.gate_verdict("new", 0, 0, m.SWAP_GROWTH_LIMIT_LOW_MB + 1.0, {"passed": True})
    assert v == "FAIL" and any("swap growth" in x for x in r)


def test_gate_node_log_missing():
    v, r = m.gate_verdict("new", None, 0, 10.0, {"passed": True})
    assert v == "FAIL" and "node log missing" in r


def test_gate_embedder_selftest_null():
    v, r = m.gate_verdict("new", 0, 0, 10.0, None)
    assert v == "FAIL" and "embedder selftest verdict null" in r


def test_gate_fallbacks_and_unknown_growth():
    v, r = m.gate_verdict("new", 0, 2, None, {"passed": True})
    assert v == "FAIL" and "fallbacks 2" in r and any("swap growth" in x for x in r)


def test_pick_candidate_count():
    assert m.pick_candidate_count({"candidate_count": 15}, {"wide_candidate_count": 30}) == 15
    assert m.pick_candidate_count({}, {"wide_candidate_count": 25}) == 25
    assert m.pick_candidate_count({"candidate_count": 0}, {}) == 30


def test_chat_model_id():
    assert m.chat_model_id({"data": [{"id": "abc"}, {"id": "d"}]}) == "abc"
    assert m.chat_model_id({"data": []}) is None
    assert m.chat_model_id({}) is None


def test_main_new_without_node_log_aborts(monkeypatch, capsys):
    import subprocess

    def boom(*a, **k):
        raise AssertionError("must not touch network/subprocess")

    for name in ("_get_json", "_post_json", "listener_pid", "wait_unload"):
        monkeypatch.setattr(m, name, boom)
    monkeypatch.setattr(subprocess, "run", boom)
    monkeypatch.setattr(subprocess, "Popen", boom)
    monkeypatch.setattr(m.urllib.request, "urlopen", boom)
    assert m.main(["--label", "new"]) == 2
    assert "--node-log required" in capsys.readouterr().err


def test_default_ports_include_sparse():
    assert m.DEFAULT_PORTS["sparse"] == 8004


def test_rss_return_pass_and_over():
    ok, r = m.rss_return_check({"chat": 500.0}, {"chat": 600.0}, 150)
    assert ok and r == []
    ok, r = m.rss_return_check({"chat": 500.0}, {"chat": 651.0}, 150)
    assert not ok and "chat" in r[0]


def test_rss_return_none_handling():
    ok, r = m.rss_return_check({"sparse": None}, {"sparse": 900.0}, 150)
    assert ok
    ok, r = m.rss_return_check({"sparse": 300.0}, {"sparse": None}, 150)
    assert not ok and "unknown" in r[0]


def test_gate_rss_return_false_fails():
    v, r = m.gate_verdict("new", 0, 0, 10.0, {"passed": True}, rss_return_ok=False)
    assert v == "FAIL" and any("rss" in x for x in r)
    v, _ = m.gate_verdict("new", 0, 0, 10.0, {"passed": True}, rss_return_ok=True)
    assert v == "PASS"


def test_wait_unload_all_sparse_loaded_then_unloaded(monkeypatch):
    seq = iter([True, False])
    state = {"sparse": True}

    def fake(url, timeout=5.0):
        if url.endswith(":8004/health"):
            state["sparse"] = next(seq)
            return {"loaded": state["sparse"]}
        if ":8001" in url:
            return {"state": "unloaded"}
        return {"loaded": False}

    monkeypatch.setattr(m, "_get_json", fake)
    monkeypatch.setattr(m.time, "sleep", lambda s: None)
    urls = {
        "embedder": "http://127.0.0.1:8000",
        "reranker": "http://127.0.0.1:8001",
        "sparse": "http://127.0.0.1:8004",
    }
    assert m.wait_unload_all(urls, 60) is True


def test_wait_unload_all_timeout_when_loaded(monkeypatch):
    monkeypatch.setattr(m, "_get_json", lambda u, timeout=5.0: {"loaded": True})
    monkeypatch.setattr(m.time, "sleep", lambda s: None)
    assert m.wait_unload_all({"sparse": "http://127.0.0.1:8004"}, 0) is False


def test_wait_unload_all_unreachable_needs_listener_gone(monkeypatch):
    def boom(u, timeout=5.0):
        raise OSError("down")

    monkeypatch.setattr(m, "_get_json", boom)
    monkeypatch.setattr(m.time, "sleep", lambda s: None)
    monkeypatch.setattr(m, "listener_pid", lambda p: 123)
    assert m.wait_unload_all({"sparse": "http://127.0.0.1:8004"}, 0) is False
    monkeypatch.setattr(m, "listener_pid", lambda p: None)
    assert m.wait_unload_all({"sparse": "http://127.0.0.1:8004"}, 0) is True


def test_listener_pid_no_lsof_and_default_out():
    assert "lsof" not in inspect.getsource(m)
    assert "listening_pid" in inspect.getsource(m.listener_pid)
    assert m.DEFAULT_OUT.endswith(os.path.join("docs", "eval", "15-MEM08-MEASUREMENT.md"))


def test_summarize_no_swap_samples_growth_none():
    r = m.summarize([{"swap_mb": None, "rss": {}}])
    assert r["swap_start_mb"] is None and r["swap_growth_mb"] is None


def test_gate_cpu_null_selftest_ok():
    v, r = m.gate_verdict("new", 0, 0, 10.0, None, emb_device="cpu")
    assert v == "PASS" and not any("selftest" in x for x in r)
    for dev in ("mps", None):
        v, r = m.gate_verdict("new", 0, 0, 10.0, None, emb_device=dev)
        assert "embedder selftest verdict null" in r


def test_read_swap_win32(monkeypatch):
    import types

    fake = types.SimpleNamespace(swap_memory=lambda: types.SimpleNamespace(used=2 * 1048576))
    monkeypatch.setitem(__import__("sys").modules, "psutil", fake)
    monkeypatch.setattr(m.sys, "platform", "win32")
    assert m.read_swap_mb() == 2.0
    monkeypatch.setattr(m.sys, "platform", "linux")
    assert m.read_swap_mb() is None


def test_pagefile_cim_none_off_windows(monkeypatch):
    monkeypatch.setattr(m.sys, "platform", "linux")
    assert m.read_pagefile_cim_mb() is None


def test_private_mb_none_off_windows(monkeypatch):
    monkeypatch.setattr(m.sys, "platform", "linux")
    assert m.read_private_mb(123) is None


def test_swap_growth_limit_selection(monkeypatch):
    assert m.SWAP_GROWTH_LIMIT_LOW_MB == 3072 and m.SWAP_GROWTH_LIMIT_HIGH_MB == 6144
    assert m.swap_growth_limit_mb(8, 9, 15) == 3072
    assert m.swap_growth_limit_mb(12, 9, 15) == 3072
    assert m.swap_growth_limit_mb(15.5, 9, 15) == 6144


def test_high_tier_min_ram_yaml_and_fallback(monkeypatch, tmp_path):
    assert m.high_tier_min_ram_gb() == 15.0
    monkeypatch.setattr(m, "REPO", str(tmp_path))
    assert m.high_tier_min_ram_gb() == float(m.HIGH_TIER_MIN_RAM_GB_FALLBACK)


def test_gate_uses_limit_mb():
    v, _ = m.gate_verdict("new", 0, 0, 4000.0, {"passed": True}, limit_mb=6144)
    assert v == "PASS"
    v, _ = m.gate_verdict("new", 0, 0, 4000.0, {"passed": True})
    assert v == "FAIL"


def test_summarize_private():
    r = m.summarize([{"swap_mb": 1.0, "rss": {}, "private": {"chat": 5.0}},
                     {"swap_mb": 1.0, "rss": {}, "private": {"chat": 9.0}}])
    assert r["peak_private_mb"] == {"chat": 9.0}


def test_driver_deadline():
    assert m.driver_deadline(100.0, 600.0, 30.0) == 670.0
    assert m.driver_deadline(0.0, 60.0) == 60.0 - m.DRIVER_GRACE_DEFAULT_S


def test_gate_driver_overran_fails():
    v, r = m.gate_verdict("new", 0, 0, 10.0, {"passed": True}, driver_overran=True)
    assert v == "FAIL" and "driver exceeded --duration" in r


def test_request_snapshot_and_table(monkeypatch):
    monkeypatch.setattr(m, "read_swap_mb", lambda: 7.0)
    monkeypatch.setattr(m, "read_rss_mb", lambda ports: {"chat": 100.0, "sparse": None})
    a = m.request_snapshot({"chat": 1}, 0, "before")
    b = m.request_snapshot({"chat": 1}, 0, "after")
    assert a["req_idx"] == 0 and a["phase"] == "before" and b["phase"] == "after" and a["swap_mb"] == 7.0
    t = m.format_request_table([a, b])
    assert any("| 0 | before | 100 | - | 7 |" in line for line in t)
