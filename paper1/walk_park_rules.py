"""Park-path decision rules for the 800 m walk park-removal conditions.

This module implements only the *decision* step. Given simplified walk parent segments
with their raw OSM node lineage, the ways that own each raw node pair, and the assembled
leisure=park/garden areas, it decides which positions along each parent are removed in
the two conditions ``base`` and ``plus_undetermined``.

Rules for the walk revision (see EXTENSION.md):
  * Candidate ways have highway footway/path/pedestrian/steps. A footway tagged
    footway=sidewalk or footway=crossing is kept. Any other highway is a non-candidate owner.
  * A way is a structure when bridge (default "no") is not "no", tunnel (default "no") is
    not "no", or layer (default "0") is not "0".
  * The decision is made per undirected raw OSM node pair. Every owner way of the pair
    must say "remove". If any owner keeps the pair, the whole pair is kept.
  * Only the positive-length interior of the area union is removed. A stretch lying on an
    area boundary is kept and its length is audited. A zero-length pair is never cut; it is
    only counted when it lies in an area.
  * Ordinary candidates are removed in both conditions. Structure candidates follow the
    adopted table only: park_path is removed in both conditions, undetermined only in
    plus_undetermined, and crossing_structure is kept. A structure owner missing from the
    table is never guessed. If the pair's decision depends on it, the pair is
    ``unresolved`` and the condition is held (``unclassified_structure``).
  * Station status per condition, in precedence order: area_incomplete,
    unclassified_structure, no_removal, cut.

Input schema (every item is required; nothing missing is inferred):
  ways
      Iterable of mappings ``{"id": int, "tags": {str: str}, "nodes": [int, ...]}``.
      The caller must pass exactly the ways that pass the OSMnx 2.0.1 "walk" network filter
      for the station's query. This module does not apply that filter.
  parents
      Mapping ``parent_id -> Parent(path, coords)``. ``path`` is the tuple of raw OSM node
      ids of one physical simplified edge in a fixed (canonical) orientation, with at least
      two entries. ``coords`` is the tuple of projected (x, y) positions in metres
      (EPSG:32654 in the release), one per path node and in the same order. The two end
      coordinates must be the projected positions of the end nodes. The parent length is
      the sum of ``math.hypot`` over consecutive coords in path order.
  areas
      Sequence of ``(area_id, polygon)`` with shapely Polygon/MultiPolygon geometries in the
      same projected CRS. Only successfully assembled areas are passed; adopted exclusions
      (e.g. ``park_area_decisions.json``) are applied by the caller.
  structure_table
      Mapping ``way_id -> final_class`` with final_class in FINAL_CLASSES. On disk it is a
      tab-separated file with columns ``way_id`` and ``final_class``
      (``data/supplement/park_classification.tsv``).

Out of scope (implemented elsewhere, not reproduced here): building parents from the
OSMnx graph, the walk filter, cutting parents into pieces, recounting street_count,
re-reaching 800 m from the fixed origin and computing the indicators.
"""
from __future__ import annotations

import csv
import hashlib
import json
import math
from pathlib import Path
from typing import NamedTuple

from shapely import STRtree, union_all
from shapely.geometry import LineString, Point, box
from shapely.ops import unary_union

CANDIDATE_HIGHWAY = ("footway", "path", "pedestrian", "steps")
KEPT_FOOTWAY = ("sidewalk", "crossing")
FINAL_CLASSES = ("park_path", "crossing_structure", "undetermined")
CONDITIONS = ("base", "plus_undetermined")
CANDIDATE_CLASSES = ("candidate", "candidate_structure")
STATUS_ORDER = ("area_incomplete", "unclassified_structure", "no_removal", "cut")
TABLE_COLUMNS = ("way_id", "final_class")


class RuleError(RuntimeError):
    """Invalid input or lineage defect: a technical stop, never a silent fallback."""


class Parent(NamedTuple):
    path: tuple
    coords: tuple


# ----------------------------------------------------------------------------- classes
def is_structure(tags):
    return (tags.get("bridge", "no") != "no" or tags.get("tunnel", "no") != "no"
            or tags.get("layer", "0") != "0")


def way_class(tags):
    if tags.get("highway") not in CANDIDATE_HIGHWAY:
        return "other_highway"
    if tags.get("footway") in KEPT_FOOTWAY:
        return "kept_sidewalk_crossing"
    if is_structure(tags):
        return "candidate_structure"
    return "candidate"


# ----------------------------------------------------------------------------- inputs
def _check_ways(ways):
    out = []
    seen = set()
    for w in ways:
        try:
            wid, tags, nodes = w["id"], w["tags"], w["nodes"]
        except (KeyError, TypeError) as exc:
            raise RuleError(f"way record lacks id/tags/nodes: {w!r}") from exc
        if not isinstance(wid, int) or isinstance(wid, bool):
            raise RuleError(f"way id must be int: {wid!r}")
        if wid in seen:
            raise RuleError(f"duplicate way id {wid}")
        if not isinstance(tags, dict) or not all(isinstance(k, str) and isinstance(v, str)
                                                  for k, v in tags.items()):
            raise RuleError(f"way {wid}: tags must map str to str")
        nodes = list(nodes)
        if len(nodes) < 2 or not all(isinstance(n, int) and not isinstance(n, bool) for n in nodes):
            raise RuleError(f"way {wid}: nodes must be at least two ints")
        seen.add(wid)
        out.append(dict(id=wid, tags=tags, nodes=nodes))
    return out


def _check_parent(pid, P):
    if len(P.path) < 2 or len(P.coords) != len(P.path):
        raise RuleError(f"parent {pid}: {len(P.coords)} coords for {len(P.path)} path nodes")
    for c in P.coords:
        if len(c) != 2 or not all(isinstance(v, (int, float)) and math.isfinite(v) for v in c):
            raise RuleError(f"parent {pid}: coordinate {c!r} is not a finite (x, y)")


def parent_length(coords):
    length = 0.0
    for a, b in zip(coords[:-1], coords[1:]):
        length += math.hypot(b[0] - a[0], b[1] - a[1])
    return length


def owner_map(ways):
    """Undirected raw pair (min, max) -> set of owner way ids."""
    owners = {}
    for w in ways:
        refs = w["nodes"]
        for a, b in zip(refs[:-1], refs[1:]):
            if a != b:
                owners.setdefault((min(a, b), max(a, b)), set()).add(int(w["id"]))
    return owners


def check_table(table):
    for wid, final in table.items():
        if not isinstance(wid, int) or isinstance(wid, bool):
            raise RuleError(f"structure table way id must be int: {wid!r}")
        if final not in FINAL_CLASSES:
            raise RuleError(f"way {wid}: final_class {final!r} not in {FINAL_CLASSES}")
    return dict(table)


def load_structure_table(path, *, expected_sha256=None):
    """Read the adopted ``way_id<TAB>final_class`` table; optional sha256 pin."""
    data = Path(path).read_bytes()
    if expected_sha256 is not None and hashlib.sha256(data).hexdigest() != expected_sha256:
        raise RuleError("structure table sha256 differs from the expected pin")
    reader = csv.DictReader(data.decode("utf-8").splitlines(), delimiter="\t")
    if tuple(reader.fieldnames or ()) != TABLE_COLUMNS:
        raise RuleError(f"structure table columns {reader.fieldnames} != {list(TABLE_COLUMNS)}")
    out = {}
    for row in reader:
        try:
            wid = int(row["way_id"])
        except (TypeError, ValueError) as exc:
            raise RuleError(f"structure table row unreadable: {row}") from exc
        if wid in out:
            raise RuleError(f"way {wid}: duplicate row")
        out[wid] = row["final_class"]
    return check_table(out)


def merge_tables(fixed, supplement, blocking):
    """Fixed table plus a reviewed supplement; refuses overlap or any uncovered blocking way."""
    fixed, supplement = check_table(fixed), check_table(supplement)
    overlap = sorted(set(fixed) & set(supplement))
    if overlap:
        raise RuleError(f"supplement repeats fixed-table ways {overlap[:5]}")
    missing = sorted(set(blocking) - set(fixed) - set(supplement))
    if missing:
        raise RuleError(f"decision-dependent structure ways without a reviewed class: {missing}")
    return {**fixed, **supplement}


# ----------------------------------------------------------------------------- geometry
def _lines(geom):
    if geom.is_empty:
        return []
    if geom.geom_type == "LineString":
        return [geom] if geom.length > 0 else []
    if hasattr(geom, "geoms"):
        return [g for sub in geom.geoms for g in _lines(sub)]
    return []


def interior_lines(line, area):
    """Parts of ``line`` inside ``area`` but not on its boundary; and the boundary length."""
    inside = line.intersection(area)
    on_boundary = _lines(line.intersection(area.boundary))
    if on_boundary:
        inside = inside.difference(unary_union(on_boundary))
    return _lines(inside), sum(g.length for g in on_boundary)


def merge_intervals(intervals):
    merged = []
    for a, b in sorted(intervals):
        if merged and a <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))
    return merged


class AreaIndex(NamedTuple):
    geoms: list
    ids: list
    tree: object


def area_index(areas):
    ids, geoms = [], []
    for area_id, g in areas:
        if g.is_empty or g.geom_type not in ("Polygon", "MultiPolygon"):
            raise RuleError(f"area {area_id}: not a non-empty polygon")
        ids.append(area_id)
        geoms.append(g)
    if len(set(ids)) != len(ids):
        raise RuleError("duplicate area id")
    return AreaIndex(geoms=geoms, ids=ids, tree=STRtree(geoms) if geoms else None)


def _union_for(geom, areas, ucache):
    if areas.tree is None:
        return None, ()
    idx = tuple(sorted(int(i) for i in areas.tree.query(geom, predicate="intersects")))
    if not idx:
        return None, ()
    if idx not in ucache:
        ucache[idx] = union_all([areas.geoms[i] for i in idx])
    return ucache[idx], idx


def incomplete_area_ids(query_polygons, located_failures):
    """Ids of located but unassembled areas whose bbox meets a projected query polygon.

    ``located_failures``: iterable of ``(area_id, (minx, miny, maxx, maxy))`` in the same CRS.
    """
    return sorted(a for a, b in located_failures if any(q.intersects(box(*b)) for q in query_polygons))


# ----------------------------------------------------------------------------- decisions
def physical_part(key, A, B, plen, ws, cls, way_tags, areas, table, ucache):
    """Decision for one undirected raw pair (A -> B in canonical min->max orientation)."""
    part = dict(key=key, A=A, B=B, plen=plen, owners=sorted(ws), classes={w: cls[w] for w in ws},
                pieces=[], interior_m=0.0, boundary_m=0.0, zero_in_area=False, area_ids=(),
                verdict={c: "keep" for c in CONDITIONS}, owner_decisions={c: {} for c in CONDITIONS},
                unregistered=())
    if plen == 0.0:
        u, _ = _union_for(Point(A), areas, ucache)
        part["zero_in_area"] = u is not None and u.contains(Point(A))
        return part
    line = LineString([A, B])
    u, idx = _union_for(line, areas, ucache)
    if u is None:
        return part
    pieces, on_b = interior_lines(line, u)
    part["boundary_m"], part["area_ids"] = on_b, tuple(areas.ids[i] for i in idx)
    part["interior_m"] = sum(g.length for g in pieces)
    if not pieces:
        return part

    def pos(c):  # an end equal to the pair's own node is that node exactly
        c = tuple(map(float, c[:2]))
        if c == A:
            return 0.0
        if c == B:
            return plen
        return float(line.project(Point(c)))

    part["pieces"] = [tuple(sorted(pos(c) for c in (g.coords[0], g.coords[-1]))) for g in pieces]
    part["unregistered"] = tuple(sorted(w for w in ws if cls[w] == "candidate_structure" and w not in table))
    for c in CONDITIONS:
        decs = {}
        for w in sorted(ws):
            k = cls[w]
            if k == "candidate":
                dec = "remove"
            elif k == "candidate_structure":
                if w not in table:
                    dec = "unregistered_structure"
                else:
                    final = table[w]
                    dec = ("remove" if final == "park_path" or (c == "plus_undetermined" and final == "undetermined")
                           else f"keep:structure_{final}")
            elif k == "other_highway":
                dec = f"keep:other_highway:{way_tags[w].get('highway', '')}"
            else:
                dec = f"keep:{k}"
            decs[w] = dec
        part["owner_decisions"][c] = decs
        if any(d.startswith("keep") for d in decs.values()):
            part["verdict"][c] = "keep"
        elif any(d == "unregistered_structure" for d in decs.values()):
            part["verdict"][c] = "unresolved"
        else:
            part["verdict"][c] = "remove"
    return part


def decide(parents, ways, areas, table):
    """Removed intervals per parent (parent coordinates, metres) for both conditions.

    Returns ``(removed, audit, parts_in_areas)``. ``removed[condition][parent_id]`` is a tuple
    of merged ``(start_m, end_m)`` intervals along the parent's canonical orientation.
    """
    ways = _check_ways(ways)
    table = check_table(table)
    if not isinstance(areas, AreaIndex):
        areas = area_index(areas)
    owners = owner_map(ways)
    way_tags = {w["id"]: w["tags"] for w in ways}
    cls = {w: way_class(t) for w, t in way_tags.items()}
    ucache, pcache = {}, {}
    removed = {c: {} for c in CONDITIONS}
    audit = {c: dict(removed_length_m=0.0, cut_parents=0, removed_part_occurrences=0, boundary_overlap_m=0.0,
                     zero_length_candidate_in_area=0, kept_in_area_m={}, structure_in_area_m={},
                     unresolved_part_occurrences=0, unresolved_ways=[]) for c in CONDITIONS}
    unresolved = {c: set() for c in CONDITIONS}
    parts_in_areas = {}
    for pid, P in parents.items():
        _check_parent(pid, P)
        coords = P.coords
        found = {c: [] for c in CONDITIONS}
        offset = 0.0
        for i, (p, q) in enumerate(zip(P.path[:-1], P.path[1:])):
            (xa, ya), (xb, yb) = coords[i], coords[i + 1]
            plen = math.hypot(xb - xa, yb - ya)
            key = (p, q) if p <= q else (q, p)
            ws = owners.get(key)
            if not ws:
                raise RuleError(f"parent {pid} part {(p, q)}: raw pair has no owner way")
            if p == q and plen > 0.0:
                raise RuleError(f"parent {pid}: positive-length part on one raw node {p}")
            if not any(cls[w] in CANDIDATE_CLASSES for w in ws):
                offset += plen
                continue
            fwd = p <= q
            A, B = ((xa, ya), (xb, yb)) if fwd else ((xb, yb), (xa, ya))
            part = pcache.get(key)
            if part is None:
                part = pcache[key] = physical_part(key, A, B, plen, ws, cls, way_tags, areas, table, ucache)
            elif (part["A"], part["B"]) != (A, B):
                raise RuleError(f"raw pair {key} has two projected positions")
            for c in CONDITIONS:
                if part["zero_in_area"]:
                    audit[c]["zero_length_candidate_in_area"] += 1
                if part["boundary_m"]:
                    audit[c]["boundary_overlap_m"] += part["boundary_m"]
            if part["pieces"]:
                parts_in_areas[key] = part
                for w, k in part["classes"].items():
                    if k == "candidate_structure":
                        final = table.get(w, "UNREGISTERED")
                        for c in CONDITIONS:
                            d = audit[c]["structure_in_area_m"]
                            d[final] = d.get(final, 0.0) + part["interior_m"]
                for c in CONDITIONS:
                    verdict = part["verdict"][c]
                    if verdict == "remove":
                        audit[c]["removed_part_occurrences"] += 1
                        for a, b in part["pieces"]:
                            if not fwd:
                                a, b = plen - b, plen - a
                            a, b = offset + min(max(a, 0.0), plen), offset + min(max(b, 0.0), plen)
                            if b > a:
                                found[c].append((a, b))
                    elif verdict == "keep":
                        for dec in sorted({v for v in part["owner_decisions"][c].values() if v != "remove"}):
                            d = audit[c]["kept_in_area_m"]
                            d[dec] = d.get(dec, 0.0) + part["interior_m"]
                    else:
                        audit[c]["unresolved_part_occurrences"] += 1
                        unresolved[c].update(part["unregistered"])
            offset += plen
        for c in CONDITIONS:
            if found[c]:
                L = parent_length(coords)
                merged = [(min(max(a, 0.0), L), min(max(b, 0.0), L)) for a, b in merge_intervals(found[c])]
                merged = [(a, b) for a, b in merged if b > a]
                if merged:
                    removed[c][pid] = tuple(merged)
                    audit[c]["removed_length_m"] += sum(b - a for a, b in merged)
                    audit[c]["cut_parents"] += 1
    for c in CONDITIONS:
        audit[c]["unresolved_ways"] = sorted(unresolved[c])
    return removed, audit, parts_in_areas


def decision_dependent_ways(parts_in_areas):
    """Unregistered structure ways whose absence from the table leaves a pair unresolved."""
    out = {}
    for p in parts_in_areas.values():
        for w in p["unregistered"]:
            out[w] = out.get(w, False) or any(v == "unresolved" for v in p["verdict"].values())
    return sorted(w for w, dep in out.items() if dep)


def condition_status(area_incomplete_ids, unresolved_ways, removed_for_condition):
    """Status of one station under one condition, in the fixed precedence order."""
    if area_incomplete_ids:
        return "area_incomplete"
    if unresolved_ways:
        return "unclassified_structure"
    if not removed_for_condition:
        return "no_removal"
    return "cut"


def part_summary(part, table):
    return dict(raw_pair=list(part["key"]), interior_m=part["interior_m"], boundary_m=part["boundary_m"],
                area_ids=list(part["area_ids"]), verdict=dict(part["verdict"]),
                owners=[dict(way_id=w, way_class=part["classes"][w], final_class=table.get(w),
                             decision={c: part["owner_decisions"][c][w] for c in CONDITIONS})
                        for w in part["owners"]])


def classification_digest(parts_in_areas):
    """Table-independent fingerprint of the pairs, owners and interior positions in areas."""
    rows = sorted((list(k), p["owners"], [p["classes"][w] for w in p["owners"]],
                   [list(x) for x in p["pieces"]], list(p["area_ids"])) for k, p in parts_in_areas.items())
    return hashlib.sha256(json.dumps(rows, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


# ----------------------------------------------------------------------------- synthetic tests
# Small artificial fixtures only (no OSM data).
RES = {"highway": "residential"}
FOOT = {"highway": "footway"}
SIDEWALK = {"highway": "footway", "footway": "sidewalk"}
BRIDGE = {"highway": "footway", "bridge": "yes"}


def _W(i, tags, nodes):
    return dict(id=i, tags=tags, nodes=list(nodes))


def _P(path, xy):
    return Parent(path=tuple(path), coords=tuple(tuple(map(float, xy[n])) for n in path))


TRI_XY = {1: (0, 0), 2: (100, 0), 3: (50, 50), 6: (50, -30), 7: (150, 0)}
TRI_PARENTS = {"a": _P([1, 2], TRI_XY), "b": _P([1, 3, 2], TRI_XY), "c": _P([1, 6, 2], TRI_XY),
               "d": _P([2, 7], TRI_XY)}
TRI_WAYS = [_W(11, RES, [1, 2]), _W(12, RES, [1, 3, 2]), _W(13, FOOT, [1, 6, 2]), _W(14, RES, [2, 7])]
TRI_AREAS = [("park", box(40, -40, 60, -20))]
TRI_REMOVED = 2 * math.hypot(10, 6)


def test_footway_interior_removed_in_both_conditions():
    removed, audit, parts = decide(TRI_PARENTS, TRI_WAYS, TRI_AREAS, {})
    assert removed["base"] == removed["plus_undetermined"] and list(removed["base"]) == ["c"]
    assert math.isclose(audit["base"]["removed_length_m"], TRI_REMOVED, abs_tol=1e-9)
    (a, b), = removed["base"]["c"]
    assert math.isclose(b - a, TRI_REMOVED, abs_tol=1e-9), "pieces on both sides of node 6 merge"
    assert set(parts) == {(1, 6), (2, 6)}


def test_sidewalk_co_owner_keeps_pair():
    ways = TRI_WAYS + [_W(15, SIDEWALK, [1, 6])]
    removed, audit, parts = decide(TRI_PARENTS, ways, TRI_AREAS, {})
    assert parts[(1, 6)]["verdict"]["base"] == "keep"
    assert parts[(1, 6)]["owner_decisions"]["base"][15] == "keep:kept_sidewalk_crossing"
    assert parts[(2, 6)]["verdict"]["base"] == "remove"
    assert math.isclose(audit["base"]["removed_length_m"], TRI_REMOVED / 2, abs_tol=1e-9)


def test_structure_table_rules():
    ways = [w if w["id"] != 13 else _W(13, BRIDGE, [1, 6, 2]) for w in TRI_WAYS]
    for final, (nb, npu) in {"park_path": (1, 1), "undetermined": (0, 1), "crossing_structure": (0, 0)}.items():
        removed, audit, _ = decide(TRI_PARENTS, ways, TRI_AREAS, {13: final})
        assert (len(removed["base"]), len(removed["plus_undetermined"])) == (nb, npu), final
        assert not audit["base"]["unresolved_ways"]
    removed, audit, parts = decide(TRI_PARENTS, ways, TRI_AREAS, {})
    assert removed == {"base": {}, "plus_undetermined": {}}
    assert audit["base"]["unresolved_ways"] == [13] == audit["plus_undetermined"]["unresolved_ways"]
    assert decision_dependent_ways(parts) == [13]
    co = ways + [_W(15, SIDEWALK, [1, 6, 2])]
    removed, audit, parts = decide(TRI_PARENTS, co, TRI_AREAS, {})
    assert not audit["base"]["unresolved_ways"] and parts[(1, 6)]["unregistered"] == (13,)
    assert all(p["verdict"]["base"] == "keep" for p in parts.values())
    assert decision_dependent_ways(parts) == []


def test_boundary_lying_footway_kept():
    xy = {1: (0, 0), 2: (10, 0)}
    removed, audit, parts = decide({"p": _P([1, 2], xy)}, [_W(21, FOOT, [1, 2])], [("a", box(0, 0, 10, 5))], {})
    assert removed["base"] == {} and parts == {}
    assert math.isclose(audit["base"]["boundary_overlap_m"], 10.0, abs_tol=1e-9)


def test_reverse_orientation_and_merge_across_node():
    xy = {5: (0, 0), 4: (100, 0)}
    removed, _, _ = decide({"r": _P([5, 4], xy)}, [_W(31, FOOT, [4, 5])], [("a", box(20, -5, 40, 5))], {})
    (a, b), = removed["base"]["r"]
    assert math.isclose(a, 20.0, abs_tol=1e-9) and math.isclose(b, 40.0, abs_tol=1e-9)
    xy = {1: (0, 0), 2: (50, 0), 3: (100, 0)}
    removed, _, _ = decide({"m": _P([1, 2, 3], xy)}, [_W(32, FOOT, [1, 2, 3])], [("a", box(40, -5, 60, 5))], {})
    (a, b), = removed["base"]["m"]
    assert math.isclose(a, 40.0, abs_tol=1e-9) and math.isclose(b, 60.0, abs_tol=1e-9)


def test_technical_stops():
    for parents, ways, table in (
            ({"x": _P([1, 2], TRI_XY)}, [_W(41, FOOT, [1, 3])], {}),  # pair without owner
            (TRI_PARENTS, TRI_WAYS, {13: "guess"}),  # unknown final class
            ({"x": Parent((1, 2), ((0.0, 0.0),))}, TRI_WAYS, {})):  # coords do not match path
        try:
            decide(parents, ways, TRI_AREAS, table)
        except RuleError:
            continue
        raise AssertionError("expected RuleError")
    try:
        merge_tables({1: "park_path"}, {1: "undetermined"}, [])
    except RuleError:
        pass
    else:
        raise AssertionError("overlapping supplement must stop")
    try:
        merge_tables({1: "park_path"}, {}, [2])
    except RuleError:
        pass
    else:
        raise AssertionError("uncovered blocking way must stop")


def test_status_precedence_and_incomplete_areas():
    assert condition_status(["x"], [1], {"p": ((0, 1),)}) == "area_incomplete"
    assert condition_status([], [1], {"p": ((0, 1),)}) == "unclassified_structure"
    assert condition_status([], [], {}) == "no_removal"
    assert condition_status([], [], {"p": ((0, 1),)}) == "cut"
    q = [box(0, 0, 10, 10)]
    assert incomplete_area_ids(q, [("in", (5, 5, 20, 20)), ("out", (30, 30, 40, 40))]) == ["in"]


def test_table_loader():
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        good = Path(d) / "t.tsv"
        good.write_text("way_id\tfinal_class\n1\tpark_path\n2\tundetermined\n", encoding="utf-8")
        assert load_structure_table(good) == {1: "park_path", 2: "undetermined"}
        pin = hashlib.sha256(good.read_bytes()).hexdigest()
        assert load_structure_table(good, expected_sha256=pin) == {1: "park_path", 2: "undetermined"}
        for text in ("way_id\tfinal_class\n1\tpark_path\n1\tpark_path\n", "way_id\tclass\n1\tpark_path\n",
                     "way_id\tfinal_class\n1\tmaybe\n"):
            bad = Path(d) / "b.tsv"
            bad.write_text(text, encoding="utf-8")
            try:
                load_structure_table(bad)
            except RuleError:
                continue
            raise AssertionError(text)
        try:
            load_structure_table(good, expected_sha256="0" * 64)
        except RuleError:
            pass
        else:
            raise AssertionError("sha pin must be enforced")


if __name__ == "__main__":
    for _name, _fn in sorted(globals().items()):
        if _name.startswith("test_") and callable(_fn):
            _fn()
            print("PASS", _name)
    print("ALL PASS")
