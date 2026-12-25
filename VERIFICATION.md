# Verification

Run the commands in [Reproduce the study](REPRODUCE.md) and [Optional measurements](EXTENSION.md). Station IDs, ranks and counts must match exactly. Numerical tolerances apply to floating-point values.

| Command | Compares | Rule |
| --- | --- | --- |
| `walk_verify analysis` | Feature selection, 188,805 pair similarities, top-ten lists, frozen tables in `data/walk_reference/`, distance statistics | Exact IDs and counts; 1e-12 (similarities), 1e-8 (distance models) |
| `walk_verify roads` | 39 remeasured columns per station | 1e-12 absolute plus 1e-12 relative |
| `walk_region` | Membership of 615 stations; road length of 44 inside stations | 1e-6 m absolute plus 1e-9 relative |
| `walk_park_batch` | 39 indicators and status under three park conditions | 1e-12 absolute plus 1e-12 relative |
| `walk_audit` | 1,600 m classification against WGS84 geodesics; nearby pairs; six Table 7 draws | Exact decisions and counts; absolute tolerance 1e-9 on the maximum absolute relative distance error |

## Expected audit results

- The projected and WGS84 geodesic distances classify the same 1,959 pairs within 1,600 m. Among 615 stations, 270 have a nearby station in their top ten, accounting for 467 directed matches.
- Figure 2 uses six draws with seed 20261130 and 43 explicit exclusions. The first draw in each group matches the published pair. The audit checks the order as well as the IDs. The original check for station names or IDs in private documents and the visual interpretation are outside its scope.
- The park runs leave 615, 612 and 610 measurable stations under no removal, basic removal and additional removal.

## Coverage and failures

The basic check compares the saved selection, matrix, rankings, distance correlations and reference columns in the sensitivity, regional and example-pair tables. It does not check every derived column or table. Use the distance option for confidence intervals and model fits.

If a check fails, confirm the source files, package versions and station order. BLAS builds and thread counts can affect close rankings. Keep the supplied reference values unchanged.
