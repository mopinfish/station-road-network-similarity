"""Remeasure the 800 m walk park conditions for all stations (or one) and check the saved tables.

Run from the repository root:

  python -m paper1.walk_park_batch --archive park_inputs_800.zip --output DIR --workers 2 [--station 1130103]

Inputs
  --archive        ZIP whose top level holds exactly one ``{code}.json.gz`` per station in the
                   input format of ``paper1.walk_park_measure``; nothing else, no directories.
  data/walk/park_inputs.json
                   {"count": 615, "bytes": <ZIP size>, "sha256": <sha256 of the ZIP>, "members": {<code>: <sha256 of {code}.json.gz>}}
                   The member keys must equal the 615 stations of the reference tables.
  data/walk/park_structure_walk.tsv
                   structure table, pinned by ``walk_park_measure.TABLE_SHA256``.
  data/walk/metrics_800.tsv, park_base.tsv, park_plus_undetermined.tsv
                   reference tables, pinned by data/walk/input_sha256.json.

Each target member is read from the ZIP (never extracted) and its sha256 is checked. Then
``walk_park_measure.load_station`` and ``measure_station`` validate and measure it. The 39 values
of the empty removal are compared with metrics_800.tsv. For each condition the ``reason`` must
be equal, and the 39 values are compared with park_<condition>.tsv. A blank cell must be a
missing value (None). A number must satisfy |a - b| <= 1e-12 + 1e-12 * |b|. Values exist only
for the reasons ok and no_removal.

Outputs (DIR must not exist):
  DIR/stations/<code>.json   one measurement record per measured station
  DIR/summary.json           coverage, counts, largest differences, failures and mismatches

Exit status 0: every target station was measured, and every cell and reason was compared
within tolerance. Exit status 1: a station failed, a value mismatched, or a station was not
compared. Exit status 2: invalid input or output directory, detected before measuring.

Status: written without execution. It has not been run against the archive.
"""
from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import json
import math
import re
import sys
import zipfile
from collections import Counter
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from concurrent.futures.process import BrokenProcessPool
from pathlib import Path

from .road_measurement import FEATURES
from .walk_park_measure import TABLE_SHA256, load_station, measure_station
from .walk_park_rules import CONDITIONS, RuleError, load_structure_table

OUTPUT_FORMAT = "paper1_walk_park_batch_v1"
STATION_COUNT = 615
MEMBER_SUFFIX = ".json.gz"
CODE_PATTERN = re.compile(r"[0-9]+")
SHA_PATTERN = re.compile(r"[0-9a-f]{64}")
ATOL = 1e-12
RTOL = 1e-12
VALUE_REASONS = frozenset({"ok", "no_removal"})
CONDITION_REASONS = frozenset({"ok", "no_removal", "origin_isolated", "area_incomplete",
                               "unclassified_structure"})
TABLES = {"empty": ("metrics_800.tsv", ()),
          **{c: (f"park_{c}.tsv", ("reason", "complete8")) for c in CONDITIONS}}
MISMATCH_LIMIT = 200


class BatchError(RuntimeError):
    """Invalid batch input; raised before any station is measured."""


# ----------------------------------------------------------------------------- inputs
def sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_reference(path, extra):
    """Reference table keyed by g_cd: {"values": {feature: float | None}[, "reason": str]}."""
    with Path(path).open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.reader(f, delimiter="\t"))
    if not rows:
        raise BatchError(f"{path.name}: empty table")
    header = rows[0]
    if header != ["g_cd", *extra, *FEATURES]:
        raise BatchError(f"{path.name}: columns differ from g_cd, {list(extra)} and the 39 features")
    table = {}
    for line, row in enumerate(rows[1:], 2):
        if len(row) != len(header):
            raise BatchError(f"{path.name}:{line}: {len(row)} cells for {len(header)} columns")
        code = row[0]
        if not CODE_PATTERN.fullmatch(code) or code in table:
            raise BatchError(f"{path.name}:{line}: invalid or duplicate g_cd {code!r}")
        cells = dict(zip(header, row))
        values = {}
        for f in FEATURES:
            text = cells[f]
            if text == "":
                values[f] = None
                continue
            try:
                number = float(text)
            except ValueError:
                raise BatchError(f"{path.name}:{line}: {f} is not a number") from None
            if not math.isfinite(number):
                raise BatchError(f"{path.name}:{line}: {f} is not finite")
            values[f] = number
        rec = {"values": values}
        if "reason" in extra:
            reason = cells["reason"]
            if reason not in CONDITION_REASONS:
                raise BatchError(f"{path.name}:{line}: unknown reason {reason!r}")
            if reason not in VALUE_REASONS and any(v is not None for v in values.values()):
                raise BatchError(f"{path.name}:{line}: values present for reason {reason}")
            rec["reason"] = reason
        table[code] = rec
    return table


def load_references(data):
    pins = json.loads((data / "input_sha256.json").read_text(encoding="utf-8"))
    if not isinstance(pins, dict):
        raise BatchError("input_sha256.json must be an object")
    refs = {}
    for key, (name, extra) in TABLES.items():
        path = data / name
        if pins.get(name) != sha256_file(path):
            raise BatchError(f"{name}: sha256 differs from input_sha256.json")
        refs[key] = read_reference(path, extra)
    ids = set(refs["empty"])
    if len(ids) != STATION_COUNT or any(set(t) != ids for t in refs.values()):
        raise BatchError(f"reference tables must list the same {STATION_COUNT} stations")
    return refs, ids


def load_manifest(path, ids):
    obj = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(obj, dict) or set(obj) != {"count", "bytes", "sha256", "members"}:
        raise BatchError("park_inputs.json: expected count, bytes, sha256 and members")
    if obj["count"] != STATION_COUNT or not isinstance(obj["bytes"], int) or obj["bytes"] <= 0:
        raise BatchError("invalid count or archive size")
    archive_sha, members = obj["sha256"], obj["members"]
    if not isinstance(archive_sha, str) or not SHA_PATTERN.fullmatch(archive_sha):
        raise BatchError("park_inputs.json: sha256 must be 64 lowercase hex digits")
    if not isinstance(members, dict):
        raise BatchError("park_inputs.json: members must be an object")
    for code, digest in members.items():
        if not CODE_PATTERN.fullmatch(code):
            raise BatchError(f"park_inputs.json: invalid station code {code!r}")
        if not isinstance(digest, str) or not SHA_PATTERN.fullmatch(digest):
            raise BatchError(f"park_inputs.json: invalid sha256 for {code}")
    if set(members) != ids:
        raise BatchError(f"park_inputs.json: members differ from the {STATION_COUNT} reference stations")
    return archive_sha, members, obj["bytes"]


def check_archive_names(zf, members):
    infos = zf.infolist()
    names = [i.filename for i in infos]
    if len(names) != len(set(names)) or any(i.is_dir() for i in infos):
        raise BatchError("archive contains duplicate names or directories")
    if set(names) != {code + MEMBER_SUFFIX for code in members}:
        raise BatchError("archive members must be exactly {code}.json.gz for the listed stations")


# ----------------------------------------------------------------------------- worker
def measure_member(code, raw, table, table_sha):
    """Validate and measure one station in a worker process; never raises."""
    try:
        obj = json.loads(gzip.decompress(raw))
        if not isinstance(obj, dict) or obj.get("station") != code:
            raise BatchError(f"station field differs from the member name {code}")
        record = measure_station(load_station(obj), table)
        record.update(input_sha256=hashlib.sha256(raw).hexdigest(), table_sha256=table_sha)
        return code, True, record
    except Exception as exc:  # reported as a failed station, never skipped
        return code, False, f"{type(exc).__name__}: {exc}"


# ----------------------------------------------------------------------------- comparison
class Comparison:
    def __init__(self):
        self.cells = 0
        self.reasons = 0
        self.max_abs = 0.0
        self.max_fraction = 0.0
        self.mismatches = 0
        self.examples = []
        self.reason_counts = Counter()
        self.stations = set()

    def _miss(self, code, item, actual, expected):
        self.mismatches += 1
        if len(self.examples) < MISMATCH_LIMIT:
            self.examples.append(dict(station=code, item=item, actual=repr(actual)[:120],
                                      expected=repr(expected)[:120]))

    def values(self, code, where, values, ref):
        if values is not None and (not isinstance(values, dict) or list(values) != list(FEATURES)):
            self._miss(code, where + ".keys", values if not isinstance(values, dict) else sorted(values),
                       "the 39 features in order")
        got = values if isinstance(values, dict) else {}
        for f in FEATURES:
            self.cells += 1
            expected, actual = ref[f], got.get(f)
            if expected is None:
                if actual is not None:
                    self._miss(code, f"{where}.{f}", actual, None)
                continue
            if actual is None or isinstance(actual, bool) or not isinstance(actual, (int, float)):
                self._miss(code, f"{where}.{f}", actual, expected)
                continue
            a = float(actual)
            delta = abs(a - expected)
            limit = ATOL + RTOL * abs(expected)
            if not (math.isfinite(a) and delta <= limit):  # NaN fails here
                self._miss(code, f"{where}.{f}", actual, expected)
            if math.isfinite(delta):
                self.max_abs = max(self.max_abs, delta)
                self.max_fraction = max(self.max_fraction, delta / limit)

    def record(self, code, record, refs):
        if record.get("station") != code:
            self._miss(code, "station", record.get("station"), code)
        empty = record.get("empty")
        self.values(code, "empty", empty.get("values") if isinstance(empty, dict) else None,
                    refs["empty"][code]["values"])
        conds = record.get("conditions")
        if not isinstance(conds, dict) or set(conds) != set(CONDITIONS):
            self._miss(code, "conditions", sorted(conds) if isinstance(conds, dict) else conds,
                       list(CONDITIONS))
            conds = conds if isinstance(conds, dict) else {}
        for c in CONDITIONS:
            ref = refs[c][code]
            res = conds.get(c)
            res = res if isinstance(res, dict) else {}
            reason = res.get("reason")
            self.reasons += 1
            self.reason_counts[f"{c}:{reason}"] += 1
            if reason != ref["reason"]:
                self._miss(code, f"{c}.reason", reason, ref["reason"])
            if ("values" in res) != (ref["reason"] in VALUE_REASONS):
                self._miss(code, f"{c}.values_present", "values" in res, ref["reason"] in VALUE_REASONS)
            self.values(code, c, res.get("values"), ref["values"])
        self.stations.add(code)


# ----------------------------------------------------------------------------- batch
def handle(code, outcome, stations_dir, refs, comparison, failures):
    rcode, ok, payload = outcome
    if rcode != code:
        failures[code] = f"worker returned station {rcode}"
        return
    if not ok:
        failures[code] = payload
        return
    try:
        text = json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
        with (stations_dir / f"{code}.json").open("x", encoding="utf-8") as f:
            f.write(text)
    except (ValueError, OSError) as exc:
        failures[code] = f"record not saved: {exc}"
        return
    comparison.record(code, payload, refs)


def measure_all(zf, targets, members, table, table_sha, workers, stations_dir, refs, comparison, failures):
    queue = iter(targets)
    pending = {}

    def submit_next(pool):
        for code in queue:
            try:
                raw = zf.read(code + MEMBER_SUFFIX)
            except (zipfile.BadZipFile, OSError, KeyError) as exc:
                failures[code] = f"archive read failed: {exc}"
                continue
            if hashlib.sha256(raw).hexdigest() != members[code]:
                failures[code] = "member sha256 differs from park_inputs.json"
                continue
            pending[pool.submit(measure_member, code, raw, table, table_sha)] = code
            return True
        return False

    done = 0
    try:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            for _ in range(2 * workers):  # bounded number of members held in memory
                if not submit_next(pool):
                    break
            while pending:
                finished, _ = wait(pending, return_when=FIRST_COMPLETED)
                for future in finished:
                    code = pending.pop(future)
                    try:
                        outcome = future.result()
                    except BrokenProcessPool:
                        failures[code] = "worker pool broken"
                        raise
                    except Exception as exc:
                        failures[code] = f"worker error: {type(exc).__name__}: {exc}"
                    else:
                        handle(code, outcome, stations_dir, refs, comparison, failures)
                    done += 1
                    if done % 10 == 0 or done == len(targets):
                        print(f"{done}/{len(targets)}", file=sys.stderr, flush=True)
                    submit_next(pool)
    except BrokenProcessPool as exc:
        for code in pending.values():
            failures.setdefault(code, f"worker pool broken: {exc}")
        for code in queue:
            failures.setdefault(code, "not measured: worker pool broken")


def run(args):
    if args.workers < 1:
        raise BatchError("--workers must be at least 1")
    data = args.data
    refs, ids = load_references(data)
    archive_sha, members, size = load_manifest(data / "park_inputs.json", ids)
    if args.station is not None and args.station not in ids:
        raise BatchError(f"--station {args.station} is not one of the reference stations")
    targets = sorted(ids) if args.station is None else [args.station]
    table_path = data / "park_structure_walk.tsv"
    table = load_structure_table(table_path, expected_sha256=TABLE_SHA256)
    table_sha = sha256_file(table_path)
    if args.archive.stat().st_size != size or sha256_file(args.archive) != archive_sha:
        raise BatchError("archive sha256 differs from park_inputs.json")

    comparison, failures = Comparison(), {}
    with zipfile.ZipFile(args.archive) as zf:
        check_archive_names(zf, members)
        args.output.mkdir(parents=True, exist_ok=False)
        stations_dir = args.output / "stations"
        stations_dir.mkdir()
        measure_all(zf, targets, members, table, table_sha, args.workers, stations_dir, refs,
                    comparison, failures)

    n = len(targets)
    cells_expected = n * len(TABLES) * len(FEATURES)
    reasons_expected = n * len(CONDITIONS)
    not_compared = sorted(set(targets) - comparison.stations)
    complete = (not not_compared and comparison.cells == cells_expected
                and comparison.reasons == reasons_expected)
    passed = complete and not failures and comparison.mismatches == 0
    mode = "all" if args.station is None else "single"
    result = ("PASS_615" if mode == "all" else "PASS_SINGLE_STATION") if passed else "FAIL"
    summary = dict(format=OUTPUT_FORMAT, mode=mode, result=result,
                   archive_sha256=archive_sha, table_sha256=table_sha,
                   tolerance=dict(atol=ATOL, rtol=RTOL),
                   stations_targeted=n, stations_compared=len(comparison.stations),
                   stations_not_compared=not_compared,
                   cells_compared=comparison.cells, cells_expected=cells_expected,
                   reasons_compared=comparison.reasons, reasons_expected=reasons_expected,
                   max_abs_difference=comparison.max_abs,
                   max_fraction_of_tolerance=comparison.max_fraction,
                   reason_counts=dict(sorted(comparison.reason_counts.items())),
                   failure_count=len(failures), failures=dict(sorted(failures.items())),
                   mismatch_count=comparison.mismatches, mismatch_examples=comparison.examples)
    text = json.dumps(summary, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    with (args.output / "summary.json").open("x", encoding="utf-8") as f:
        f.write(text)
    print(text, end="")
    return 0 if passed else 1


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--archive", type=Path, required=True, help="ZIP of {code}.json.gz station inputs")
    parser.add_argument("--output", type=Path, required=True, help="new directory (must not exist)")
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--station", help="measure and check one station only")
    parser.add_argument("--data", type=Path, default=Path("data/walk"))
    args = parser.parse_args(argv)
    try:
        return run(args)
    except (BatchError, RuleError, OSError, ValueError, zipfile.BadZipFile) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
