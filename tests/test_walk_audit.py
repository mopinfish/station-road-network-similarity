from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
from paper1 import walk_audit  # noqa: E402

DATA, REFERENCE = ROOT / "data" / "walk", ROOT / "data" / "walk_reference"


@pytest.fixture()
def results(tmp_path):
    """Results dir built only from the public reference matrix and public station IDs."""
    ids = walk_audit.read_table(DATA / "station_geography.tsv", "g_cd").sort_index().index.to_numpy()
    sim = np.load(REFERENCE / "similarity.npy", allow_pickle=False)
    np.save(tmp_path / "similarity.npy", sim)
    rows = []
    for s in range(len(ids)):
        others = np.delete(np.arange(len(ids)), s)
        top = others[np.lexsort((others, -sim[s, others]))][:10]
        rows.append([ids[s], *ids[top]])
    columns = ["g_cd"] + [f"rank_{k}" for k in range(1, 11)]
    pd.DataFrame(rows, columns=columns).to_csv(tmp_path / "top10.tsv", sep="\t", index=False)
    return tmp_path


def failed(report):
    return [c["name"] for c in report["checks"] if not c["passed"]]


def test_audit_passes_with_frozen_seed(results):
    report = walk_audit.audit(results, DATA, REFERENCE)
    assert report["passed"], failed(report)
    assert report["figure2"]["seed"] == walk_audit.SEED


def test_audit_fails_when_seed_changes(results, monkeypatch):
    monkeypatch.setattr(walk_audit, "SEED", walk_audit.SEED + 1)
    report = walk_audit.audit(results, DATA, REFERENCE)
    assert not report["passed"]
    assert any("adoption order" in name or "presented rank" in name for name in failed(report))
