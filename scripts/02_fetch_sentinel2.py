"""Sentinel-2 L2A late-summer mosaics of the lake-bed domain, one per year.

For each year in common.PAIRS the six MGRS tiles over the lake are taken from
AWS Earth Search for both acquisition dates (west + east orbit). Per tile the
item with the ESA-reprocessed baseline (boa offset already applied) and the
fewest nodata pixels is chosen. Bands B03/B08 (10 m, averaged 2x2) and B11/SCL
(20 m) are read over HTTPS (only the COG blocks intersecting the grid) and
warped onto the 20 m analysis grid. Pixels flagged by SCL_INVALID are dropped;
the first date is primary and the second fills its gaps.

Output: data/raw/refl_<year>.tif (float32 reflectance: green, nir, swir16; NaN
= no valid observation) and data/raw/scenes.json (provenance).

    python scripts/02_fetch_sentinel2.py [--years 2018,2025] [--workers 6]
"""
from __future__ import annotations

import argparse
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import rasterio
import rasterio.errors
import requests
from rasterio.enums import Resampling
from rasterio.features import geometry_mask
from rasterio.vrt import WarpedVRT
from rasterio.windows import Window, from_bounds

import geopandas as gpd

from common import (BANDS, PAIRS, PROC, RAW, SCL_INVALID, STAC_COLLECTION, STAC_URL, TILES,
                    USER_AGENT, WORK_CRS, dump, load)

GDAL_ENV = dict(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", CPL_VSIL_CURL_ALLOWED_EXTENSIONS=".tif",
                GDAL_HTTP_MAX_RETRY="5", GDAL_HTTP_RETRY_DELAY="2", VSI_CACHE="TRUE")


def items_for(date: str) -> dict[str, dict]:
    g = load(PROC / "grid.json")
    from rasterio.warp import transform_bounds
    bbox = transform_bounds(WORK_CRS, "EPSG:4326", *g["bounds"])
    body = {"collections": [STAC_COLLECTION], "bbox": list(bbox),
            "datetime": f"{date}T00:00:00Z/{date}T23:59:59Z", "limit": 100}
    for i in range(5):  # the STAC endpoint occasionally times out; retry with backoff
        try:
            r = requests.post(STAC_URL, json=body, headers={"User-Agent": USER_AGENT}, timeout=(20, 120))
            r.raise_for_status()
            break
        except requests.RequestException as exc:
            if i == 4:
                raise
            print(f"    STAC search retry {i + 1}/4 for {date}: {type(exc).__name__}")
            time.sleep(10 * (i + 1))
    best: dict[str, dict] = {}
    for it in r.json()["features"]:
        p = it["properties"]
        tile = (p.get("grid:code") or "").replace("MGRS-", "")
        if tile not in TILES:
            continue
        key = (not bool(p.get("earthsearch:boa_offset_applied")), p.get("s2:nodata_pixel_percentage", 100),
               p.get("eo:cloud_cover", 100))
        if tile not in best or key < best[tile][0]:
            best[tile] = (key, it)
    return {t: v[1] for t, v in best.items()}


def dn_offset(item: dict) -> float:
    p = item["properties"]
    if p.get("earthsearch:boa_offset_applied"):
        return 0.0
    try:
        return -1000.0 if float(p.get("s2:processing_baseline", "0")) >= 4.0 else 0.0
    except ValueError:
        return 0.0


def read_tile(item: dict, grid: dict, attempts: int = 4) -> dict | None:
    """_read_tile with retries: the S3 endpoint occasionally drops a TLS handshake."""
    for i in range(attempts):
        try:
            return _read_tile(item, grid)
        except rasterio.errors.RasterioIOError as exc:
            if i == attempts - 1:
                raise
            print(f"    retry {item['id']}: {exc}")
            time.sleep(5 * (i + 1))
    return None


def _read_tile(item: dict, grid: dict) -> dict | None:
    """Warp one tile's four bands onto the part of the grid it overlaps."""
    T = rasterio.Affine(*grid["transform"])
    out = {}
    with rasterio.Env(**GDAL_ENV):
        with rasterio.open(item["assets"]["scl"]["href"]) as src:
            l, b, r, t = src.bounds
        gl, gb, gr, gt = grid["bounds"]
        l, b, r, t = max(l, gl), max(b, gb), min(r, gr), min(t, gt)
        if l >= r or b >= t:
            return None
        win = from_bounds(l, b, r, t, T).round_offsets().round_lengths()
        win = win.intersection(Window(0, 0, grid["width"], grid["height"]))
        wt = rasterio.windows.transform(win, T)
        for band, key in BANDS.items():
            with rasterio.open(item["assets"][key]["href"]) as src:
                rs = Resampling.nearest if band == "SCL" else (
                    Resampling.average if src.res[0] < 20 else Resampling.nearest)
                with WarpedVRT(src, crs=WORK_CRS, transform=wt, width=win.width, height=win.height,
                               resampling=rs, src_nodata=0, nodata=0) as vrt:
                    out[band] = vrt.read(1)
    return {"window": win, "bands": out}


def mosaic_date(date: str, grid: dict, workers: int) -> tuple[np.ndarray, list[dict]]:
    items = items_for(date)
    H, W = grid["height"], grid["width"]
    refl = np.full((3, H, W), np.nan, dtype="float32")
    prov = []
    with ThreadPoolExecutor(workers) as ex:
        results = list(ex.map(lambda it: (it, read_tile(it, grid)), items.values()))
    for it, res in results:
        p = it["properties"]
        prov.append({"id": it["id"], "tile": p.get("grid:code"), "datetime": p["datetime"],
                     "eo:cloud_cover": p.get("eo:cloud_cover"),
                     "s2:nodata_pixel_percentage": p.get("s2:nodata_pixel_percentage"),
                     "s2:processing_baseline": p.get("s2:processing_baseline"),
                     "earthsearch:boa_offset_applied": p.get("earthsearch:boa_offset_applied"),
                     "dn_offset": dn_offset(it)})
        if res is None:
            continue
        w, bands = res["window"], res["bands"]
        sl = (slice(w.row_off, w.row_off + w.height), slice(w.col_off, w.col_off + w.width))
        scl = bands["SCL"]
        ok = ~np.isin(scl, SCL_INVALID)
        for b in ("B03", "B08", "B11"):
            ok &= bands[b] > 0
        off = dn_offset(it)
        for i, b in enumerate(("B03", "B08", "B11")):
            v = (bands[b].astype("float32") + off) / 10000.0
            dst = refl[i][sl]
            fill = ok & np.isnan(dst)
            dst[fill] = v[fill]
    return refl, prov


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--years", default=",".join(map(str, PAIRS)))
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    grid = load(PROC / "grid.json")
    dom = gpd.read_file(PROC / "domain.geojson").to_crs(WORK_CRS)
    inside = ~geometry_mask(dom.geometry, out_shape=(grid["height"], grid["width"]),
                            transform=rasterio.Affine(*grid["transform"]))
    scenes_path = RAW / "scenes.json"
    scenes = load(scenes_path) if scenes_path.exists() else {}
    for y in [int(s) for s in a.years.split(",")]:
        out = RAW / f"refl_{y}.tif"
        if out.exists() and not a.force:
            print(y, "exists")
            continue
        primary, prov1 = mosaic_date(PAIRS[y][0], grid, a.workers)
        secondary, prov2 = mosaic_date(PAIRS[y][1], grid, a.workers)
        gap = np.isnan(primary[0])
        n_fill = int((gap & ~np.isnan(secondary[0]) & inside).sum())
        for i in range(3):
            primary[i][gap] = secondary[i][gap]
        del secondary
        primary[:, ~inside] = np.nan
        valid = int((~np.isnan(primary[0]) & inside).sum())
        cover = valid / int(inside.sum())
        with rasterio.open(out, "w", driver="GTiff", width=grid["width"], height=grid["height"], count=3,
                           dtype="float32", crs=WORK_CRS, transform=rasterio.Affine(*grid["transform"]),
                           nodata=np.nan, compress="deflate", predictor=3, tiled=True) as dst:
            dst.write(primary)
            for i, d in enumerate(("green B03", "nir B08", "swir16 B11"), 1):
                dst.set_band_description(i, d)
        scenes[str(y)] = {"dates": PAIRS[y], "primary": prov1, "secondary": prov2,
                          "pixels_filled_from_secondary": n_fill, "domain_valid_fraction": round(cover, 4)}
        dump(scenes, scenes_path)
        print(f"{y}: {len(prov1)}+{len(prov2)} items, domain coverage {cover:.1%}, filled {n_fill:,} px")
    return 0


if __name__ == "__main__":
    sys.exit(main())
