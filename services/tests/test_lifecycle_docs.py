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


# ── 18-05: macOS dev-laptop checklist ───────────────────────────────────────
MAC_CHECKLIST = REPO / "docs" / "MAC-LIFECYCLE-CHECKLIST.md"


def _section(t: str, head: str) -> str:
    i = t.index(head)
    j = t.find("\n## ", i + len(head))
    return t[i:] if j < 0 else t[i:j]


def test_mac_checklist_bilingual_same_steps():
    t = MAC_CHECKLIST.read_text(encoding="utf-8")
    assert len(t.splitlines()) >= 40
    en, ja = _section(t, "## English"), _section(t, "## 日本語")
    step = re.compile(r"^\|\s*(\d+)\s*\|", re.M)
    n_en, n_ja = step.findall(en), step.findall(ja)
    assert n_en and n_en == n_ja
    assert len(JA.findall(ja)) > 200 and len(JA.findall(en)) < 20
    for col in ("Pass/Fail", "合否"):
        assert col in t, col


def test_mac_checklist_keywords():
    t = MAC_CHECKLIST.read_text(encoding="utf-8")
    for kw in ("install.sh", "GeoRhizome AI.app", "Update GeoRhizome AI.app", "Enter", "Cmd-W", "Cmd-Q",
               "kill -9", "shutdown.done", "watchdog.log", "lsof -nP -iTCP:8000-8004 -sTCP:LISTEN", "docker ps",
               "georhizome-core", "localhost:3001", "sysctl vm.swapusage", "Windows"):
        assert kw in t, kw
    ja = _section(t, "## 日本語")
    for kw in ("Cmd-W", "Cmd-Q", "kill -9", "sysctl vm.swapusage", "アイコン", "ワークスペース"):
        assert kw in ja, kw
