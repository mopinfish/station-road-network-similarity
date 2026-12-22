# Source notices and distribution conditions

The original notices below accompanied paper1-v0.1.1 (2026-11-16). They continue to apply to their identified inputs; the walk-revision notice below covers the additional material in paper1-v0.3.0.

Author-created software, tests and technical documentation are licensed under MIT in the accompanying repository. That license does not replace the conditions of research data or third-party contents. Copyright in these new technical descriptions: Noboru Otsuka.

## OpenStreetMap and the numerical database

© OpenStreetMap contributors. [OpenStreetMap copyright and licence](https://www.openstreetmap.org/copyright). OpenStreetMap is available under the [Open Database License 1.0](https://opendatacommons.org/licenses/odbl/1-0/).

The release treats the OSM-derived numerical database and the author-created database rights in `park_classification.tsv` and `park_area_decisions.json` under ODbL 1.0. This conservative policy does not assert an exemption for aggregates or expected-output files. It does not purport to license unrelated third-party rights. The full selected numerical tables, METHODS.md and the additional saved contents form the machine-readable disclosure package; original OSM history files, contributor personal metadata and private observations are not included. See [OSMF attribution guidance](https://osmfoundation.org/wiki/Licence/Attribution_Guidelines).

## Station definitions and coordinates

`station_representatives.tsv` derives from the 2026-07-31 free station edition provided by [駅データ.jp](https://www.ekidata.jp/). See the [source terms](https://www.ekidata.jp/agreement.php), checked 2026-11-16 (page revision 2025-06-04). Those terms permit use, processing and third-party supply; unprocessed supply must be free of charge and the stated prohibited uses remain applicable. This supplement is distributed free of charge. IDs, member definitions and adopted centroid coordinates are derived station data, not MIT-licensed program configuration. No assertion is made that the author can replace the provider's conditions with ODbL. The station table is identified separately from OSM-derived numerical database rights.

## TMU reference layer

Source: **「『災害復興に関するGISデータアーカイブ』データ」**.

`tmu_land_readjustment_20231208.geojson` is an unchanged saved copy of [関東大震災復興区画整理事業区域：東京市：GeoJSON](https://masumura.ues.tmu.ac.jp/dr_gis/download/gke_landreadjustment_tokyo_json/). Creation: July 2023; attribute update: December 2023. Creators named by the source: 佐々木里菜・松澤智佳子・益邑明伸（東京都立大学）. Original reference: 復興事務局編『帝都復興事業誌』土地區劃整理篇「東京土地区画整理図（整理後）」.

The [archive's own terms](https://masumura.ues.tmu.ac.jp/dr_gis/termsofconditions/), checked 2026-11-16, permit use including commercial use except improper purposes and require the stated attribution, subject to any dataset-specific instructions. This separate source layer is **not relicensed by the author under MIT or ODbL**. Preserve the source notice and consult the original terms. The source does not expressly state a right to sublicense it under an arbitrary replacement licence. Inclusion as an unchanged, independently identified reference input preserves those original conditions; there is no representation that all third-party rights have become the author's.

## No broader claims

These disclosures do not establish spatial independence, causal road-sharing effects, permission to redistribute contributor personal metadata, or identical future availability of the original downloads. The Geofabrik Kanto history was retrieved on 2026-08-07 JST (2026-08-06 UTC). The exact transfer completion time and final redirect URL are unknown. The distribution address opened was `https://osm-internal.download.geofabrik.de/asia/japan/kanto-internal.osh.pbf`. The reconstructed snapshot represents 2026-07-27 15:04:33 UTC. The current TMU website's displayed file size differs from the saved file, so the saved SHA identifies this input rather than claiming that today's download is byte-identical.

## Walk revision

The baseline graphs under `data/walk_roads/` and their station-level indicators under `data/walk/` use the 2026-07-27 15:04:33 UTC snapshot reconstructed from the Geofabrik Kanto OSM history file. These data carry © OpenStreetMap contributors attribution and ODbL 1.0 terms. Station-group filenames/IDs and projected representative coordinates retain the station-provider conditions above. `station_geography.tsv` records membership and measured road coverage using the same TMU reference polygons and attribution. The supplied graph databases use an attribute allow-list and exclude OSM editor personal metadata. See [WALK_REVISION.md](WALK_REVISION.md).

## Park inputs for the 800 m walk analysis

© OpenStreetMap contributors. The OSM-derived contents of `park_inputs_800.zip` and the author's database rights in `data/walk/park_structure_walk.tsv` are available under [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/). See [OpenStreetMap attribution](https://www.openstreetmap.org/copyright). Station codes, including filenames, retain the [station provider's conditions](https://www.ekidata.jp/agreement.php). The data are supplied free of charge. The MIT grant covers code, not these datasets. No contributor account metadata or history files are included.
