#!/usr/bin/env python3
"""D6 gate: correct_rate >= 0.80 AND hallucinations == 0. Gates file is hash-locked (T-22-14).

Usage: check_qa_gate.py --summary summary.json [--gates qa_gates.json]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

HERE = Path(__file__).resolve().parent
GATES_PATH = HERE / "qa_gates.json"
GATES_SHA256 = "50b6e144d14cfaee7af1dcd09f071b004cacfc4710538ad0b7d5b771a7916f5b"


def load_gates(path: Path = GATES_PATH, expected: str = GATES_SHA256) -> Dict[str, Any]:
    raw = Path(path).read_bytes().replace(b"\r\n", b"\n")
    got = hashlib.sha256(raw).hexdigest()
    if got != expected:
        raise SystemExit(f"qa_gates.json tampered (D6 locked): sha256 {got} != {expected}")
    return json.loads(raw)


def evaluate(summary: Dict[str, Any], gates: Dict[str, Any]) -> Dict[str, Any]:
    g = {
        "correct_rate": summary.get("n", 0) > 0 and summary["correct_rate"] >= gates["min_correct_rate"],
        "hallucinations": summary.get("hallucinations", 1) <= gates["max_hallucinations"],
    }
    return {"gates": g, "pass": all(g.values())}


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--summary", required=True)
    ap.add_argument("--gates", default=str(GATES_PATH))
    a = ap.parse_args(argv)
    gates = load_gates(Path(a.gates))
    s = json.loads(Path(a.summary).read_text(encoding="utf-8"))
    res = evaluate(s, gates)
    print(f"correct_rate={s.get('correct_rate', 0):.3f} (>= {gates['min_correct_rate']}) "
          f"hallucinations={s.get('hallucinations')} (<= {gates['max_hallucinations']}) PASS={res['pass']}")
    if not res["pass"]:
        print("FAIL: " + ", ".join(k for k, ok in res["gates"].items() if not ok))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
