# Methods

## Inputs

Walk networks come from the OpenStreetMap snapshot of 2026-07-27 15:04:33 UTC, extracted with OSMnx 2.0.1 for 615 station groups at 600, 800 and 1,000 m. Each origin is the walk-network node nearest the station's representative point.

## Indicators

Each saved graph yields 39 indicators. `feature_registry.tsv` marks the 29 selection candidates, duplicates and audit columns.

## Selection and similarity

At 800 m, each candidate is rescaled to [0, 1]. Its sample standard deviation is multiplied by one minus its largest absolute cosine with a more dispersed column (the most dispersed column uses its smallest). Rank the indicators by this score, based on [Xie et al. (2021)](https://doi.org/10.3389/fgene.2021.684100). Stop when all six categories are represented. This selects eight indicators. These are standardised by median and interquartile range (IQR) over the 615 stations. Rank other stations by cosine similarity. Break ties by ascending station code.

## Comparisons

- **Radius, scale, clipping:** refit scales at each radius (median/IQR or mean/SD), or clip raw values at Q1−3 IQR and Q3+3 IQR.
- **Omission:** omit one indicator at a time across all stations. Group stations by the largest component’s share of squared vector length. Report mean top-ten overlap after omitting that component in each group.
- **Distant pairs:** representatives more than 1,600 m apart at 800 m. Radius comparisons use twice the larger radius.
- **District:** 44 stations lie inside the Tokyo land readjustment area (EPSG:32654); in-area road length is measured.
- **Park removal:** eligible park paths are cut and the 800 m reach repeated from the same origin; 610 stations are measurable under both conditions.
- **Distance models:** 20 repetitions of five-fold station cross-validation and 2,000 bootstrap replicates.

## Scope

The code uses extracted walking networks, a classification table for grade-separated roads and prepared park areas. It repeats the park-path cut decisions and remeasures the networks. It does not recreate these inputs. Figure interpretation is the author's assessment.
