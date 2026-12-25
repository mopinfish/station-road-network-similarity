# Data

The walk study uses the four directories below. Keep station codes as text. TSV headers name columns; JSON files record orders, settings and checksums.

| Directory | Contents |
| --- | --- |
| `walk/` | Station-level inputs: indicators at 600, 800 and 1,000 m (`metrics_*.tsv`), `feature_registry.tsv`, `station_geography.tsv` (district membership and in-district road length), park-condition indicators (`park_base.tsv`, `park_plus_undetermined.tsv`), adopted structure-way classes (`park_structure_walk.tsv`), `illustrated_pairs.tsv`, and checksums (`input_sha256.json`, `park_inputs.json`) |
| `walk_roads/` | Manifests for the three walk-graph ZIPs (archive and member SHA-256). Download the ZIPs as described in [EXTENSION.md](../EXTENSION.md). |
| `walk_reference/` | Frozen tables and matrix that analysis output is checked against |
| `supplement/` | Station representatives (615 station groups) and the unchanged district layer (69 polygons) |

For the separate fixed-road tables, see [data transformations](../FIXED_ROAD_DATA.md).

## Terms

Data files are outside the MIT grant for code. OSM-derived databases are under ODbL 1.0 (© OpenStreetMap contributors). Station codes and coordinates, and the district layer, keep their original conditions. See [DATA_LICENSE.md](../DATA_LICENSE.md), [SOURCE_NOTICES.md](../SOURCE_NOTICES.md) and [DATA_AVAILABILITY.md](../DATA_AVAILABILITY.md).
