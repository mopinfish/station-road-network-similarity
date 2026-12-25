"""Audit station-pair distances and the figure-2 pair draw against walk_analysis output.

Run from the public repository root:
    python -m paper1.walk_audit --results results-walk --output walk-audit.json

Replays the pair draw of the adopted freeze protocol (seed and explicit exclusions are
frozen constants below): in each stratum the first pair in shuffled order that is not
explicitly excluded is selected, and its rank is checked against the presented rank.
The non-public manuscript/dialogue text filters are not re-run here.
"""

import argparse
import hashlib
import json
import math
import random
import sys
from pathlib import Path

import numpy as np
import pandas as pd

SEED = 20261130
# Explicit exclusions of the adopted blind-selection freeze (43 unordered pairs, codes ascending).
_EXCLUDED = """
1130101-1130208 1130102-1130208 1130208-1130220 1130208-1130225 1130208-1130227
1130208-2200701 1130208-2300101 1130208-2400208 1130208-2800109 1130208-2800208
1130208-2800217 1130208-2800511 1130208-2800610 1130208-2800622 1130208-9930101
1130208-9930102 1130208-9930121 1130208-9931103 1130319-9930129 1131222-9930114
1131312-2800610 1131313-2700104 1131322-2800110 1131517-1132110 1132005-2600604
2200108-9930106 2200115-9931110 2201003-2300302 2400110-2800507 2400111-2500125
2400127-2800901 2400603-2800103 2400612-9930417 2500111-2600504 2500117-9930524
2600203-9930120 2600205-2600510 2600513-2800226 2700205-9933403 2700206-9930316
2800318-9930517 2800908-9930410 2800917-9930319
"""
EXPLICIT_EXCLUSIONS = frozenset(
    tuple(sorted(token.split("-"))) for token in _EXCLUDED.split()
)

# Reference values from the adopted proximity analysis (representatives in EPSG:32654).
MAX_REL_ERROR = 0.00027810726726981683
EXPECTED = dict(
    near_pairs=1959,
    near_stations=587,
    far_candidate_range=[594, 614],
    ellipsoid_flips=0,
    top_k={"10": dict(near_slots=467, stations_with_near=270, ties_at_k=0)},
)
N_STATIONS, N_PAIRS = 615, 615 * 614 // 2
# Ranks of the six presented pairs, in presentation order.
PRESENTED_RANKS = [187554, 316, 1418, 93683, 188397, 94659]


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read_table(path, index=None):
    frame = pd.read_csv(
        path, sep="\t", dtype=str if index is None else {index: str}, float_precision="round_trip"
    )
    return frame if index is None else frame.set_index(index)


def rank_pairs(values, i, j):
    """1-based rank of every pair: cosine descending, then codes ascending."""
    order = np.lexsort((j, i, -values))
    rank = np.empty(len(values), dtype=np.int64)
    rank[order] = np.arange(1, len(values) + 1)
    return order, rank


def mismatches(observed, expected, path=""):
    found = []
    for key, want in expected.items():
        have = observed.get(key)
        here = f"{path}/{key}"
        if isinstance(want, dict):
            found += mismatches(have, want, here)
        elif have != want:
            found.append(dict(at=here, observed=have, expected=want))
    return found


def jsonable(value):
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating,)):
        return float(value)
    if isinstance(value, (np.bool_,)):
        return bool(value)
    if isinstance(value, np.ndarray):
        return value.tolist()
    raise TypeError(type(value))


def audit(results, data, reference):
    from pyproj import Geod, Transformer

    checks = []

    def add(name, ok, detail=None):
        checks.append(dict(name=name, passed=bool(ok), detail=detail))

    # ---- inputs -----------------------------------------------------------------
    manifest = json.loads((data / "input_sha256.json").read_text())
    files = {
        "station_geography.tsv": data / "station_geography.tsv",
        "illustrated_pairs.tsv": data / "illustrated_pairs.tsv",
    }
    add(
        "input fingerprints",
        all(sha256(p) == manifest[name] for name, p in files.items()),
        {name: sha256(p) for name, p in files.items()},
    )
    geo = read_table(files["station_geography.tsv"], "g_cd").sort_index()
    ids = np.array(geo.index)
    n = len(ids)
    xy = geo[["x_m", "y_m"]].to_numpy(dtype=float)
    add(
        "station population",
        n == N_STATIONS and len(set(ids)) == n and bool(np.isfinite(xy).all()),
        n,
    )
    sim = np.load(results / "similarity.npy", allow_pickle=False)
    ref_sim = np.load(reference / "similarity.npy", allow_pickle=False)
    add(
        "similarity matrix shape/symmetry/diagonal",
        sim.shape == (n, n)
        and bool(np.isfinite(sim).all())
        and float(np.abs(sim - sim.T).max()) < 1e-12
        and float(np.abs(np.diag(sim) - 1).max()) < 1e-12,
    )
    add(
        "results matrix equals frozen reference matrix",
        ref_sim.shape == sim.shape and float(np.abs(sim - ref_sim).max()) <= 1e-12,
        float(np.abs(sim - ref_sim).max()),
    )
    top10 = read_table(results / "top10.tsv")
    add("top10 station order", top10.g_cd.tolist() == ids.tolist())

    # ---- distances: all pairs, UTM plane vs WGS84 ellipsoid ----------------------
    i, j = np.triu_indices(n, 1)
    m = len(i)
    add("pair count", m == N_PAIRS, m)
    plane = np.array(
        [math.hypot(xy[b, 0] - xy[a, 0], xy[b, 1] - xy[a, 1]) for a, b in zip(i.tolist(), j.tolist())]
    )
    lon, lat = Transformer.from_crs("EPSG:32654", "EPSG:4326", always_xy=True).transform(
        xy[:, 0], xy[:, 1]
    )
    lon, lat = np.asarray(lon, float), np.asarray(lat, float)
    _, _, ell = Geod(ellps="WGS84").inv(lon[i], lat[i], lon[j], lat[j])
    ell = np.abs(np.asarray(ell, float))
    add("all distances finite and positive", bool(np.isfinite(plane).all() and np.isfinite(ell).all() and (plane > 0).all() and (ell > 0).all()))
    add("math.hypot equals numpy hypot", float(np.abs(plane - np.hypot(xy[j, 0] - xy[i, 0], xy[j, 1] - xy[i, 1])).max()) < 1e-6)
    rel = (plane - ell) / ell
    distance_summary = dict(
        max_abs_relative_error=float(np.abs(rel).max()),
        mean_relative_error=float(rel.mean()),
        min_relative_error=float(rel.min()),
        max_relative_error=float(rel.max()),
        closest_margin_to_1600_m=dict(
            plane=float(np.abs(plane - 1600).min()), ellipsoid=float(np.abs(ell - 1600).min())
        ),
    )
    add(
        "maximum relative distance error",
        abs(distance_summary["max_abs_relative_error"] - MAX_REL_ERROR) < 1e-9,
        distance_summary["max_abs_relative_error"],
    )

    dist = np.zeros((n, n))
    dist[i, j] = dist[j, i] = plane
    eye = np.eye(n, dtype=bool)
    other = [np.delete(np.arange(n), s) for s in range(n)]
    order_by_station = [o[np.lexsort((o, -sim[s, o]))] for s, o in enumerate(other)]
    listed = top10.drop(columns="g_cd").to_numpy()
    index = {g: k for k, g in enumerate(ids)}
    add(
        "top10.tsv equals recomputed neighbours",
        bool(
            all(
                listed[s].tolist() == ids[order_by_station[s][:10]].tolist() for s in range(n)
            )
        ),
    )
    listed_idx = np.vectorize(index.get)(listed)

    proximity = {}
    for threshold in (1600,):
        near = (dist <= threshold) & ~eye
        far_count = near.size and (n - 1 - near.sum(axis=1))
        stats = {k: dict(near_slots=0, stations_with_near=0, ties_at_k=0) for k in (10,)}
        for s in range(n):
            rank = order_by_station[s]
            if (~near[s, rank]).sum() < 10:
                raise ValueError("Too few far candidates")
            for k in stats:
                hits = int(near[s, rank[:k]].sum())
                stats[k]["near_slots"] += hits
                stats[k]["stations_with_near"] += int(hits > 0)
                stats[k]["ties_at_k"] += int(sim[s, rank[k - 1]] == sim[s, rank[k]])
        flips = (plane <= threshold) != (ell <= threshold)
        summary = dict(
            near_pairs=int((plane <= threshold).sum()),
            near_stations=int(near.any(axis=1).sum()),
            far_candidate_range=[int(far_count.min()), int(far_count.max())],
            ellipsoid_flips=int(flips.sum()),
            flips_plane_only=int(((plane <= threshold) & ~(ell <= threshold)).sum()),
            flips_ellipsoid_only=int(((ell <= threshold) & ~(plane <= threshold)).sum()),
            top_k={str(k): v for k, v in stats.items()},
        )
        proximity[str(threshold)] = summary
        diff = mismatches(summary, EXPECTED)
        add(f"proximity summary at {threshold} m matches adopted analysis", not diff, diff)
        add(f"near pair count is symmetric at {threshold} m", int(near.sum()) == 2 * summary["near_pairs"])
        file_slots = int(near[np.arange(n)[:, None], listed_idx].sum())
        add(
            f"near slots in top-10 recounted from top10.tsv at {threshold} m",
            file_slots == summary["top_k"]["10"]["near_slots"],
            file_slots,
        )

    # ---- figure 2: replay the pair draw -----------------------------------------
    values = sim[i, j]
    order, rank = rank_pairs(values, i, j)
    add(
        "lexsort ranking equals python tuple ranking",
        order.tolist()
        == sorted(range(m), key=lambda p, v=values.tolist(): (-v[p], int(i[p]), int(j[p]))),
    )
    _, ref_rank = rank_pairs(ref_sim[i, j], i, j)

    public = read_table(files["illustrated_pairs.tsv"]).sort_values("pair")
    public_pairs = [tuple(p) for p in zip(public.left_id, public.right_id)]
    pair_index = lambda a, b: (
        index[a] * n - index[a] * (index[a] + 1) // 2 + index[b] - index[a] - 1
    )
    public_index = [pair_index(a, b) for a, b in public_pairs]
    add(
        "public pairs are valid and ascending in code",
        all(i[p] == index[a] and j[p] == index[b] for p, (a, b) in zip(public_index, public_pairs)),
    )
    public_ranks = [int(rank[p]) for p in public_index]
    add(
        "public pair ranks identical under results and reference matrix",
        public_ranks == [int(ref_rank[p]) for p in public_index],
        public_ranks,
    )
    add("public pairs are not explicitly excluded", not any(p in EXPLICIT_EXCLUSIONS for p in public_pairs))

    width = (m + 99) // 100
    mid = (m - width) // 2
    bands = [(0, width), (mid, mid + width), (m - width, m)]
    strata = []
    for lo, hi in bands:
        split = (lo + hi + 1) // 2
        strata += [(lo, split), (split, hi)]
    owner = {}
    for number, rk in zip(public["pair"], public_ranks):
        stratum = [s for s, (a, b) in enumerate(strata) if a <= rk - 1 < b]
        owner.setdefault(stratum[0], []).append((number, rk))
    add(
        "each of the six strata holds exactly one public pair",
        sorted(owner) == list(range(6)) and all(len(v) == 1 for v in owner.values()),
        {s: v for s, v in owner.items()},
    )

    add("public pair ranks equal presented ranks", public_ranks == PRESENTED_RANKS, public_ranks)
    rng = random.Random(SEED)
    replay, picks = [], []
    for st, (lo, hi) in enumerate(strata):
        positions = list(range(lo, hi))
        rng.shuffle(positions)
        trials = []
        for position in positions:
            p = int(order[position])
            pair = (str(ids[i[p]]), str(ids[j[p]]))
            excluded = pair in EXPLICIT_EXCLUSIONS
            trials.append(
                dict(
                    trial=len(trials) + 1,
                    rank=position + 1,
                    pair=list(pair),
                    status="explicit_exclusion" if excluded else "first_adopted",
                )
            )
            if not excluded:
                picks.append((position + 1, *pair))
                break
        adopted = trials[-1]["status"] == "first_adopted"
        replay.append(
            dict(
                stratum=st,
                rank_range=[lo + 1, hi],
                trials=trials,
                explicit_skips=sum(t["status"] == "explicit_exclusion" for t in trials),
                adopted_rank=trials[-1]["rank"] if adopted else None,
            )
        )
    first_ranks = [r["adopted_rank"] for r in replay]
    presented_by_stratum = [
        next((r for r in PRESENTED_RANKS if a <= r - 1 < b), None) for a, b in strata
    ]
    add("six strata each first-adopted a pair", len(picks) == 6 and all(len(r["trials"]) == 1 for r in replay))
    add(
        "first non-excluded pair of each stratum is at the presented rank",
        first_ranks == presented_by_stratum,
        dict(first_adopted=first_ranks, presented=presented_by_stratum),
    )
    rng.shuffle(picks)
    adoption = [
        dict(observation=f"{k:02d}", rank=r, pair=[a, b]) for k, (r, a, b) in enumerate(picks, 1)
    ]
    add(
        "adoption order ranks equal presented ranks",
        [p["rank"] for p in adoption] == PRESENTED_RANKS,
        [p["rank"] for p in adoption],
    )
    add(
        "adoption order equals public illustrated_pairs order",
        [tuple(p["pair"]) for p in adoption] == public_pairs,
        adoption,
    )

    return dict(
        stations=n,
        pairs=m,
        distance=distance_summary,
        proximity=proximity,
        figure2=dict(
            seed=SEED,
            explicit_exclusion_count=len(EXPLICIT_EXCLUSIONS),
            bands=[list(b) for b in bands],
            strata_rank_ranges=[[a + 1, b] for a, b in strata],
            public_pair_ranks=dict(zip(public["pair"], public_ranks)),
            strata=replay,
            adoption_order=adoption,
            presented_ranks=PRESENTED_RANKS,
            note="The non-public manuscript/dialogue text filters are not re-run here.",
        ),
        checks=checks,
        inputs={
            "results/similarity.npy": sha256(results / "similarity.npy"),
            "results/top10.tsv": sha256(results / "top10.tsv"),
            "walk_reference/similarity.npy": sha256(reference / "similarity.npy"),
            **{f"walk/{k}": sha256(v) for k, v in files.items()},
        },
        versions=dict(
            python=sys.version.split()[0],
            numpy=np.__version__,
            pandas=pd.__version__,
            pyproj=__import__("pyproj").__version__,
        ),
        passed=all(c["passed"] for c in checks),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, required=True, help="walk_analysis output directory")
    parser.add_argument("--output", type=Path, required=True, help="new JSON file")
    parser.add_argument("--data", type=Path, default=Path("data/walk"))
    parser.add_argument("--reference", type=Path, default=Path("data/walk_reference"))
    args = parser.parse_args()
    if args.output.exists():
        parser.error(f"{args.output} already exists")
    report = audit(args.results, args.data, args.reference)
    with args.output.open("x") as stream:
        json.dump(report, stream, indent=2, ensure_ascii=False, allow_nan=False, default=jsonable)
        stream.write("\n")
    failed = [c["name"] for c in report["checks"] if not c["passed"]]
    print(json.dumps(dict(passed=report["passed"], failed=failed), indent=2))
    sys.exit(0 if report["passed"] else 1)
