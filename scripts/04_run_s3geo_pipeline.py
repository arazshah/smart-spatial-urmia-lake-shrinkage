"""The reference analysis - every analytical step is an s3geo plugin capability.

Per year (2017-2025):
  1. band_math.calculate_band_math          surface class: 1 water, 2 salt, 3 other
                                            (MNDWI from green/SWIR, NIR and green thresholds)
  2. band_math.calculate_band_math          water / salt indicator rasters (1/0)
  3. zonal_statistics.calculate_zonal_statistics   indicator sums per sector -> km2
Baseline -> final (2018 -> 2025):
  4. band_math.calculate_band_math          transition code 10*class_2018 + class_2025
  5. zonal_statistics                       water lost / salt gained per sector
  6. raster_to_vector.raster_to_vector      open-water bodies 2018 and 2025 (exact outlines)
     area_perimeter_calc.calculate_area_perimeter   polygon areas
     attribute_statistics.calculate_attribute_statistics   total / largest body

Rasters are passed as ndarrays ({"data": ndarray, "metadata": {...}}); the
numpy engine (s3geo branch perf/raster-numpy-engine) keeps them as arrays.
These numbers are the reference the LLM-planned run (05) is checked against.
"""
from __future__ import annotations

import csv
import sys
import time

import geopandas as gpd
import numpy as np
import rasterio

from plugins.area_perimeter_calc import calculate_area_perimeter
from plugins.attribute_statistics import calculate_attribute_statistics
from plugins.band_math import calculate_band_math
from plugins.raster_to_vector import raster_to_vector
from plugins.zonal_statistics import calculate_zonal_statistics

from common import (BASELINE_YEAR, FINAL_YEAR, GREEN_SALT_MIN, NIR_WATER_MAX, PAIRS, PROC, RAW, RES_M,
                    WORK_CRS, dump, load)

LOG: list[dict] = []
PX_KM2 = RES_M * RES_M / 1e6

MNDWI = "safe_div(b1 - b3, b1 + b3, 0)"
CLASS_EXPR = (f"where(({MNDWI} > 0) and (b2 < {NIR_WATER_MAX}), 1, "
              f"where((b1 >= {GREEN_SALT_MIN}) or ({MNDWI} > 0), 2, 3))")


def step(name, fn, **kw):
    t0 = time.time()
    out = fn(**kw)
    dt = time.time() - t0
    LOG.append({"step": name, "plugin_fn": f"{fn.__module__}.{fn.__name__}", "seconds": round(dt, 2)})
    print(f"  {name:<40} {dt:7.1f} s", flush=True)
    return out


def meta(grid, **extra):
    return {"transform": grid["transform"], "crs": WORK_CRS, **extra}


def write_tif(arr, name, grid, desc, dtype="float32"):
    with rasterio.open(PROC / name, "w", driver="GTiff", width=grid["width"], height=grid["height"], count=1,
                       dtype=dtype, crs=WORK_CRS, transform=rasterio.Affine(*grid["transform"]),
                       nodata=0 if dtype == "uint8" else np.nan, compress="deflate") as dst:
        dst.write(arr.astype(dtype), 1)
        dst.set_band_description(1, desc)


def zonal_sum(raster, sectors, key):
    vo = step(f"zonal[{key}]", calculate_zonal_statistics, raster=raster, zones=sectors,
              stats=["count", "valid_count", "sum"], zone_id_field="sector_id", all_touched=False,
              include_zone_geometry=False, stat_prefix=f"{key}_", precision=6)
    return {f["properties"]["zone_id"]: f["properties"] for f in vo.features}


def main() -> int:
    grid = load(PROC / "grid.json")
    sectors_gdf = gpd.read_file(PROC / "sectors.geojson")
    sectors = sectors_gdf.__geo_interface__
    names = dict(zip(sectors_gdf.sector_id, sectors_gdf.name))
    print(f"grid {grid['width']}x{grid['height']} @ {RES_M} m, {len(names)} sectors")

    classes: dict[int, np.ndarray] = {}
    rows = []
    for year in PAIRS:
        with rasterio.open(RAW / f"refl_{year}.tif") as src:
            refl = src.read()
        print(year)
        cls = step(f"band_math class[{year}]", calculate_band_math,
                   raster={"data": refl, "metadata": meta(grid, band_names=["green", "nir", "swir16"])},
                   expression=CLASS_EXPR, output_dtype="float")
        # keep only what later steps need, as float32 (class codes are exact in float32)
        if year in (BASELINE_YEAR, FINAL_YEAR):
            classes[year] = cls.data.astype("float32")
        write_tif(np.nan_to_num(cls.data, nan=0), f"class_{year}.tif", grid, "1 water 2 salt 3 other", "uint8")
        stats = {}
        for key, expr in (("water", "where(b1 == 1, 1, 0)"), ("salt", "where(b1 == 2, 1, 0)")):
            ind = step(f"band_math {key}[{year}]", calculate_band_math,
                       raster={"data": cls.data, "metadata": meta(grid)}, expression=expr)
            stats[key] = zonal_sum(ind, sectors, key)
            del ind
        del cls
        for sid in names:
            w, s = stats["water"][sid], stats["salt"][sid]
            rows.append({"year": year, "sector_id": sid, "sector": names[sid],
                         "pixels": w["water_count"], "valid_pixels": w["water_valid_count"],
                         "water_px": int(w["water_sum"] or 0), "salt_px": int(s["salt_sum"] or 0),
                         "water_km2": round((w["water_sum"] or 0) * PX_KM2, 3),
                         "salt_km2": round((s["salt_sum"] or 0) * PX_KM2, 3)})
        del refl

    with open(PROC / "sector_year_table.csv", "w", newline="", encoding="utf-8") as fh:
        wr = csv.DictWriter(fh, fieldnames=list(rows[0]))
        wr.writeheader()
        wr.writerows(rows)

    # ---- change 2018 -> 2025 -------------------------------------------------------
    b, f = BASELINE_YEAR, FINAL_YEAR
    pair = np.stack([classes[b], classes[f]])
    trans = step("band_math transition", calculate_band_math,
                 raster={"data": pair, "metadata": meta(grid)}, expression="10 * b1 + b2")
    write_tif(np.nan_to_num(trans.data, nan=0), "transition_2018_2025.tif", grid, "10*class2018+class2025", "uint8")
    lost = step("band_math water_lost", calculate_band_math, raster={"data": pair, "metadata": meta(grid)},
                expression="where((b1 == 1) and (b2 != 1), 1, 0)")
    to_salt = step("band_math water_to_salt", calculate_band_math, raster={"data": pair, "metadata": meta(grid)},
                   expression="where((b1 == 1) and (b2 == 2), 1, 0)")
    z_lost = zonal_sum(lost, sectors, "lost")
    z_salt = zonal_sum(to_salt, sectors, "tosalt")
    del lost, to_salt, pair
    uniq, cnt = np.unique(trans.data[np.isfinite(trans.data)], return_counts=True)
    del trans
    transition_km2 = {str(int(u)): round(float(c) * PX_KM2, 2) for u, c in zip(uniq, cnt)}

    # ---- open-water bodies -----------------------------------------------------------
    bodies = {}
    for year in (b, f):
        polys = step(f"raster_to_vector water[{year}]", raster_to_vector,
                     raster={"data": classes[year], "metadata": meta(grid)}, include_values=[1],
                     mode="components", connectivity=4, include_pixel_properties=False, precision=2)
        measured = step(f"area_perimeter water[{year}]", calculate_area_perimeter, features=polys,
                        precision=1)
        total = step(f"attribute_statistics water[{year}]", calculate_attribute_statistics, features=measured,
                     fields=["_area", "pixel_count"], max_top_values=0)
        st = {p["_stat_field"]: p for p in (x["properties"] for x in total.features)}
        bodies[year] = {"bodies": st["_area"]["_count"], "total_km2": round(st["_area"]["_sum"] / 1e6, 3),
                        "largest_km2": round(st["_area"]["_max"] / 1e6, 3),
                        "pixels": st["pixel_count"]["_sum"],
                        "bodies_ge_1km2": sum(1 for x in measured.features if x["properties"]["_area"] >= 1e6)}
        gpd.GeoDataFrame.from_features(
            [x for x in measured.features if x["properties"]["_area"] >= 1e6], crs=WORK_CRS
        ).to_file(PROC / f"water_bodies_{year}.geojson", driver="GeoJSON")

    change = []
    by = {(r["year"], r["sector_id"]): r for r in rows}
    for sid in names:
        r0, r1 = by[(b, sid)], by[(f, sid)]
        change.append({"sector_id": sid, "sector": names[sid], "area_km2": round(r0["pixels"] * PX_KM2, 2),
                       f"water_{b}_km2": r0["water_km2"], f"water_{f}_km2": r1["water_km2"],
                       f"salt_{b}_km2": r0["salt_km2"], f"salt_{f}_km2": r1["salt_km2"],
                       "water_lost_px": int(z_lost[sid]["lost_sum"] or 0),
                       "water_to_salt_px": int(z_salt[sid]["tosalt_sum"] or 0),
                       "water_lost_km2": round((z_lost[sid]["lost_sum"] or 0) * PX_KM2, 3),
                       "water_to_salt_km2": round((z_salt[sid]["tosalt_sum"] or 0) * PX_KM2, 3)})
    change.sort(key=lambda x: -x["water_lost_km2"])
    for i, c in enumerate(change, 1):
        c["rank_water_lost"] = i
    with open(PROC / "sector_change_table.csv", "w", newline="", encoding="utf-8") as fh:
        wr = csv.DictWriter(fh, fieldnames=list(change[0]))
        wr.writeheader()
        wr.writerows(change)

    totals = {}
    for year in PAIRS:
        yr = [r for r in rows if r["year"] == year]
        totals[year] = {"water_km2": round(sum(r["water_km2"] for r in yr), 2),
                        "salt_km2": round(sum(r["salt_km2"] for r in yr), 2),
                        "valid_fraction": round(sum(r["valid_pixels"] for r in yr) / sum(r["pixels"] for r in yr), 4)}
    dump({"grid": grid, "class_expression": CLASS_EXPR, "timings": LOG, "totals": totals,
          "transition_km2": transition_km2, "water_bodies": bodies,
          "lost_total_km2": round(sum(c["water_lost_km2"] for c in change), 2)},
         PROC / "run_summary.json")
    for year, t in totals.items():
        print(year, t)
    print("bodies", bodies)
    return 0


if __name__ == "__main__":
    sys.exit(main())
