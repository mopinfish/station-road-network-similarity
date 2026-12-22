# paper1-v0.4.0 extension: reconstruction district and park-removal remeasurement

This release adds two entry points to the walk-network revision of paper1-v0.3.0 ([WALK_REVISION.md](WALK_REVISION.md)). Both start from published, station-level inputs, recompute values that v0.3.0 supplied only as premeasured tables, and compare their results with those tables.

| Entry point | Recomputes | Inputs | Compared with |
| --- | --- | --- | --- |
| `paper1.walk_region` | Station membership in the reconstruction district and the in-district walk length of the 44 inside stations | Station representatives, the Tokyo land readjustment layer, the v0.3.0 800 m walk graphs | `data/walk/station_geography.tsv` |
| `paper1.walk_park_batch` | The 39 indicators at 800 m under the empty, basic and extra-removal park conditions | `park_inputs_800.zip` (new asset), `data/walk/park_structure_walk.tsv` | `data/walk/metrics_800.tsv`, `data/walk/park_base.tsv`, `data/walk/park_plus_undetermined.tsv` |

The reference tables are unchanged from v0.3.0. The saved measurements serve as checks. The downstream analysis (`paper1.walk_analysis`) still reads the premeasured tables and is unchanged. Earlier tags keep their own inputs and results.

Use Python 3.11 or later (extension tested with 3.12.14) with `requirements.txt`, run from the repository root, and write each run to a path that does not yet exist.

## Reconstruction district

The district step reuses the 800 m walk-graph asset already published with paper1-v0.3.0. No new graph asset is needed. If `data/walk_roads/walk_800.zip` is not present yet, download the existing file:

    gh release download paper1-v0.3.0 --repo mopinfish/station-road-network-similarity --pattern 'walk_800.zip' --dir data/walk_roads

Then run:

    python -m paper1.walk_region --self-test
    python -m paper1.walk_region --output region-geography.tsv

Before measuring, the command checks the ZIP against the SHA-256 and the 615 member names in `data/walk_roads/walk_800.json`. It also checks individual graph hashes for the 44 inside stations. It stops on any mismatch.

**Rules.**
- A station is inside when the union of the 69 Tokyo land readjustment polygons covers its representative point in EPSG:32654. A point on the boundary counts as inside. Each polygon is projected vertex by vertex from EPSG:6668 with `always_xy=True`, without densifying, repair or buffering.
- For each inside station, the saved 800 m graph is projected and made undirected.
- An edge wholly covered by the union adds its full length. A crossing edge adds the length of its intersection with the union. An edge without saved geometry is treated as the straight segment between its nodes.
- Each station's total length must match `total_edge_length_L` in `data/walk/metrics_800.tsv` within 1e-5 m.

**Result.**
- The output has the same columns as `station_geography.tsv`. After writing it, the command compares the two row by row (absolute tolerance 1e-6 m plus relative tolerance 1e-9) and prints a JSON summary.
- In the release check, all 615 memberships and all 44 inside stations agreed. The largest differences were 3.1e-9 m for coordinates and 2.4e-8 m for lengths.
- Applying a plain intersection to every edge, including wholly covered ones, would shorten two stations by about 1.355 m each. That is why covered edges use their full length.
- Two coverage ratios calculated separately from the TSV (not printed in the JSON) are: the median of the 44 per-station ratios is 88.385575%, and the pooled ratio (summed lengths divided once) is 81.055387%.

## Park-removal remeasurement

Use the index in `data/walk/park_inputs.json` and download the [archive](https://github.com/mopinfish/station-road-network-similarity/releases/download/paper1-v0.4.0/park_inputs_800.zip) (107,305,104 bytes, SHA-256 `8c86a3bed584bca705d1a012b2a460f34884b6f76b134f67fe5d91ae2a1c74c5`).

    gh release download paper1-v0.4.0 --repo mopinfish/station-road-network-similarity --pattern 'park_inputs_800.zip'

Run all 615 stations, or one station as a quick check:

    python -m paper1.walk_park_batch --archive park_inputs_800.zip --output park-results-800 --workers 2
    python -m paper1.walk_park_batch --archive park_inputs_800.zip --output park-results-1130103 --workers 2 --station 1130103

`--workers N` processes N stations concurrently. Run time depends on the size of the station network. The output directory must be new. It contains `stations/<code>.json` for each successful measurement and summary.json with counts, differences and failures. A full run can take hours.

**What each station input contains.**
- The ZIP holds one input per station, 615 in total, in the format `paper1_walk_park_input_v1` (gzip-compressed JSON).
- The network part: the fixed origin node; the simplified walk parent segments that have at least one end in the official 800 m reach, with their raw OSM node lineage, projected geometry and directed OSMnx lengths; and the end nodes with their original street counts.
- The way and area part: the owner ways, with tags limited to `highway`, `footway`, `bridge`, `tunnel` and `layer`, and the assembled `leisure=park`/`garden` areas that intersect the listed parents. Owner ways retain original node sequences, including IDs outside the listed segments. Area polygons are not clipped to the reach.
- Three items taken as given from the whole extraction buffer: the IDs of areas whose assembly is incomplete, whether either condition removes anything elsewhere in the buffer, and the structure ways that remain unresolved. They are needed because only part of the buffer is listed.

**What the command does for each station and condition.**
1. It decides the removed intervals from `data/walk/park_structure_walk.tsv`. The file's SHA-256 (`9fb4b11979396e004582a7e530acd6ab7e0465c2151af4f193e25f9258951b21`) is pinned in the code.
2. It cuts the parents at the interval ends and recounts street counts with OSMnx 2.0.1.
3. It repeats the 800 m reach from the same origin node.
4. It remeasures the 39 indicators.

**Conditions and statuses.**
- *Basic* removes ordinary candidate paths and structure ways classified `park_path`. *Extra removal* also removes structure ways classified `undetermined`. Ways classified `crossing_structure` are always kept.
- Cut ends are artificial endpoints. They are not counted as intersections or dead ends, but the reached fragment length is retained.
- Each condition's status is one of `area_incomplete`, `unclassified_structure`, `no_removal`, `ok` or `origin_isolated`.
- With no removal applied, the recomputed street counts and reach must equal the baseline in the station input; otherwise the station stops.

**Result.**
- In the release data, no station is `area_incomplete` or `unclassified_structure`.
- Basic condition: 600 `ok`, 12 `no_removal` and 3 `origin_isolated`, so 612 stations are measurable.
- Extra-removal condition: 598 `ok`, 12 `no_removal` and 5 `origin_isolated`, so 610 stations are measurable.
- The comparison in WALK_REVISION.md uses the 610 stations measurable under both conditions.
- An isolated origin leaves that station's measurements blank. It is a measurement hold, not a run failure. There were no failures.

Match the results with `metrics_800.tsv` (empty condition), `park_base.tsv` and `park_plus_undetermined.tsv` by station code and column name. The tolerance is absolute 1e-12 plus relative 1e-12 times the reference value. The command performs this check automatically. Look for PASS_615 for all stations or PASS_SINGLE_STATION for one. A single-station check does not certify the cohort.

## Starting point and scope

The district step starts from station representatives, the regional layer and the saved 800 m graphs. Compared with v0.3.0, it removes one limitation: the GIS intersection is now redone from public files.

The park step starts from two fixed inputs: the adopted structure-way table and the 615 station inputs. It rebuilds the park-modified graphs only from these inputs, not from the unmodified v0.3.0 graph alone. It does not:

- reproduce the historical OSM snapshot or the OSMnx walk filter (the filter cannot be re-checked from the inputs);
- classify structure ways or assemble park areas from raw OSM;
- re-derive the origin node, the incomplete-area IDs, the buffer-wide removal flags or the unresolved ways;
- include the internal converter that produced the station inputs from the adopted run.

The other limits in [WALK_REVISION.md](WALK_REVISION.md) still apply.

## Classification and reference tables

| File | Rows | Use |
| --- | --- | --- |
| `data/walk/park_structure_walk.tsv` | 1,540 | Adopted structure-way table for the walk park conditions. Read by `walk_park_batch`. |
| `data/supplement/park_classification.tsv` | 1,545 | Retained unchanged for the earlier procedure and its disclosure supplement. Not used by the walk park commands. |

Both files have the columns `way_id` and `final_class`. Compared with the earlier table, the walk table adds 4 ways and omits 9. The 1,536 shared ways all have the same class.

The district and park reference tables listed at the top (`station_geography.tsv`, `metrics_800.tsv`, `park_base.tsv`, `park_plus_undetermined.tsv`) are the v0.3.0 premeasured results, kept unchanged as expected values.

## Verification and limits

Pre-release verification covered both measurement procedures:

- **Separate environment.** The district and park code was installed in its own local environment and run there from the public-format inputs only.
- **District.** It agreed with `station_geography.tsv` for all 615 stations.
- **Park, per-station measurement.**
  - All 615 inputs passed.
  - In all three conditions, every indicator matched the published numerical tables. Status, missingness and reach/cut details were also checked against saved research records.
  - The empty condition reproduced the input street counts and reach at every station.
  - The largest difference was 1.4e-10, or 18.1% of the tolerance.

Edges may be added to the measured graph in a different order from the adopted run, so sums can differ in the last bits. Agreement is therefore tested within the tolerance, not byte for byte. The ZIP command was tested on station 1130103. The cohort check used the same station files and measurement code separately, then the batch comparison on all 615 saved outputs.

The agreement shows that the published inputs and code reproduce the adopted measurements. It does not check the upstream steps listed under "Starting point and scope". It also does not replace the author's interpretation of the figures.

## Source conditions

© OpenStreetMap contributors.
- **Park inputs.** `park_inputs_800.zip` and the measured tables are databases derived from OpenStreetMap. The author's database rights are offered under [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/); preserve attribution to [OpenStreetMap](https://www.openstreetmap.org/copyright). They contain OSM node and way IDs, projected coordinates and the limited tags listed above. They contain no names, other tags, editor metadata or contributor account data.
- **Station codes.** Station codes, including those used as file names, and station representative coordinates keep the original 駅データ.jp source conditions (2026-07-31 edition).
- **District data.** District membership and area intersections derive from the Tokyo Metropolitan University disaster recovery GIS archive. Attribution: 「『災害復興に関するGISデータアーカイブ』データ」, 佐々木里菜・松澤智佳子・益邑明伸（東京都立大学）, 関東大震災復興区画整理事業区域：東京市.
- **Code.** Program code is covered by the repository MIT licence.

See [SOURCE_NOTICES.md](SOURCE_NOTICES.md) for the terms of each source.
