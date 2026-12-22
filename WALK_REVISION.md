# Walk-network revision

For the additional 800 m checks see [Park paths and district overlays](EXTENSION.md). The numerical and graph commands below still use the same inputs as paper1-v0.3.0.

Use Python 3.11 or later (reference version 3.12.3). Run from this repository root using the packages in `requirements.txt` and an output directory that does not already exist.

```sh
python -m paper1.walk_analysis --output results-walk
```

The calculation verifies the fingerprints in `data/walk/input_sha256.json`. The feature-ranking rule follows [Xie et al. (2021)](https://doi.org/10.3389/fgene.2021.684100), with a six-category stopping rule. It takes the 39 measured columns for each of 615 station groups as inputs. The register records which 29 columns enter selection and which columns are duplicates or audit variables. Rows of the output matrix follow ascending station group code; the same codes appear in the first column of `top10.tsv`. All station pairs are unordered for correlations. Neighbours are directional, exclude the station itself, and use ascending station code for equal cosine similarities.

| Quantities | Input or convention | Recomputed output |
| --- | --- | --- |
| Selection and all 188,805 main pair similarities | At 800 m, rescale each candidate to [0,1]. Multiply its sample standard deviation by one minus the largest absolute feature cosine among columns with greater dispersion. For the uniquely most dispersed column use the smallest absolute cosine with another column. Stop at the first prefix spanning all six categories. Use medians and IQRs of all 615 stations to standardize the selected eight columns for cosine similarity. | `feature_scores.tsv`, `selected.json`, `similarity.npy`, `top10.tsv` |
| Radius, scale and clipping | For 600, 800 and 1,000 m, fit each radius's own median/IQR or mean/population SD. At fixed 800 m clip raw values to Q1−3 IQR through Q3+3 IQR and use the original scale. | `sensitivities.tsv`, `clip_groups.tsv`, `norm_overlap.tsv` |
| Single-component omission | Omit the same column at all stations in each of eight comparisons. Separately omit the focal station's largest absolute standardized component from the focal and all candidate vectors. Group by its share of squared norm, with cut points 0.5 and 0.8. | `sensitivities.tsv`, `dominance.tsv` |
| Six illustrated pairs and feature redundancy | The six fixed pair IDs designate the cases. Compute their similarities with the adopted eight, alternative 21, previous seven and all 29; split the Nishi-shinjuku–Minami-asagaya cosine into feature contributions and compare its absolute changes with all pairs. The seven-feature comparison serves the author's response. It refits the older clipping/variance/correlation rule to the walk data; the earlier public release used different indicators. | `illustrated_pairs.tsv`, `pair_changes.tsv`, `case_contributions.tsv`, `candidate_correlations.tsv`, `omitted_matches.tsv`, `redundancy.tsv` |
| Reconstruction district and distance | Use station representatives in UTM zone 54N (EPSG:32654), their membership in the Tokyo land readjustment area, and measured lengths inside and across the area. Calculate all pairs and those more than 1,600 m apart. The coverage ratio uses each of the 44 inside stations; the pooled ratio sums lengths before division. | `region.tsv`, `region_ecdf.tsv.gz`, `region_features.tsv`, `region_coverage.tsv`, `distance.tsv` |
| Park removal | Use the premeasured basic and extra-removal tables, preserving the original 800 m scale. Compare only the 610 stations measurable under both conditions. Distances over 1,600 m define the additional candidate set. | `sensitivities.tsv`, `park_example.tsv` |

For the four distance models and uncertainty estimates, use a separate output directory:

```sh
OPENBLAS_NUM_THREADS=4 OMP_NUM_THREADS=4 MKL_NUM_THREADS=4 python -m paper1.walk_analysis --output results-walk-distance --fit-distance
```

This constructs new station folds for the 615-station walk population, using the published station-level five-fold cross-validation procedure for 20 seeds (3000–3019) in each distance condition, and performs 2,000 station bootstrap replicates (seeds 4000–5999). Both stations of an evaluated pair belong to the held-out set. Model-level validation is reported in `distance_models_{all,far}.tsv`; the empirical 2.5th and 97.5th percentiles of the bootstrap rank correlations appear in `distance.tsv`. The model functions, fold rules and resampling routine are reused from the previous public release.

## Source conditions and processing scope

© OpenStreetMap contributors. The measured indicator tables and regional length aggregates are derived databases. The author's database rights are offered under [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/); preserve attribution to [OpenStreetMap](https://www.openstreetmap.org/copyright). Program code is covered by the repository MIT licence. Station identifiers, station representative coordinates and station-derived case IDs retain the original 駅データ.jp source conditions (2026-07-31 edition). They are distributed free of charge. District membership and area intersections derive from the Tokyo Metropolitan University disaster recovery GIS archive. Attribution: 「『災害復興に関するGISデータアーカイブ』データ」, 佐々木里菜・松澤智佳子・益邑明伸（東京都立大学）, 関東大震災復興区画整理事業区域：東京市. The third-party content retains its respective source terms, as detailed in [SOURCE_NOTICES.md](SOURCE_NOTICES.md).

The source walk graphs were extracted from the 2026-07-27 15:04:33 UTC OSM snapshot with OSMnx 2.0.1. At each radius, the closest walk-network node to the station representative served as the origin for network-distance truncation. Park comparisons partially removed eligible paths, repeated the 800 m reach from the original node, excluded artificial endpoints from intersection/dead-end counts and retained reached fragment length. In the basic (extra-removal) table, 3 (5) isolated origins have missing measurements. The optional regression models use projected representative coordinates for between-station distances, distinct from walk-network route distances.

The numerical entry point starts after road extraction, measurement and park classification. It recomputes the reported comparisons from station-level inputs. It does not independently recreate the source historical OSM snapshot, classify park paths, redo the GIS intersection or generate the six historical blinded observations. The figures' visual interpretation is an author assessment. No OSM contributor account metadata, private observation logs or raw station provider database is distributed in this revision.

## Recalculate the 39 indicators from saved walk graphs

Download the separate Release files next to their manifests, using the existing directory from the checkout:

```sh
gh release download paper1-v0.3.0 --repo mopinfish/station-road-network-similarity --pattern 'walk_*.zip' --dir data/walk_roads
```

Direct downloads for [600 m](https://github.com/mopinfish/station-road-network-similarity/releases/download/paper1-v0.3.0/walk_600.zip), [800 m](https://github.com/mopinfish/station-road-network-similarity/releases/download/paper1-v0.3.0/walk_800.zip), and [1,000 m](https://github.com/mopinfish/station-road-network-similarity/releases/download/paper1-v0.3.0/walk_1000.zip) are also available. The additional `data/walk_roads/walk_{600,800,1000}.zip` bundles each contain 615 fixed station graphs. They are separate from the v0.2.0 road-fragment asset. Each radius has a manifest of the ZIP and all uncompressed GraphML member hashes. The following example recalculates the 39 columns for one station. Remove `--station` for all 615; use `--workers N` to process N stations concurrently. Run each radius into a new output path.

```sh
python -m paper1.walk_measure --radius 800 --station 9933605 --output measured-station.tsv
python -m paper1.walk_measure --radius 800 --workers 4 --output measured-800.tsv
```

The graph entry point projects the saved directed graph to EPSG:32654 and converts it to an undirected street network with OSMnx. It uses each edge's projected polyline length and the saved node street counts measured with the extraction buffer. Only real nodes and complete retained edges occur at this stage. It computes the 39 columns, including weighted path lengths and betweenness, from graph topology and geometry. It does not read the numerical indicator table when measuring. Match results to `data/walk/metrics_800.tsv` by station code and column name. At 600 and 1,000 m the procedure is the same. Remeasurement time depends on graph size; all-pairs shortest paths and centrality dominate for the largest urban stations.

The graph bundles contain the already-extracted simplified directed multigraphs, with numeric node/way IDs, topology, node coordinates, original street counts, edge route lengths/geometries, coordinate reference system and simplification flag. Road names, free-text OSM tags, editor metadata, station provider records and source history files are omitted. The bundles are OSM-derived databases under ODbL 1.0, © OpenStreetMap contributors. Their station code filenames also retain the station provider's original conditions described above. The tables used for the park-removal comparisons consist of measured values and per-station measurement status. This package does not regenerate the park-modified graph from the unmodified graph.

## Verify results

```sh
python -m paper1.walk_verify analysis results-walk
python -m paper1.walk_verify analysis results-walk-distance
python -m paper1.walk_verify roads --require-all --radius 800 measured-800.tsv
```

The numerical check compares every pair to the frozen reference matrix, checks the selected feature orders and scores, and checks distance statistics. It also matches `sensitivities.tsv`, `region.tsv` and `illustrated_pairs.tsv` row by row with the frozen tables in `data/walk_reference/`; columns that have no frozen value, such as `all29`, are not checked. The road check aligns station codes and tests all 39 measured columns. Omit `--require-all` when checking a subset. See [verification and tolerances](VERIFICATION.md).

The methods diagram illustrates the protocol. The six map pairs are identified by station IDs in `data/walk/illustrated_pairs.tsv`; their geometry is in the 800 m road asset, and their computed cosine values appear in the case output. The workflow does not recreate the original human reading. `region_ecdf.tsv.gz` supplies the data points for the regional cumulative distribution figure. Supplemental tables S2–S10 correspond, in order, to the regional features, coverage, distance models, illustrated pairs, redundancy, SD-radius comparisons, dominance strata, same-column omissions and park comparisons above.

The earlier ground-network processing yielded 611 stations with the 29 candidates and 614 with its eight selected indicators. The walk network is independently extracted around the nearest walk-network node, and has complete 29-candidate records at all 615 stations. The two releases therefore have different fit populations. For radius comparisons, the `far` candidate sets require representative distances strictly greater than twice the larger radius (1,600 or 2,000 m). Both the nearest origin node and the representative station point are meaningful here; inter-station distances always use the representatives in the walk analysis.
