"""Known-input tests of the walk-revision contracts that differ from v0.2.0."""

import numpy as np
import pandas as pd
import pytest

from paper1.walk_analysis import feature_selection, scale, top_indices
from paper1.walk_verify import check_table

REFERENCE = pd.DataFrame(
    {
        "pair": ["01", "02"],
        "left_id": ["0100", "0200"],
        "pairs": [10, 20],
        "rho": [0.5, -0.25],
    }
)


def frozen_check(tmp_path, observed):
    REFERENCE.to_csv(tmp_path / "reference.tsv", sep="\t", index=False)
    observed.to_csv(tmp_path / "observed.tsv", sep="\t", index=False)
    return check_table(
        tmp_path / "observed.tsv",
        tmp_path / "reference.tsv",
        ("pair",),
        ("pairs",),
        ("left_id",),
    )


def test_frozen_table_matches_by_key_and_ignores_extra_columns(tmp_path):
    observed = REFERENCE.iloc[::-1].assign(extra=1.0)
    observed.loc[observed.pair == "01", "rho"] += 5e-13
    result = frozen_check(tmp_path, observed)
    assert result["rows"] == 2 and result["values"] == 2
    assert 0 < result["max_absolute_difference"] <= 1e-12


@pytest.mark.parametrize(
    "change",
    [
        lambda f: f.iloc[:1],
        lambda f: f.assign(pairs=[10, 21]),
        lambda f: f.assign(left_id=["100", "0200"]),
        lambda f: f.assign(rho=[0.5, -0.25 + 2e-12]),
        lambda f: f.drop(columns="rho"),
    ],
    ids=["missing_row", "integer", "identifier_text", "tolerance", "column"],
)
def test_frozen_table_rejects_differences(tmp_path, change):
    with pytest.raises((AssertionError, ValueError)):
        frozen_check(tmp_path, change(REFERENCE.copy()))


def test_top_dispersion_is_compared_with_least_similar_other_feature():
    frame = pd.DataFrame(
        {"a": [0, 0, 1, 1], "b": [1, 0.6, 0.4, 0], "c": [0, 0.3, 0.8, 1]}
    )
    scores, selected = feature_selection(frame, {"a": "x", "b": "y", "c": "z"})
    a = frame.a.to_numpy()
    smallest = min(
        a @ frame[col] / (np.linalg.norm(a) * np.linalg.norm(frame[col]))
        for col in ("b", "c")
    )
    assert np.isclose(scores.at["a", "anti_similarity"], a.std(ddof=1) * (1 - smallest))
    assert set(selected["anti_similarity"]) == set(frame)


def test_iqr_and_population_sd_and_order_for_equal_candidates():
    x = np.array([[0.0], [1.0], [2.0], [5.0]])
    np.testing.assert_allclose(scale(x)[1:], [[1.5], [2.0]])
    np.testing.assert_allclose(scale(x, "sd")[2], x.std(axis=0, ddof=0))
    mask = ~np.eye(12, dtype=bool)
    mask[0, 1] = False
    ranks = top_indices(np.ones((12, 12)), mask)
    assert list(ranks[0]) == list(range(2, 12))
