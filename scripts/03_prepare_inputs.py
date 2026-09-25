"""Sectors of the lake bed and the surface-class threshold calibration.

Sectors: every lake-bed pixel is assigned to its nearest coastal county
(Euclidean distance on the 20 m grid). The lake is not part of any county,
so this is the partition used to ask "which shore lost its water?". The
sector polygons are traced on pixel edges, so zonal_statistics with
all_touched=False selects exactly the pixels of the sector raster.

Calibration: pooled Otsu thresholds of NIR over MNDWI>0 pixels and of green
over the remaining pixels, 2018-2025 (random 400k-pixel sample per year).
The paper uses the rounded values in common.py; this script records how
close they are.

Outputs (data/processed/): sectors.geojson, sectors.tif, calibration.json
"""
from __future__ import annotations

import sys

import geopandas as gpd
import numpy as np
import rasterio
from rasterio.features import geometry_mask, rasterize, shapes
from scipy import ndimage
from shapely.geometry import shape

from common import (BASELINE_YEAR, FINAL_YEAR, GREEN_SALT_MIN, NIR_WATER_MAX, PROC, RAW, WORK_CRS, dump,
                    load)


def otsu(x: np.ndarray, bins: int = 512) -> float:
    x = x[np.isfinite(x)]
    h, e = np.histogram(x, bins=bins)
    c = (e[:-1] + e[1:]) / 2
    w1 = np.cumsum(h)
    w2 = w1[-1] - w1
    m = np.cumsum(h * c)
    mu1 = m / np.maximum(w1, 1)
    mu2 = (m[-1] - m) / np.maximum(w2, 1)
    return float(c[np.argmax(w1 * w2 * (mu1 - mu2) ** 2)])


def main() -> int:
    grid = load(PROC / "grid.json")
    T = rasterio.Affine(*grid["transform"])
    shp = (grid["height"], grid["width"])
    domain = gpd.read_file(PROC / "domain.geojson").to_crs(WORK_CRS)
    counties = gpd.read_file(PROC / "counties_coastal.geojson").to_crs(WORK_CRS)
    inside = ~geometry_mask(domain.geometry, out_shape=shp, transform=T)

    county_r = rasterize(((g, int(i)) for g, i in zip(counties.geometry, counties.sector_id)),
                         out_shape=shp, transform=T, fill=0, dtype="int32")
    # nearest county pixel for every pixel (county pixels are the "features")
    _, (ir, ic) = ndimage.distance_transform_edt(county_r == 0, return_indices=True)
    sector = county_r[ir, ic].astype("int32")
    sector[~inside] = 0

    with rasterio.open(PROC / "sectors.tif", "w", driver="GTiff", width=shp[1], height=shp[0], count=1,
                       dtype="int32", crs=WORK_CRS, transform=T, nodata=0, compress="deflate") as dst:
        dst.write(sector, 1)

    polys: dict[int, list] = {}
    for geom, val in shapes(sector, mask=sector > 0, transform=T, connectivity=4):
        polys.setdefault(int(val), []).append(shape(geom))
    rows = []
    for sid, parts in sorted(polys.items()):
        g = gpd.GeoSeries(parts, crs=WORK_CRS).union_all()
        c = counties.loc[counties.sector_id == sid].iloc[0]
        rows.append({"sector_id": sid, "name": c["name"], "pixels": int((sector == sid).sum()),
                     "area_km2": round(float((sector == sid).sum()) * grid["res_m"] ** 2 / 1e6, 2), "geometry": g})
    sectors = gpd.GeoDataFrame(rows, crs=WORK_CRS)
    sectors.to_file(PROC / "sectors.geojson", driver="GeoJSON")

    rng = np.random.default_rng(0)
    nir_s, green_s, per_year = [], [], {}
    for y in range(BASELINE_YEAR, FINAL_YEAR + 1):
        with rasterio.open(RAW / f"refl_{y}.tif") as src:
            g, n, s = src.read()
        with np.errstate(invalid="ignore", divide="ignore"):
            mndwi = (g - s) / (g + s)
        wet = mndwi > 0
        a = n[wet & np.isfinite(n)]
        b = g[np.isfinite(g) & ~(wet & (n < NIR_WATER_MAX))]
        nir_s.append(rng.choice(a, min(a.size, 400_000), replace=False))
        green_s.append(rng.choice(b, min(b.size, 400_000), replace=False))
        per_year[y] = {"otsu_nir_over_mndwi_pos": round(otsu(a), 3), "otsu_green_rest": round(otsu(b), 3)}
    calib = {
        "pooled_otsu_nir": round(otsu(np.concatenate(nir_s)), 3),
        "pooled_otsu_green": round(otsu(np.concatenate(green_s)), 3),
        "per_year": per_year,
        "used": {"NIR_WATER_MAX": NIR_WATER_MAX, "GREEN_SALT_MIN": GREEN_SALT_MIN},
    }
    dump(calib, PROC / "calibration.json")
    print(sectors[["sector_id", "name", "area_km2"]].to_string(index=False))
    print("total", sectors.area_km2.sum(), "km2; calibration", calib["pooled_otsu_nir"], calib["pooled_otsu_green"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
