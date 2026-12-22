"""Recompute the reconstruction-district inputs of the walk revision from public files.

For the 615 station groups, a station is inside when the union of the Tokyo land
readjustment polygons covers its representative point in EPSG:32654. The boundary
counts as inside. For each inside station, the 800 m walk graph is projected and made
undirected, and the length of every edge is split into the part inside the area and
the total. ``data/walk/station_geography.tsv`` is read only as the expected values for
the final comparison; nothing computed here depends on it.

Inputs (relative to the repository root):
  data/supplement/station_representatives.tsv, data/supplement/tmu_land_readjustment_20231208.geojson
  data/walk_roads/walk_800.zip with data/walk_roads/walk_800.json
  data/walk/metrics_800.tsv (total-length cross-check) and data/walk/station_geography.tsv (expected)

Area rule: each Polygon feature is projected vertex by vertex from EPSG:6668 to
EPSG:32654 with always_xy=True, with no densifying, repair or buffer. Invalid input stops.
Length rule: an edge without saved geometry is the straight segment between its nodes;
covered edges add their full length, and crossing edges add the length of their
intersection with the union.

    python -m paper1.walk_region --output region-geography.tsv
    python -m paper1.walk_region --self-test
"""

import argparse
import hashlib
import json
import math
import tempfile
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd

SOURCE_CRS = "EPSG:6668"
TARGET_CRS = "EPSG:32654"
RADIUS = 800
N_STATIONS = 615
N_INSIDE = 44
N_POLYGONS = 69
N_DISTRICTS = 65
ABS_TOL_M = 1e-6
REL_TOL = 1e-9
COORD_TOL_M = 1e-6
TOTAL_TOL_M = 1e-5
POLYGON_FILE = "tmu_land_readjustment_20231208.geojson"
REPRESENTATIVE_FILE = "station_representatives.tsv"
GEOGRAPHY_COLUMNS = (
    "g_cd", "x_m", "y_m", "inside_region", "regional_length_m", "total_length_m",
)
LENGTH_COLUMNS = ("regional_length_m", "total_length_m")


class RegionError(RuntimeError):
    """Input, geometry or agreement failure: stop, never a silent fallback."""


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    with Path(path).open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def close(a, b):
    """Elementwise agreement abs 1e-6 m + rel 1e-9 (NaN never agrees)."""
    a, b = np.asarray(a, dtype=float), np.asarray(b, dtype=float)
    return np.abs(a - b) <= ABS_TOL_M + REL_TOL * np.maximum(np.abs(a), np.abs(b))


def read_table(path, **kwargs):
    return pd.read_csv(
        path, sep="\t", dtype={"g_cd": str}, float_precision="round_trip", **kwargs
    )


# ------------------------------------------------------------------ area and membership
def area_union(geojson, *, n_polygons=N_POLYGONS, n_districts=N_DISTRICTS):
    """GeoJSON dict in EPSG:6668 -> union of its polygons in EPSG:32654."""
    from pyproj import Transformer
    from shapely.geometry import Polygon
    from shapely.ops import unary_union

    crs = ((geojson.get("crs") or {}).get("properties") or {}).get("name")
    if crs != SOURCE_CRS:
        raise RegionError(f"area CRS {crs!r} is not {SOURCE_CRS}")
    features = geojson.get("features") or []
    if len(features) != n_polygons:
        raise RegionError(f"{len(features)} area features, expected {n_polygons}")
    transformer = Transformer.from_crs(SOURCE_CRS, TARGET_CRS, always_xy=True)
    polygons, numbers = [], set()
    for k, feature in enumerate(features):
        geometry = feature.get("geometry") or {}
        if geometry.get("type") != "Polygon" or not geometry.get("coordinates"):
            raise RegionError(f"area feature {k} is not a Polygon")
        rings = []
        for ring in geometry["coordinates"]:
            xs, ys = transformer.transform([c[0] for c in ring], [c[1] for c in ring])
            points = [(float(x), float(y)) for x, y in zip(xs, ys)]
            if not all(math.isfinite(v) for p in points for v in p):
                raise RegionError(f"area feature {k}: non-finite projected vertex")
            rings.append(points)
        try:
            polygon = Polygon(rings[0], rings[1:])
        except ValueError as exc:
            raise RegionError(f"area feature {k}: {exc}") from exc
        if polygon.is_empty or not polygon.is_valid:
            raise RegionError(f"area feature {k}: invalid polygon (not repaired)")
        polygons.append(polygon)
        numbers.add((feature.get("properties") or {}).get("Number"))
    if None in numbers or len(numbers) != n_districts:
        raise RegionError(f"{len(numbers)} district numbers, expected {n_districts}")
    union = unary_union(polygons)
    if union.is_empty or not union.is_valid:
        raise RegionError("area union is empty or invalid")
    return union


def membership(union, points):
    """{g_cd: (x, y)} in EPSG:32654 -> {g_cd: (inside, on_boundary)}; boundary is inside."""
    from shapely.geometry import Point

    boundary = union.boundary
    result = {}
    for code, (x, y) in points.items():
        if not (math.isfinite(x) and math.isfinite(y)):
            raise RegionError(f"station {code}: non-finite representative point")
        point = Point(x, y)
        result[code] = (bool(union.covers(point)), bool(boundary.intersects(point)))
    return result


# ------------------------------------------------------------------ road lengths
def projected_network(xml):
    """Saved directed GraphML text -> undirected street network in EPSG:32654."""
    import osmnx as ox

    directed = ox.load_graphml(graphml_str=xml)
    return ox.convert.to_undirected(ox.project_graph(directed, to_crs=TARGET_CRS))


def edge_lengths(network, union, prepared=None):
    """Projected undirected multigraph -> (length inside the union, total length)."""
    from shapely.geometry import LineString
    from shapely.prepared import prep

    prepared = prep(union) if prepared is None else prepared
    total = covered = 0.0
    for u, v, edge in network.edges(data=True):
        line = edge.get("geometry")
        if line is None:
            line = LineString(
                [(network.nodes[k]["x"], network.nodes[k]["y"]) for k in (u, v)]
            )
        length = float(line.length)
        if not math.isfinite(length):
            raise RegionError(f"edge {u}-{v}: non-finite length")
        total += length
        if prepared.covers(line):
            covered += length
        elif prepared.intersects(line):
            covered += float(line.intersection(union).length)
    if not (0.0 <= covered <= total + TOTAL_TOL_M):
        raise RegionError(f"inside length {covered} outside [0, {total}]")
    return covered, total


def read_graph(bundle, code, expected_sha):
    xml = bundle.read(code + ".graphml")
    if sha256_bytes(xml) != expected_sha:
        raise RegionError(f"Incorrect graph checksum for station {code}")
    return xml.decode("utf-8")


# ------------------------------------------------------------------ public inputs
def check_supplement(supplement):
    manifest = json.loads((supplement / "manifest.json").read_text())
    for name in (REPRESENTATIVE_FILE, POLYGON_FILE):
        entry = manifest["files"].get(f"data/supplement/{name}")
        if entry is None or sha256_file(supplement / name) != entry["sha256"]:
            raise RegionError(f"Supplement fingerprint mismatch: {name}")


def check_walk_inputs(walk, names):
    fingerprints = json.loads((walk / "input_sha256.json").read_text())
    for name in names:
        if name not in fingerprints or sha256_file(walk / name) != fingerprints[name]:
            raise RegionError(f"Walk input fingerprint mismatch: {name}")


def load_representatives(path, n_stations=N_STATIONS):
    frame = read_table(path).set_index("g_cd")
    if not frame.index.is_unique or len(frame) != n_stations:
        raise RegionError(f"Expected {n_stations} unique station codes in {path.name}")
    frame = frame.sort_index()[["centroid_x_m", "centroid_y_m"]]
    if not np.isfinite(frame.to_numpy(dtype=float)).all():
        raise RegionError("Non-finite representative coordinate")
    return frame


def compute(
    walk_roads=Path("data/walk_roads"),
    supplement=Path("data/supplement"),
    walk=Path("data/walk"),
    n_stations=N_STATIONS,
):
    """Public inputs -> station table in the column order of station_geography.tsv."""
    from shapely.prepared import prep

    check_supplement(supplement)
    check_walk_inputs(walk, [f"metrics_{RADIUS}.tsv"])
    stations = load_representatives(supplement / REPRESENTATIVE_FILE, n_stations)
    union = area_union(json.loads((supplement / POLYGON_FILE).read_text()))
    prepared = prep(union)
    flags = membership(
        union,
        {g: (r.centroid_x_m, r.centroid_y_m) for g, r in stations.iterrows()},
    )
    manifest = json.loads((walk_roads / f"walk_{RADIUS}.json").read_text())
    archive = walk_roads / f"walk_{RADIUS}.zip"
    if manifest.get("radius_m") != RADIUS or sha256_file(archive) != manifest["sha256"]:
        raise RegionError("Incorrect walk graph archive or manifest")
    if set(manifest["members"]) != set(stations.index):
        raise RegionError("Graph archive members differ from the representative codes")
    metrics = read_table(
        walk / f"metrics_{RADIUS}.tsv", usecols=["g_cd", "total_edge_length_L"]
    ).set_index("g_cd")
    if not metrics.index.is_unique or set(metrics.index) != set(stations.index):
        raise RegionError("Measured table differs from the representative codes")
    rows = []
    with zipfile.ZipFile(archive) as bundle:
        for code, point in stations.iterrows():
            inside = flags[code][0]
            covered = total = math.nan
            if inside:
                xml = read_graph(bundle, code, manifest["members"][code])
                covered, total = edge_lengths(projected_network(xml), union, prepared)
                saved = float(metrics.at[code, "total_edge_length_L"])
                if not abs(total - saved) < TOTAL_TOL_M:
                    raise RegionError(
                        f"station {code}: total length {total} != measured {saved}"
                    )
            rows.append(
                dict(
                    g_cd=code,
                    x_m=float(point.centroid_x_m),
                    y_m=float(point.centroid_y_m),
                    inside_region=int(inside),
                    regional_length_m=covered,
                    total_length_m=total,
                )
            )
    return pd.DataFrame(rows, columns=list(GEOGRAPHY_COLUMNS)).set_index("g_cd")


# ------------------------------------------------------------------ comparison
def load_expected(path):
    frame = read_table(path).set_index("g_cd")
    if list(frame.columns) != list(GEOGRAPHY_COLUMNS[1:]) or not frame.index.is_unique:
        raise RegionError(f"Unexpected schema or duplicate codes in {Path(path).name}")
    return frame.sort_index()


def compare(observed, expected, n_inside=N_INSIDE):
    """Match recomputed membership and lengths to the expected table by station code."""
    observed, expected = observed.sort_index(), expected.sort_index()
    if not observed.index.equals(expected.index):
        raise RegionError("Station codes differ from the expected table")
    got = observed["inside_region"].to_numpy(dtype=int)
    want = expected["inside_region"].to_numpy(dtype=int)
    if not np.isin(want, (0, 1)).all():
        raise RegionError("Expected membership is not 0/1")
    if not np.array_equal(got, want):
        codes = list(expected.index[got != want])
        raise RegionError(f"Membership differs at {len(codes)} stations: {codes}")
    if int(got.sum()) != n_inside:
        raise RegionError(f"{int(got.sum())} inside stations, expected {n_inside}")
    xy = ["x_m", "y_m"]
    coord_gap = float(
        np.max(np.abs(observed[xy].to_numpy(float) - expected[xy].to_numpy(float)))
    )
    if not coord_gap <= COORD_TOL_M:
        raise RegionError(f"Representative coordinates differ by {coord_gap} m")
    inside = want.astype(bool)
    gaps = {}
    for column in LENGTH_COLUMNS:
        a = observed[column].to_numpy(dtype=float)
        b = expected[column].to_numpy(dtype=float)
        for label, values in (("observed", a), ("expected", b)):
            if not (np.isfinite(values[inside]).all() and np.isnan(values[~inside]).all()):
                raise RegionError(f"{label} {column}: values must exist only inside")
        bad = ~close(a[inside], b[inside])
        if bad.any():
            codes = list(expected.index[inside][bad])
            raise RegionError(f"{column} differs at {codes}")
        gaps[column] = float(np.max(np.abs(a[inside] - b[inside]))) if inside.any() else 0.0
    ratio = observed["regional_length_m"][inside] / observed["total_length_m"][inside]
    if ((ratio < 0) | (ratio > 1 + REL_TOL)).any():
        raise RegionError("Inside length exceeds total length")
    return {
        "stations": int(len(expected)),
        "inside_stations": int(got.sum()),
        "max_coordinate_difference_m": coord_gap,
        "max_length_difference_m": gaps,
    }


# ------------------------------------------------------------------ artificial tests
def _raises(error, func, *args, **kwargs):
    try:
        func(*args, **kwargs)
    except error:
        return
    raise AssertionError(f"{func.__name__} did not raise {error.__name__}")


def _square(lon, lat, size, number):
    ring = [
        [lon, lat], [lon + size, lat], [lon + size, lat + size],
        [lon, lat + size], [lon, lat],
    ]
    return {
        "type": "Feature",
        "properties": {"Number": number},
        "geometry": {"type": "Polygon", "coordinates": [ring]},
    }


def _geojson(features, crs=SOURCE_CRS):
    return {
        "type": "FeatureCollection",
        "crs": {"type": "name", "properties": {"name": crs}},
        "features": features,
    }


def test_area_union_projects_and_checks_counts():
    from shapely.geometry import Point

    features = [_square(139.70, 35.60, 0.01, 1), _square(139.75, 35.60, 0.01, 2)]
    union = area_union(_geojson(features), n_polygons=2, n_districts=2)
    assert union.geom_type == "MultiPolygon" and len(union.geoms) == 2
    assert 1.5e6 < union.area < 2.5e6  # two ~0.9 km x 1.1 km squares in m^2
    from pyproj import Transformer

    x, y = Transformer.from_crs(SOURCE_CRS, TARGET_CRS, always_xy=True).transform(
        139.705, 35.605
    )
    assert union.covers(Point(x, y))
    _raises(RegionError, area_union, _geojson(features, "EPSG:4326"),
            n_polygons=2, n_districts=2)
    _raises(RegionError, area_union, _geojson(features), n_polygons=3, n_districts=2)
    _raises(RegionError, area_union, _geojson(features), n_polygons=2, n_districts=1)
    bowtie = _square(139.70, 35.60, 0.01, 1)
    bowtie["geometry"]["coordinates"] = [
        [[139.70, 35.60], [139.71, 35.61], [139.71, 35.60], [139.70, 35.61],
         [139.70, 35.60]]
    ]
    _raises(RegionError, area_union, _geojson([bowtie]), n_polygons=1, n_districts=1)


def test_membership_includes_boundary():
    from shapely.geometry import box

    flags = membership(
        box(0, 0, 10, 10), {"in": (5.0, 5.0), "edge": (10.0, 3.0), "out": (11.0, 5.0)}
    )
    assert flags == {"in": (True, False), "edge": (True, True), "out": (False, False)}
    _raises(RegionError, membership, box(0, 0, 1, 1), {"bad": (math.nan, 0.0)})


def test_edge_lengths_split_inside_and_total():
    import networkx as nx
    from shapely.geometry import LineString, box

    graph = nx.MultiGraph()
    for node, (x, y) in {1: (2, 2), 2: (8, 2), 3: (5, 5), 4: (15, 5), 5: (20, 20),
                         6: (25, 20), 7: (10, 0)}.items():
        graph.add_node(node, x=float(x), y=float(y))
    graph.add_edge(1, 2, geometry=LineString([(2, 2), (2, 8), (8, 8), (8, 2)]))  # 18 in
    graph.add_edge(1, 2)  # parallel straight edge, 6 in
    graph.add_edge(3, 4)  # crosses x=10: 5 in of 10
    graph.add_edge(5, 6)  # 5 out
    graph.add_edge(2, 7, geometry=LineString([(8, 2), (10, 0)]))  # touches corner, in
    covered, total = edge_lengths(graph, box(0, 0, 10, 10))
    diagonal = math.hypot(2, 2)
    assert math.isclose(total, 18 + 6 + 10 + 5 + diagonal, rel_tol=0, abs_tol=1e-12)
    assert math.isclose(covered, 18 + 6 + 5 + diagonal, rel_tol=0, abs_tol=1e-12)
    assert edge_lengths(nx.MultiGraph(), box(0, 0, 1, 1)) == (0.0, 0.0)


def _expected_frame():
    return pd.DataFrame(
        {
            "x_m": [1.0, 2.0, 3.0],
            "y_m": [4.0, 5.0, 6.0],
            "inside_region": [0, 1, 1],
            "regional_length_m": [math.nan, 50.0, 0.0],
            "total_length_m": [math.nan, 100.0, 80.0],
        },
        index=pd.Index(["0300", "0100", "0200"], name="g_cd"),
    )


def test_compare_accepts_tolerance_and_rejects_differences():
    expected = _expected_frame()
    observed = expected.iloc[::-1].copy()
    observed.loc["0100", "total_length_m"] += 5e-8
    observed.loc["0300", "x_m"] += 1e-9
    result = compare(observed, expected, n_inside=2)
    assert result["stations"] == 3 and result["inside_stations"] == 2
    assert 0 < result["max_length_difference_m"]["total_length_m"] <= 1e-7
    changes = [
        lambda f: f.assign(inside_region=[1, 1, 1]),
        lambda f: f.assign(total_length_m=[math.nan, 100.0 + 2e-6, 80.0]),
        lambda f: f.assign(regional_length_m=[1.0, 50.0, 0.0]),
        lambda f: f.assign(regional_length_m=[math.nan, math.nan, 0.0]),
        lambda f: f.assign(y_m=[4.0, 5.0 + 1e-5, 6.0]),
        lambda f: f.iloc[:2],
    ]
    for change in changes:
        _raises(RegionError, compare, change(expected.copy()), expected, n_inside=2)
    _raises(RegionError, compare, expected.copy(), expected, n_inside=3)


def test_expected_table_schema_is_checked():
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "geography.tsv"
        frame = _expected_frame().reset_index()
        frame.to_csv(path, sep="\t", index=False)
        loaded = load_expected(path)
        assert list(loaded.index) == ["0100", "0200", "0300"]
        frame.drop(columns="y_m").to_csv(path, sep="\t", index=False)
        _raises(RegionError, load_expected, path)


def self_test():
    tests = [
        test_area_union_projects_and_checks_counts,
        test_membership_includes_boundary,
        test_edge_lengths_split_inside_and_total,
        test_compare_accepts_tolerance_and_rejects_differences,
        test_expected_table_schema_is_checked,
    ]
    for test in tests:
        test()
    return {"artificial_tests": len(tests)}


# ------------------------------------------------------------------ command line
def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    cli.add_argument("--self-test", action="store_true")
    cli.add_argument("--output", type=Path)
    cli.add_argument("--walk-roads", type=Path, default=Path("data/walk_roads"))
    cli.add_argument("--supplement", type=Path, default=Path("data/supplement"))
    cli.add_argument("--walk", type=Path, default=Path("data/walk"))
    args = cli.parse_args(argv)
    if args.self_test:
        print(json.dumps(self_test(), indent=2))
        return
    if args.output is None:
        cli.error("--output is required unless --self-test is given")
    if args.output.exists():
        raise FileExistsError(args.output)
    observed = compute(args.walk_roads, args.supplement, args.walk)
    with args.output.open("x", newline="") as handle:
        observed.reset_index().to_csv(
            handle, sep="\t", index=False, lineterminator="\n", float_format="%.17g"
        )
    check_walk_inputs(args.walk, ["station_geography.tsv"])
    result = compare(observed, load_expected(args.walk / "station_geography.tsv"))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
