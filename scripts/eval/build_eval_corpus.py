"""Eval corpus helper (plan 15-05). Writes only under an eval-data dir; counts-only output.

  manifest --docs A.md [B.md ...] --chunks eval-data/chunks.json --out eval-data/corpus_manifest.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from typing import Any, Dict, List, Optional

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
DEFAULT_SLUG = "eval-hybrid-15"
TARGET_MIN_CHUNKS = 300
ORDINAL_RULE = "per-source order by chunkIndex (else first appearance); key=sha256(NFC text):sha256(source bytes):ordinal"


def in_eval_data(path: str) -> bool:
    return "eval-data" in os.path.normpath(os.path.abspath(path)).split(os.sep)


def _require_eval_data(path: str) -> None:
    if not in_eval_data(path):
        raise SystemExit(f"refusing path outside an eval-data directory: {path}")


def doc_record(path: str) -> Dict[str, Any]:
    with open(path, "rb") as f:
        data = f.read()
    return {"name": os.path.basename(path), "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def build_manifest(docs: List[str], chunk_count: int, slug: str = DEFAULT_SLUG,
                   config_path: Optional[str] = None) -> Dict[str, Any]:
    with open(config_path or os.path.join(ROOT, "config", "app_config.json"), encoding="utf-8") as f:
        ts = json.load(f)["text_splitter"]
    m: Dict[str, Any] = {
        "docs": [doc_record(d) for d in docs],
        "chunk_count": chunk_count,
        "chunk_size": ts["chunk_size"],
        "chunk_overlap": ts["chunk_overlap"],
        "nfc": True,
        "workspace_slug": slug,
        "ordinal_rule": ORDINAL_RULE,
    }
    if chunk_count < TARGET_MIN_CHUNKS:
        m["chunk_count_below_target"] = True
    return m


def make_slice(src: str, out: str, target_bytes: int) -> Dict[str, Any]:
    """Deterministic prefix slice of src, cut before the first '# ' heading at/after target_bytes."""
    _require_eval_data(out)
    with open(src, "rb") as f:
        data = f.read()
    off, cut = 0, len(data)
    for ln in data.split(b"\n"):
        if off >= target_bytes and ln.startswith(b"# "):
            cut = off
            break
        off += len(ln) + 1
    part = data[:cut]
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with open(out, "wb") as f:
        f.write(part)
    return {"source_path": src, "source_sha256": hashlib.sha256(data).hexdigest(),
            "byte_range": [0, cut], "slice_bytes": len(part),
            "slice_sha256": hashlib.sha256(part).hexdigest(), "slice_file": os.path.basename(out)}


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("manifest")
    m.add_argument("--docs", nargs="+", required=True)
    m.add_argument("--chunks", required=True)
    m.add_argument("--out", required=True)
    m.add_argument("--slug", default=DEFAULT_SLUG)
    sl = sub.add_parser("slice")
    sl.add_argument("--src", required=True)
    sl.add_argument("--out", required=True)
    sl.add_argument("--target-bytes", type=int, default=850000)
    m.add_argument("--slice-meta", default=None)
    a = p.parse_args(argv)
    if a.cmd == "slice":
        meta = make_slice(a.src, a.out, a.target_bytes)
        with open(a.out + ".meta.json", "w", encoding="utf-8") as f:
            json.dump(meta, f, indent=2)
        print(f"slice_bytes={meta['slice_bytes']}")
        return 0
    _require_eval_data(a.out)
    _require_eval_data(a.chunks)
    with open(a.chunks, encoding="utf-8") as f:
        chunks = json.load(f)
    if not all(v.get("has_sparse") for v in chunks.values()):
        raise SystemExit("chunks without sparse values present")
    man = build_manifest(a.docs, len(chunks), a.slug)
    if a.slice_meta:
        with open(a.slice_meta, encoding="utf-8") as f:
            man["slice"] = json.load(f)
        man["corpus_deviation"] = "D-03 full doc replaced by deterministic prefix slice (user decision, 8 GB memory)"
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(man, f, ensure_ascii=False, indent=2)
    print(f"chunk_count={man['chunk_count']} docs={len(man['docs'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
