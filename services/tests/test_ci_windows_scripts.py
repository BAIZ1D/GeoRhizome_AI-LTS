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
