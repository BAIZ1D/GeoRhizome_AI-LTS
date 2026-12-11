"""Unit tests for the Windows X-close watchdog (17-02). Fakes only: no real processes or docker."""
from __future__ import annotations

import os
import sys
from typing import Any, Dict, List, Optional

import pytest

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.join(REPO, "installers"))

import georhizome_setup as gs  # noqa: E402
from core import platform_compat as pc  # noqa: E402


# ── platform_compat.process_create_time / process_parent ────────────────────
def test_process_create_time_current_pid_never_raises():
    t = pc.process_create_time(os.getpid())
    if pc.IS_WINDOWS or sys.platform.startswith("linux") or sys.platform == "darwin":
        assert isinstance(t, int) and t > 0
    else:
        assert t is None or isinstance(t, int)


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS ps lstart probe")
def test_process_create_time_darwin_stable():
    a = pc.process_create_time(os.getpid())
    b = pc.process_create_time(os.getpid())
    assert isinstance(a, int) and a > 0 and a == b


def test_parse_lstart():
    assert isinstance(pc._parse_lstart("Thu Dec  4 10:11:12 2026\n"), int)
    assert pc._parse_lstart("Thu Dec  4 10:11:12 2026") > 0
    assert pc._parse_lstart("") is None
    assert pc._parse_lstart("garbage") is None


def test_process_create_time_darwin_branch_with_fake_ps(monkeypatch):
    import subprocess as sp

    class R:
        def __init__(self, out):
            self.stdout, self.returncode = out, 0

    monkeypatch.setattr(pc.sys, "platform", "darwin")
    monkeypatch.setattr(pc, "IS_WINDOWS", False)
    seen = []
    monkeypatch.setattr(sp, "run", lambda argv, **kw: seen.append((argv, kw)) or R("Thu Dec  4 10:11:12 2026\n"))
    assert isinstance(pc.process_create_time(1234), int)
    assert seen[0][0] == ["/bin/ps", "-o", "lstart=", "-p", "1234"]
    assert seen[0][1]["env"]["LC_ALL"] == "C"
    monkeypatch.setattr(sp, "run", lambda argv, **kw: R(""))
    assert pc.process_create_time(1234) is None


@pytest.mark.parametrize("pid", [None, 0, -1, 2**31 - 2])
def test_process_create_time_invalid_pid_is_none(pid):
    assert pc.process_create_time(pid) is None


def test_process_parent_never_raises():
    r = pc.process_parent(os.getpid())
    assert r is None or (isinstance(r[0], int) and isinstance(r[1], str))
    assert pc.process_parent(0) is None


# ── watch_launcher ──────────────────────────────────────────────────────────
class Clock:
    def __init__(self) -> None:
        self.ticks = 0

    def sleep(self, _s: float) -> None:
        self.ticks += 1


def test_watch_shutdown_done_skips_teardown(tmp_path):
    calls: List[Any] = []
    clock = Clock()

    def sleep(s: float) -> None:
        clock.sleep(s)
        if clock.ticks == 2:
            (tmp_path / "shutdown.done").write_text("")

    r = gs.watch_launcher(42, str(tmp_path), created=7, poll=0.01, alive_fn=lambda p: True,
                          created_fn=lambda p: 7, teardown_fn=lambda gr: calls.append(gr), sleep_fn=sleep)
    assert r == "shutdown-done" and calls == []
    assert "shutdown-done" in (tmp_path / "logs" / "watchdog.log").read_text(encoding="utf-8")


def test_watch_launcher_dead_runs_teardown_once(tmp_path):
    calls: List[Any] = []
    state = {"n": 0}

    def alive(_p: int) -> bool:
        state["n"] += 1
        return state["n"] < 3

    r = gs.watch_launcher(42, str(tmp_path), created=7, poll=0.01, alive_fn=alive, created_fn=lambda p: 7,
                          teardown_fn=lambda gr: calls.append(gr), sleep_fn=lambda s: None)
    assert r == "teardown" and calls == [str(tmp_path)]
    assert "teardown" in (tmp_path / "logs" / "watchdog.log").read_text(encoding="utf-8")


def test_watch_pid_reuse_counts_as_dead(tmp_path):
    calls: List[Any] = []
    r = gs.watch_launcher(42, str(tmp_path), created=7, poll=0.01, alive_fn=lambda p: True,
                          created_fn=lambda p: 99, teardown_fn=lambda gr: calls.append(gr), sleep_fn=lambda s: None)
    assert r == "teardown" and len(calls) == 1


# ── teardown ────────────────────────────────────────────────────────────────
class Runner:
    def __init__(self, fail: bool = False) -> None:
        self.calls: List[Dict[str, Any]] = []
        self.fail = fail

    def __call__(self, argv, **kw):
        self.calls.append({"argv": list(argv), **kw})
        if self.fail:
            raise OSError("compose failed")

        class R:
            returncode = 0
            stdout = ""
            stderr = ""

        return R()


def test_teardown_compose_down_and_listener_kills(tmp_path):
    runner = Runner()
    killed: List[int] = []
    listening = {8001: [111], 8003: [333]}
    gs.teardown(str(tmp_path), runner=runner, killer=lambda port: killed.append(port) or listening.get(port, []),
                listeners_fn=lambda port: listening.get(port, []), docker_fn=lambda name: "/fake/docker")
    assert runner.calls[0]["argv"] == ["/fake/docker", "compose", "down"]
    assert runner.calls[0]["cwd"] == str(tmp_path) and runner.calls[0]["timeout"] == 120
    assert killed == [8001, 8003]
    log = (tmp_path / "logs" / "watchdog.log").read_text(encoding="utf-8")
    assert "compose down" in log and "8003" in log


def test_teardown_default_ports_constant():
    assert tuple(gs.WATCHDOG_PORTS) == (8000, 8001, 8002, 8003, 8004, 8005)
    seen: List[int] = []
    gs.teardown("/nonexistent-gr-dir-for-test", runner=Runner(), killer=lambda p: [],
                listeners_fn=lambda p: seen.append(p) or [], docker_fn=lambda n: None)
    assert seen == list(gs.WATCHDOG_PORTS)


def test_teardown_idempotent_no_docker_no_listeners(tmp_path):
    runner = Runner()
    killed: List[int] = []
    for _ in range(2):
        gs.teardown(str(tmp_path), runner=runner, killer=lambda p: killed.append(p) or [],
                    listeners_fn=lambda p: [], docker_fn=lambda n: None)
    assert runner.calls == [] and killed == []


def test_teardown_survives_compose_failure(tmp_path):
    gs.teardown(str(tmp_path), runner=Runner(fail=True), killer=lambda p: [],
                listeners_fn=lambda p: [], docker_fn=lambda n: "/fake/docker")
    assert "compose down failed" in (tmp_path / "logs" / "watchdog.log").read_text(encoding="utf-8")


# ── launcher pid resolution + spawn ─────────────────────────────────────────
def test_launcher_pid_skips_venv_python_redirector():
    tree = {50: (40, "python.exe"), 40: (30, "cmd.exe")}
    assert gs.launcher_pid(50, parent_fn=lambda p: tree.get(p)) == 40
    tree2 = {50: (45, "python.exe"), 45: (40, "python.exe"), 40: (30, "cmd.exe")}
    assert gs.launcher_pid(50, parent_fn=lambda p: tree2.get(p)) == 40
    assert gs.launcher_pid(50, parent_fn=lambda p: None) == 50
    assert gs.launcher_pid(40, parent_fn=lambda p: tree.get(p)) == 40


class Popen:
    def __init__(self) -> None:
        self.argv: Optional[List[str]] = None
        self.kw: Dict[str, Any] = {}

    def __call__(self, argv, **kw):
        self.argv, self.kw = list(argv), kw

        class P:
            pid = 4321

        return P()


def test_spawn_watchdog_detached_and_cleans_stale(tmp_path):
    (tmp_path / "shutdown.done").write_text("")
    (tmp_path / "watchdog.pid").write_text("1")
    popen = Popen()
    rc = gs.spawn_watchdog(str(tmp_path), ppid_fn=lambda: 777, popen=popen, created_fn=lambda p: 555,
                           parent_fn=lambda p: (1, "cmd.exe"), is_windows=True)
    assert rc == 0
    assert not (tmp_path / "shutdown.done").exists()
    assert (tmp_path / "watchdog.pid").read_text().strip() == "4321"
    a = popen.argv
    assert a[0] == sys.executable and a[1].endswith("georhizome_setup.py") and a[2] == "watch-launcher"
    assert a[a.index("--pid") + 1] == "777" and a[a.index("--created") + 1] == "555"
    assert a[a.index("--gr") + 1] == str(tmp_path)
    for k, v in pc.detached_popen_kwargs().items():
        assert popen.kw[k] == v


def test_spawn_watchdog_posix_is_notice_only(tmp_path, capsys):
    popen = Popen()
    assert gs.spawn_watchdog(str(tmp_path), popen=popen, is_windows=False) == 0
    assert popen.argv is None
    assert gs.spawn_watchdog(str(tmp_path), pid=0, popen=popen, is_windows=False) == 0
    assert popen.argv is None


def test_spawn_watchdog_posix_with_pid(tmp_path):
    (tmp_path / "shutdown.done").write_text("")
    (tmp_path / "watchdog.pid").write_text("1")
    popen = Popen()
    walked = []
    rc = gs.spawn_watchdog(str(tmp_path), pid=4242, popen=popen, created_fn=lambda p: 99,
                           parent_fn=lambda p: walked.append(p), ppid_fn=lambda: 1, is_windows=False)
    assert rc == 0 and walked == []
    assert not (tmp_path / "shutdown.done").exists()
    assert (tmp_path / "watchdog.pid").read_text().strip() == "4321"
    assert popen.argv == [sys.executable, os.path.abspath(gs.__file__), "watch-launcher", "--pid", "4242",
                          "--created", "99", "--gr", str(tmp_path)]
    if not pc.IS_WINDOWS:
        assert popen.kw["start_new_session"] is True


def test_main_parses_watchdog_commands(monkeypatch, tmp_path):
    got: Dict[str, Any] = {}
    monkeypatch.setattr(gs, "watch_launcher", lambda pid, gr, created, **kw: got.update(pid=pid, gr=gr, created=created) or "teardown")
    monkeypatch.setattr(gs, "spawn_watchdog", lambda gr, **kw: got.update(spawn=gr, kw=kw) or 0)
    assert gs.main(["watch-launcher", "--pid", "12", "--created", "34", "--gr", str(tmp_path)]) == 0
    assert got["pid"] == 12 and got["created"] == 34 and got["gr"] == str(tmp_path)
    assert gs.main(["spawn-watchdog", "--gr", str(tmp_path)]) == 0
    assert got["spawn"] == str(tmp_path) and not got["kw"].get("pid")
    assert gs.main(["spawn-watchdog", "--gr", str(tmp_path), "--pid", "4242"]) == 0
    assert got["kw"]["pid"] == 4242


def test_main_teardown_subcommand(monkeypatch, tmp_path):
    calls: List[str] = []
    monkeypatch.setattr(gs, "teardown", lambda gr, **kw: calls.append(gr))
    assert gs.main(["teardown", "--gr", str(tmp_path)]) == 0
    assert calls == [str(tmp_path)]
