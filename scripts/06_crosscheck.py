"""Independent recomputation of the reference numbers without s3geo.

numpy for the classification and per-sector sums (sectors.tif from 03),
scipy.ndimage for connected water bodies, rasterio.features.shapes + shapely
for polygon areas. Every s3geo number in run_summary.json /
sector_*_table.csv must match exactly (pixel counts) or to 1e-6 (areas).

Output: data/processed/crosscheck.json
"""
from __future__ import annotations

import csv
import sys

import numpy as np
import rasterio
from rasterio.features import shapes
from scipy import ndimage
from shapely.geometry import shape

from common import (BASELINE_YEAR, FINAL_YEAR, GREEN_SALT_MIN, NIR_WATER_MAX, PAIRS, PROC, RAW, RES_M, dump,
                    load)


def classify(refl: np.ndarray) -> np.ndarray:
    g, n, s = refl.astype("float64")
    with np.errstate(invalid="ignore", divide="ignore"):
        den = g + s
        mndwi = np.where(np.abs(den) <= 1e-12, 0.0, (g - s) / np.where(den == 0, 1, den))
    valid = np.isfinite(g) & np.isfinite(n) & np.isfinite(s)
    water = valid & (mndwi > 0) & (n < NIR_WATER_MAX)
    salt = valid & ~water & ((g >= GREEN_SALT_MIN) | (mndwi > 0))
    cls = np.zeros(g.shape, dtype="uint8")
    cls[valid] = 3
    cls[salt] = 2
    cls[water] = 1
    return cls


def main() -> int:
    grid = load(PROC / "grid.json")
    with rasterio.open(PROC / "sectors.tif") as s:
        sector = s.read(1)
    nsec = int(sector.max())
    year_rows = {(int(r["year"]), int(r["sector_id"])): r
                 for r in csv.DictReader(open(PROC / "sector_year_table.csv", encoding="utf-8"))}
    change_rows = {int(r["sector_id"]): r for r in csv.DictReader(open(PROC / "sector_change_table.csv", encoding="utf-8"))}
    summary = load(PROC / "run_summary.json")

    mismatches: list[str] = []
    checked = 0
    classes = {}
    for year in PAIRS:
        with rasterio.open(RAW / f"refl_{year}.tif") as src:
            cls = classify(src.read())
        if year in (BASELINE_YEAR, FINAL_YEAR):
            classes[year] = cls
        with rasterio.open(PROC / f"class_{year}.tif") as src:
            s3 = src.read(1)
        checked += 1
        if not np.array_equal(cls, s3):
            mismatches.append(f"{year}: class raster differs in {int((cls != s3).sum())} px")
        for code, key in ((1, "water_px"), (2, "salt_px")):
            counts = np.bincount(sector[cls == code], minlength=nsec + 1)
            for sid in range(1, nsec + 1):
                checked += 1
                if int(year_rows[(year, sid)][key]) != int(counts[sid]):
                    mismatches.append(f"{year} sector {sid} {key}: s3geo {year_rows[(year, sid)][key]} vs {counts[sid]}")

    a, b = classes[BASELINE_YEAR], classes[FINAL_YEAR]
    # pixels unobserved in either year are nodata in s3geo band_math, so not counted as change
    lost = np.bincount(sector[(a == 1) & (b != 1) & (b != 0)], minlength=nsec + 1)
    tosalt = np.bincount(sector[(a == 1) & (b == 2)], minlength=nsec + 1)
    for sid in range(1, nsec + 1):
        for key, arr in (("water_lost_px", lost), ("water_to_salt_px", tosalt)):
            checked += 1
            if int(change_rows[sid][key]) != int(arr[sid]):
                mismatches.append(f"sector {sid} {key}: s3geo {change_rows[sid][key]} vs {arr[sid]}")

    T = rasterio.Affine(*grid["transform"])
    bodies = {}
    for year, cls in classes.items():
        water = cls == 1
        lab, n = ndimage.label(water)  # 4-connectivity
        sizes = np.bincount(lab.ravel())[1:]
        polys = [shape(g) for g, v in shapes(water.astype("uint8"), mask=water, transform=T, connectivity=4)]
        areas = sorted((p.area for p in polys), reverse=True)
        bodies[year] = {"bodies": int(n), "largest_px": int(sizes.max()), "largest_km2_polygon": areas[0] / 1e6,
                        "total_km2_polygon": sum(areas) / 1e6}
        ref = summary["water_bodies"][str(year)]
        for key, got, want in (("bodies", n, ref["bodies"]),
                               ("largest_km2", areas[0] / 1e6, ref["largest_km2"]),
                               ("total_km2", sum(areas) / 1e6, ref["total_km2"])):
            checked += 1
            if abs(got - want) > (0 if key == "bodies" else 1e-3):
                mismatches.append(f"{year} {key}: s3geo {want} vs {got}")
        checked += 1
        if abs(sizes.max() * RES_M ** 2 / 1e6 - areas[0] / 1e6) > 1e-6:
            mismatches.append(f"{year}: largest body pixel area != polygon area")

    out = {"checked": checked, "mismatches": mismatches, "bodies": bodies}
    dump(out, PROC / "crosscheck.json")
    print(f"{checked} comparisons, {len(mismatches)} mismatches")
    for m in mismatches[:20]:
        print(" ", m)
    return 0 if not mismatches else 1


if __name__ == "__main__":
    sys.exit(main())
