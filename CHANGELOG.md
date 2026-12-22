# Change log

## paper1-v0.4.0

Recompute district membership and road coverage. Re-evaluate park-path cuts and remeasure the network from saved station inputs and a fixed structural-way decision table. Add one ZIP and reuse the three walk graph archives from paper1-v0.3.0. Clarify the history retrieval date. No changes to the published measurement tables or selection rule.

## paper1-v0.3.0 — 2026-12-11

Add the walk-network revision for 615 stations. The new entry points measure saved walk networks at three radii, select eight of 29 candidates, and reproduce the main similarities and sensitivity analyses from the measured inputs. Each radius has a separate ODbL Release asset. See [instructions, sources and limitations](WALK_REVISION.md). Older tags preserve their own network definitions and reported results.

## paper1-v0.2.0 — 2026-11-17

Add a fixed-archive fetcher, a self-contained 39-indicator measurement implementation from saved road reach/fragments, and a small JSON-to-main-input adapter with executable full-cohort instructions. Complete the 615-record, three-range comparison and unchanged main downstream verification. Keep station correspondence separate from the ODbL road archive; provide standalone archive methods and per-file conditions. Pin the separate road archive to the paper1-v0.2.0 Release asset with its fixed size and SHA256. Existing published versions and scientific inputs remain unchanged.

## paper1-v0.1.1 — 2026-11-16

Restore the original CRLF bytes in 23 TSV files that Git normalized to LF in paper1-v0.1.0. Numerical values, algorithms and expected results are unchanged. Add `.gitattributes` to preserve exact file bytes on commit and checkout. Version 0.1.0 has manifest mismatches for these files and should not be used for byte-level reproduction; its tag remains unchanged.

## paper1-v0.1.0 — 2026-11-16

New minimal numerical implementations from saved paper indicators and adopted analysis settings. The executable workflow starts from saved indicators; upstream road-generation reproduction is outside its scope.

Selected MIT for original code/tests/technical documentation; data are excluded from that grant. Added research-team and university affiliation credits, licensing scope and software citation metadata.

Released the saved-input disclosure supplement and data terms: adopted classifications/decisions, station representatives, unchanged regional layer, upstream methods and source notices. Scientific code and existing numerical inputs are unchanged; no new analysis.
