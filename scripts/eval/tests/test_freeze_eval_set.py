from __future__ import annotations

import copy
import json
import os
import sys
import unicodedata

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import freeze_eval_set as fz  # noqa: E402

STYLES = ["chunk_derived", "paraphrase", "colloquial", "multi_chunk"]


def mk_queries(n_ja=3, n_en=1):
    qs = []
    for i in range(n_ja):
        qs.append({"qid": f"j{i}", "lang": "ja", "style": STYLES[i % 4], "text": f"synthetic ja query {i}"})
    for i in range(n_en):
        qs.append({"qid": f"e{i}", "lang": "en", "style": STYLES[i % 4], "text": f"synthetic en query {i}"})
    return qs


def mk_labels(qs):
    return {q["qid"]: [{"chunk_key": f"k-{q['qid']}", "grade": 2}, {"chunk_key": "other", "grade": 0}] for q in qs}


MANIFEST = {"docs": [{"name": "d", "bytes": 1, "sha256": "x"}], "chunk_count": 2, "chunk_size": 1,
            "chunk_overlap": 0, "nfc": True, "workspace_slug": "w"}


def test_validate_queries_rejections():
    q = mk_queries()
    assert fz.validate_queries(q) == []
    bad = copy.deepcopy(q)
    bad[0]["extra"] = 1
    assert fz.validate_queries(bad)
    bad = copy.deepcopy(q)
    bad[0]["lang"] = "fr"
    assert fz.validate_queries(bad)
    bad = copy.deepcopy(q)
    bad[0]["text"] = "  "
    assert fz.validate_queries(bad)
    bad = copy.deepcopy(q)
    bad[1]["qid"] = bad[0]["qid"]
    assert fz.validate_queries(bad)


def test_strict_count():
    assert fz.validate_queries(mk_queries(3, 1), strict_count=True)  # too few
    ok = mk_queries(105, 20)
    assert fz.validate_queries(ok, strict_count=True) == []
    assert fz.validate_queries(mk_queries(60, 60)[:] + mk_queries(0, 0), strict_count=True)  # en count / share
    low_ja = [{"qid": f"a{i}", "lang": "en" if i < 26 else "ja", "style": "paraphrase", "text": "t"}
              for i in range(100)]
    assert any("ja share" in e for e in fz.validate_queries(low_ja, strict_count=True))


def test_validate_labels():
    qs = mk_queries()
    lab = mk_labels(qs)
    assert fz.validate_labels(lab, qs) == []
    for mutate in (
        lambda l: l["j0"].append({"chunk_key": "z", "grade": 4}),
        lambda l: l["j0"].append({"chunk_key": "z", "grade": 1.5}),
        lambda l: l["j0"].append({"chunk_key": "z", "grade": True}),
        lambda l: l["j0"].append({"chunk_key": 5, "grade": 1}),
        lambda l: l.update({"nope": [{"chunk_key": "a", "grade": 1}]}),
        lambda l: l.update({"j1": [{"chunk_key": "a", "grade": 0}]}),
    ):
        b = copy.deepcopy(lab)
        mutate(b)
        assert fz.validate_labels(b, qs), mutate


def test_chunk_key_nfc():
    composed = "ガ"
    decomposed = unicodedata.normalize("NFD", composed)
    assert composed != decomposed
    assert fz.chunk_key(composed, b"src", 0) == fz.chunk_key(decomposed, b"src", 0)
    assert fz.chunk_key("a", b"src", 0) != fz.chunk_key("a", b"src", 1)


def test_canonical_hash_order_independent():
    assert fz.canonical_hash({"a": 1, "b": [1, 2]}) == fz.canonical_hash({"b": [1, 2], "a": 1})
    assert fz.canonical_hash({"a": 1}) != fz.canonical_hash({"a": 2})


def test_freeze_refuses_outside_eval_data(tmp_path):
    qs = mk_queries()
    with pytest.raises(fz.FreezeError):
        fz.freeze(qs, mk_labels(qs), MANIFEST, str(tmp_path / "elsewhere"))


def test_freeze_writes_idempotent_and_counts(tmp_path):
    qs = mk_queries()
    out = str(tmp_path / "eval-data")
    d1 = fz.freeze(qs, mk_labels(qs), MANIFEST, out)
    d2 = fz.freeze(qs, mk_labels(qs), MANIFEST, out)
    assert d1 == d2
    meta = json.load(open(os.path.join(d1, "FREEZE.json")))
    assert meta["counts"] == {"queries": 4, "en": 1, "ja": 3, "labels": 8}
    assert meta["schema_version"] == 1 and len(meta["sha256"]) == 64
    for n in ("queries.json", "labels.json", "corpus_manifest.json"):
        assert os.path.exists(os.path.join(d1, n))
    assert os.path.basename(d1) == meta["sha256"][:12]


def test_verify_detects_tamper(tmp_path):
    qs = mk_queries()
    d = fz.freeze(qs, mk_labels(qs), MANIFEST, str(tmp_path / "eval-data"))
    assert fz.verify(d)[0] is True
    assert fz.main(["verify", d]) == 0
    p = os.path.join(d, "queries.json")
    data = json.load(open(p))
    data[0]["text"] = "tampered"
    json.dump(data, open(p, "w"))
    assert fz.verify(d)[0] is False
    assert fz.main(["verify", d]) != 0


def test_non_utf8_rejected(tmp_path):
    p = tmp_path / "q.json"
    p.write_bytes(b"[\xff\xfe]")
    with pytest.raises(fz.FreezeError):
        fz.load_json(str(p))


def test_merge_spotcheck_and_agreement():
    qs = mk_queries()
    lab = mk_labels(qs)
    spot = {"j0": [{"chunk_key": "k-j0", "grade": 3}, {"chunk_key": "other", "grade": 2}]}
    merged, agree = fz.merge_spotcheck(lab, spot, qs)
    g = {e["chunk_key"]: e["grade"] for e in merged["j0"]}
    assert g == {"k-j0": 3, "other": 2}  # user overrides
    assert agree["all"]["n"] == 2 and agree["all"]["exact"] == 0.0 and agree["all"]["within1"] == 0.5
    assert "lang:ja" in agree and "style:chunk_derived" in agree


def test_spotcheck_sample_deterministic_stratified():
    qs = [{"qid": f"q{i}", "lang": "en" if i % 5 == 0 else "ja", "style": STYLES[i % 4], "text": "t"}
          for i in range(100)]
    lab = mk_labels(qs)
    s1 = fz.spotcheck_sample(qs, lab)
    assert s1 == fz.spotcheck_sample(qs, lab)
    assert len(s1) == fz.SPOTCHECK_N and 25 <= len(s1) <= 30
    ids = {x["qid"] for x in s1}
    assert {q["lang"] for q in qs if q["qid"] in ids} == {"ja", "en"}
    assert {q["style"] for q in qs if q["qid"] in ids} == set(STYLES)


def test_leakcheck(tmp_path):
    ev = tmp_path / "eval-data"
    ev.mkdir()
    secret = "this is a long synthetic query text"
    (ev / "queries.json").write_text(json.dumps([{"qid": "a", "lang": "en", "style": "paraphrase", "text": secret}]))
    clean = tmp_path / "clean.md"
    clean.write_text("metrics only: nDCG 0.5")
    dirty = tmp_path / "dirty.md"
    dirty.write_text("report quoting: a long synthetic query text ok")
    assert fz.main(["leakcheck", str(clean), "--eval-dir", str(ev)]) == 0
    assert fz.main(["leakcheck", str(dirty), "--eval-dir", str(ev)]) == 1
