# Data licensing scope for the release

The software, tests and author-created technical documents use MIT. That grant does not cover the research data. The following terms apply to the data in this release.

## Numerical database and classification decisions

To the extent the author holds database rights, the selected numerical database under `data/main/`, `data/sensitivity/` and `data/regional_distance/`, including inputs, expected results, fixed scales, pair distances, station candidate lists and summaries, is available under the [Open Database License 1.0](https://opendatacommons.org/licenses/odbl/1-0/). The same treatment applies to the author-created database rights in `data/supplement/park_classification.tsv` and `data/supplement/park_area_decisions.json`.

© OpenStreetMap contributors. The original OpenStreetMap database is available under ODbL 1.0. This release policy does not claim that numerical aggregation, removal of geometry or storage as an expected result exempts a derived database from the source conditions. See [OpenStreetMap copyright](https://www.openstreetmap.org/copyright).

ODbL governs database rights, not every separate right in each item. Station IDs and other station-derived contents retain the station provider's applicable terms; regional memberships and regional summaries retain the reference-layer attribution. These third-party rights are not purportedly replaced by the author's grant.

## Separately identified third-party inputs

| Input | Applicable source conditions |
| --- | --- |
| `data/supplement/station_representatives.tsv` | Derived from 駅データ.jp; its processing and third-party provision terms remain applicable. Distribution is free of charge. |
| `data/supplement/tmu_land_readjustment_20231208.geojson` | Unchanged TMU archive input under the archive's original terms and required attribution; not relicensed by the author under MIT or ODbL. |

See `SOURCE_NOTICES.md` for the providers, source editions, links and required notices. The data manifests and data-directory notices do not extend the MIT grant to these files.

## Disclosure package

The package provides the complete selected numerical tables, the upstream transformation descriptions in `METHODS.md`, and the additional adopted classifications, station definitions/representatives and regional reference input in `data/supplement/`. It is prepared as the concrete disclosure corresponding to the database and method/additional-content alternatives in ODbL section 4.6. Its scope has to be read with the distinct rights over third-party contents above; it is not a certification of every legal classification.

The original OSM history and contributor personal metadata are excluded. The Geofabrik Kanto history was retrieved on 2026-08-07 JST (2026-08-06 UTC). The exact transfer completion time and final redirect URL are unknown. The released v0.1.1 code starts from saved indicators. The v0.2.0 extension adds measurement from saved road reach/fragments, while upstream acquisition and reach extraction remain described methods, not executable regeneration from external OSM. It preserves the adopted research inputs and definitions.

## Fixed-road extension

The separately packaged `road_measurement_v1` database is prepared under ODbL 1.0, including road geometry, identifiers, reach/fragments and adopted road origins. See its `ROAD_DATA_LICENSE.md` and `SOURCE_NOTICES.md`. It carries no research-only or noncommercial restriction. Its fixed Release asset URL, size and SHA256 are recorded in `road_data.json`.

`data/road_measurement/station_map.tsv` is a separate station-derived correspondence/offset table under the provider's original conditions, with its own notice. It is excluded from the software MIT grant and is not relicensed as part of the ODbL road archive. Data-directory metadata/notices do not extend MIT to data. New fetcher and measurement code and their tests remain under the existing software MIT licence. The archive contains its own methods description (`METHODS.md`), a link to the fixed v0.1.1 upstream methods, and per-file conditions in its manifest. Adopted road origins are road points selected using station representative points; this does not claim independence from station-derived information.

## Walk revision

The saved walk graphs in `data/walk_roads/` are OSM-derived databases, © OpenStreetMap contributors, under ODbL 1.0. The author-controlled rights in the numerical database in `data/walk/` are distributed under ODbL 1.0. The same applies to the frozen reference results in `data/walk_reference/`, which hold expected values only. They are data, not software, and are not covered by the MIT grant. Station codes and pair IDs in these tables keep the station provider's terms, and regional group results keep the TMU archive notice. Station codes and station-derived representatives retain the 駅データ.jp terms; the geographic memberships/lengths retain the TMU archive notice. See [the walk revision methods and data inventory](WALK_REVISION.md). This extension preserves the separately identified rights in third-party contents and excludes editor metadata and raw station-provider records.

## Park inputs for the 800 m walk analysis

© OpenStreetMap contributors. The OSM-derived contents of `park_inputs_800.zip` and the author's database rights in `data/walk/park_structure_walk.tsv` are available under [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/). See [OpenStreetMap attribution](https://www.openstreetmap.org/copyright). Station codes, including filenames, retain the [station provider's conditions](https://www.ekidata.jp/agreement.php). The data are supplied free of charge. The MIT grant covers code, not these datasets. No contributor account metadata or history files are included.
