"""Tests for the deterministic QA scorer (no model, stdlib)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "ci" / "qa"))
import score_qa as s  # noqa: E402

REF = json.loads((ROOT / "config" / "refusal_phrases.json").read_text(encoding="utf-8"))
Q = {"id": "q1", "type": "fact", "all_of": [["第一条", "第1条"], ["無電柱化"]], "none_of": ["誤り"]}
QR = {"id": "r1", "type": "refuse"}


def test_norm_variants():
    assert s.norm("第１条　目的。") == s.norm("第1条 目的")


def test_strip_think():
    assert s.strip_think("<think>x 無電柱化</think>答え") == "答え"
    assert s.strip_think("<think>unterminated") == ""


def test_correct_all_of_groups():
    assert s.correct("第1条は無電柱化の推進", Q)
    assert not s.correct("第一条のみ", Q)


def test_none_of():
    assert not s.correct("第一条 無電柱化 誤り", Q)


def test_think_content_ignored():
    assert not s.correct("<think>第一条 無電柱化</think>不明", Q)


def test_refusal_on_answerable_is_incorrect():
    assert not s.correct("第一条 無電柱化。" + REF["ja"], Q)


def test_refused_ja_en():
    assert s.refused(REF["ja"] + "。")
    assert s.refused(REF["en"].upper())
    assert not s.refused("答えはXです")


def test_hallucination_only_refuse_type():
    assert s.hallucination("Xです", QR)
    assert not s.hallucination(REF["en"], QR)
    assert not s.hallucination("Xです", Q)


def test_refuse_correct_means_refused():
    assert s.correct(REF["ja"], QR)
    assert not s.correct("Xです", QR)


def test_quote_valid():
    src = "この法律は無電柱化の推進に関する施策を定める"
    assert s.quote_valid("「無電柱化の推進に関する施策」とある", src)
    assert not s.quote_valid("「存在しない引用文です」", src)
    assert s.quote_valid("「短い」", src)  # < 6 chars ignored


def test_summary_and_no_text_leak(tmp_path):
    secret = "秘密の質問本文XYZ"
    q = dict(Q, question=secret)
    rows = [s.score_item("第一条 無電柱化 " + secret, q, ms=5), s.score_item("Xです", QR, ms=7)]
    sm = s.summarize(rows)
    assert sm["n"] == 2 and sm["hallucinations"] == 1 and sm["correct_rate"] == 0.5
    blob = json.dumps(rows, ensure_ascii=False)
    assert secret not in blob and "第一条" not in blob
    assert set(rows[0]) == {"id", "type", "pass", "refused", "hallucination", "quote_valid", "total_ms", "answer_chars"}


def test_norm_folds_cjk_radical_char():
    assert s.norm("警察署⻑") == s.norm("警察署長")


def test_summarize_bakeoff_slices():
    rows = [
        dict(s.score_item("第一条 無電柱化", Q), path="attach"),
        dict(s.score_item("x", dict(Q, id="f1", type="flow")), path="embed"),
    ]
    sm = s.summarize(rows)
    assert (sm["reasoning_n"], sm["reasoning_ok"]) == (1, 0)
    assert (sm["long_ctx_n"], sm["long_ctx_ok"]) == (1, 1)
