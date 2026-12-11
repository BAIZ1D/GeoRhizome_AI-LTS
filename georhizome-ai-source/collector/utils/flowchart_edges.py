"""Recover directed edges of vector flowcharts from PDF drawing geometry.

No model involved. Boxes (closed paths) carry the native node text; stroked
polylines are connectors; a short V of two strokes (or two short curves, or a
small filled polygon) at one end of a connector is its arrowhead. Edges are
returned as ``(src_text, dst_text)`` pairs and are purely additive: the page's
native text is never touched. Precision over recall: a connector without
exactly one resolvable arrowhead yields no edge.

Parameters come from ``config/app_config.json`` -> ``vision.flowchart_edges``
(``snap_tolerance_pt``, ``max_drawings``, ``arrowhead_max_pt``,
``min_box_pt``); documented fallbacks apply when the key is absent.
"""
from __future__ import annotations

import json
import math
import os
import unicodedata
from typing import Any, Dict, List, Optional, Sequence, Tuple

FALLBACKS: Dict[str, float] = {
    "snap_tolerance_pt": 3.0,  # connector end -> box border distance
    "max_drawings": 5000,  # T-21-18: above this the page is skipped
    "arrowhead_max_pt": 12.0,  # longest limb / extent of an arrowhead
    "min_box_pt": 12.0,  # smallest box side considered a node
}

Pt = Tuple[float, float]
Node = Tuple[Tuple[float, float, float, float], str]


def load_edge_config() -> Dict[str, float]:
    cfg = dict(FALLBACKS)
    path = os.path.abspath(
        os.path.join(os.path.dirname(__file__), "..", "..", "..", "config", "app_config.json")
    )
    try:
        with open(path, "r", encoding="utf-8") as fh:
            section = json.load(fh).get("vision", {}).get("flowchart_edges", {})
        for k in cfg:
            if isinstance(section.get(k), (int, float)):
                cfg[k] = section[k]
    except Exception:
        pass
    return cfg


def _norm(text: str) -> str:
    return unicodedata.normalize("NFKC", text or "").strip()


def _d(a: Pt, b: Pt) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _p(pt: Any) -> Pt:
    return (float(pt.x), float(pt.y))


def _classify(drawings: Sequence[dict], cfg: Dict[str, float]):
    """-> boxes [(x0,y0,x1,y1)], polylines [[Pt..]], heads [(Pt, reach)]."""
    boxes: List[Tuple[float, float, float, float]] = []
    lines: List[List[Pt]] = []
    heads: List[Tuple[Pt, float]] = []
    hmax, bmin = cfg["arrowhead_max_pt"], cfg["min_box_pt"]
    for dr in drawings:
        items = dr.get("items") or []
        kinds = [it[0] for it in items]
        if not items or any(k not in ("l", "c", "re") for k in kinds):
            continue
        r = dr["rect"]
        if kinds == ["re"]:
            rc = items[0][1]
            if rc.width >= bmin and rc.height >= bmin:
                boxes.append((rc.x0, rc.y0, rc.x1, rc.y1))
            continue
        starts = [_p(it[1]) for it in items]
        ends = [_p(it[-1]) for it in items]
        chained = all(_d(ends[i], starts[i + 1]) < 0.5 for i in range(len(items) - 1))
        closed = chained and _d(ends[-1], starts[0]) < 0.5
        small = max(r.width, r.height) <= hmax
        if len(items) == 2 and chained and not closed and small:
            heads.append((ends[0], 0.0))  # V / two chords: tip is the shared vertex
        elif closed and len(items) >= 3 and small and dr.get("fill") is not None:
            heads.append((((r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2), hmax / 2))
        elif closed and len(items) >= 4 and r.width >= bmin and r.height >= bmin:
            boxes.append((r.x0, r.y0, r.x1, r.y1))
        elif chained and not closed and all(k == "l" for k in kinds):
            lines.append([starts[0]] + ends)
    return boxes, lines, heads


def _text_nodes(
    page: Any, boxes: Sequence[Tuple[float, float, float, float]], heading: bool = False
) -> List[Node]:
    """Attach each text block to the smallest box containing its centre.

    ``heading=True`` labels a node with its topmost text block only (the box heading)
    instead of all the box text."""
    texts: Dict[int, List[Tuple[float, float, str]]] = {}
    for b in page.get_text("blocks"):
        if len(b) > 6 and b[6] != 0:
            continue
        cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
        best, best_area = None, None
        for i, (x0, y0, x1, y1) in enumerate(boxes):
            if x0 <= cx <= x1 and y0 <= cy <= y1:
                area = (x1 - x0) * (y1 - y0)
                if best_area is None or area < best_area:
                    best, best_area = i, area
        t = "".join(str(b[4]).split())
        if best is not None and t:
            texts.setdefault(best, []).append((b[1], b[0], t))
    if heading:
        return [(boxes[i], _norm(sorted(v)[0][2])) for i, v in texts.items()]
    return [(boxes[i], _norm("".join(t for _, _, t in sorted(v)))) for i, v in texts.items()]


def find_nodes(page: Any, cfg: Optional[Dict[str, float]] = None, heading: bool = False) -> List[Node]:
    cfg = cfg or load_edge_config()
    boxes, _, _ = _classify(page.get_drawings(), cfg)
    return _text_nodes(page, boxes, heading)


def _border_dist(pt: Pt, box: Tuple[float, float, float, float]) -> float:
    x0, y0, x1, y1 = box
    dx = max(x0 - pt[0], 0.0, pt[0] - x1)
    dy = max(y0 - pt[1], 0.0, pt[1] - y1)
    if dx or dy:
        return math.hypot(dx, dy)
    return min(pt[0] - x0, x1 - pt[0], pt[1] - y0, y1 - pt[1])


def _snap(pt: Pt, nodes: Sequence[Node], tol: float) -> Optional[int]:
    best, key = None, None
    for i, (box, _) in enumerate(nodes):
        dist = _border_dist(pt, box)
        if dist <= tol:
            k = (round(dist, 3), (box[2] - box[0]) * (box[3] - box[1]))
            if key is None or k < key:
                best, key = i, k
    return best


def extract_edges(
    page: Any,
    nodes: Optional[Sequence[Node]] = None,
    snap_tolerance_pt: Optional[float] = None,
) -> List[Tuple[str, str]]:
    """Directed (src_text, dst_text) pairs for the page's vector flowchart."""
    try:
        cfg = load_edge_config()
        tol = float(snap_tolerance_pt if snap_tolerance_pt is not None else cfg["snap_tolerance_pt"])
        drawings = page.get_drawings()
        if not drawings or len(drawings) > cfg["max_drawings"]:
            return []
        boxes, lines, heads = _classify(drawings, cfg)
        node_list = list(nodes) if nodes is not None else _text_nodes(page, boxes)
        if len(node_list) < 2 or not lines or not heads:
            return []

        def head_at(pt: Pt) -> int:
            return sum(1 for hp, reach in heads if _d(pt, hp) <= tol + reach)

        edges: List[Tuple[str, str]] = []
        for idx, ln in enumerate(lines):
            a, b = ln[0], ln[-1]
            ha, hb = head_at(a), head_at(b)
            if (ha > 0) == (hb > 0):
                continue  # none or both: direction ambiguous
            tail, tip = (b, a) if ha else (a, b)
            dst = _snap(tip, node_list, tol)
            if dst is None:
                continue
            for src in _sources(tail, idx, lines, node_list, tol, heads, head_at):
                if src != dst:
                    pair = (node_list[src][1], node_list[dst][1])
                    if pair[0] and pair[1] and pair not in edges:
                        edges.append(pair)
        return edges
    except Exception:
        return []


def _sources(tail: Pt, own: int, lines, nodes, tol: float, heads, head_at) -> List[int]:
    """Nodes feeding a connector tail, following headless connectors that join it
    at a junction (fan-in)."""
    found: List[int] = []
    seen = {own}
    frontier = [tail]
    for _ in range(4):
        nxt: List[Pt] = []
        for pt in frontier:
            n = _snap(pt, nodes, tol)
            if n is not None:
                if n not in found:
                    found.append(n)
                continue
            for j, ln in enumerate(lines):
                if j in seen:
                    continue
                if _d(pt, ln[0]) <= tol and not head_at(ln[0]) and not head_at(ln[-1]):
                    seen.add(j)
                    nxt.append(ln[-1])
                elif _d(pt, ln[-1]) <= tol and not head_at(ln[0]) and not head_at(ln[-1]):
                    seen.add(j)
                    nxt.append(ln[0])
        if not nxt:
            break
        frontier = nxt
    return found
