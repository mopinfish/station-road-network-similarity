"""Park-path cut, street count, re-reach and remeasurement for the 800 m walk park conditions.

Stage order (one station):
  1. ``walk_park_rules.decide`` (unchanged) decides removed intervals per parent and condition.
  2. ``build_reduced`` cuts parents into pieces (port of the adopted cut rule): cut points are
     artificial nodes with negative ids; a real node that drops to degree 2 stays a real node;
     nothing is re-simplified.
  3. ``street_counts`` recounts street_count with OSMnx 2.0.1 ``count_streets_per_node`` on the
     buffered parent model after the cut: one undirected edge per intact parent or remaining
     piece, so a remaining stub still counts at its real node and a wholly removed route no
     longer counts. With an empty removal it must equal the official attribute.
  4. ``reach_graph`` + ``reach``: the official ``truncate_graph_dist`` is called again on the cut
     directed graph from the SAME origin node with the same distance (node-wise cutoff on the
     OSMnx great-circle ``length``). A piece's ``length`` sums, over the raw OSM node pairs it
     overlaps, each pair's own great-circle length times the cut fraction of that pair in
     projected position (a wholly covered pair contributes its own length exactly). An edge or
     piece is kept only when both ends are within the cutoff (induced subgraph); no continuous
     partial reach, no nearest_nodes, no largest-component step.
  5. ``measured_graph`` + ``road_measurement.measure`` (unchanged): intact reached parents are
     ``complete``; reached pieces are ``park_cut`` stubs whose cut ends are ``boundary`` leaves.
     They enter L and the hull but not the complete-segment family. Lengths for the metrics
     are projected geometry lengths; great-circle lengths are used only for reach.

Station status per condition, in precedence order: area_incomplete, unclassified_structure,
no_removal, cut (then ``ok`` or ``origin_isolated``). Identical removal maps reuse the result.

See VERIFICATION.md for the comparison with the two saved park tables. The empty-removal values
returned under ``empty`` should be compared with ``data/walk/metrics_800.tsv`` and the
conditions with the park tables at the repository tolerance (1e-12); the order in which edges
are added to the measured graph may differ from the adopted run, so sums can differ in the
last bits.

Input specification (one station, UTF-8 JSON, optionally gzip; produced by a separate converter)
------------------------------------------------------------------------------------------------
Top-level keys (exactly these):
  format                "paper1_walk_park_input_v1"
  station               station group code (string)
  crs                   "EPSG:32654"
  radius_m              800
  origin                int; source node of the official 800 m truncate_graph_dist call
                        (the nearest walk-network node used by the walk extraction)
  nodes                 list of {"id", "x", "y", "baseline", "street_count"}
                          * exactly the end nodes of the listed parents (positive OSM ids)
                          * order: nodes of the official truncated 800 m graph in that graph's
                            node order first, then the remaining ones in buffered-graph order
                          * x, y: from ox.project_graph(G_buff, to_crs="EPSG:32654")
                          * baseline: node belongs to the official truncated 800 m graph
                          * street_count: official node attribute for baseline nodes, else null
  parents               list of {"id", "path", "coords", "measure_reversed", "edges"}
                          * every physical simplified parent of the buffered graph G_buff (the
                            graph street_count was counted on), formed by pairing reciprocal
                            directed edges with the same raw OSM node path (track_merged
                            lineage), that has AT LEAST ONE end node with baseline true; no
                            others. Parallel parents with an identical path stay separate.
                          * id: stable string, e.g. "P" + sha256(repr(path))[:16] + "." + index
                          * path: raw OSM node ids in canonical orientation
                            (tuple(path) <= tuple(reversed(path))); list sorted by path, equal
                            paths in index order
                          * coords: projected vertices of the parent's first directed edge
                            geometry (projected G_buff), in canonical orientation, one per path
                            node, ends NOT replaced; for an edge without geometry, the two
                            projected end nodes. Ends must agree with the node x, y within 1e-6 m.
                          * measure_reversed: for parents in the official graph, true when the
                            physical edge of ox.convert.to_undirected(ox.project_graph(G_official,
                            to_crs="EPSG:32654")) has its geometry running path[-1] -> path[0]
                            (for an edge without geometry, LineString([xy[u], xy[v]]) with (u, v)
                            as listed by physical.edges(keys=True)); otherwise false (unused)
                          * edges: every directed edge of this parent present in the pre-reach
                            graph (the graph passed to truncate_graph_dist), [] if absent.
                            {"reversed": travels path[-1] -> path[0],
                             "length": the official OSMnx ``length`` attribute,
                             "pair_lengths": per raw pair IN TRAVEL ORDER,
                                             ox.distance.great_circle of the raw lon/lat nodes}
                            sum(pair_lengths) must reproduce length within 1e-12 relative.
                            A parent with both ends baseline must list its edges.
  ways                  list of {"id", "tags", "nodes"}: every way passing the OSMnx 2.0.1
                        "walk" filter for the station query that contains a raw pair of a
                        listed parent (all owners of every pair). tags: only the keys among
                        highway, footway, bridge, tunnel, layer that the way has. nodes: full
                        node list. The walk filter cannot be re-checked here.
  areas                 list of {"id", "wkb_hex"}: assembled leisure=park/garden areas (status
                        ok, adopted exclusions of park_area_decisions.json applied) that
                        intersect a listed parent; EPSG:32654 WKB hex; area-set order preserved
  area_incomplete_ids   walk_park_rules.incomplete_area_ids(projected query polygons,
                        located failures)
  full_buffer_decision  {condition: {"unresolved_ways": [int], "has_removal": bool}} for both
                        conditions, from walk_park_rules.decide over ALL buffered parents with
                        the same table (needed because only part of the buffer is listed)

Not needed: names or other tags, raw lon/lat, editor metadata, station provider records.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import math
from pathlib import Path
from typing import NamedTuple

import networkx as nx
import osmnx as ox
from shapely import wkb
from shapely.geometry import LineString, box

from .road_measurement import FEATURES
from .road_measurement import measure as measure_restored
from .walk_park_rules import (CONDITIONS, Parent, RuleError, condition_status, decide,
                              load_structure_table, parent_length)

INPUT_FORMAT = "paper1_walk_park_input_v1"
OUTPUT_FORMAT = "paper1_walk_park_measure_v1"
CRS = "EPSG:32654"
RADIUS_M = 800
TAG_KEYS = ("highway", "footway", "bridge", "tunnel", "layer")
XY_MISMATCH_LIMIT_M = 1e-6
LENGTH_MATCH_REL = 1e-12
TOP_KEYS = {"format", "station", "crs", "radius_m", "origin", "nodes", "parents", "ways", "areas",
            "area_incomplete_ids", "full_buffer_decision"}


class MeasureError(RuntimeError):
    """Invalid input or contract defect: a technical stop, never a silent fallback."""


class DirectedEdge(NamedTuple):
    reversed: bool
    length: float
    pair_lengths: tuple  # travel order


class InputParent(NamedTuple):
    pid: str
    path: tuple
    coords: tuple  # projected geometry, canonical orientation (measurement of intact edges)
    cut_coords: tuple  # ends replaced by the projected nodes (rules and cutting)
    length_m: float
    measure_reversed: bool
    edges: tuple


class Station(NamedTuple):
    code: str
    origin: int
    node_order: tuple
    xy: dict
    official_sc: dict
    baseline: frozenset
    parents: dict
    ways: list
    areas: list
    area_incomplete_ids: tuple
    full_buffer: dict
    end_xy_max_diff_m: float


class Piece(NamedTuple):
    piece_id: str
    parent_id: str
    start_m: float
    end_m: float
    u: int
    v: int
    coords: tuple


class Reduced(NamedTuple):
    pieces: dict  # piece_id -> Piece (cut parents only)
    cut_nodes: dict  # cut id -> (parent_id, position)
    cut_xy: dict
    intact: frozenset
    cut: frozenset
    removed_whole: frozenset
    ring_parents_cut: frozenset
    removed: dict


# ----------------------------------------------------------------------------- input
def _keys(rec, expected, what):
    if not isinstance(rec, dict) or set(rec) != set(expected):
        got = sorted(rec) if isinstance(rec, dict) else type(rec).__name__
        raise MeasureError(f"{what}: keys {got} != {sorted(expected)}")


def _node_id(x, what):
    if not isinstance(x, int) or isinstance(x, bool) or x <= 0:
        raise MeasureError(f"{what}: node id {x!r} is not a positive int")
    return x


def _num(x, what):
    if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x):
        raise MeasureError(f"{what}: {x!r} is not a finite number")
    return float(x)


def _bool(x, what):
    if not isinstance(x, bool):
        raise MeasureError(f"{what}: {x!r} is not a bool")
    return x


def load_station(obj):
    """Validate one station record of the intermediate input; nothing missing is inferred."""
    _keys(obj, TOP_KEYS, "station input")
    if obj["format"] != INPUT_FORMAT or obj["crs"] != CRS:
        raise MeasureError("unexpected format or crs")
    if obj["radius_m"] != RADIUS_M or isinstance(obj["radius_m"], bool):
        raise MeasureError(f"radius_m must be {RADIUS_M}")
    code = obj["station"]
    if not isinstance(code, str) or not code:
        raise MeasureError("station code must be a non-empty string")

    order, xy, sc, baseline = [], {}, {}, set()
    for r in obj["nodes"]:
        _keys(r, ("id", "x", "y", "baseline", "street_count"), "node")
        n = _node_id(r["id"], "node")
        if n in xy:
            raise MeasureError(f"duplicate node {n}")
        xy[n] = (_num(r["x"], f"node {n} x"), _num(r["y"], f"node {n} y"))
        s = r["street_count"]
        if _bool(r["baseline"], f"node {n} baseline"):
            if not isinstance(s, int) or isinstance(s, bool) or s < 0:
                raise MeasureError(f"baseline node {n}: street_count {s!r} is not a non-negative int")
            sc[n] = s
            baseline.add(n)
        elif s is not None:
            raise MeasureError(f"non-baseline node {n} carries a street_count")
        order.append(n)
    origin = _node_id(obj["origin"], "origin")
    if origin not in baseline:
        raise MeasureError("origin is not a baseline node")

    parents, prev, worst, ends = {}, None, 0.0, set()
    for r in obj["parents"]:
        _keys(r, ("id", "path", "coords", "measure_reversed", "edges"), "parent")
        pid = r["id"]
        if not isinstance(pid, str) or not pid or pid in parents:
            raise MeasureError(f"parent id {pid!r} is empty, not a string or duplicated")
        path = tuple(_node_id(n, f"parent {pid}") for n in r["path"])
        if len(path) < 2:
            raise MeasureError(f"parent {pid}: path shorter than two nodes")
        if path > path[::-1]:
            raise MeasureError(f"parent {pid}: path is not in canonical orientation")
        if prev is not None and path < prev:
            raise MeasureError(f"parent {pid}: parents are not sorted by path")
        prev = path
        u, v = path[0], path[-1]
        if u not in xy or v not in xy:
            raise MeasureError(f"parent {pid}: end node without a node record")
        if u not in baseline and v not in baseline:
            raise MeasureError(f"parent {pid}: no end in the baseline reach (outside the input scope)")
        ends.update((u, v))
        coords = []
        for c in r["coords"]:
            if not isinstance(c, (list, tuple)) or len(c) != 2:
                raise MeasureError(f"parent {pid}: coordinate {c!r} is not (x, y)")
            coords.append((_num(c[0], f"parent {pid}"), _num(c[1], f"parent {pid}")))
        if len(coords) != len(path):
            raise MeasureError(f"parent {pid}: {len(coords)} coords for {len(path)} path nodes")
        worst = max(worst, math.dist(coords[0], xy[u]), math.dist(coords[-1], xy[v]))
        cut_coords = (xy[u], *coords[1:-1], xy[v])
        plens = [math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(cut_coords[:-1], cut_coords[1:])]
        edges = []
        for e in r["edges"]:
            _keys(e, ("reversed", "length", "pair_lengths"), f"parent {pid} edge")
            rev = _bool(e["reversed"], f"parent {pid} edge reversed")
            glen = _num(e["length"], f"parent {pid} length")
            pl = tuple(_num(w, f"parent {pid} pair length") for w in e["pair_lengths"])
            if len(pl) != len(path) - 1 or any(w < 0.0 for w in pl):
                raise MeasureError(f"parent {pid}: pair_lengths must be {len(path) - 1} non-negative values")
            total = sum(pl)  # OSMnx simplification sums the merged edge lengths in path order
            if abs(total - glen) > LENGTH_MATCH_REL * max(1.0, glen):
                raise MeasureError(f"parent {pid}: pair length sum {total!r} != length {glen!r}")
            for plen, w in zip(plens, pl[::-1] if rev else pl):
                if plen == 0.0 and w != 0.0:
                    raise MeasureError(f"parent {pid}: zero projected length with great-circle length {w}")
            edges.append(DirectedEdge(rev, glen, pl))
        if u in baseline and v in baseline and not edges:
            raise MeasureError(f"parent {pid}: both ends are baseline nodes but no pre-reach edge is listed")
        parents[pid] = InputParent(pid, path, tuple(coords), cut_coords, parent_length(cut_coords),
                                   _bool(r["measure_reversed"], f"parent {pid} measure_reversed"),
                                   tuple(edges))
    if worst > XY_MISMATCH_LIMIT_M:
        raise MeasureError(f"projected parent ends differ from projected nodes by {worst} m")
    if set(xy) != ends:
        raise MeasureError("node records must be exactly the end nodes of the listed parents")

    ways = []
    for w in obj["ways"]:
        _keys(w, ("id", "tags", "nodes"), "way")
        if not isinstance(w["tags"], dict) or set(w["tags"]) - set(TAG_KEYS):
            raise MeasureError(f"way {w['id']!r}: only tags {TAG_KEYS} are accepted")
        ways.append(dict(id=w["id"], tags=dict(w["tags"]), nodes=list(w["nodes"])))
    areas = []
    for a in obj["areas"]:
        _keys(a, ("id", "wkb_hex"), "area")
        if not isinstance(a["id"], str) or not isinstance(a["wkb_hex"], str):
            raise MeasureError("area id and wkb_hex must be strings")
        areas.append((a["id"], wkb.loads(bytes.fromhex(a["wkb_hex"]))))
    incomplete = obj["area_incomplete_ids"]
    if not isinstance(incomplete, list) or not all(isinstance(i, str) for i in incomplete):
        raise MeasureError("area_incomplete_ids must be a list of strings")
    fb = obj["full_buffer_decision"]
    _keys(fb, CONDITIONS, "full_buffer_decision")
    full = {}
    for c in CONDITIONS:
        _keys(fb[c], ("unresolved_ways", "has_removal"), f"full_buffer_decision {c}")
        ws = fb[c]["unresolved_ways"]
        if not isinstance(ws, list) or not all(isinstance(i, int) and not isinstance(i, bool) for i in ws):
            raise MeasureError(f"full_buffer_decision {c}: unresolved_ways must be ints")
        full[c] = dict(unresolved_ways=sorted(set(ws)),
                       has_removal=_bool(fb[c]["has_removal"], f"full_buffer_decision {c}"))
    return Station(code, origin, tuple(order), xy, sc, frozenset(baseline), parents, ways, areas,
                   tuple(sorted(incomplete)), full, worst)


# ----------------------------------------------------------------------------- cutting
def _cumulative(P):
    """Positions of the parent's path nodes, summed in the same order as its length."""
    cum = [0.0]
    for c0, c1 in zip(P.cut_coords[:-1], P.cut_coords[1:]):
        cum.append(cum[-1] + math.hypot(c1[0] - c0[0], c1[1] - c0[1]))
    if cum[-1] != P.length_m:
        raise MeasureError(f"parent {P.pid}: length differs from its coords")
    return cum


def _point_at(P, cum, t):
    for i in range(len(cum) - 1):
        if cum[i] <= t <= cum[i + 1] and cum[i + 1] > cum[i]:
            (x0, y0), (x1, y1) = P.cut_coords[i], P.cut_coords[i + 1]
            r = (t - cum[i]) / (cum[i + 1] - cum[i])
            return (x0 + (x1 - x0) * r, y0 + (y1 - y0) * r)
    raise MeasureError(f"position {t} outside parent {P.pid}")


def build_reduced(parents, xy, removed):
    """Pieces of every parent after removing ``removed`` (parent coordinates, metres)."""
    unknown = set(removed) - set(parents)
    if unknown:
        raise MeasureError(f"removal for unknown parents {sorted(unknown)[:3]}")
    pieces, cut_nodes, cut_xy = {}, {}, {}
    intact, cut, whole, rings = set(), set(), set(), set()
    next_id = min([0, *(n for P in parents.values() for n in (P.path[0], P.path[-1]))]) - 1
    for pid, P in parents.items():
        ivs = tuple(removed.get(pid, ()))
        if not ivs:
            intact.add(pid)
            continue
        L, u, v = P.length_m, P.path[0], P.path[-1]
        if L == 0.0:
            raise MeasureError(f"zero-length parent {pid} cannot be cut")
        kept, prev, last_b = [], 0.0, None
        for a, b in ivs:  # sorted, positive length, disjoint and not touching
            if not (0.0 <= a < b <= L) or (last_b is not None and a <= last_b):
                raise MeasureError(f"parent {pid}: invalid removed intervals {ivs}")
            if a > prev:
                kept.append((prev, a))
            prev = last_b = b
        if prev < L:
            kept.append((prev, L))
        if not kept:
            whole.add(pid)
            continue
        cut.add(pid)
        if u == v:
            rings.add(pid)
        cum = _cumulative(P)
        for i, (s, e) in enumerate(kept):
            ends = []
            for t, real in ((s, u if s == 0.0 else None), (e, v if e == L else None)):
                if real is not None:  # the parent's own end: a real node
                    ends.append(real)
                else:
                    cid = next_id
                    next_id -= 1
                    cut_nodes[cid] = (pid, t)
                    cut_xy[cid] = _point_at(P, cum, t)
                    ends.append(cid)
            a, b = ends
            inner = [k for k in range(len(cum)) if s < cum[k] < e]
            exy = [xy[n] if n > 0 else cut_xy[n] for n in (a, b)]
            coords = (exy[0], *(P.cut_coords[k] for k in inner), exy[1])
            piece_id = f"{pid}#{i}"
            pieces[piece_id] = Piece(piece_id, pid, s, e, a, b,
                                     tuple(tuple(map(float, c)) for c in coords))
    return Reduced(pieces, cut_nodes, cut_xy, frozenset(intact), frozenset(cut), frozenset(whole),
                   frozenset(rings), dict(removed))


# ----------------------------------------------------------------------------- street count
def street_counts(parents, red):
    """SC1 on the buffered parent model after the cut, with OSMnx count_streets_per_node."""
    G = nx.MultiGraph()
    for pid, P in parents.items():
        u, v = P.path[0], P.path[-1]
        G.add_node(u)
        G.add_node(v)
        if pid in red.intact:
            G.add_edge(u, v, key=pid)
    for cid in red.cut_nodes:
        G.add_node(cid)
    for piece_id, p in red.pieces.items():
        G.add_edge(p.u, p.v, key=piece_id)
    sc = ox.stats.count_streets_per_node(G.to_directed())
    return {n: int(sc[n]) for n in G if n > 0}


# ----------------------------------------------------------------------------- reach
def canonical_pairs(P, edge):
    """(projected start offset, projected length, great-circle length) per raw pair, canonical order."""
    gc = edge.pair_lengths[::-1] if edge.reversed else edge.pair_lengths
    out, off = [], 0.0
    for (xa, ya), (xb, yb), w in zip(P.cut_coords[:-1], P.cut_coords[1:], gc):
        plen = math.hypot(xb - xa, yb - ya)
        out.append((off, plen, w))
        off += plen
    return out


def piece_length(pairs, start, end):
    """Great-circle length of [start, end]: each raw pair's own length times its cut fraction."""
    acc = 0.0
    for off, plen, w in pairs:
        if plen == 0.0:
            continue
        lo, hi = max(start, off), min(end, off + plen)
        if lo == off and hi == off + plen:  # whole pair: its own length exactly
            acc += w
        elif hi > lo:
            acc += w * (hi - lo) / plen
    return acc


def reach_graph(station, red):
    """Directed pre-reach graph with every cut parent replaced by its pieces (per direction)."""
    H = nx.MultiDiGraph()
    H.add_nodes_from(station.node_order)
    by_parent = {}
    for p in red.pieces.values():
        by_parent.setdefault(p.parent_id, []).append(p)
    for pid, P in station.parents.items():
        if not P.edges or pid in red.removed_whole:
            continue
        u, v = P.path[0], P.path[-1]
        for i, e in enumerate(P.edges):
            if pid in red.intact:
                a, b = (v, u) if e.reversed else (u, v)
                H.add_edge(a, b, key=f"{pid}/{i}", length=e.length, parent_id=pid)
                continue
            pairs = canonical_pairs(P, e)
            for piece in by_parent[pid]:
                a, b = (piece.v, piece.u) if e.reversed else (piece.u, piece.v)
                for n in (a, b):
                    if n < 0 and n not in H:
                        H.add_node(n)
                H.add_edge(a, b, key=f"{piece.piece_id}/{i}",
                           length=piece_length(pairs, piece.start_m, piece.end_m),
                           parent_id=pid, park_piece=piece.piece_id)
    return H


def reach(H, origin, radius):
    """Official truncate_graph_dist from the fixed origin; None if the origin is isolated."""
    if origin not in H or H.degree(origin) == 0:
        return None
    return ox.truncate.truncate_graph_dist(H, origin, radius)


# ----------------------------------------------------------------------------- measurement
def measured_graph(station, red, T):
    """Reached intact parents (complete) plus reached pieces as boundary-ended stubs."""
    reached = set(T.nodes)
    bad = [(u, v) for u, v, d in T.edges(data=True) if "park_piece" in d and u > 0 and v > 0]
    if bad:
        raise MeasureError(f"piece edges between real nodes: {bad[:3]}")
    intact_in_T = {d["parent_id"] for _, _, d in T.edges(data=True) if "park_piece" not in d}
    G = nx.MultiGraph(crs=CRS)
    for n in station.node_order:
        if n in reached:
            x, y = station.xy[n]
            G.add_node(n, x=x, y=y, kind="real")
    parents_meas, status = {}, {}
    for pid, P in station.parents.items():
        if pid not in intact_in_T:
            continue
        u, v = P.path[0], P.path[-1]
        coords, (a, b) = (P.coords[::-1], (v, u)) if P.measure_reversed else (P.coords, (u, v))
        geom = LineString(coords)
        G.add_edge(a, b, key=pid, segment_id=pid, length=geom.length, geometry=geom)
        parents_meas[pid] = dict(u=u, v=v, length_m=geom.length, is_self_loop=u == v)
        status[pid] = {"status": "complete"}
    edgeless = G.number_of_edges() == 0
    if edgeless and G.number_of_nodes() != 1:
        raise MeasureError("edgeless intact graph with other than one real node")
    piece_ids = sorted({d["park_piece"] for _, _, d in T.edges(data=True) if "park_piece" in d})
    stub_len = 0.0
    for piece_id in piece_ids:
        p = red.pieces[piece_id]
        for n in (p.u, p.v):
            if n < 0:
                if n in G:
                    raise MeasureError(f"cut point {n} reached twice")
                x, y = red.cut_xy[n]
                G.add_node(n, x=x, y=y, kind="boundary", boundary_type="park_cut", parent_id=p.parent_id)
            elif n not in G:
                raise MeasureError(f"reached piece {piece_id} without its real end {n}")
        geom = LineString(p.coords)
        G.add_edge(p.u, p.v, key=piece_id, segment_id=piece_id, length=geom.length, geometry=geom,
                   parent_id=p.parent_id)
        status[p.parent_id] = {"status": "park_cut"}
        stub_len += geom.length
    extra = dict(pieces_reached=len(piece_ids), cut_points_reached=sum(1 for n in G if n < 0),
                 park_cut_reached_length_m=stub_len, edgeless_intact=edgeless)
    return G, parents_meas, status, extra


def run_condition(station, removed, baseline=None):
    """Cut -> street_count on the cut parent model -> re-reach -> 39 columns."""
    red = build_reduced(station.parents, station.xy, removed)
    sc = street_counts(station.parents, red)
    missing = [n for n in station.baseline if n not in sc]
    if missing:
        raise MeasureError(f"baseline nodes without a parent edge: {sorted(missing)[:3]}")
    cut_audit = dict(cut_parents=len(red.cut), removed_whole_parents=len(red.removed_whole),
                     ring_parents_cut=len(red.ring_parents_cut), cut_points=len(red.cut_nodes),
                     removed_length_m=sum(b - a for ivs in removed.values() for a, b in ivs))
    T = reach(reach_graph(station, red), station.origin, RADIUS_M)
    if T is None:
        return dict(reason="origin_isolated", cut_audit=cut_audit), sc, None
    G, parents_meas, status, extra = measured_graph(station, red, T)
    xy = {n: (d["x"], d["y"]) for n, d in G.nodes(data=True)}
    restored = dict(measurement=G, xy=xy, parents=parents_meas, reach=status,
                    street_counts={n: sc[n] for n in G if n > 0}, radius=RADIUS_M)
    result = measure_restored(restored)
    real = {n for n, d in G.nodes(data=True) if d["kind"] == "real"}
    out = dict(reason="ok", values=result["values"], missing=result["missing"],
               invariants=result["invariants"], cut_audit={**cut_audit, **extra}, reached_real_nodes=len(real))
    if baseline is not None:
        new_n, new_m = 0, 0.0
        for _, _, d in G.edges(data=True):
            if d["segment_id"] in red.pieces:
                P = station.parents[d["parent_id"]]
                if not (P.path[0] in baseline and P.path[-1] in baseline):
                    new_n += 1
                    new_m += d["length"]
        out["reach_audit"] = dict(real_nodes_lost=len(baseline - real), real_nodes_new=len(real - baseline),
                                  stubs_of_parents_absent_from_baseline=new_n,
                                  stubs_of_parents_absent_from_baseline_m=new_m)
    return out, sc, real


def _removed_sha(removed_c):
    rows = [[pid, [[a, b] for a, b in ivs]] for pid, ivs in sorted(removed_c.items())]
    return hashlib.sha256(json.dumps(rows, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def measure_station(station, table):
    """Empty-removal guards, then both park conditions of one station."""
    empty, sc0, real0 = run_condition(station, {})
    if empty["reason"] != "ok":
        raise MeasureError("empty removal lost the origin")
    bad = sorted(n for n in station.baseline if sc0[n] != station.official_sc[n])
    if bad:
        raise MeasureError(f"recounted street_count differs from the official attribute at {bad[:5]} "
                           "(missing incident parent or wrong count)")
    if real0 != set(station.baseline):
        raise MeasureError("empty-removal reach differs from the baseline node set")
    rule_parents = {pid: Parent(path=P.path, coords=P.cut_coords) for pid, P in station.parents.items()}
    removed, rule_audit, _ = decide(rule_parents, station.ways, station.areas, table)
    conditions, done = {}, {}
    for c in CONDITIONS:
        fb = station.full_buffer[c]
        if not set(rule_audit[c]["unresolved_ways"]) <= set(fb["unresolved_ways"]):
            raise MeasureError(f"{c}: unresolved ways missing from full_buffer_decision")
        if removed[c] and not fb["has_removal"]:
            raise MeasureError(f"{c}: local removal contradicts full_buffer_decision")
        status = condition_status(station.area_incomplete_ids, fb["unresolved_ways"], fb["has_removal"])
        key = _removed_sha(removed[c])
        if status == "area_incomplete":
            res = dict(reason=status, area_incomplete_ids=list(station.area_incomplete_ids))
        elif status == "unclassified_structure":
            res = dict(reason=status, way_ids=list(fb["unresolved_ways"]))
        elif status == "no_removal":
            res = dict(reason=status, values=empty["values"], missing=empty["missing"],
                       invariants=empty["invariants"])
        elif key in done:
            res = dict(conditions[done[key]], reused_from=done[key])
        else:
            res, _, _ = run_condition(station, removed[c], station.baseline)
            done[key] = c
        if "values" in res:
            res["changed_columns"] = [f for f in FEATURES if res["values"][f] != empty["values"][f]]
        conditions[c] = dict(res, removed_map_sha256=key, local_removed_parents=len(removed[c]))
    return dict(format=OUTPUT_FORMAT, station=station.code, radius_m=RADIUS_M, origin_node=station.origin,
                end_xy_max_diff_m=station.end_xy_max_diff_m,
                empty_check=dict(street_count="equal", reach="equal"),
                empty=dict(values=empty["values"], missing=empty["missing"], invariants=empty["invariants"],
                           reached_real_nodes=empty["reached_real_nodes"]),
                rule_audit_listed_parents=rule_audit, conditions=conditions)


# ----------------------------------------------------------------------------- CLI
TABLE_SHA256 = "9fb4b11979396e004582a7e530acd6ab7e0465c2151af4f193e25f9258951b21"

def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--input", type=Path, required=True, help="one station input (.json or .json.gz)")
    parser.add_argument("--table", type=Path, default=Path("data/walk/park_structure_walk.tsv"))

    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.output.exists():
        raise SystemExit("output already exists")
    raw = args.input.read_bytes()
    text = gzip.decompress(raw) if args.input.suffix == ".gz" else raw
    table = load_structure_table(args.table, expected_sha256=TABLE_SHA256)
    record = measure_station(load_station(json.loads(text)), table)
    record.update(input_sha256=hashlib.sha256(raw).hexdigest(),
                  table_sha256=hashlib.sha256(args.table.read_bytes()).hexdigest())
    with args.output.open("x", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False, indent=2, allow_nan=False) + "\n")


# ----------------------------------------------------------------------------- synthetic tests
# Small artificial fixtures only (no OSM data).
RES = {"highway": "residential"}
FOOT = {"highway": "footway"}
BRIDGE = {"highway": "footway", "bridge": "yes"}


def _fixture(xy, parents, ways, areas, baseline, sc, origin=1, full=None, absent=(), lengths=None):
    ends = {n for _, path in parents for n in (path[0], path[-1])}
    nodes = [dict(id=n, x=float(x), y=float(y), baseline=n in baseline,
                  street_count=sc[n] if n in baseline else None) for n, (x, y) in xy.items() if n in ends]
    plist = []
    for pid, path in parents:
        coords = [[float(xy[n][0]), float(xy[n][1])] for n in path]
        if lengths and pid in lengths:
            fw, bw = (list(x) for x in lengths[pid])
        else:
            fw = [math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(coords[:-1], coords[1:])]
            bw = fw[::-1]
        edges = [] if pid in absent else [dict(reversed=False, length=sum(fw), pair_lengths=fw),
                                          dict(reversed=True, length=sum(bw), pair_lengths=bw)]
        plist.append(dict(id=pid, path=list(path), coords=coords, measure_reversed=False, edges=edges))
    return dict(format=INPUT_FORMAT, station="T0001", crs=CRS, radius_m=RADIUS_M, origin=origin, nodes=nodes,
                parents=plist, ways=[dict(id=i, tags=dict(t), nodes=list(ns)) for i, t, ns in ways],
                areas=[dict(id=a, wkb_hex=g.wkb_hex) for a, g in areas], area_incomplete_ids=[],
                full_buffer_decision=full or {c: dict(unresolved_ways=[], has_removal=True) for c in CONDITIONS})


def _copy(d):
    return json.loads(json.dumps(d))


def _raises(fn, exc=MeasureError):
    try:
        fn()
    except exc:
        return
    raise AssertionError(f"expected {exc.__name__}")


def _close(a, b):
    return math.isclose(a, b, rel_tol=0.0, abs_tol=1e-9)


# Cross: 1-2 footway through park "pa"; 2-5 footway to a node beyond 800 m through park "pe".
CROSS_XY = {1: (0, 0), 2: (300, 0), 3: (0, 200), 4: (300, 200), 5: (1000, 0)}
CROSS_PARENTS = [("A", (1, 2)), ("B", (1, 3)), ("C", (2, 4)), ("E", (2, 5)), ("D", (3, 4))]
CROSS_WAYS = [(11, FOOT, (1, 2)), (12, RES, (1, 3)), (13, RES, (2, 4)), (15, FOOT, (2, 5)), (14, RES, (3, 4))]
CROSS_BASE = {1, 2, 3, 4}
CROSS_SC = {1: 2, 2: 3, 3: 2, 4: 2}


def _cross(pa=(100, -10, 200, 10), ways=CROSS_WAYS, **kw):
    areas = [("pa", box(*pa)), ("pe", box(350, -10, 450, 10))]
    return _fixture(CROSS_XY, CROSS_PARENTS, ways, areas, CROSS_BASE, kw.pop("sc", CROSS_SC), **kw)


def test_cut_rereach_and_stub_of_parent_absent_from_baseline():
    rec = measure_station(load_station(_cross()), {})
    e = rec["empty"]["values"]
    assert (e["n_nodes"], e["e_edges"], e["circuit_index_mu"]) == (4, 4, 1)
    assert _close(e["total_edge_length_L"], 1000.0)
    r = rec["conditions"]["base"]
    assert r["reason"] == "ok" and rec["conditions"]["plus_undetermined"]["reused_from"] == "base"
    v = r["values"]
    assert (v["n_nodes"], v["e_edges"], v["circuit_index_mu"]) == (4, 3, 0)
    assert _close(v["total_edge_length_L"], 950.0), "stubs 100 + 100 (cut end at exactly 800 m) + 50"
    assert _close(v["basic_street_length_avg"], 700.0 / 3)
    assert _close(v["basic_streets_per_node_avg"], 9 / 4), "stubs still count at their real nodes"
    assert r["cut_audit"]["pieces_reached"] == 3 and r["cut_audit"]["cut_points_reached"] == 3
    assert r["reach_audit"]["stubs_of_parents_absent_from_baseline"] == 1
    assert _close(r["reach_audit"]["stubs_of_parents_absent_from_baseline_m"], 50.0)
    assert r["reach_audit"]["real_nodes_lost"] == 0 and "e_edges" in r["changed_columns"]


def test_stub_whose_cut_end_lies_beyond_cutoff_is_not_reached():
    r = measure_station(load_station(_cross(pa=(100, -10, 199, 10))), {})["conditions"]["base"]
    assert r["cut_audit"]["pieces_reached"] == 2, "cut end at 801 m: no partial reach"
    assert _close(r["values"]["total_edge_length_L"], 850.0)


def test_parallel_route_wholly_removed_stops_counting():
    xy = {1: (0, 0), 2: (100, 0), 3: (50, 40)}
    st = _fixture(xy, [("X", (1, 2)), ("Y", (1, 3, 2))], [(21, RES, (1, 2)), (22, FOOT, (1, 3, 2))],
                  [("p", box(-10, -10, 110, 60))], {1, 2}, {1: 2, 2: 2})
    rec = measure_station(load_station(st), {})
    assert (rec["empty"]["values"]["e_edges"], rec["empty"]["values"]["circuit_index_mu"]) == (2, 1)
    r = rec["conditions"]["base"]
    assert r["cut_audit"]["removed_whole_parents"] == 1 and r["cut_audit"]["pieces_reached"] == 0
    v = r["values"]
    assert (v["e_edges"], v["circuit_index_mu"], v["basic_intersection_count"]) == (1, 0, 0)
    assert v["basic_streets_per_node_avg"] == 1.0


def test_ring_cut_recounted_with_osmnx():
    xy = {1: (0, 0), 2: (-100, 0), 4: (100, 0), 5: (100, 100)}
    st = _fixture(xy, [("S", (1, 2)), ("R", (1, 4, 5, 1))], [(31, RES, (1, 2)), (32, FOOT, (1, 4, 5, 1))],
                  [("p", box(90, 40, 110, 60))], {1, 2}, {1: 3, 2: 1})
    rec = measure_station(load_station(st), {})
    assert rec["empty"]["values"]["basic_self_loop_proportion"] == 0.5
    r = rec["conditions"]["base"]
    assert r["cut_audit"]["ring_parents_cut"] == 1 and r["cut_audit"]["cut_points_reached"] == 2
    v = r["values"]
    assert v["e_edges"] == 1 and v["basic_self_loop_proportion"] == 0.0
    assert _close(v["basic_streets_per_node_avg"], (3 + 1) / 2), "loop (2) becomes two stubs (1 + 1)"


def test_origin_with_only_stubs_and_isolated_origin():
    xy = {1: (0, 0), 2: (100, 0)}
    args = ([("A", (1, 2))], [(41, FOOT, (1, 2))])
    r = measure_station(load_station(_fixture(xy, *args, [("p", box(40, -10, 60, 10))], {1, 2}, {1: 1, 2: 1})),
                        {})["conditions"]["base"]
    assert r["reason"] == "ok" and r["cut_audit"]["edgeless_intact"]
    assert (r["values"]["n_nodes"], r["values"]["e_edges"]) == (1, 0)
    assert _close(r["values"]["total_edge_length_L"], 40.0) and r["missing"]["mean_circuit_index_mu_a"] == "zero_area"
    assert r["reach_audit"]["real_nodes_lost"] == 1
    r = measure_station(load_station(_fixture(xy, *args, [("p", box(-10, -10, 60, 10))], {1, 2}, {1: 1, 2: 1})),
                        {})["conditions"]["base"]
    assert r["reason"] == "origin_isolated" and "values" not in r


def test_reverse_direction_piece_lengths():
    xy = {1: (0, 0), 3: (10, 0), 2: (30, 0), 6: (30, 10)}
    st = load_station(_fixture(xy, [("Q", (1, 3, 2)), ("Z", (2, 6))], [(51, FOOT, (1, 3, 2)), (52, RES, (2, 6))],
                               [], {1, 2, 6}, {1: 1, 2: 2, 6: 1}, origin=2,
                               lengths={"Q": ([11.0, 22.0], [24.0, 9.0])}))
    red = build_reduced(st.parents, st.xy, {"Q": ((0.0, 5.0),)})
    H = reach_graph(st, red)
    got = {(u, v): d["length"] for u, v, d in H.edges(data=True) if "park_piece" in d}
    assert got == {(-1, 2): 27.5, (2, -1): 28.5}, got  # 11*5/10 + 22 ; 9*5/10 + 24
    assert measure_station(st, {})["empty"]["reached_real_nodes"] == 3


def test_structure_table_separates_conditions():
    ways = [(11, BRIDGE, (1, 2))] + CROSS_WAYS[1:]
    rec = measure_station(load_station(_cross(ways=ways)), {11: "undetermined"})
    assert rec["conditions"]["base"]["values"]["e_edges"] == 4, "undetermined structure kept in base"
    assert rec["conditions"]["plus_undetermined"]["values"]["e_edges"] == 3
    _raises(lambda: measure_station(load_station(_cross(ways=ways)), {}))  # unresolved not declared


def test_status_precedence_and_no_removal():
    st = _cross()
    st["area_incomplete_ids"] = ["r9"]
    assert measure_station(load_station(st), {})["conditions"]["base"]["reason"] == "area_incomplete"
    st = _cross(full={c: dict(unresolved_ways=[99], has_removal=True) for c in CONDITIONS})
    r = measure_station(load_station(st), {})["conditions"]["base"]
    assert r["reason"] == "unclassified_structure" and r["way_ids"] == [99]
    st = _cross(full={c: dict(unresolved_ways=[], has_removal=False) for c in CONDITIONS})
    st["areas"] = []
    rec = measure_station(load_station(st), {})
    assert rec["conditions"]["base"]["reason"] == "no_removal"
    assert rec["conditions"]["base"]["values"] == rec["empty"]["values"]
    st["full_buffer_decision"] = {c: dict(unresolved_ways=[], has_removal=True) for c in CONDITIONS}
    r = measure_station(load_station(st), {})["conditions"]["base"]
    assert r["reason"] == "ok" and r["changed_columns"] == [], "removal elsewhere in the buffer only"
    _raises(lambda: measure_station(load_station(
        _cross(full={c: dict(unresolved_ways=[], has_removal=False) for c in CONDITIONS})), {}))


def test_input_technical_stops():
    good = _cross()
    load_station(good)

    def mutate(fn):
        d = _copy(good)
        fn(d)
        return lambda: load_station(d)

    _raises(mutate(lambda d: d["parents"][0]["edges"][0].update(length=301.0)))  # pair sum != length
    _raises(mutate(lambda d: d["parents"][0].update(path=[2, 1], coords=[[300.0, 0.0], [0.0, 0.0]])))
    _raises(mutate(lambda d: d["ways"][0]["tags"].update(name="x")))  # tag outside the minimal set
    _raises(mutate(lambda d: d["parents"][0]["coords"][0].__setitem__(0, 0.01)))  # end off the node
    _raises(mutate(lambda d: d["parents"][0].update(edges=[])))  # baseline-baseline without edges
    _raises(mutate(lambda d: d["nodes"].append(dict(id=99, x=0.0, y=0.0, baseline=False, street_count=None))))
    _raises(mutate(lambda d: d.update(origin=5)))  # origin outside the baseline
    far = _copy(good)
    far["parents"].append(dict(id="F", path=[5, 6], coords=[[1000.0, 0.0], [1100.0, 0.0]],
                               measure_reversed=False, edges=[]))
    far["nodes"].append(dict(id=6, x=1100.0, y=0.0, baseline=False, street_count=None))
    _raises(lambda: load_station(far))  # parent with no baseline end
    _raises(lambda: decide({"x": Parent((1, 2), ((0.0, 0.0), (1.0, 0.0)))}, [], [], {}), RuleError)


def test_empty_removal_guards():
    _raises(lambda: measure_station(load_station(_cross(sc={**CROSS_SC, 2: 2})), {}))
    no_e = _fixture(CROSS_XY, [p for p in CROSS_PARENTS if p[0] != "E"],
                    [w for w in CROSS_WAYS if w[0] != 15], [], CROSS_BASE, CROSS_SC)
    _raises(lambda: measure_station(load_station(no_e), {}))  # missing incident parent
    wrong = _fixture(CROSS_XY, CROSS_PARENTS, CROSS_WAYS, [], CROSS_BASE | {5}, {**CROSS_SC, 5: 1})
    _raises(lambda: measure_station(load_station(wrong), {}))  # baseline flag wrong


def test_build_reduced_stops():
    st = load_station(_cross())
    _raises(lambda: build_reduced(st.parents, st.xy, {"A": ((0.0, 10.0), (10.0, 20.0))}))  # touching
    _raises(lambda: build_reduced(st.parents, st.xy, {"A": ((0.0, 400.0),)}))  # beyond the parent
    _raises(lambda: build_reduced(st.parents, st.xy, {"nope": ((0.0, 1.0),)}))
    z = InputParent("Z", (1, 2), ((0.0, 0.0), (0.0, 0.0)), ((0.0, 0.0), (0.0, 0.0)), 0.0, False, ())
    _raises(lambda: build_reduced({"Z": z}, {1: (0.0, 0.0), 2: (0.0, 0.0)}, {"Z": ((0.0, 0.0),)}))
    red = build_reduced(st.parents, st.xy, {})
    assert red.intact == frozenset(st.parents) and not red.pieces


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1:
        main()
    else:
        for _name, _fn in sorted(globals().items()):
            if _name.startswith("test_") and callable(_fn):
                _fn()
                print("PASS", _name)
        print("ALL PASS")
