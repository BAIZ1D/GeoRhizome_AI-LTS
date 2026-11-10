from __future__ import annotations

import json
import os
import re
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import label_batches as lb  # noqa: E402

SENT_Q = "SENTINELQUERYTEXT"
SENT_C = "SENTINELCHUNKTEXT"


def _fixture(nq=4, per=3, lang_en=0):
    queries = [{"qid": f"q{i:03d}", "lang": "en" if i < lang_en else "ja", "style": "s",
                "text": f"{SENT_Q} {i}"} for i in range(nq)]
    chunks = {f"k{i}:{j}": {"text": f"{SENT_C} " + "あ" * 400, "lancedb_id": f"u{i}{j}"}
              for i in range(nq) for j in range(per + 1)}
    pool = {q["qid"]: [f"k{i}:{j}" for j in range(per)] for i, q in enumerate(queries)}
    sources = {q["qid"]: [f"k{i}:{per}"] for i, q in enumerate(queries)}
    return queries, chunks, pool, sources


def _ev(tmp_path):
    ev = tmp_path / "eval-data"
    ev.mkdir()
    return ev


def test_constants_match_driver():
    assert lb.EXCERPT_CHARS == 300 and lb.POOL_DEPTH == 10 and lb.MAX_QUERIES_PER_BATCH == 3
    drv = open(os.path.join(os.path.dirname(HERE), "hybrid_eval_driver.js"), encoding="utf-8").read()
    m = re.search(r"const POOL_DEPTH = (\d+);", drv)
    assert m and int(m.group(1)) == lb.POOL_DEPTH


def test_excerpt_nfc_300():
    assert len(lb.excerpt("x" * 999)) == 300
    assert lb.excerpt("ガ") == "ガ"


def test_split_max_three_queries_and_source_included():
    q, c, p, s = _fixture(nq=7)
    bs = lb.split(p, c, s, q)
    assert all(1 <= len(b["queries"]) <= 3 for b in bs)
    assert sum(len(b["queries"]) for b in bs) == 7
    for b in bs:
        for item in b["queries"]:
            keys = {x["chunk_key"] for x in item["chunks"]}
            assert s[item["qid"]][0] in keys
            assert all(len(x["excerpt"]) <= 300 for x in item["chunks"])


def test_split_budget_and_solo_oversize():
    q, c, p, s = _fixture(nq=4)
    bs = lb.split(p, c, s, q, token_budget=500)
    for b in bs:
        assert b["est_tokens"] <= 500 or len(b["queries"]) == 1
    assert any(len(b["queries"]) == 1 and b["est_tokens"] > 500 for b in bs)


def test_split_missing_chunk_fails():
    q, c, p, s = _fixture(nq=1)
    p["q000"].append("nope")
    with pytest.raises(lb.LabelError):
        lb.split(p, c, s, q)


def _labels_for(b, grade=1):
    return {item["qid"]: [{"chunk_key": x["chunk_key"], "grade": grade} for x in item["chunks"]]
            for item in b["queries"]}


def test_merge_missing_key_fails_naming_batch():
    q, c, p, s = _fixture(nq=3)
    bs = lb.split(p, c, s, q)
    lab = _labels_for(bs[0])
    lab["q000"].pop()
    with pytest.raises(lb.LabelError, match=bs[0]["batch"]):
        lb.check_labels(bs[0], lab)


def test_merge_extra_key_fails():
    q, c, p, s = _fixture(nq=3)
    bs = lb.split(p, c, s, q)
    lab = _labels_for(bs[0])
    lab["q000"].append({"chunk_key": "extra", "grade": 0})
    with pytest.raises(lb.LabelError, match="001"):
        lb.check_labels(bs[0], lab)


def test_merge_drops_no_relevant_and_keeps_wording(monkeypatch):
    monkeypatch.setattr(lb, "MIN_PRUNED", 3)
    monkeypatch.setattr(lb, "EN_RANGE", (0, 5))
    q, c, p, s = _fixture(nq=4)
    bs = lb.split(p, c, s, q)
    lf = {b["batch"]: _labels_for(b) for b in bs}
    for b in bs:
        if "q002" in lf[b["batch"]]:
            lf[b["batch"]]["q002"] = [dict(e, grade=0) for e in lf[b["batch"]]["q002"]]
    r = lb.merge(bs, lf, q)
    assert r["dropped"] == ["q002"]
    assert [x["qid"] for x in r["pruned"]] == ["q000", "q001", "q003"]
    assert r["pruned"][0] == q[0]


def test_merge_fails_below_min_and_en_range():
    q, c, p, s = _fixture(nq=4)
    bs = lb.split(p, c, s, q)
    lf = {b["batch"]: _labels_for(b) for b in bs}
    with pytest.raises(lb.LabelError, match="pruned count"):
        lb.merge(bs, lf, q)


def test_coverage_depth10_and_assert():
    labels = {"q1": [{"chunk_key": k, "grade": g} for k, g in zip("abcd", [0, 1, 2, 3])]}
    pba = {"dense": {"q1": ["a", "b"]}, "sparse": {"q1": ["c", "d"]}}
    cov = lb.coverage(pba, labels)
    assert cov["arms"]["dense"]["10"] == 1.0 and "30" in cov["arms"]["dense"]
    assert cov["grade_histogram"] == {"0": 1, "1": 1, "2": 1, "3": 1}
    with pytest.raises(lb.LabelError):
        lb.coverage({"dense": {"q1": ["a", "zz"]}}, labels)


def test_path_guard(tmp_path):
    assert lb.main(["status", "--eval-dir", str(tmp_path)]) == 1


def test_cli_no_text_on_stdout(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(lb, "MIN_PRUNED", 1)
    monkeypatch.setattr(lb, "EN_RANGE", (0, 5))
    ev = _ev(tmp_path)
    q, c, p, s = _fixture(nq=4)
    for n, o in (("queries.draft.json", q), ("chunks.json", c), ("pool.json", p), ("query_sources.json", s),
                 ("pool_by_arm.json", {"dense": p})):
        (ev / n).write_text(json.dumps(o, ensure_ascii=False), encoding="utf-8")
    assert lb.main(["split", "--eval-dir", str(ev)]) == 0
    assert lb.main(["status", "--eval-dir", str(ev)]) == 0
    for f in sorted((ev / "label_batches").glob("batch-*.json")):
        b = json.loads(f.read_text(encoding="utf-8"))
        (ev / "label_batches" / f"labels-{b['batch']}.json").write_text(json.dumps(_labels_for(b, 2)))
    assert lb.main(["status", "--eval-dir", str(ev)]) == 0
    assert lb.main(["merge", "--eval-dir", str(ev)]) == 0
    assert lb.main(["coverage", "--eval-dir", str(ev)]) == 0
    out = capsys.readouterr()
    assert SENT_Q not in out.out + out.err and SENT_C not in out.out + out.err
    assert '"pending": 0' in out.out
