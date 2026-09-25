"""Figures for the paper (plotting only - numbers come from 04's outputs)."""
from __future__ import annotations

import csv

import geopandas as gpd
import matplotlib
import numpy as np
import rasterio

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.colors import ListedColormap  # noqa: E402
from matplotlib.patches import Patch  # noqa: E402

from common import BASELINE_YEAR, FIG, FINAL_YEAR, PROC, load  # noqa: E402

WATER, SALT, OTHER, NODATA = "#2a78d6", "#eb6834", "#d9d8d3", "#ffffff"
INK, INK2, GRID = "#0b0b0b", "#52514e", "#e6e5e0"
plt.rcParams.update({"font.size": 9, "axes.edgecolor": GRID, "axes.labelcolor": INK2, "xtick.color": INK2,
                     "ytick.color": INK2, "axes.spines.top": False, "axes.spines.right": False})


def fig_timeseries():
    s = load(PROC / "run_summary.json")["totals"]
    years = sorted(int(y) for y in s)
    fig, ax = plt.subplots(figsize=(6.4, 3.2), dpi=200)
    for key, color, label in (("water_km2", WATER, "Open water"), ("salt_km2", SALT, "Salt crust")):
        full = [y for y in years if s[str(y)]["valid_fraction"] > 0.95]
        ax.plot(full, [s[str(y)][key] for y in full], color=color, lw=2, marker="o", ms=4, label=label)
        ax.text(full[-1] + 0.15, s[str(full[-1])][key], f"{label}\n{s[str(full[-1])][key]:,.0f} km²",
                color=INK, va="center", fontsize=8)
    ax.set_xlim(years[1] - 0.3, years[-1] + 1.3)
    ax.set_ylabel("km² in lake-bed domain (5,466 km²)")
    ax.grid(axis="y", color=GRID, lw=0.6)
    ax.set_xticks(years[1:])
    ax.legend(frameon=False, loc="upper center", ncol=2, bbox_to_anchor=(0.45, 1.12))
    fig.tight_layout()
    fig.savefig(FIG / "fig1_timeseries.png")
    plt.close(fig)


def fig_maps():
    fig, axes = plt.subplots(1, 2, figsize=(6.4, 4.8), dpi=200)
    sectors = gpd.read_file(PROC / "sectors.geojson")
    cmap = ListedColormap([NODATA, WATER, SALT, OTHER])
    for ax, year in zip(axes, (BASELINE_YEAR, FINAL_YEAR)):
        with rasterio.open(PROC / f"class_{year}.tif") as src:
            f = 4
            arr = src.read(1, out_shape=(src.height // f, src.width // f),
                           resampling=rasterio.enums.Resampling.mode)
            b = src.bounds
        ax.imshow(arr, cmap=cmap, vmin=0, vmax=3, extent=(b.left, b.right, b.bottom, b.top), interpolation="nearest")
        sectors.boundary.plot(ax=ax, color=INK2, lw=0.4)
        ax.set_title(f"{year}", color=INK)
        ax.set_axis_off()
    axes[0].legend(handles=[Patch(color=WATER, label="Open water"), Patch(color=SALT, label="Salt crust"),
                            Patch(color=OTHER, label="Other")], frameon=False, loc="lower left", fontsize=8)
    fig.tight_layout()
    fig.savefig(FIG / "fig2_class_maps.png")
    plt.close(fig)


def fig_sectors():
    rows = list(csv.DictReader(open(PROC / "sector_change_table.csv", encoding="utf-8")))
    rows.sort(key=lambda r: float(r["water_lost_km2"]))
    fig, ax = plt.subplots(figsize=(6.4, 3.2), dpi=200)
    vals = [float(r["water_lost_km2"]) for r in rows]
    ax.barh([r["sector"] for r in rows], vals, color=WATER, height=0.6)
    for i, v in enumerate(vals):
        ax.text(v + 8, i, f"{v:,.0f}", va="center", fontsize=8, color=INK)
    ax.set_xlabel(f"Open water lost {BASELINE_YEAR}→{FINAL_YEAR} (km²), by shore sector")
    ax.grid(axis="x", color=GRID, lw=0.6)
    ax.set_xlim(0, max(vals) * 1.15)
    fig.tight_layout()
    fig.savefig(FIG / "fig3_sector_loss.png")
    plt.close(fig)


if __name__ == "__main__":
    fig_timeseries()
    fig_maps()
    fig_sectors()
    print("figures ->", FIG)
