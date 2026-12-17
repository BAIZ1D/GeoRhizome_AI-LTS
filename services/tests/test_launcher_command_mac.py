"""Behavioural tests for installers/start_georhizome.command (18-03, MAC-03/04/06).

Runs the real launcher under bash against shims only: the venv python, docker, lsof and open are fake
scripts that log their argv. No model, docker or llama server is ever started. Each launcher runs in its
own process group with a hard timeout and the whole group is killed afterwards.
"""
from __future__ import annotations

import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Dict, List, Optional

import pytest

REPO = Path(__file__).resolve().parents[2]
LAUNCHER = REPO / "installers" / "start_georhizome.command"
TIMEOUT = 40

pytestmark = pytest.mark.skipif(sys.platform == "win32" or shutil.which("bash") is None,
                                reason="POSIX launcher")


def _shim(path: Path, body: str) -> None:
    path.write_text("#!/bin/bash\n" + body)
    path.chmod(0o755)


class Env:
    def __init__(self, tmp: Path, compose_fail: bool = False) -> None:
        self.gr = tmp / "gr"
        self.bin = tmp / "bin"
        self.calls = tmp / "calls.log"
        self.docker = tmp / "docker.log"
        self.opened = tmp / "open.log"
        venv_bin = self.gr / "source" / ".venv" / "bin"
        venv_bin.mkdir(parents=True)
        self.bin.mkdir()
        (self.gr / "tessdata").mkdir()
        _shim(venv_bin / "python3", f"""echo "$*" >> "{self.calls}"
case "$2" in
  llm-path) echo /fake/models/model.gguf; exit 0 ;;
  llm-args) echo "--n_ctx 8192"; exit 0 ;;
  startup-cleanup|spawn-watchdog|teardown|write-env) exit 0 ;;
esac
exec /bin/sleep 60
""")
        fail = 'if [ "$1 $2" = "compose up" ]; then exit 1; fi\n' if compose_fail else ""
        _shim(self.bin / "docker", f'echo "$*" >> "{self.docker}"\n{fail}exit 0\n')
        _shim(self.bin / "lsof", "exit 0\n")
        _shim(self.bin / "open", f'echo "$*" >> "{self.opened}"\nexit 0\n')
        self.env: Dict[str, str] = {
            "PATH": f"{self.bin}:/usr/bin:/bin:/usr/sbin:/sbin",
            "HOME": str(tmp),
            "GR_HOME": str(self.gr),
            "GR_OPEN_CMD": str(self.bin / "open"),
            "LC_ALL": "C",
        }

    def lines(self, p: Path) -> List[str]:
        return p.read_text().splitlines() if p.exists() else []


class Run:
    def __init__(self, e: Env, stdin: Optional[int] = subprocess.PIPE, extra: Optional[Dict[str, str]] = None):
        env = dict(e.env, **(extra or {}))
        self.p = subprocess.Popen(["bash", str(LAUNCHER)], stdin=stdin, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, env=env, start_new_session=True, text=True)
        self.out: List[str] = []
        self.success = threading.Event()
        threading.Thread(target=self._pump, daemon=True).start()

    def _pump(self) -> None:
        assert self.p.stdout is not None
        for line in self.p.stdout:
            self.out.append(line)
            if "[SUCCESS]" in line or "[ERROR] docker compose up" in line:
                self.success.set()

    def wait_ready(self) -> None:
        assert self.success.wait(TIMEOUT), "".join(self.out)

    def finish(self) -> int:
        try:
            return self.p.wait(TIMEOUT)
        finally:
            self.kill()

    def kill(self) -> None:
        try:
            os.killpg(self.p.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
        try:
            self.p.wait(5)
        except subprocess.TimeoutExpired:
            pass


@pytest.fixture
def env(tmp_path):
    return Env(tmp_path)


def _assert_torn_down(e: Env) -> None:
    calls = e.lines(e.calls)
    assert sum(1 for c in calls if re.search(r"georhizome_setup\.py teardown --gr " + re.escape(str(e.gr)) + "$", c)) == 1, calls
    docker = e.lines(e.docker)
    assert docker.count("compose down") == 1, docker
    assert (e.gr / "shutdown.done").exists()


def test_enter_shutdown(env):
    r = Run(env)
    try:
        r.wait_ready()
        assert r.p.stdin is not None
        r.p.stdin.write("\n")
        r.p.stdin.flush()
        assert r.finish() == 0, "".join(r.out)
    finally:
        r.kill()
    calls = env.lines(env.calls)
    assert any(re.search(r"spawn-watchdog --gr " + re.escape(str(env.gr)) + r" --pid \d+$", c) for c in calls), calls
    # single instance + startup teardown first: before the watchdog, write-env and every service
    first = next(i for i, c in enumerate(calls) if "startup-cleanup --gr " + str(env.gr) in c)
    assert first == 0, calls
    docker = env.lines(env.docker)
    assert "compose up -d" in docker and docker.index("compose up -d") < docker.index("compose down")
    _assert_torn_down(env)
    assert env.lines(env.opened) == ["http://localhost:3001"]
    assert any("-m llama_cpp.server" in c and "--n_ctx 8192" in c and "--n_gpu_layers -1" in c for c in calls)


@pytest.mark.parametrize("sig", [signal.SIGHUP, signal.SIGTERM, signal.SIGINT])
def test_signal_teardown(env, sig):
    r = Run(env)
    try:
        r.wait_ready()
        time.sleep(0.5)
        r.p.send_signal(sig)
        r.finish()
    finally:
        r.kill()
    _assert_torn_down(env)


def test_no_browser_when_compose_fails(tmp_path):
    e = Env(tmp_path, compose_fail=True)
    r = Run(e)
    try:
        r.wait_ready()
        assert r.p.stdin is not None
        r.p.stdin.write("\n")
        r.p.stdin.flush()
        assert r.finish() == 0
    finally:
        r.kill()
    assert e.lines(e.opened) == []
    _assert_torn_down(e)


def test_stop_flag_seam(env):
    r = Run(env, stdin=subprocess.DEVNULL, extra={"GR_STOP_FLAG": "1"})
    try:
        r.wait_ready()
        time.sleep(1)
        assert r.p.poll() is None, "launcher must wait for stop.flag"
        (env.gr / "stop.flag").write_text("")
        assert r.finish() == 0
    finally:
        r.kill()
    _assert_torn_down(env)


def test_static():
    t = LAUNCHER.read_text(encoding="utf-8")
    assert subprocess.run(["bash", "-n", str(LAUNCHER)], timeout=30).returncode == 0
    assert "--n_gpu_layers -1" in t and "llm-args" in t
    assert 'export TESSDATA_PREFIX' in t
    assert re.search(r"^\s*trap .*\bHUP\b.*$", t, re.M)
    assert "pkill -f" not in t
    assert "while true; do sleep 1; done" not in t
    assert 'spawn-watchdog --gr "$GR" --pid $$' in t
    # single instance: startup-cleanup right after cd, before flag removal / watchdog / services
    assert t.index('cd "$GR"') < t.index("startup-cleanup") < t.index('rm -f "$GR/shutdown.done"') \
        < t.index("spawn-watchdog") < t.index("local_bge_server")
