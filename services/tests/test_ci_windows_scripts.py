"""Static guards for the Windows CI PowerShell harness (PS 5.1 compatible, no wmic)."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

DIR = Path(__file__).resolve().parents[2] / "scripts" / "ci" / "windows"
SCRIPTS = sorted(DIR.glob("*.ps1"))
ROOT_SCRIPTS = ["apply_native_env.ps1", "setup_node.ps1", "start_services.ps1", "stop_and_assert.ps1"]


def _code_lines(text: str):
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("#"):
            continue
        # drop quoted strings, then trailing comments
        s = re.sub(r"'[^']*'|\"[^\"]*\"", "''", s)
        s = s.split(" #")[0]
        yield s


def test_scripts_exist():
    assert SCRIPTS, "no scripts under scripts/ci/windows"


@pytest.mark.parametrize("script", SCRIPTS, ids=lambda p: p.name)
def test_ps51_compat(script: Path):
    text = script.read_text(encoding="utf-8")
    for line in _code_lines(text):
        assert " ?? " not in line, line
        assert "&&" not in line, line
        assert "||" not in line, line
        assert not re.search(r"\bwmic\b", line, re.I), line
        assert "localhost" not in line.lower(), line
    assert not re.search(r"\bwmic\b", text, re.I)


def test_no_wait_on_service_start():
    p = DIR / "start_services.ps1"
    if p.exists():
        assert "-Wait" not in "\n".join(_code_lines(p.read_text(encoding="utf-8")))


@pytest.mark.parametrize("name", ROOT_SCRIPTS)
def test_declares_root(name: str):
    p = DIR / name
    if not p.exists():
        pytest.skip(f"{name} not yet created")
    assert re.search(r"\$Root\b", p.read_text(encoding="utf-8"))
    assert "Mandatory" in p.read_text(encoding="utf-8")


def test_assert_ports_free():
    text = (DIR / "assert_ports_free.ps1").read_text(encoding="utf-8")
    for port in (3000, 3001, 8000, 8001, 8002, 8003, 8004, 8888):
        assert str(port) in text
    assert "netstat" in text


def test_setup_node_migrate_deploy():
    text = (DIR / "setup_node.ps1").read_text(encoding="utf-8")
    assert "migrate deploy" in text and "migrate dev" not in text
    assert "PUPPETEER_SKIP_DOWNLOAD" in text


# --- Phase 17-03: installer user path (docker shim, cases, shortcuts, recorder, update) ---

REPO = DIR.parents[2]
PS1 = REPO / "installers" / "install.ps1"
WF = REPO / ".github" / "workflows" / "windows-cpu-e2e.yml"


def _t(name: str) -> str:
    return (DIR / name).read_text(encoding="utf-8-sig")


def _ja_messages():
    ps = PS1.read_text(encoding="utf-8-sig")
    absent = re.search(r'Fail "(Docker Desktop が[^。"]*インストールされていません)', ps).group(1)
    down = re.search(r'Invoke-Native "(Docker Desktop が起動していません)"', ps).group(1)
    return absent, down


def test_docker_shim_records_and_filters_path():
    t = _t("docker_shim.ps1")
    # .exe, not .cmd: the bat calls docker without `call` (a .cmd would end the launcher).
    assert "docker.exe" in t and "OutputAssembly" in t and "ConsoleApplication" in t
    assert "CurrentDirectory" in t and "GR_FAKE_DOCKER_LOG" in t
    assert "GR_FAKE_DOCKER_MODE" in t and re.search(r'"info"', t) and "return 1" in t
    assert re.search(r"Get-Command docker -All", t)
    assert re.search(r"\(Get-Command docker[^)]*\)\.Source", t)


def test_userpath_cases_messages_and_order():
    t = _t("install_userpath_cases.ps1")
    absent, down = _ja_messages()
    assert absent in t and down in t
    assert "GR_UNATTENDED" in t and "Remove-Item Env:GR_CI" in t
    assert not re.search(r"\$env:GR_CI\s*=", t)
    for case in ("absent", "down", "running"):
        assert f"'{case}'" in t, case
    assert re.search(r"-ne 1\)", t)  # absent/down must exit 1
    assert t.index("'absent'") < t.index("'down'") < t.index("'running'")
    assert "RedirectStandardInput" in t
    assert "compose pull" in t and ".georhizome" in t
    assert "lifecycle-artifacts" in t


def test_assert_shortcuts_reads_both_lnk():
    t = _t("assert_shortcuts.ps1")
    for name in ("GeoRhizome AI.lnk", "Update GeoRhizome AI.lnk"):
        assert name in t
    for prop in ("TargetPath", "WorkingDirectory", "IconLocation", "Description"):
        assert prop in t
    assert "georhizome.ico,0" in t
    assert "GetFolderPath('Desktop')" in t and "IsNullOrEmpty" in t


def test_open_recorder_appends_arg():
    t = (DIR / "open_recorder.cmd").read_text(encoding="utf-8")
    assert "GR_OPEN_LOG" in t and re.search(r"echo %~?1", t) and ">>" in t


def test_update_shortcut_branch_zip_and_normalised_hash():
    t = _t("update_shortcut.ps1")
    assert "GR_UPDATE_ZIP_URL" in t and "git archive --format=zip" in t
    assert "zipball/main" not in t
    assert "Update GeoRhizome AI.lnk" in t and "RedirectStandardInput" in t
    # CRLF/BOM-normalised SHA256 (17-03 checker warning #2)
    assert "SHA256" in t and "`r`n" in t and "0xEF" in t
    assert "installers\\start_georhizome.bat" in t and "installers\\georhizome-compose.yml" in t
    assert "compose pull" in t


def test_workflow_wires_userpath_steps():
    import yaml

    wf = yaml.safe_load(WF.read_text(encoding="utf-8"))
    steps = wf["jobs"]["windows-cpu-e2e"]["steps"]
    runs = [str(s.get("run", "")) for s in steps]
    names = [str(s.get("name", "")) for s in steps]
    i_cases = next(i for i, r in enumerate(runs) if "install_userpath_cases.ps1" in r and "absent" in r)
    i_full = next(i for i, r in enumerate(runs) if "install_userpath_cases.ps1" in r and "running" in r)
    i_sc = next(i for i, r in enumerate(runs) if "assert_shortcuts.ps1" in r)
    i_upd = next(i for i, r in enumerate(runs) if "update_shortcut.ps1" in r)
    i_stack = next(i for i, n in enumerate(names) if n.startswith("Run stack"))
    assert i_cases < i_full < i_sc < i_upd < i_stack
    full_env = steps[i_full].get("env", {})
    assert "GR_CI" not in full_env and full_env.get("GR_UNATTENDED") == "1" and "GR_LOCAL_SOURCE" in full_env
    assert "GR_SKIP_IMAGE_PULL" not in full_env
    assert any("lifecycle-artifacts" in str(s.get("with", {}).get("path", "")) for s in steps)


# --- Phase 17-04: X-close teardown, native restart, persistence (inside run_stack) ---

def _code_text(name: str) -> str:
    return "\n".join(l for l in _t(name).splitlines() if not l.strip().startswith("#"))


def _order(text: str, pats):
    pos = []
    start = 0
    for p in pats:
        m = re.compile(p).search(text, start)
        assert m, (p, pats)
        pos.append(m.start())
        start = m.end()
    return pos


def test_xclose_hard_kills_launcher_without_tree():
    t = _code_text("xclose_and_restart.ps1")
    kills = [l for l in t.splitlines() if "taskkill" in l]
    assert kills and all("/F" in l and "/PID" in l and "/T" not in l for l in kills), kills


def test_xclose_asserts_teardown_within_60s():
    t = _code_text("xclose_and_restart.ps1")
    assert re.search(r"AddSeconds\(60\)", t)
    assert "assert_ports_free.ps1" in t and "WATCHDOG_PORTS" in t
    assert "compose down" in t and ".georhizome" in t
    assert "watchdog.log" in t and "teardown complete" in t


def test_xclose_relaunch_via_lnk_then_verify():
    t = _code_text("xclose_and_restart.ps1")
    _order(t, [r"taskkill", r"assert_ports_free\.ps1", r"restart_node\.ps1", r"launch_shortcut\.ps1",
               r"persistence_check\.mjs[^\n]*verify"])
    sc = _code_text("launch_shortcut.ps1")
    assert "WScript.Shell" in sc and "GeoRhizome AI.lnk" in sc
    assert "TargetPath" in sc and "WorkingDirectory" in sc


def test_xclose_conhost_variant_is_optional_and_informational():
    t = _t("xclose_and_restart.ps1")
    assert re.search(r"\[switch\]\$ConhostVariant", t)
    assert "conhost" in t and "informational" in t.lower()


def test_restart_node_uses_platform_compat_and_new_pid():
    t = _code_text("restart_node.ps1")
    assert "_listener_pids" in t and "kill_port_listeners" in t
    assert "3001" in t and "8888" in t
    assert "assert_ports_free.ps1" in t
    assert re.search(r"start_services\.ps1[^\n]*-NodeOnly", t)
    assert re.search(r"-eq \$old", t) and "throw" in t


def test_start_services_no_longer_starts_bat():
    t = _code_text("start_services.ps1")
    assert "start_georhizome.bat" not in t
    assert "GR_CI" not in t
    assert "function Start-NodeServices" in t and "NodeOnly" in t


def test_launch_shortcut_seams():
    t = _code_text("launch_shortcut.ps1")
    for s in ("GR_UNATTENDED", "GR_STOP_FLAG", "GR_OPEN_CMD", "GR_OPEN_LOG", "open_recorder.cmd", "docker_shim.ps1", "bat.pid"):
        assert s in t, s
    assert "Remove-Item Env:GR_CI" in t


def test_run_stack_order():
    # 17-04 checker warning #1: assert the order where the calls actually are. taskkill / restart_node /
    # relaunch live in xclose_and_restart.ps1 (tested above); run_stack calls that script as one phase.
    t = _code_text("run_stack.ps1")
    _order(t, [r"launch_shortcut\.ps1", r"e2e_japanese\.mjs", r"persistence_check\.mjs[^\n]*seed",
               r"xclose_and_restart\.ps1", r"stop_and_assert\.ps1", r"shutdown-done"])
    assert "start_georhizome.bat" not in t
    assert re.search(r"open\.log", t) and "[OPEN]" in t


def test_e2e_gates_unchanged():
    t = _t("run_stack.ps1")
    assert "--warm-requests 8 --deadline-s 120 --out e2e.json" in t
    assert "--duration 1200 --wait-unload-max 1500" in t
    assert "Assert native OCR path" in t
