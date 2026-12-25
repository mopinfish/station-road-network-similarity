"""Draw paper 1 walk-network Figures 2 and 3 from public files only.

Figure 2: six illustrated station pairs, in the order of illustrated_pairs.tsv.
  Common scale: origin-centred +-850 m frame,
  one scale for every panel, projected north up (EPSG:32654, no rotation),
  800 m walk roads only, 500 m scale bar, grey origin dot, white circle at the
  station representative point (a note is printed when it lies outside the frame).
Figure 3: empirical CDF of 800 m cosine similarity by region class (II, IO, OO),
  two panels (all pairs; pairs farther than 1,600 m), black lines of three types.

    python -m paper1.walk_figures --results out/walk --roads data/walk_roads/walk_800.zip \
        --output out/walk_figures

--results is a paper1.walk_analysis output directory (needs illustrated_pairs.tsv,
region_ecdf.tsv.gz, region.tsv). The saved walk_800.json next to the ZIP is checked.
Representative points come from --data/station_geography.tsv (default data/walk).
"""

import argparse
import hashlib
import json
import zipfile
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib.collections import LineCollection  # noqa: E402
from shapely.geometry import LineString  # noqa: E402

from .walk_analysis import load_stations  # noqa: E402
from .walk_region import projected_network, read_graph  # noqa: E402

HALF_EXTENT_M = 850.0
SCALE_BAR_M = 500
RADIUS = 800
TIE_TOL_M = 1e-6
STYLES = {"II": "-", "IO": "--", "OO": ":"}
NAMES = {"II": "Inside-inside (II)", "IO": "Inside-outside (IO)", "OO": "Outside-outside (OO)"}
SCOPES = (("all", "All pairs"), ("far", "Pairs more than 1,600 m apart"))


class FigureError(RuntimeError):
    """Input or frame contract failure: stop, never draw a partial figure."""


def sha256_file(path):
    with Path(path).open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def panel(bundle, manifest, geography, code):
    """Return (code, origin_xy, center_xy, offset_m, lines) for one station."""
    network = projected_network(read_graph(bundle, code, manifest["members"][code]))
    nodes = list(network.nodes)
    xy = np.array([(network.nodes[n]["x"], network.nodes[n]["y"]) for n in nodes])
    center = geography.loc[code, ["x_m", "y_m"]].to_numpy(dtype=float)
    dist = np.hypot(*(xy - center).T)
    order = np.argsort(dist, kind="stable")
    if len(order) > 1 and dist[order[1]] - dist[order[0]] <= TIE_TOL_M:
        raise FigureError(f"station {code}: tied nearest origin candidates")
    origin = xy[order[0]]
    lines = set()
    for u, v, edge in network.edges(data=True):
        line = edge.get("geometry")
        if line is None:
            line = LineString([(network.nodes[k]["x"], network.nodes[k]["y"]) for k in (u, v)])
        points = tuple((float(x), float(y)) for x, y in line.coords)
        lines.add(min(points, points[::-1]))
    lines = sorted(lines)
    for points in lines:
        for x, y in points:
            if abs(x - origin[0]) > HALF_EXTENT_M or abs(y - origin[1]) > HALF_EXTENT_M:
                raise FigureError(f"station {code}: vertex outside +-{HALF_EXTENT_M} m frame")
    return code, origin, center, float(dist[order[0]]), lines


def draw_panel(ax, item, label):
    code, origin, center, offset, lines = item
    ox, oy = origin
    ax.add_collection(
        LineCollection([list(p) for p in lines], colors="#000000", linewidths=0.8, capstyle="butt")
    )
    ax.plot([ox], [oy], marker="o", markersize=4, color="#808080", linestyle="none")
    if abs(center[0] - ox) <= HALF_EXTENT_M and abs(center[1] - oy) <= HALF_EXTENT_M:
        ax.plot([center[0]], [center[1]], marker="o", markersize=5, markerfacecolor="white",
                markeredgecolor="#000000", linestyle="none")
    else:
        ax.text(ox - 820, oy + 760, f"representative point outside frame (offset {offset:.0f} m)",
                fontsize=7, va="top")
    x0, y0 = ox - 800, oy - 800
    ax.plot([x0, x0 + SCALE_BAR_M], [y0, y0], color="#000000", linewidth=2)
    ax.text(x0, y0 + 25, f"{SCALE_BAR_M} m", fontsize=7)
    ax.text(ox - 820, oy + 820, f"{label} {code}", fontsize=8, va="top")
    ax.set_xlim(ox - HALF_EXTENT_M, ox + HALF_EXTENT_M)
    ax.set_ylim(oy - HALF_EXTENT_M, oy + HALF_EXTENT_M)
    ax.set_aspect("equal", adjustable="box")
    ax.set_axis_off()


def figure2(results, roads, data, output):
    pairs = pd.read_csv(results / "illustrated_pairs.tsv", sep="\t", dtype=str)
    if len(pairs) != 6:
        raise FigureError("illustrated_pairs.tsv must list six pairs")
    manifest = json.loads(roads.with_suffix(".json").read_text())
    if manifest.get("radius_m") != RADIUS or sha256_file(roads) != manifest["sha256"]:
        raise FigureError("Incorrect walk graph archive or manifest")
    geography = load_stations(data / "station_geography.tsv")
    fig, axes = plt.subplots(len(pairs), 2, figsize=(8, 4 * len(pairs)))
    with zipfile.ZipFile(roads) as bundle:
        for row, (_, pair) in zip(axes, pairs.iterrows()):
            for ax, code, side in zip(row, (pair.left_id, pair.right_id), ("Left", "Right")):
                draw_panel(ax, panel(bundle, manifest, geography, code), f"{pair.pair}{side[0]}")
    fig.text(.5,.992,"↑  Grid north     •  Origin     ○  Station representative",ha="center",va="top")
    fig.tight_layout(rect=(0,0,1,.98))
    save(fig, output, "figure2_pairs")


def figure3(results, output):
    ecdf = pd.read_csv(results / "region_ecdf.tsv.gz", sep="\t", dtype={"group": str})
    counts = pd.read_csv(results / "region.tsv", sep="\t", dtype={"group": str})
    fig, axes = plt.subplots(1, 2, figsize=(9, 3.6), sharey=True)
    for ax, (scope, title) in zip(axes, SCOPES):
        for group, style in STYLES.items():
            sub = ecdf[(ecdf["subset"] == scope) & (ecdf["group"] == group)]
            n = int(counts[(counts["subset"] == scope) & (counts["group"] == group)]["n"].iloc[0])
            if sub.empty:
                raise FigureError(f"missing ECDF for {scope}/{group}")
            x = np.concatenate([[sub["similarity"].iloc[0]], sub["similarity"].to_numpy()])
            y = np.concatenate([[0.0], sub["cumulative_fraction"].to_numpy()])
            ax.step(x, y, where="post", color="black", linestyle=style, linewidth=1.2,
                    label=f"{NAMES[group]}, n = {n:,}")
        ax.set_title(title, fontsize=9)
        ax.set_xlabel("Cosine similarity (800 m)", fontsize=9)
        ax.set_ylim(0.0, 1.02)
        ax.legend(fontsize=7, loc="upper left", frameon=False)
    axes[0].set_ylabel("Cumulative fraction", fontsize=9)
    fig.tight_layout()
    save(fig, output, "figure3_region_ecdf")


def save(fig, output, name):
    fig.savefig(output / f"{name}.png", dpi=300)
    fig.savefig(output / f"{name}.pdf")
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, required=True, help="walk_analysis output dir")
    parser.add_argument("--roads", type=Path, required=True, help="walk_800.zip")
    parser.add_argument("--output", type=Path, required=True, help="new directory")
    parser.add_argument("--data", type=Path, default=Path("data/walk"))
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    plt.rcParams.update({"pdf.fonttype": 42, "font.family": "sans-serif"})
    figure2(args.results, args.roads, args.data, args.output)
    figure3(args.results, args.output)


if __name__ == "__main__":
    main()
