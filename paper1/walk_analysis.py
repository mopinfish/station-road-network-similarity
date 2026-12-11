"""Reproduce the walk-network revision from measured station indicator tables."""

import argparse
import hashlib
from itertools import combinations
import json
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.spatial.distance import cdist
from scipy.stats import spearmanr

from . import main_analysis, regional_distance


def feature_selection(frame, categories):
    """Rank the 29 candidates, then take the shortest prefix spanning six categories."""
    x = frame.to_numpy()
    span = np.ptp(x, axis=0)
    if not np.isfinite(x).all() or np.any(span <= 0):
        raise ValueError("Selection requires complete, nonconstant candidates")
    y = (x - x.min(axis=0)) / span
    spread = y.std(axis=0, ddof=1)
    if np.count_nonzero(spread == spread.max()) != 1:
        raise ValueError("Maximum feature dispersion is tied")
    column_norms = np.linalg.norm(y, axis=0)
    cosines = np.abs(y.T @ y) / np.outer(column_norms, column_norms)
    comparison = np.empty_like(spread)
    for i, value in enumerate(spread):
        larger = spread > value
        comparison[i] = (
            cosines[i, larger].max() if larger.any() else np.delete(cosines[i], i).min()
        )
    scores = pd.DataFrame(
        {"dispersion": spread, "comparison_cosine": comparison}, index=frame.columns
    )
    scores["anti_similarity"] = spread * (1 - comparison)
    scores["exponential"] = spread * np.exp(-comparison)
    scores["reciprocal"] = spread / comparison
    selected = {}
    for method in ("anti_similarity", "exponential", "reciprocal"):
        order = scores[method].sort_values(ascending=False, kind="stable").index
        k = max(
            next(i for i, f in enumerate(order, 1) if categories[f] == category)
            for category in set(categories.values())
        )
        selected[method] = list(order[:k])
    return scores, selected


def scale(x, method="iqr"):
    if method == "iqr":
        q1, center, q3 = np.quantile(x, [0.25, 0.5, 0.75], axis=0)
        width = q3 - q1
    else:
        center, width = x.mean(axis=0), x.std(axis=0)
    if np.any(width <= 0) or not np.isfinite(x).all():
        raise ValueError("The supplied complete cohort does not support this scale")
    return (x - center) / width, center, width


def cosine(z):
    vectors = main_analysis.normalize(z)
    if np.any(vectors["zero"]):
        raise ValueError("Undefined cosine for a zero vector")
    return vectors["unit"] @ vectors["unit"].T


def top_indices(matrix, mask):
    if np.min(mask.sum(axis=1)) < 10:
        raise ValueError("Fewer than ten eligible candidates for a station")
    return np.argsort(np.where(mask, -matrix, np.inf), axis=1, kind="stable")[:, :10]


def overlap(left, right):
    return np.array([len(set(a) & set(b)) for a, b in zip(left, right)])


def compare(left, right, mask):
    pairs = np.triu(mask, 1)
    counts = overlap(top_indices(left, mask), top_indices(right, mask))
    return {
        "pairs": int(pairs.sum()),
        "rho": float(spearmanr(left[pairs], right[pairs]).statistic),
        "mean_shared_top10": float(counts.mean()),
    }


def load_stations(path, ids=None):
    frame = pd.read_csv(
        path, sep="\t", dtype={"g_cd": str}, float_precision="round_trip"
    ).set_index("g_cd")
    if not frame.index.is_unique or len(frame) != 615:
        raise ValueError(f"Expected 615 unique station codes in {path.name}")
    frame = frame.sort_index()
    if ids is not None and not frame.index.equals(ids):
        raise ValueError(f"Station codes differ in {path.name}")
    return frame


def distribution(x):
    q1, median, q3 = np.quantile(x, [0.25, 0.5, 0.75])
    return dict(n=len(x), q1=q1, median=median, q3=q3, iqr=q3 - q1)


def save_table(path, records):
    pd.DataFrame(records).to_csv(path, sep="\t", index=False)


def run(data, output, fit_distance=False):
    manifest = json.loads((data / "input_sha256.json").read_text())
    for filename, expected in manifest.items():
        actual = hashlib.sha256((data / filename).read_bytes()).hexdigest()
        if actual != expected:
            raise ValueError(f"Input fingerprint mismatch: {filename}")
    output.mkdir(parents=True, exist_ok=False)
    main = load_stations(data / "metrics_800.tsv")
    ids = main.index
    station = load_stations(data / "station_geography.tsv", ids)
    registry = pd.read_csv(data / "feature_registry.tsv", sep="\t")
    if list(main.columns) != registry.feature.tolist():
        raise ValueError(
            "Measured indicator schema differs from the 39-column registry"
        )
    candidates = registry[registry.role == "candidate"].sort_values("candidate_order")
    categories = dict(zip(candidates.feature, candidates.category))
    raw = main[list(categories)]
    scores, sets = feature_selection(raw, categories)
    scores.to_csv(output / "feature_scores.tsv", sep="\t", index_label="feature")
    sets["previous_selection"] = main_analysis.select_features(raw)["selection_order"]
    if set(sets["exponential"]) != set(sets["reciprocal"]):
        raise ValueError("The secondary selections differ on this dataset")
    (output / "selected.json").write_text(json.dumps(sets, indent=2) + "\n")
    cols = sets["anti_similarity"]
    x = raw[cols].to_numpy()
    z, center, width = scale(x)
    matrix = cosine(z)
    np.save(output / "similarity.npy", matrix)
    xy = station[["x_m", "y_m"]].to_numpy()
    distances = cdist(xy, xy)
    all_pairs = ~np.eye(len(ids), dtype=bool)
    top = top_indices(matrix, all_pairs)
    save_table(
        output / "top10.tsv",
        [
            dict(
                g_cd=code, **{f"rank_{i}": ids[j] for i, j in enumerate(candidates, 1)}
            )
            for code, candidates in zip(ids, top)
        ],
    )
    summaries = []

    def add(label, a, b, dist, cutoff):
        for subset, mask in (
            ("all", ~np.eye(len(a), dtype=bool)),
            ("far", dist > cutoff),
        ):
            summaries.append(
                dict(
                    comparison=label,
                    subset=subset,
                    cutoff_m=cutoff,
                    **compare(a, b, mask),
                )
            )

    vector_checks = []
    for method in ("iqr", "sd"):
        matrices = {}
        norms = {}
        for r in (600, 800, 1000):
            vals = load_stations(data / f"metrics_{r}.tsv", ids)[cols].to_numpy()
            scaled, _, _ = scale(vals, method)
            matrices[r] = cosine(scaled)
            norms[r] = np.linalg.norm(scaled, axis=1)
        for a, b in combinations(matrices, 2):
            add(f"{method}_{a}_{b}", matrices[a], matrices[b], distances, 2 * b)
            anchor = 800 if 800 in (a, b) else 600
            orders = [
                np.argsort(np.where(all_pairs, -m, np.inf), axis=1, kind="stable")[
                    :, :20
                ]
                for m in (matrices[a], matrices[b])
            ]
            for k in (5, 10, 20):
                matched = overlap(orders[0][:, :k], orders[1][:, :k])
                vector_checks.append(
                    dict(
                        method=method,
                        r1=a,
                        r2=b,
                        k=k,
                        anchor_m=anchor,
                        norm_vs_overlap_rho=spearmanr(norms[anchor], matched).statistic,
                    )
                )
        if method == "sd":
            add("800_scale_only", matrix, matrices[800], distances, 1600)
    save_table(output / "norm_overlap.tsv", vector_checks)
    q1, q3 = np.quantile(x, [0.25, 0.75], axis=0)
    clipped = np.clip(x, q1 - 3 * width, q3 + 3 * width)
    bounded = cosine((clipped - center) / width)
    add("clipping", matrix, bounded, distances, 1600)
    exposed = (x != clipped).any(axis=1)
    shared = overlap(top, top_indices(bounded, all_pairs))
    save_table(
        output / "clip_groups.tsv",
        [
            dict(
                exposed=str(flag),
                stations=int((exposed == flag).sum()),
                mean_shared_top10=shared[exposed == flag].mean(),
            )
            for flag in (True, False)
        ],
    )
    max_feature = np.abs(z).argmax(axis=1)
    shares = (z * z).max(axis=1) / (z * z).sum(axis=1)
    conditional = np.empty(len(z), dtype=int)
    for i, col in enumerate(cols):
        reduced = cosine(np.delete(z, i, axis=1))
        add("omit_" + col, matrix, reduced, distances, 1600)
        means = overlap(top, top_indices(reduced, all_pairs))
        conditional[max_feature == i] = means[max_feature == i]
    groups = np.digitize(shares, [0.5, 0.8])
    save_table(
        output / "dominance.tsv",
        [
            dict(
                group=i,
                stations=int((groups == i).sum()),
                mean_shared_top10=conditional[groups == i].mean(),
            )
            for i in range(3)
        ],
    )
    parks = {
        k: load_stations(data / f"park_{k}.tsv", ids)
        for k in ("base", "plus_undetermined")
    }
    joint = np.logical_and.reduce(
        [p[cols].notna().all(axis=1).to_numpy() for p in parks.values()]
    )
    keep = ids[joint]
    park_base = matrix[np.ix_(joint, joint)]
    park_dist = distances[np.ix_(joint, joint)]
    examples = []
    for name, frame in parks.items():
        clean = cosine((frame.loc[keep, cols].to_numpy() - center) / width)
        add("park_" + name, park_base, clean, park_dist, 1600)
        i, j = keep.get_loc("2800216"), keep.get_loc("2800407")
        for phase, arr in (("before", park_base), ("after", clean)):
            rank = np.argsort(
                np.where(np.arange(len(keep)) != i, -arr[i], np.inf), kind="stable"
            )
            examples.append(
                dict(
                    condition=name,
                    phase=phase,
                    eligible=int(frame[cols].notna().all(axis=1).sum()),
                    common=len(keep),
                    rank=int(np.flatnonzero(rank == j)[0] + 1),
                    similarity=arr[i, j],
                )
            )
    save_table(output / "park_example.tsv", examples)
    save_table(output / "sensitivities.tsv", summaries)
    i, j = np.triu_indices(len(ids), 1)
    inside = station.inside_region.astype(bool).to_numpy()
    region = []
    ecdf_tables = []
    df = []
    for scope, mask in (
        ("all", np.ones(len(i), bool)),
        ("far", distances[i, j] > 1600),
    ):
        d = distances[i[mask], j[mask]] / 1000
        sims = matrix[i[mask], j[mask]]
        df.append(
            dict(subset=scope, pairs=int(mask.sum()), rho=spearmanr(d, sims).statistic)
        )
        for label, region_mask in (
            ("II", inside[i] & inside[j]),
            ("IO", inside[i] ^ inside[j]),
            ("OO", ~(inside[i] | inside[j])),
        ):
            values = matrix[i[mask & region_mask], j[mask & region_mask]]
            region.append(dict(subset=scope, group=label, **distribution(values)))
            coordinates, counts = np.unique(values, return_counts=True)
            ecdf_tables.append(
                pd.DataFrame(
                    dict(
                        subset=scope,
                        group=label,
                        similarity=coordinates,
                        cumulative_fraction=counts.cumsum() / len(values),
                    )
                )
            )
        if fit_distance:
            folds = {
                s: regional_distance.folds_for(len(ids), s) for s in range(3000, 3020)
            }
            fits = regional_distance.cross_validate(
                len(ids), i[mask], j[mask], d, sims, folds
            )
            save_table(output / f"distance_models_{scope}.tsv", fits[2])
            boot = regional_distance.bootstrap(
                len(ids), i[mask], j[mask], d, sims, range(4000, 6000)
            )
            save_table(output / f"distance_bootstrap_{scope}.tsv", boot)
            df[-1]["lower"], df[-1]["upper"] = np.quantile(
                [r["rho"] for r in boot], [0.025, 0.975]
            )
    save_table(output / "distance.tsv", df)
    save_table(output / "region.tsv", region)
    pd.concat(ecdf_tables).to_csv(
        output / "region_ecdf.tsv.gz",
        sep="\t",
        index=False,
        compression={"method": "gzip", "compresslevel": 2, "mtime": 0},
    )
    save_table(
        output / "region_features.tsv",
        [
            dict(feature=c, inside=bool(flag), **distribution(main[c][inside == flag]))
            for c in cols
            for flag in (True, False)
        ],
    )
    lengths = station.loc[inside, ["regional_length_m", "total_length_m"]]
    ratio = lengths.regional_length_m / lengths.total_length_m
    save_table(
        output / "region_coverage.tsv",
        [
            dict(
                **distribution(ratio),
                minimum=ratio.min(),
                maximum=ratio.max(),
                pooled=lengths.regional_length_m.sum() / lengths.total_length_m.sum(),
            )
        ],
    )
    corr = raw.corr()
    corr.to_csv(output / "candidate_correlations.tsv", sep="\t")
    redundancy = []
    same_group = []
    for feature in categories:
        if feature in cols:
            continue
        same = [c for c in cols if categories[c] == categories[feature]]
        best = max(same, key=lambda col: abs(corr.at[feature, col]))
        same_group.append(
            dict(
                category=categories[feature],
                omitted=feature,
                selected=best,
                r=corr.at[feature, best],
            )
        )
    for name, features in (("all29", list(categories)), ("selected8", cols)):
        correlations = corr.loc[features, features].to_numpy()[
            np.triu_indices(len(features), 1)
        ]
        redundancy.append(
            dict(
                method=name,
                pairs=len(correlations),
                strong_pairs=int((np.abs(correlations) > 0.7).sum()),
            )
        )
    save_table(output / "redundancy.tsv", redundancy)
    save_table(output / "omitted_matches.tsv", same_group)
    p, q = ids.get_loc("2800219"), ids.get_loc("2800224")
    six = pd.read_csv(data / "illustrated_pairs.tsv", sep="\t", dtype=str)
    changes = []
    contributions = []
    for name, features in (
        ("selected8", cols),
        ("previous7", sets["previous_selection"]),
        ("secondary21", sets["exponential"]),
        ("all29", list(categories)),
    ):
        alt_z, _, _ = scale(raw[features].to_numpy())
        norm = main_analysis.normalize(alt_z)["unit"]
        sim = norm @ norm.T
        six[name] = [
            sim[ids.get_loc(a), ids.get_loc(b)]
            for a, b in zip(six.left_id, six.right_id)
        ]
        contributions.extend(
            dict(method=name, feature=f, contribution=u * v)
            for f, u, v in zip(features, norm[p], norm[q])
        )
        if name in ("previous7", "secondary21"):
            delta = sim[i, j] - matrix[i, j]
            case = sim[p, q] - matrix[p, q]
            changes.append(
                dict(
                    method=name,
                    case_delta=case,
                    n_absolute_ge=int((np.abs(delta) >= abs(case)).sum()),
                    n=len(delta),
                )
            )
    six.to_csv(output / "illustrated_pairs.tsv", sep="\t", index=False)
    save_table(output / "pair_changes.tsv", changes)
    save_table(output / "case_contributions.tsv", contributions)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=Path("data/walk"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--fit-distance",
        action="store_true",
        help="Also run all station-level CV fits and bootstrap replicates",
    )
    args = parser.parse_args()
    run(args.data, args.output, args.fit_distance)
