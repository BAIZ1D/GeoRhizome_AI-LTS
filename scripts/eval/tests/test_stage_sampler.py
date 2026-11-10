from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import stage_sampler as ss  # noqa: E402


@pytest.fixture(autouse=True)
def _no_lookup(monkeypatch):
    mem = ss.load_mem_module()
    monkeypatch.setattr(mem, "listener_pid", lambda port: os.getpid())
    monkeypatch.setattr(mem, "read_swap_mb", lambda: 100.0)


def test_trivial_child_writes_json(tmp_path):
    out = tmp_path / "eval-data" / "stage-x.json"
    rc = ss.main(["--name", "x", "--ports", "8000", "--out", str(out), "--",
                  sys.executable, "-c", "import time; time.sleep(1.2)"])
    assert rc == 0
    d = json.loads(out.read_text())
    assert d["name"] == "x" and d["exit_code"] == 0
    assert d["wall_s"] >= 1.0
    assert d["swap_start_mb"] == 100.0 and d["swap_peak_mb"] == 100.0
    assert "port8000" in d["peak_rss_mb"]
    assert d["eval_proc_peak_rss_mb"] > 0


def test_exit_code_propagates(tmp_path):
    out = tmp_path / "eval-data" / "s.json"
    rc = ss.main(["--name", "y", "--out", str(out), "--", sys.executable, "-c", "raise SystemExit(3)"])
    assert rc == 3
    assert json.loads(out.read_text())["exit_code"] == 3


def test_refuses_non_eval_data_out(tmp_path):
    rc = ss.main(["--name", "z", "--out", str(tmp_path / "s.json"), "--", sys.executable, "-c", "pass"])
    assert rc == 2
    assert not (tmp_path / "s.json").exists()


@pytest.mark.skipif(sys.platform == "win32", reason="lsof fallback is POSIX only")
def test_listener_pid_real_listener_without_net_connections(monkeypatch):
    """psutil.net_connections is AccessDenied on macOS non-root: lsof fallback must find the LISTEN pid."""
    import socket

    import importlib.util

    spec = importlib.util.spec_from_file_location("mmf_real", ss._MEM_PATH)
    mem = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mem)
    import psutil

    def denied(*a, **k):
        raise psutil.AccessDenied(pid=0)

    monkeypatch.setattr(psutil, "net_connections", denied)
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    s.listen(1)
    try:
        assert mem.listener_pid(s.getsockname()[1]) == os.getpid()
    finally:
        s.close()
