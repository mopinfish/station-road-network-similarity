# Optional measurements

These steps remeasure walk-study values from saved inputs and compare them with the shipped tables. For the main analysis, use the [reproduction guide](REPRODUCE.md). Use Python 3.12 and `requirements.txt`, run from the repository root, and write each output to a new path.

## Download the assets

Road graphs (600, 800 and 1,000 m) go in `data/walk_roads/`. Download only the radii you need. Skip files already present.

- [walk_600.zip](https://github.com/mopinfish/station-road-network-similarity/releases/download/paper1-v0.5.0/walk_600.zip)
- [walk_800.zip](https://github.com/mopinfish/station-road-network-similarity/releases/download/paper1-v0.5.0/walk_800.zip)
- [walk_1000.zip](https://github.com/mopinfish/station-road-network-similarity/releases/download/paper1-v0.5.0/walk_1000.zip)

To download all three into a directory without the ZIPs, use GitHub CLI.

    gh release download paper1-v0.5.0 --repo mopinfish/station-road-network-similarity --pattern 'walk_*.zip' --dir data/walk_roads

Park inputs (800 m) go in the repository root. Download [park_inputs_800.zip](https://github.com/mopinfish/station-road-network-similarity/releases/download/paper1-v0.5.0/park_inputs_800.zip) or run:

    gh release download paper1-v0.5.0 --repo mopinfish/station-road-network-similarity --pattern 'park_inputs_800.zip'

The measurement commands verify their inputs against the manifests (`data/walk_roads/*.json`, `data/walk/park_inputs.json`).

## Measurements

**39 road indicators.** The first command measures one station, the second all 615. For other radii, change the radius and output filename in both measurement and verification commands. Omit `--require-all` when checking a subset.

    python -m paper1.walk_measure --radius 800 --station 9933605 --output measured-station.tsv
    python -m paper1.walk_measure --radius 800 --workers 4 --output measured-800.tsv
    python -m paper1.walk_verify roads --require-all --radius 800 measured-800.tsv

**Reconstruction district.** Needs `walk_800.zip`. Checks membership for all 615 stations and measures road length within the district for the 44 stations inside it.

    python -m paper1.walk_region --self-test
    python -m paper1.walk_region --output region-geography.tsv

**Park removal.** Remeasures the 39 indicators at 800 m with no removal, basic removal and additional removal. Add `--station 1130103` for one station. A full run can take hours and ends with `PASS_615`; `PASS_SINGLE_STATION` does not certify the full set.

    python -m paper1.walk_park_batch --archive park_inputs_800.zip --output park-results-800 --workers 2

See [verification criteria](VERIFICATION.md) and [source credits](SOURCE_NOTICES.md).
