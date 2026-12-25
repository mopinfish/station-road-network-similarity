# Reproduce the walk study

Download the source archive of tag `paper1-v0.5.0` from https://github.com/mopinfish/station-road-network-similarity/archive/refs/tags/paper1-v0.5.0.zip and extract it. Open the folder containing `paper1/` and `data/` in a POSIX shell. Use Python 3.12 and a new name for each output.

Steps 1–4 use the included data. If you ran the README quick start, continue at step 4. Steps 5 and 6 are independent options. See [measurement instructions](EXTENSION.md) to compute indicators from saved graphs.

## 1. Install

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
```

## 2. Basic analysis

```sh
python -m paper1.walk_analysis --output results-walk
```

This recomputes the feature selection, the 188,805 pair similarities, and the sensitivity, example-pair, regional and park-removal tables from saved station-level inputs.

## 3. Basic verification

```sh
python -m paper1.walk_verify analysis results-walk
```

Expect 615 stations and 188,805 pairs. A successful check reports `distance_intervals_checked=false` and compares results with the frozen tables in `data/walk_reference/`. Treat a nonzero exit status as failure.

## 4. Audit

```sh
python -m paper1.walk_audit --results results-walk --output audit.json
```

Check that the command reports `"passed": true`. The audit compares projected and geodesic distances, counts nearby stations among the ten most similar neighbours and repeats the draw for Figure 2. See [expected results](VERIFICATION.md).

## 5. Distance models (optional)

Run this step for the confidence intervals in Table 10.

```sh
OPENBLAS_NUM_THREADS=4 OMP_NUM_THREADS=4 MKL_NUM_THREADS=4 \
  python -m paper1.walk_analysis --output results-walk-distance --fit-distance
python -m paper1.walk_verify analysis results-walk-distance
```

It fits four distance models by repeated cross-validation and uses 2,000 station bootstrap samples to estimate the 95% intervals in `results-walk-distance/distance.tsv`.

## 6. Plotting (optional)

Skip the download if you already have `data/walk_roads/walk_800.zip`. The code checks the file against `data/walk_roads/walk_800.json`.

```sh
curl -fL -o data/walk_roads/walk_800.zip \
  https://github.com/mopinfish/station-road-network-similarity/releases/download/paper1-v0.5.0/walk_800.zip
python -m pip install matplotlib==3.11.2
python -m paper1.walk_figures --results results-walk \
  --roads data/walk_roads/walk_800.zip --output figures
```

The PNG and PDF files show the same data with English labels and a separate layout. The white circle marks the station representative and the grey point the network origin. Reuse requires the credits in [SOURCE_NOTICES.md](SOURCE_NOTICES.md), including © OpenStreetMap contributors.

## Match outputs to tables and figures

| Item | Location |
| --- | --- |
| Table 1 | METHODS.md; `data/walk_roads/*.json` |
| Table 2 | `data/walk/feature_registry.tsv` |
| Table 3 | `results-walk/feature_scores.tsv`, `results-walk/selected.json` |
| Table 4 | `data/walk/metrics_800.tsv` (selected columns); `paper1/walk_measure.py` (logic) |
| Table 5 | `results-walk/clip_groups.tsv` |
| Table 6 | `results-walk/sensitivities.tsv` |
| Table 7 | `results-walk/illustrated_pairs.tsv` (columns `selected8` and `secondary21`, rows 01–06 are Figure 2a–f) |
| Table 8 | `results-walk/region.tsv` |
| Table 9 | `results-walk/region_features.tsv` |
| Table 10 | `results-walk/distance.tsv` (intervals need step 5); `audit.json` (threshold check) |
| Figure 1 | Methods diagram; not generated |
| Figures 2–3 | `figures/` (step 6) |

## Scope

The workflow starts with 615 station groups. It does not rebuild the station groups or the OSM snapshot, extract the original networks, classify structures or construct park areas. The draw reproduces the selected pairs and their order. It does not repeat the confidential document checks or the author’s visual assessment.
