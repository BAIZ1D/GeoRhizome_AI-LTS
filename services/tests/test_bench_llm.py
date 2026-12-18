"""Bake-off result shaping/aggregation with fake timings (no model, stdlib)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "ci" / "bakeoff"))
import bench_llm as b  # noqa: E402


def test_shape_ok_and_failed():
    ok = b.shape_result(cand_id="m", runtime="0.3.19", mode="gguf", load_ok=True, error_class=None,
                        peak_rss_bytes=3 * 1024 ** 3, prefill_tokens=8000, prefill_s=100.0,
                        decode_tokens=127, decode_s=25.4)
    assert ok["rss_gb"] == 3.0 and ok["prefill_tps"] == 80.0 and ok["decode_tps"] == 5.0
    bad = b.shape_result(cand_id="m", runtime="0.3.19", mode="gguf", load_ok=False, error_class="ValueError",
                         peak_rss_bytes=999, prefill_tokens=1, prefill_s=1.0, decode_tokens=1, decode_s=1.0)
    assert bad["load_ok"] is False and bad["error_class"] == "ValueError" and bad["rss_gb"] == 0.0
    assert set(ok) == set(bad)


def test_tok_per_s_zero_guard():
    assert b.tok_per_s(10, 0) == 0.0 and b.tok_per_s(0, 5) == 0.0


def test_p95_and_rate():
    assert b.p95([]) == 0.0 and b.p95(list(range(1, 101))) == 95
    assert b.rate(3, 4) == 0.75 and b.rate(0, 0) is None


def test_filler_is_synthetic_and_sized():
    f = b.synthetic_filler(100)
    assert len(f) == 100 and "道路" in f


def test_aggregate_and_table(tmp_path):
    leg = tmp_path / "leg1"
    leg.mkdir()
    (leg / "bench.json").write_text(json.dumps({"id": "m1", "runtime": "0.3.38", "load_ok": True, "rss_gb": 3.1,
                                                "prefill_tps": 50.0, "decode_tps": 4.0}))
    (leg / "summary.json").write_text(json.dumps({"n": 24, "correct_rate": 0.75, "hallucinations": 1,
                                                  "reasoning_n": 3, "reasoning_ok": 2,
                                                  "long_ctx_n": 12, "long_ctx_ok": 9}))
    (leg / "qa-metrics.jsonl").write_text("\n".join(json.dumps({"total_ms": ms}) for ms in (1000, 2000, 30000)))
    dead = tmp_path / "leg2"
    dead.mkdir()
    (dead / "bench.json").write_text(json.dumps({"id": "m2", "runtime": "0.3.38", "load_ok": False}))
    rows = b.aggregate(tmp_path)
    assert rows[0]["qa_correct_rate"] == 0.75 and rows[0]["reasoning_rate"] == 0.6667
    assert rows[0]["long_ctx_rate"] == 0.75 and rows[0]["p95_answer_s"] == 30.0
    assert rows[1]["load_ok"] is False and rows[1]["qa_correct_rate"] is None
    t = b.render_table(rows)
    assert "qa_correct_rate" in t and t.count("\n") == 4
