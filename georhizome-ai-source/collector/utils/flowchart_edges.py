"""Recover directed edges of vector flowcharts from PDF drawing geometry.

No model involved. Boxes (closed paths) carry the native node text; stroked
polylines are connectors; a short V of two strokes (or two short curves, or a
small filled polygon) at one end of a connector is its arrowhead. Edges are
returned as ``(src_text, dst_text)`` pairs (``extract_labeled_edges`` adds the
connector label, e.g. 該当する, taken from native text near the connector) and are purely additive: the page's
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
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

FALLBACKS: Dict[str, float] = {
    "snap_tolerance_pt": 3.0,  # connector end -> box border distance
    "max_drawings": 5000,  # T-21-18: above this the page is skipped
    "arrowhead_max_pt": 12.0,  # longest limb / extent of an arrowhead
    "min_box_pt": 12.0,  # smallest box side considered a node
}

LABEL_FALLBACKS: Dict[str, Any] = {
    "enabled": True,
    "max_chars": 12,  # longer native text is a caption / body, not an edge label
    "max_dist_pt": 15.0,  # label bbox -> connector polyline (p14: labels 3-5 pt, stray headings >= 30 pt)
    "crop_margin_pt": 24.0,  # VLM fallback crop (22-07)
    "vlm_fallback": True,
    "vlm_max_calls_per_page": 3,
}
CLUSTER_PAD_PT = 10.0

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


def load_label_config() -> Dict[str, Any]:
    """``vision.flowchart_edges.labels`` with documented fallbacks."""
    cfg = dict(LABEL_FALLBACKS)
    path = os.path.abspath(
        os.path.join(os.path.dirname(__file__), "..", "..", "..", "config", "app_config.json")
    )
    try:
        with open(path, "r", encoding="utf-8") as fh:
            section = json.load(fh).get("vision", {}).get("flowchart_edges", {}).get("labels", {})
        for k, default in LABEL_FALLBACKS.items():
            v = section.get(k)
            if isinstance(default, bool):
                if isinstance(v, bool):
                    cfg[k] = v
            elif isinstance(v, (int, float)) and not isinstance(v, bool):
                cfg[k] = v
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
    out: List[Tuple[str, str]] = []
    for a, b, _ in extract_labeled_edges(page, nodes, snap_tolerance_pt, labels=False):
        if (a, b) not in out:
            out.append((a, b))
    return out


def _seg_rect_dist(a: Pt, b: Pt, rect: Tuple[float, float, float, float]) -> float:
    """Distance from segment ab to an axis-aligned rect (0 when they touch)."""
    x0, y0, x1, y1 = rect
    # Liang-Barsky clip: segment intersects rect -> 0
    t0, t1 = 0.0, 1.0
    dx, dy = b[0] - a[0], b[1] - a[1]
    for p, q in ((-dx, a[0] - x0), (dx, x1 - a[0]), (-dy, a[1] - y0), (dy, y1 - a[1])):
        if p == 0:
            if q < 0:
                break
        else:
            r = q / p
            if p < 0:
                t0 = max(t0, r)
            else:
                t1 = min(t1, r)
            if t0 > t1:
                break
    else:
        return 0.0
    best = min(_border_dist(a, rect), _border_dist(b, rect))
    for c in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)):
        l2 = dx * dx + dy * dy
        t = 0.0 if l2 == 0 else max(0.0, min(1.0, ((c[0] - a[0]) * dx + (c[1] - a[1]) * dy) / l2))
        best = min(best, _d(c, (a[0] + t * dx, a[1] + t * dy)))
    return best


def _label_candidates(page: Any, nodes: Sequence[Node], lcfg: Dict[str, Any]):
    """Short native text blocks inside the figure but outside every node box:
    [(text, (x0,y0,x1,y1))]. Page numbers / captions sit outside the drawing cluster."""
    try:
        clusters = [(r.x0, r.y0, r.x1, r.y1) for r in page.cluster_drawings()]
    except Exception:
        clusters = []
    out = []
    for b in page.get_text("blocks"):
        if len(b) > 6 and b[6] != 0:
            continue
        t = _norm("".join(str(b[4]).split()))
        if not t or len(t) > int(lcfg["max_chars"]):
            continue
        cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
        if any(x0 <= cx <= x1 and y0 <= cy <= y1 for (x0, y0, x1, y1), _ in nodes):
            continue
        if not any(
            x0 - CLUSTER_PAD_PT <= cx <= x1 + CLUSTER_PAD_PT and y0 - CLUSTER_PAD_PT <= cy <= y1 + CLUSTER_PAD_PT
            for x0, y0, x1, y1 in clusters
        ):
            continue
        out.append((t, (b[0], b[1], b[2], b[3])))
    return out


def extract_labeled_edges(
    page: Any,
    nodes: Optional[Sequence[Node]] = None,
    snap_tolerance_pt: Optional[float] = None,
    labels: Optional[bool] = None,
    label_reader: Optional[Callable[[Tuple[float, float, float, float]], Optional[str]]] = None,
) -> List[Tuple[str, str, Optional[str]]]:
    """Directed (src_text, dst_text, label|None) triples. A label is native text near
    a connector (one label per connector, one connector per label); a connector's
    label applies to every edge it produces. Deduplicated on (src, dst, label).

    ``label_reader(rect)`` (optional, e.g. a VLM closure supplied by the pipeline; this module
    stays model-free) is asked for the text inside a small crop (``crop_margin_pt``) around the
    midpoint of every *decision* connector (its source has >= 2 outgoing connectors) that still
    has no geometry label, at most ``vlm_max_calls_per_page`` times per call. Errors, empty or
    over-long answers leave the edge unlabeled."""
    try:
        cfg = load_edge_config()
        lcfg = load_label_config()
        use_labels = bool(lcfg["enabled"]) if labels is None else bool(labels)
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

        # one record per connector: (polylines incl. chain, [(src, dst)])
        conns: List[Tuple[List[List[Pt]], List[Tuple[str, str]]]] = []
        for idx, ln in enumerate(lines):
            a, b = ln[0], ln[-1]
            ha, hb = head_at(a), head_at(b)
            if (ha > 0) == (hb > 0):
                continue  # none or both: direction ambiguous
            tail, tip = (b, a) if ha else (a, b)
            dst = _snap(tip, node_list, tol)
            if dst is None:
                continue
            chain: List[int] = []
            pairs: List[Tuple[str, str]] = []
            for src in _sources(tail, idx, lines, node_list, tol, heads, head_at, chain):
                if src != dst:
                    pair = (node_list[src][1], node_list[dst][1])
                    if pair[0] and pair[1]:
                        pairs.append(pair)
            if pairs:
                conns.append(([ln] + [lines[j] for j in chain], pairs))

        assigned: Dict[int, str] = {}
        if use_labels and conns:
            cands = _label_candidates(page, node_list, lcfg)
            maxd = float(lcfg["max_dist_pt"])
            scored = []
            for li, (_, rect) in enumerate(cands):
                for ci, (polys, _) in enumerate(conns):
                    d = min(_seg_rect_dist(pl[k], pl[k + 1], rect) for pl in polys for k in range(len(pl) - 1))
                    if d <= maxd:
                        scored.append((d, li, ci))
            used_l, used_c = set(), set()
            for d, li, ci in sorted(scored):  # greedy one-to-one, nearest first
                if li not in used_l and ci not in used_c:
                    used_l.add(li)
                    used_c.add(ci)
                    assigned[ci] = cands[li][0]

        if use_labels and label_reader is not None and bool(lcfg["vlm_fallback"]):
            out_deg: Dict[str, int] = {}
            for _, pairs in conns:
                for src in {a for a, _ in pairs}:
                    out_deg[src] = out_deg.get(src, 0) + 1
            budget = int(lcfg["vlm_max_calls_per_page"])
            margin = float(lcfg["crop_margin_pt"])
            for ci, (polys, pairs) in enumerate(conns):
                if budget <= 0:
                    break
                if ci in assigned or not any(out_deg.get(a, 0) >= 2 for a, _ in pairs):
                    continue
                mx, my = _polyline_mid(polys[0])
                budget -= 1
                try:
                    got = label_reader((mx - margin, my - margin, mx + margin, my + margin))
                except Exception:
                    got = None
                got = _norm("".join(str(got).split())) if got else ""
                if got and len(got) <= int(lcfg["max_chars"]):
                    assigned[ci] = got

        edges: List[Tuple[str, str, Optional[str]]] = []
        for ci, (_, pairs) in enumerate(conns):
            for a, b in pairs:
                e = (a, b, assigned.get(ci))
                if e not in edges:
                    edges.append(e)
        return edges
    except Exception:
        return []


def _polyline_mid(pl: Sequence[Pt]) -> Pt:
    """Point at half the arc length of a polyline."""
    total = sum(_d(pl[k], pl[k + 1]) for k in range(len(pl) - 1))
    half = total / 2.0
    for k in range(len(pl) - 1):
        seg = _d(pl[k], pl[k + 1])
        if seg >= half and seg > 0:
            t = half / seg
            return (pl[k][0] + t * (pl[k + 1][0] - pl[k][0]), pl[k][1] + t * (pl[k + 1][1] - pl[k][1]))
        half -= seg
    return pl[0]


def _sources(tail: Pt, own: int, lines, nodes, tol: float, heads, head_at, chain: Optional[List[int]] = None) -> List[int]:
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
                    if chain is not None:
                        chain.append(j)
                    nxt.append(ln[-1])
                elif _d(pt, ln[-1]) <= tol and not head_at(ln[0]) and not head_at(ln[-1]):
                    seen.add(j)
                    if chain is not None:
                        chain.append(j)
                    nxt.append(ln[0])
        if not nxt:
            break
        frontier = nxt
    return found
