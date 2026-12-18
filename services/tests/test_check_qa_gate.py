"""Tests for the locked D6 QA gate."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "ci" / "qa"))
import check_qa_gate as g  # noqa: E402

GATES = g.load_gates()


def test_numbers_locked():
    assert GATES == {"min_correct_rate": 0.80, "max_hallucinations": 0}


def test_pass():
    assert g.evaluate({"n": 24, "correct_rate": 0.8, "hallucinations": 0}, GATES)["pass"]


def test_low_rate_fails():
    assert not g.evaluate({"n": 24, "correct_rate": 0.79, "hallucinations": 0}, GATES)["pass"]


def test_hallucination_fails():
    assert not g.evaluate({"n": 24, "correct_rate": 1.0, "hallucinations": 1}, GATES)["pass"]


def test_empty_fails():
    assert not g.evaluate({"n": 0, "correct_rate": 0.0, "hallucinations": 0}, GATES)["pass"]


def test_tampered_gates_rejected(tmp_path):
    p = tmp_path / "qa_gates.json"
    p.write_text(json.dumps({"min_correct_rate": 0.1, "max_hallucinations": 9}))
    with pytest.raises(SystemExit):
        g.load_gates(p)


def test_sha_file_matches():
    import hashlib
    want = (ROOT / "scripts/ci/qa/qa_gates.sha256").read_text().strip()
    assert hashlib.sha256((ROOT / "scripts/ci/qa/qa_gates.json").read_bytes()).hexdigest() == want == g.GATES_SHA256


def test_main_exit_codes(tmp_path):
    ok = tmp_path / "s.json"
    ok.write_text(json.dumps({"n": 10, "correct_rate": 0.9, "hallucinations": 0}))
    bad = tmp_path / "b.json"
    bad.write_text(json.dumps({"n": 10, "correct_rate": 0.9, "hallucinations": 2}))
    assert g.main(["--summary", str(ok)]) == 0
    assert g.main(["--summary", str(bad)]) == 1
