"""Structure checks for the Windows lifecycle checklist and the G1-G7 coverage matrix (17-06)."""
from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
CHECKLIST = REPO / "docs" / "WINDOWS-LIFECYCLE-CHECKLIST.md"
COVERAGE = REPO / "docs" / "eval" / "17-COVERAGE.md"
JA = re.compile(r"[぀-ヿ一-鿿]")


def test_checklist_bilingual_with_result_columns():
    t = CHECKLIST.read_text(encoding="utf-8")
    assert len(JA.findall(t)) > 200
    assert re.search(r"\b(the|and|Docker Desktop is)\b", t)
    for col in ("合否", "Pass/Fail", "証跡", "Evidence"):
        assert col in t, col


def test_checklist_keywords():
    t = CHECKLIST.read_text(encoding="utf-8")
    for kw in ("SmartScreen", "Unblock-File", "ExecutionPolicy", "Defender", "Docker Desktop", "WSL",
               "host.docker.internal", "GeoRhizome AI.lnk", "Update GeoRhizome AI.lnk", "watchdog.log"):
        assert kw in t, kw
    assert "proxy" in t.lower() and "プロキシ" in t
    assert "Unrestricted" not in t.replace("never Unrestricted", "").replace("Unrestricted にしない", "")
    ps = (REPO / "installers" / "install.ps1").read_text(encoding="utf-8-sig")
    for msg in ("Docker Desktop がインストールされていません", "Docker Desktop が起動していません"):
        assert msg in ps and msg in t


def _rows():
    t = COVERAGE.read_text(encoding="utf-8")
    rows = {}
    for line in t.splitlines():
        m = re.match(r"\|\s*(G[1-7])\b", line)
        if m:
            rows.setdefault(m.group(1), []).append(line)
    return rows


def test_coverage_rows_honest():
    rows = _rows()
    assert sorted(rows) == [f"G{i}" for i in range(1, 8)]
    for g, lines in rows.items():
        for line in lines:
            assert "CI:" in line or "Manual:" in line, line
            for claim in re.findall(r"CI:[^;|]*", line):
                assert re.search(r"run (PENDING|\d+)", claim), (g, claim)
            for claim in re.findall(r"Manual:[^;|]*", line):
                assert re.search(r"checklist #\d+", claim), (g, claim)
    assert all("CI:" not in l for l in rows["G7"])


def test_g4_keypress_not_claimed_by_stop_flag():
    g4 = " ".join(_rows()["G4"])
    assert "stop.flag" in g4 and "real Enter: Manual" in g4
    assert "real X: Manual" in g4
