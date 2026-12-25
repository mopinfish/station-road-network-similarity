# Data availability

## What is distributed

The repository holds the station-level inputs and reference tables for the walk study (see [data/README.md](data/README.md)). The basic analysis and audit need no external data.

| Task | Additional files |
| --- | --- |
| Measure 39 indicators | One walk ZIP per radius (600, 800 or 1,000 m) |
| Map the six pairs or calculate district coverage | `walk_800.zip` |
| Remeasure park conditions | `park_inputs_800.zip` |

See [download links and commands](EXTENSION.md). Each archive covers 615 stations. The repository includes checksums in `data/walk_roads/` and `data/walk/park_inputs.json`.

## Sources

The supplied inputs derive from OpenStreetMap (27 July 2026), 駅データ.jp (31 July 2026) and the Tokyo Metropolitan University disaster recovery GIS archive. The raw OSM history and station CSV are excluded. See [source details and attribution](SOURCE_NOTICES.md) and [data terms](DATA_LICENSE.md).
