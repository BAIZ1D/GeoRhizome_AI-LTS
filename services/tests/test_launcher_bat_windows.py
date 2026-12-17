"""Static guards for installers/start_georhizome.bat (CI-safe, wmic-free)."""
from __future__ import annotations

import re
from pathlib import Path
from typing import List, Tuple

BAT = Path(__file__).resolve().parents[2] / "installers" / "start_georhizome.bat"


def _lines() -> List[str]:
    return BAT.read_text(encoding="utf-8").replace("\r\n", "\n").split("\n")


def _code_lines() -> List[Tuple[int, str]]:
    return [
        (i, ln)
        for i, ln in enumerate(_lines(), 1)
        if ln.strip() and not ln.strip().lower().startswith("rem ")
    ]


def _guarded_flags() -> List[Tuple[int, str, bool]]:
    """Return (lineno, line, inside_non_GR_CI_guard) for every code line."""
    out = []
    depth = 0
    guard_depths: List[int] = []
    for i, ln in _code_lines():
        s = ln.strip().lower()
        single = s.startswith("if not defined gr_ci ") and not s.endswith("(")
        opens = s.endswith("(")
        if opens:
            if s.startswith("if not defined gr_ci"):
                guard_depths.append(depth)
            depth += 1
        guarded = bool(guard_depths) or single
        out.append((i, ln, guarded))
        if s == ")" or s.startswith(") "):
            depth -= 1
            if guard_depths and guard_depths[-1] == depth:
                guard_depths.pop()
    return out


def test_no_wmic():
    bad = [(i, ln) for i, ln in _code_lines() if "wmic" in ln.lower()]
    assert not bad, bad


def test_no_timeout_t():
    assert not re.search(r"timeout\s+/t", BAT.read_text(encoding="utf-8"), re.I)


def test_docker_only_when_not_ci():
    bad = [
        (i, ln)
        for i, ln, g in _guarded_flags()
        if re.match(r"\s*(if not defined gr_ci\s+)?docker\b", ln, re.I) and not g
    ]
    assert not bad, bad


def test_pause_only_in_non_ci_branch():
    # GR_CI implies GR_UNATTENDED (17-01), so a GR_UNATTENDED guard also keeps CI from pausing.
    bad = [
        (i, ln)
        for i, ln, g in _guarded_flags()
        if re.search(r"\bpause\b", ln, re.I) and not (g or re.search(r"if not defined GR_UNATTENDED", ln, re.I))
    ]
    assert not bad, bad


def test_stop_flag_and_ci_teardown():
    txt = BAT.read_text(encoding="utf-8")
    assert txt.count("stop.flag") >= 2
    assert "[SUCCESS] システムのシャットダウン" in txt


def test_taskkill_on_all_ports():
    txt = BAT.read_text(encoding="utf-8")
    assert "taskkill /F /T /PID" in txt
    assert "LISTENING" in txt
    m = re.search(r"for %%\w in \(([\d ]+)\) do call :kill_port", txt)
    assert m, "shutdown loop calling :kill_port missing"
    assert m.group(1).split() == ["8000", "8001", "8002", "8003", "8004", "8005"]
    assert re.search(r"call :kill_port 8003", txt)


def test_parity_contract():
    txt = BAT.read_text(encoding="utf-8")
    assert txt.count("llm-args") >= 2
    assert "requires flash" in txt


# --- Phase 17-01: narrow CI seams ---

def _text() -> str:
    return BAT.read_text(encoding="utf-8")


def test_narrow_seams_present():
    t = _text()
    for flag in ("GR_OPEN_CMD", "GR_UNATTENDED", "GR_STOP_FLAG"):
        assert flag in t, flag


def test_gr_ci_implies_narrow_flags_at_top():
    lines = [ln for _, ln in _code_lines()]
    idx = next(i for i, ln in enumerate(lines) if re.match(r"\s*if defined GR_CI \(", ln, re.I))
    head = " ".join(lines[idx:idx + 4])
    for flag in ("GR_UNATTENDED=1", "GR_STOP_FLAG=1", "GR_SKIP_IMAGE_PULL=1"):
        assert flag in head, head
    first_service = next(i for i, ln in enumerate(lines) if "local_bge_server" in ln)
    assert idx < first_service


def test_pause_only_when_not_unattended():
    for _, ln in _code_lines():
        if re.search(r"\bpause\b", ln, re.I):
            assert re.search(r"if not defined GR_UNATTENDED", ln, re.I), ln


def test_browser_open_seam():
    t = _text()
    assert re.search(r'if defined GR_OPEN_CMD \(call "%GR_OPEN_CMD%" "http://localhost:3001"\) else \(start "" "http://localhost:3001"\)', t)
    assert "start http://localhost:3001" not in t


# --- Phase 17-02: X-close watchdog wiring ---

def test_watchdog_spawned_after_cd_before_services():
    lines = [ln for _, ln in _code_lines()]
    cd = next(i for i, ln in enumerate(lines) if ln.strip().lower() == 'cd /d "%gr%"')
    spawn = next(i for i, ln in enumerate(lines) if "spawn-watchdog" in ln)
    first_service = next(i for i, ln in enumerate(lines) if "local_bge_server" in ln)
    stale = next(i for i, ln in enumerate(lines) if re.search(r'del /q "%GR%\\shutdown\.done"', ln))
    assert cd < stale < spawn < first_service
    assert re.search(r'start "" /b "%PY%" "%HELPER%" spawn-watchdog --gr "%GR%"', lines[spawn])
    assert spawn == cd + 1 or all(not re.match(r"\s*start\b", ln, re.I) for ln in lines[cd + 1:spawn])


def test_teardown_writes_shutdown_done_last():
    lines = [ln for _, ln in _code_lines()]
    sd = next(i for i, ln in enumerate(lines) if ln.strip().lower() == ":shutdown")
    down = next(i for i in range(sd, len(lines)) if "docker compose down" in lines[i])
    kill = next(i for i in range(sd, len(lines)) if "call :kill_port %%P" in lines[i])
    done = next(i for i in range(sd, len(lines)) if re.search(r'>\s*"%GR%\\shutdown\.done"', lines[i]))
    exit_ = next(i for i in range(sd, len(lines)) if lines[i].strip().lower().startswith("exit /b"))
    assert sd < down < kill < done < exit_


def test_vision_supervisor_started_lazily_and_torn_down():
    txt = BAT.read_text(encoding="utf-8")
    assert re.search(r'start "" /b "%PY%" "%SRC%\\services\\local_vision_server\.py" > "%LOGS%\\vision\.log"', txt)
    assert "8005" in re.search(r"for %%\w in \(([\d ]+)\) do call :kill_port", txt).group(1).split()
    assert "call :kill_port 8105" in txt  # the supervisor's llama-server child


# --- Single instance + startup teardown (phase 21 follow-up) ---

def test_startup_cleanup_before_flags_watchdog_and_services():
    lines = [ln for _, ln in _code_lines()]
    cd = next(i for i, ln in enumerate(lines) if ln.strip().lower() == 'cd /d "%gr%"')
    su = next(i for i, ln in enumerate(lines) if "startup-cleanup" in ln)
    stop_del = next(i for i, ln in enumerate(lines) if re.search(r'del /q "%GR%\\stop\.flag"', ln))
    done_del = next(i for i, ln in enumerate(lines) if re.search(r'del /q "%GR%\\shutdown\.done"', ln))
    spawn = next(i for i, ln in enumerate(lines) if "spawn-watchdog" in ln)
    first_service = next(i for i, ln in enumerate(lines) if "local_bge_server" in ln)
    assert cd < su < stop_del < done_del < spawn < first_service
    assert 'startup-cleanup --gr "%GR%"' in lines[su]
    assert not re.match(r"\s*start\b", lines[su], re.I)  # synchronous, not `start /b`
