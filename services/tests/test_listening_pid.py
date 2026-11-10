from __future__ import annotations

import subprocess

from core import platform_compat as pc


class _R:
    def __init__(self, out):
        self.stdout = out


def test_listening_pid_parses_first_pid(monkeypatch):
    calls = []
    monkeypatch.setattr(pc, "IS_WINDOWS", False)
    monkeypatch.setattr(pc, "which_tool", lambda n: "/usr/sbin/lsof")
    monkeypatch.setattr(pc.subprocess, "run", lambda argv, **k: calls.append(argv) or _R("4321\n99\n"))
    assert pc.listening_pid(8004) == 4321
    assert "-sTCP:LISTEN" in calls[0] and "-iTCP:8004" in calls[0]


def test_listening_pid_windows_missing_error(monkeypatch):
    def boom(*a, **k):
        raise subprocess.TimeoutExpired("lsof", 5)

    monkeypatch.setattr(pc.subprocess, "run", boom)
    monkeypatch.setattr(pc, "IS_WINDOWS", True)
    assert pc.listening_pid(8000) is None
    monkeypatch.setattr(pc, "IS_WINDOWS", False)
    monkeypatch.setattr(pc, "which_tool", lambda n: None)
    assert pc.listening_pid(8000) is None
    monkeypatch.setattr(pc, "which_tool", lambda n: "/usr/sbin/lsof")
    assert pc.listening_pid(8000) is None
    monkeypatch.setattr(pc.subprocess, "run", lambda *a, **k: _R(""))
    assert pc.listening_pid(8000) is None
