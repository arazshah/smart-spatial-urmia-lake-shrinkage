"""Lake-bed domain, coastal counties and the analysis grid.

Lake Urmia is not an ADM2 unit: in gbOpen IRN ADM2 it is the interior ring
(hole) of the union of the surrounding counties. That hole (the legal lake
extent in the OSM-derived boundaries) plus a 1 km buffer is the lake-bed
domain. Coastal counties = ADM2 units within 1 km of the hole; every lake-bed
pixel is later assigned to its nearest coastal county ("sector").

Outputs (data/processed/): domain.geojson, counties_coastal.geojson (UTM 38N),
grid.json (20 m grid snapped to the Sentinel-2 20 m lattice).
"""
from __future__ import annotations

import math
import sys

import geopandas as gpd
import requests
import shapely
from shapely.ops import unary_union

from common import DOMAIN_BUFFER_M, GB_BASE, GB_FILES, PROC, RAW, RES_M, USER_AGENT, WORK_CRS, dump


def fetch() -> None:
    for name in GB_FILES:
        out = RAW / name
        if out.exists() and out.stat().st_size > 10_000 or (out.exists() and name.endswith(".json") and out.stat().st_size > 500):
            continue
        r = requests.get(GB_BASE + name, headers={"User-Agent": USER_AGENT}, timeout=300)
        r.raise_for_status()
        out.write_bytes(r.content)
        print("downloaded", name, len(r.content))


def main() -> int:
    fetch()
    adm2 = gpd.read_file(RAW / GB_FILES[0])
    near = adm2.cx[44.3:46.8, 36.6:38.9]
    union = unary_union(near.geometry.buffer(0))
    polys = list(union.geoms) if union.geom_type == "MultiPolygon" else [union]
    holes = [shapely.Polygon(r) for p in polys for r in p.interiors]
    hs = gpd.GeoSeries(holes, crs=4326).to_crs(WORK_CRS)
    lake = hs.iloc[int(hs.area.values.argmax())]
    if lake.area < 3e9:
        print("unexpected: largest hole", lake.area / 1e6, "km2", file=sys.stderr)
        return 1
    domain = lake.buffer(DOMAIN_BUFFER_M)

    cu = near.to_crs(WORK_CRS)
    coastal = cu[cu.distance(lake.exterior) <= DOMAIN_BUFFER_M].copy()
    coastal = coastal.reset_index(drop=True)
    coastal["sector_id"] = range(1, len(coastal) + 1)
    coastal["name"] = coastal["shapeName"]
    coastal["county_km2"] = (coastal.area / 1e6).round(1)
    coastal = coastal[["sector_id", "name", "shapeID", "county_km2", "geometry"]]
    coastal.to_file(PROC / "counties_coastal.geojson", driver="GeoJSON")

    gpd.GeoDataFrame({"name": ["lake_bed_domain"], "lake_hole_km2": [round(lake.area / 1e6, 1)],
                      "domain_km2": [round(domain.area / 1e6, 1)]},
                     geometry=[domain], crs=WORK_CRS).to_file(PROC / "domain.geojson", driver="GeoJSON")
    gpd.GeoDataFrame({"name": ["lake_hole"]}, geometry=[lake], crs=WORK_CRS).to_file(
        PROC / "lake_hole.geojson", driver="GeoJSON")

    minx, miny, maxx, maxy = domain.bounds
    minx, miny = math.floor(minx / RES_M) * RES_M, math.floor(miny / RES_M) * RES_M
    maxx, maxy = math.ceil(maxx / RES_M) * RES_M, math.ceil(maxy / RES_M) * RES_M
    grid = {"crs": WORK_CRS, "res_m": RES_M, "width": int((maxx - minx) / RES_M),
            "height": int((maxy - miny) / RES_M), "bounds": [minx, miny, maxx, maxy],
            "transform": [RES_M, 0.0, minx, 0.0, -RES_M, maxy]}
    dump(grid, PROC / "grid.json")
    print(f"lake hole {lake.area/1e6:,.1f} km2, domain {domain.area/1e6:,.1f} km2, "
          f"{len(coastal)} coastal counties: {', '.join(coastal['name'])}")
    print(f"grid {grid['width']} x {grid['height']} @ {RES_M} m")
    return 0


if __name__ == "__main__":
    sys.exit(main())
