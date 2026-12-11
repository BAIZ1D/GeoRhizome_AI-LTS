"""Tests for the locked D12 vision gate checker (stdlib only)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "ci" / "vision"))
import check_vision_gate as g  # noqa: E402

GATES = g.load_gates()
WIN = "windows-2025"


def base(item="a", cer=0.5, runner=WIN, cls="picture_text"):
    return {"item": item, "cls": cls, "variant": "baseline", "runner": runner, "cer": cer}


def row(item="a", cer=0.2, variant="v1", runner=WIN, cls="picture_text", **kw):
    r = {"item": item, "cls": cls, "variant": variant, "runner": runner, "cer": cer, "out_ref_rate": 0.01,
         "encode_ms": 5000, "decode_ms": 20000, "rss_mb": 3000, "loop": False}
    r.update(kw)
    return r


def run(rows):
    return g.evaluate(rows, GATES)


def test_gate_numbers_locked():
    assert GATES["cer_reduction_min"] == 0.30
    assert GATES["out_of_ref_max"] == 0.05
    assert GATES["p95_seconds_max"] == 90
    assert GATES["peak_rss_gb_max"] == 4.0
    assert GATES["loop_flagged_max"] == 0
    assert GATES["native_text_regression"] == 0
    assert GATES["runner"] == "windows-2025" and GATES["locked"] is True


def test_all_pass():
    res = run([base(), row()])
    assert res["best"] == "v1" and res["variants"]["v1"]["pass"]


@pytest.mark.parametrize(
    "extra,gate",
    [
        ({"cer": 0.4}, "cer_reduction"),  # 20% reduction
        ({"out_ref_rate": 0.06}, "out_of_ref"),
        ({"decode_ms": 95000}, "p95_seconds"),
        ({"rss_mb": 4200}, "peak_rss_gb"),
        ({"loop": True}, "loops"),
    ],
)
def test_each_gate_fails(extra, gate):
    res = run([base(), row(**extra)])
    assert res["best"] is None
    assert res["variants"]["v1"]["gates"][gate] is False


def test_native_regression_fails():
    res = run([base(), row(), row(item="n", cls="native", cer=0.1, base_cer=0.0)])
    assert res["variants"]["v1"]["gates"]["native_regression"] is False
    assert res["best"] is None


def test_native_equal_passes():
    res = run([base(), row(), row(item="n", cls="native", cer=0.1, base_cer=0.1)])
    assert res["best"] == "v1"


def test_ubuntu_rows_never_gate():
    res = run([base(), base(runner="ubuntu-latest"), row(runner="ubuntu-latest")])
    assert res["variants"] == {}
    # a failing ubuntu row does not poison a passing windows variant
    res = run([base(), row(), row(runner="ubuntu-latest", cer=0.9, loop=True)])
    assert res["best"] == "v1"


def test_not_evaluated_variant_excluded():
    res = run([base(), row(), row(variant="v2"), {"item": "a", "variant": "v2", "runner": WIN, "not_evaluated": True}])
    assert res["best"] == "v1"
    assert res["variants"]["v2"]["fully_evaluated"] is False


def test_missing_item_not_fully_evaluated():
    res = run([base("a"), base("b"), row("a")])
    assert res["best"] is None


def test_tamper_detected(tmp_path):
    p = tmp_path / "gates.json"
    d = json.loads((g.GATES_PATH).read_text())
    d["p95_seconds_max"] = 900
    p.write_text(json.dumps(d))
    with pytest.raises(SystemExit):
        g.load_gates(p)


def test_cli_exit_codes(tmp_path):
    m = tmp_path / "m.jsonl"
    m.write_text("\n".join(json.dumps(r) for r in [base(), row()]))
    assert g.main(["--metrics", str(m)]) == 0
    m.write_text("\n".join(json.dumps(r) for r in [base(), row(loop=True)]))
    assert g.main(["--metrics", str(m)]) == 1


def test_crlf_checkout_still_verifies(tmp_path):
    p = tmp_path / "gates.json"
    p.write_bytes(g.GATES_PATH.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
    assert g.load_gates(p)["locked"] is True


def test_unmeasured_rss_fails():
    res = run([base(), row(rss_mb=0)])
    assert res["variants"]["v1"]["gates"]["peak_rss_gb"] is False


def test_scanned_and_flowchart_informational_not_gated():
    slow_tile = row(item="s#t0", cls="scanned_tile", decode_ms=400000, rss_mb=9000, loop=True)
    scanned = row(item="s", cls="scanned", cer=0.9)
    flow = row(item="f", cls="flowchart", decode_ms=300000)
    res = run([base(), row(), slow_tile, scanned, flow])
    assert res["best"] == "v1"


def test_gated_scope_is_pictures():
    assert GATES["gated_classes"] == ["picture_text"]
