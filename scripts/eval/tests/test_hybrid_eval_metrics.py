from __future__ import annotations

import json
import math
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import hybrid_eval_metrics as hm  # noqa: E402


def test_recall_basic():
    assert hm.recall_at_k(["a", "b", "c"], {"a": 1, "d": 2}, 3) == 0.5


def test_recall_no_relevant_raises():
    with pytest.raises(ValueError):
        hm.recall_at_k(["a"], {"a": 0}, 3)


def test_ndcg_hand_computed():
    dcg = 1 / math.log2(2) + 7 / math.log2(3)
    idcg = 7 / math.log2(2) + 1 / math.log2(3)
    assert hm.ndcg_at_k(["b", "a"], {"a": 3, "b": 1}, 2) == pytest.approx(dcg / idcg, abs=1e-9)


def test_unjudged_counts_as_zero():
    assert hm.ndcg_at_k(["x", "a"], {"a": 1}, 2) == pytest.approx(1 / math.log2(3))


def test_mrr():
    assert hm.mrr_at_k(["x", "y", "a"], {"a": 1}, 10) == pytest.approx(1 / 3)
    assert hm.mrr_at_k(["x"] * 10 + ["a"], {"a": 1}, 10) == 0


def test_judged_coverage():
    assert hm.judged_coverage(["a", "b", "c", "d"], {"a", "c"}, 4) == 0.5


def test_bootstrap_identical_and_constant():
    a = [0.2, 0.4, 0.6]
    assert hm.paired_bootstrap_ci(a, a, 200, 1) == (0, 0, 0)
    m, lo, hi = hm.paired_bootstrap_ci(a, [x + 0.1 for x in a], 200, 1)
    assert m == pytest.approx(0.1) and lo == pytest.approx(0.1) and hi == pytest.approx(0.1)


def test_bootstrap_deterministic():
    a = [0.1, 0.5, 0.3, 0.9, 0.2]
    b = [0.2, 0.4, 0.5, 0.9, 0.6]
    assert hm.paired_bootstrap_ci(a, b, 500, 15) == hm.paired_bootstrap_ci(a, b, 500, 15)
    m, lo, hi = hm.paired_bootstrap_ci(a, b, 500, 15)
    assert lo <= m <= hi


def test_decide_strict():
    assert hm.decide((0.1, 0.01, 0.2), (0.1, 0.01, 0.2))["default_on"] is True
    assert hm.decide((0.1, 0.0, 0.2), (0.1, 0.01, 0.2))["default_on"] is False
    assert hm.decide((0.1, 0.01, 0.2), (0.1, -0.01, 0.2))["default_on"] is False


def test_pctl_nearest_rank():
    assert hm.pctl_nearest_rank(list(range(1, 21)), 0.95) == 19
    assert hm.pctl_nearest_rank([], 0.5) is None


def test_pool_limited_flag():
    labels = {"q1": [{"chunk_key": "a", "grade": 2}]}
    rec = [{"qid": "q1", "arm": "rrf_rerank", "ranked": ["a"], "pool_size": 15,
            "ms": {"total": 10}, "fallback": False}]
    s = hm.summarize_arm(rec, labels)
    assert s["pool_limited"] is True and s["pool_limited_at"] == [30, 50]
    rec[0]["arm"] = "rrf"
    assert hm.summarize_arm(rec, labels)["pool_limited"] is False


def _setup_runs(tmp_path, decisional=True):
    runs = tmp_path / "eval-data" / "runs"
    runs.mkdir(parents=True)
    labels = {f"q{i}": [{"chunk_key": f"k{i}", "grade": 2}] for i in range(8)}
    base = [{"qid": f"q{i}", "arm": "dense_rerank", "ranked": ["zz"], "pool_size": 15,
             "ms": {"total": 5}, "fallback": False} for i in range(8)]
    cand = [{"qid": f"q{i}", "arm": "rrf_rerank", "ranked": [f"k{i}"], "pool_size": 15,
             "ms": {"total": 6}, "fallback": False} for i in range(8)]
    (runs / "arm-dense_rerank.json").write_text(json.dumps(base))
    (runs / "arm-rrf_rerank.json").write_text(json.dumps(cand))
    (runs / "run-manifest.json").write_text(json.dumps({"decisional": decisional, "config_sha256": "abc"}))
    lp = tmp_path / "eval-data" / "labels.json"
    lp.write_text(json.dumps(labels))
    return runs, lp


def test_report_no_query_text(tmp_path):
    runs, lp = _setup_runs(tmp_path)
    # SENTINEL_QUERY_TEXT lives only in the (separate) queries file, never passed to report
    (tmp_path / "eval-data" / "queries.json").write_text(json.dumps([{"qid": "q0", "text": "SENTINEL_QUERY_TEXT"}]))
    out = tmp_path / "report.md"
    assert hm.main(["report", "--runs", str(runs), "--labels", str(lp), "--out", str(out), "--B", "200"]) == 0
    text = out.read_text()
    assert "SENTINEL_QUERY_TEXT" not in text
    assert "default_on: true" in text
    assert "per D-05" in text


def test_render_report_ignores_sentinel_in_meta_free_inputs():
    s = hm.summarize_arm([], {})
    text = hm.render_report({"dense": {**s, "arm": "dense"}}, {}, {"default_on": False, "reason": "r"},
                            {"queries": ["SENTINEL_QUERY_TEXT"]})
    assert "SENTINEL_QUERY_TEXT" not in text


def test_report_non_decisional(tmp_path):
    runs, lp = _setup_runs(tmp_path, decisional=False)
    out = tmp_path / "r.md"
    hm.main(["report", "--runs", str(runs), "--labels", str(lp), "--out", str(out), "--B", "200"])
    t = out.read_text()
    assert "NON-DECISIONAL" in t and "default_on: false" in t


def _cfg(tmp_path, name, hybrid, sparse):
    p = tmp_path / name
    p.write_text(json.dumps({"hybrid": {"enabled": hybrid}, "sparse": {"enabled": sparse}}))
    return str(p)


def _rep(tmp_path, body):
    p = tmp_path / "rep.md"
    p.write_text("## Decision\n\n" + body + "\n")
    return str(p)


def test_check_decision_match(tmp_path):
    r = _rep(tmp_path, "default_on: true")
    assert hm.main(["check-decision", "--report", r, "--config", _cfg(tmp_path, "a.json", True, True)]) == 0


def test_check_decision_mismatch(tmp_path):
    r = _rep(tmp_path, "default_on: true")
    assert hm.main(["check-decision", "--report", r, "--config", _cfg(tmp_path, "a.json", False, True)]) != 0


def test_check_decision_second_tree_mismatch(tmp_path):
    r = _rep(tmp_path, "default_on: false")
    a, b = _cfg(tmp_path, "a.json", False, False), _cfg(tmp_path, "b.json", True, True)
    assert hm.main(["check-decision", "--report", r, "--config", a, "--config", b]) != 0


def test_check_decision_sparse_off(tmp_path):
    r = _rep(tmp_path, "default_on: true")
    assert hm.main(["check-decision", "--report", r, "--config", _cfg(tmp_path, "a.json", True, False)]) != 0


def test_check_decision_non_decisional(tmp_path):
    r = _rep(tmp_path, "NON-DECISIONAL\n\ndefault_on: false")
    assert hm.main(["check-decision", "--report", r, "--config", _cfg(tmp_path, "a.json", False, False)]) != 0


def test_render_report_avoids_plain_table_separator():
    """Plain |---|---|--- appears in corpus markdown tables and trips leakcheck."""
    s = hm.summarize_arm([], {})
    text = hm.render_report({"dense": {**s, "arm": "dense"}}, {"ndcg@10": (0.0, -0.1, 0.1)},
                            {"default_on": False, "reason": "r"}, {})
    assert "|---|---|" not in text
    assert "|:--|---:|" in text
