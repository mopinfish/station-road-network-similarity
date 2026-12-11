"""Calculate 39 station indicators from a saved, already-truncated OSMnx walk graph."""

import argparse
import csv
import hashlib
import json
import time
import zipfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import osmnx as ox
from shapely.geometry import LineString

from .road_measurement import FEATURES, measure


def measure_station(task):
    archive, code, expected, radius = task
    with zipfile.ZipFile(archive) as bundle:
        xml = bundle.read(code + ".graphml")
    if hashlib.sha256(xml).hexdigest() != expected:
        raise ValueError(f"Incorrect graph checksum for station {code}")
    directed = ox.load_graphml(graphml_str=xml.decode("utf-8"))
    network = ox.convert.to_undirected(ox.project_graph(directed, to_crs="EPSG:32654"))
    xy = {n: (attr["x"], attr["y"]) for n, attr in network.nodes(data=True)}
    counts = {n: int(attr["street_count"]) for n, attr in network.nodes(data=True)}
    for _, attr in network.nodes(data=True):
        attr["kind"] = "real"
    parents = {}
    for u, v, key, edge in network.edges(keys=True, data=True):
        line = edge.get("geometry")
        if line is None:
            line = LineString([xy[u], xy[v]])
        edge.update(geometry=line, length=line.length)
        parents[u, v, key] = dict(u=u, v=v, length_m=line.length, is_self_loop=(u == v))
    # The walk extraction uses nodal cutoff. Every retained edge is complete at baseline.
    restored = dict(
        measurement=network,
        xy=xy,
        parents=parents,
        street_counts=counts,
        reach={key: {"status": "complete"} for key in parents},
        radius=radius,
    )
    result = measure(restored)
    return {"g_cd": code, **result["values"]}


def run(data, radius, stations, workers, output):
    if output.exists():
        raise FileExistsError(output)
    if workers < 1:
        raise ValueError("workers must be positive")
    manifest = json.loads((data / f"walk_{radius}.json").read_text())
    archive = data / f"walk_{radius}.zip"
    with archive.open("rb") as handle:
        if hashlib.file_digest(handle, "sha256").hexdigest() != manifest["sha256"]:
            raise ValueError("Incorrect archive checksum")
    codes = sorted(stations or manifest["members"])
    if len(codes) != len(set(codes)) or set(codes) - set(manifest["members"]):
        raise ValueError("Duplicate or unknown station")
    jobs = [(archive, code, manifest["members"][code], radius) for code in codes]
    start = time.monotonic()
    with ProcessPoolExecutor(max_workers=workers) as pool:
        rows = list(pool.map(measure_station, jobs))
    with output.open("x", newline="") as handle:
        writer = csv.DictWriter(
            handle, ["g_cd", *FEATURES], delimiter="\t", lineterminator="\n"
        )
        writer.writeheader()
        writer.writerows(rows)
    print(
        f"{len(rows)} stations at {radius} m; {time.monotonic() - start:.1f} seconds",
        flush=True,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=Path("data/walk_roads"))
    parser.add_argument("--radius", type=int, choices=(600, 800, 1000), default=800)
    parser.add_argument(
        "--station",
        action="append",
        help="Repeat for selected station group codes; omit for all 615",
    )
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    run(args.data, args.radius, args.station, args.workers, args.output)
