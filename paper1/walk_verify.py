"""Check walk measurements or numerical output against the frozen publication inputs/results."""

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd


def read(path):
    return pd.read_csv(
        path, sep="\t", dtype={"g_cd": str}, float_precision="round_trip"
    )


def check_measurements(measured, reference, require_all=False):
    actual = read(measured).set_index("g_cd")
    expected = read(reference).set_index("g_cd")
    if (
        list(actual.columns) != list(expected.columns)
        or not actual.index.is_unique
        or actual.empty
    ):
        raise ValueError(
            "Measured column schema, station uniqueness or row count is invalid"
        )
    if require_all and set(actual.index) != set(expected.index):
        raise ValueError(
            "Measured table does not cover the expected station population"
        )
    aligned = expected.loc[actual.index].to_numpy()
    np.testing.assert_allclose(
        actual.to_numpy(), aligned, rtol=1e-12, atol=1e-12, equal_nan=True
    )
    return {
        "stations": len(actual),
        "columns": len(actual.columns),
        "max_absolute_difference": float(
            np.nanmax(np.abs(actual.to_numpy() - aligned))
        ),
    }


FROZEN_TABLES = {
    "sensitivities.tsv": (("comparison", "subset"), ("pairs",), ()),
    "region.tsv": (("subset", "group"), ("n",), ()),
    "illustrated_pairs.tsv": (("pair",), (), ("left_id", "right_id")),
}


def check_table(observed_path, reference_path, keys, integers=(), labels=()):
    """Match a frozen table by key; extra output columns are not checked."""
    text = {name: str for name in (*keys, *labels)}
    observed, expected = (
        pd.read_csv(path, sep="\t", dtype=text, float_precision="round_trip")
        for path in (observed_path, reference_path)
    )
    missing = set(expected.columns) - set(observed.columns)
    if missing:
        raise ValueError(f"{observed_path.name} lacks columns: {sorted(missing)}")
    observed, expected = (
        frame.set_index(list(keys)) for frame in (observed, expected)
    )
    if not (observed.index.is_unique and expected.index.is_unique):
        raise ValueError(f"Duplicate keys in {observed_path.name}")
    if set(observed.index) != set(expected.index):
        raise ValueError(f"Row keys differ from the reference: {observed_path.name}")
    observed = observed.loc[expected.index, list(expected.columns)]
    exact = [*integers, *labels]
    floats = [c for c in expected.columns if c not in exact]
    np.testing.assert_array_equal(observed[exact], expected[exact])
    np.testing.assert_allclose(
        observed[floats].to_numpy(dtype=float),
        expected[floats].to_numpy(dtype=float),
        rtol=0,
        atol=1e-12,
    )
    gap = np.abs(
        observed[floats].to_numpy(dtype=float) - expected[floats].to_numpy(dtype=float)
    )
    return {
        "rows": len(expected),
        "values": int(gap.size),
        "max_absolute_difference": float(gap.max()) if gap.size else 0.0,
    }


def check_analysis(output, reference):
    expected = json.loads((reference / "selection.json").read_text())
    selected = json.loads((output / "selected.json").read_text())
    if set(selected) != {
        "anti_similarity",
        "exponential",
        "reciprocal",
        "previous_selection",
    }:
        raise ValueError("Missing or unexpected selection methods")
    for method, names in selected.items():
        if names != expected[method]:
            raise ValueError("Feature selection/order mismatch: " + method)
    scores = read(output / "feature_scores.tsv").set_index("feature").anti_similarity
    np.testing.assert_allclose(
        scores,
        [expected["anti_similarity_scores"][f] for f in scores.index],
        atol=1e-12,
        rtol=0,
    )
    observed = np.load(output / "similarity.npy", allow_pickle=False)
    target = np.load(reference / "similarity.npy", allow_pickle=False)
    np.testing.assert_allclose(observed, target, rtol=0, atol=1e-12)
    code_list = np.array(expected["station_codes"])
    candidate_table = pd.read_csv(output / "top10.tsv", sep="\t", dtype=str)
    np.testing.assert_array_equal(candidate_table["g_cd"], code_list)
    ranking = target.copy()
    np.fill_diagonal(ranking, -np.inf)
    wanted_neighbors = code_list[np.argsort(-ranking, axis=1, kind="stable")[:, :10]]
    np.testing.assert_array_equal(candidate_table.iloc[:, 1:], wanted_neighbors)
    distances = read(output / "distance.tsv").set_index("subset")
    frozen = (
        read(reference / "spearman.tsv").set_index("condition").loc[distances.index]
    )
    np.testing.assert_array_equal(distances.pairs, frozen.n_pairs)
    np.testing.assert_allclose(distances.rho, frozen.rho, rtol=0, atol=1e-12)
    if "lower" in distances:
        np.testing.assert_allclose(
            distances[["lower", "upper"]],
            frozen[["interval_lower", "interval_upper"]],
            rtol=0,
            atol=1e-12,
        )
        summary = read(reference / "cv_model_summary.tsv")
        cols = [
            "rmse_median",
            "rmse_p2_5",
            "rmse_p97_5",
            "oos_r2_median",
            "oos_r2_p2_5",
            "oos_r2_p97_5",
        ]
        for scope in distances.index:
            models = read(output / f"distance_models_{scope}.tsv").set_index("model")
            ref = (
                summary[summary.condition == scope].set_index("model").loc[models.index]
            )
            np.testing.assert_allclose(models[cols], ref[cols], atol=1e-8, rtol=0)
    tables = {
        name: check_table(output / name, reference / name, *rule)
        for name, rule in FROZEN_TABLES.items()
    }
    return {
        "stations": len(observed),
        "station_pairs": len(observed) * (len(observed) - 1) // 2,
        "max_absolute_difference": float(np.max(np.abs(observed - target))),
        "distance_intervals_checked": "lower" in distances,
        "frozen_tables": tables,
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest="mode", required=True)
    numerical = sub.add_parser("analysis")
    numerical.add_argument("output", type=Path)
    numerical.add_argument(
        "--reference", type=Path, default=Path("data/walk_reference")
    )
    roads = sub.add_parser("roads")
    roads.add_argument("measured", type=Path)
    roads.add_argument("--radius", type=int, choices=(600, 800, 1000), default=800)
    roads.add_argument("--data", type=Path, default=Path("data/walk"))
    roads.add_argument("--require-all", action="store_true")
    args = cli.parse_args()
    result = (
        check_analysis(args.output, args.reference)
        if args.mode == "analysis"
        else check_measurements(
            args.measured, args.data / f"metrics_{args.radius}.tsv", args.require_all
        )
    )
    print(json.dumps(result, indent=2))
