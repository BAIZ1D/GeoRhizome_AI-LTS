from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts" / "eval" / "vision"))

import metrics as m  # noqa: E402


def test_cer_identical():
    assert m.cer("abc", "abc") == 0


def test_cer_one_sub():
    assert abs(m.cer("abc", "abd") - 1 / 3) < 1e-9


def test_cer_nfkc_whitespace():
    assert m.cer("123 4", "１２３４") == 0


def test_bag_cer_order_free():
    assert m.bag_cer("abcd", "dcba") == 0
    assert m.cer("abcd", "dcba") > 0


def test_out_of_ref():
    assert m.out_of_ref_rate("abc", "abxy") == 0.5
    assert m.out_of_ref_rate("abc", "") == 0.0


def test_insertion_rate():
    assert abs(m.insertion_rate("ab", "aXb") - 1 / 3) < 1e-9
    assert m.insertion_rate("ab", "ab") == 0


def test_has_loop_true():
    assert m.has_loop("前置き" + "ああい" * 5)


def test_has_loop_false():
    assert not m.has_loop("土壌汚染対策法に基づく調査及び措置に関するガイドライン")


def test_edge_prf():
    p, r, f = m.edge_prf([("A", "B"), ("B", "C")], [("A", "B"), ("C", "B")])
    assert p == 0.5 and r == 0.5 and f == 0.5
    assert m.edge_prf([("A", "B")], [])[:2] == (0.0, 0.0)


def test_cer_cover_partial_reference():
    assert m.cer_cover("あいう", "XXあいうYYY") == 0.0
    assert abs(m.cer_cover("あいう", "XXあXうYYY") - 1 / 3) < 1e-9
    assert m.cer_cover("あいう", "") == 1.0
    assert m.cer("あいう", "XXあいうYYY") > 0.5  # full CER penalises the uncovered text


def test_has_loop_phrase_level():
    phrase = "道路管理者は許可を与えることができる"
    assert m.has_loop("前置き" + phrase * 3, 9, 80, 3)
    assert not m.has_loop("前置き" + phrase * 2, 9, 80, 3)
    assert not m.has_loop("○－○－○－○－" + "土壌汚染対策法に基づく調査及び措置", 9, 80, 3)
