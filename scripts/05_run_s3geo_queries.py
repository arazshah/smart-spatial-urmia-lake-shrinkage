"""Ask s3geo the study's questions in plain language and check its answers.

Each question is sent to s3geo.query() with the data as named layers; the LLM
writes the plan, s3geo validates/repairs/plans/executes it. The answers are
compared with the reference run (04). Nothing in this script computes the
answer - it only builds the layers, asks, and compares.

    MODE=live   python scripts/05_run_s3geo_queries.py   # needs LLM_API_KEY (avalai)
    MODE=replay python scripts/05_run_s3geo_queries.py   # re-run saved LLM plans
    MODE=replay S3GEO_PLANS_DIR=llm/reference_plans S3GEO_RESULTS_DIR=/tmp/ref \
        python scripts/05_run_s3geo_queries.py           # expressibility check (hand-written plans)

Outputs: <plans>/Q*.json (live), <results>/runs_<mode>.csv, checks_<mode>.csv, summary_<mode>.json
"""
from __future__ import annotations

import csv
import json
import os
import sys

import geopandas as gpd
import numpy as np
import rasterio

from common import BASELINE_YEAR, FINAL_YEAR, PROC, RAW, WORK_CRS, dump, load
from s3geo_llm import RESULTS, ask, features_of, find_prop, llm_config

BANDS = ["green", "nir", "swir16"]

QUESTIONS = {
    "Q1": ("Classify every pixel of refl_2025 into surface classes. MNDWI = (green - swir16) / (green + swir16). "
           "Class 1 = open water: MNDWI greater than 0 and nir below 0.30. Class 2 = salt crust: not water, and "
           "green at least 0.40 or MNDWI greater than 0. Class 3 = everything else."),
    "Q2": ("How many pixels of open water are in each shore sector in 2025? Open water in refl_2025 is "
           "MNDWI = (green - swir16) / (green + swir16) greater than 0 and nir below 0.30. Report the count "
           "per sector_id."),
    "Q3": ("How many pixels of salt crust are in each shore sector in 2025? In refl_2025, with "
           "MNDWI = (green - swir16) / (green + swir16), a pixel is open water if MNDWI > 0 and nir < 0.30, "
           "and salt crust if it is not open water and (green >= 0.40 or MNDWI > 0). Report the count per "
           "sector_id."),
    "Q4": ("refl_2018_2025 stacks late-summer 2018 (bands 1-3: green, nir, swir16) and 2025 (bands 4-6: green, "
           "nir, swir16). Open water in a year is MNDWI = (green - swir16) / (green + swir16) > 0 and nir < 0.30. "
           "Which shore sectors lost the most open water? Count, per sector_id, the pixels that were open water "
           "in 2018 but are not open water in 2025."),
    "Q5": ("Turn the open-water pixels of refl_2025 (MNDWI = (green - swir16) / (green + swir16) > 0 and "
           "nir < 0.30) into water-body polygons of connected pixels, compute each polygon's area in square "
           "metres, and give the total area and the area of the largest water body."),
    "Q6": ("refl_2018_2025 stacks 2018 (bands 1-3: green, nir, swir16) and 2025 (bands 4-6, same order). "
           "With MNDWI = (green - swir16) / (green + swir16): open water = MNDWI > 0 and nir < 0.30; salt crust "
           "= not open water and (green >= 0.40 or MNDWI > 0). How many pixels per sector_id were open water "
           "in 2018 and salt crust in 2025?"),
}


def raster_layer(arr: np.ndarray, grid: dict, names: list[str]) -> dict:
    return {"data": arr, "metadata": {"transform": grid["transform"], "crs": WORK_CRS, "band_names": names}}


def zonal_counts(out) -> dict[int, float] | None:
    """{sector_id: pixel count} from a zonal output: *sum*, or *mean* x *valid_count*."""
    feats = features_of(out)
    if not feats:
        return None
    res = {}
    for f in feats:
        p = f["properties"]
        zid = p.get("zone_id", p.get("sector_id"))
        k_sum = find_prop(p, "sum")
        if k_sum and p[k_sum] is not None:
            res[int(zid)] = float(p[k_sum])
            continue
        k_mean, k_valid = find_prop(p, "mean"), find_prop(p, "valid_count")
        if k_mean and k_valid and p[k_mean] is not None:
            res[int(zid)] = float(p[k_mean]) * float(p[k_valid])
    return res or None


def main() -> int:
    mode = os.getenv("MODE") or ("live" if llm_config()["api_key_set"] else "replay")
    grid = load(PROC / "grid.json")
    sectors = gpd.read_file(PROC / "sectors.geojson")[["sector_id", "name", "geometry"]]
    with rasterio.open(RAW / f"refl_{FINAL_YEAR}.tif") as s:
        r1 = s.read()
    with rasterio.open(RAW / f"refl_{BASELINE_YEAR}.tif") as s:
        r0 = s.read()
    L25 = {"refl_2025": raster_layer(r1, grid, BANDS), "sectors": sectors}
    L_pair = {"refl_2018_2025": raster_layer(np.concatenate([r0, r1]), grid,
                                             [f"{b}_2018" for b in BANDS] + [f"{b}_2025" for b in BANDS]),
              "sectors": sectors}
    del r0
    layers = {"Q1": L25, "Q2": L25, "Q3": L25, "Q4": L_pair, "Q5": L25, "Q6": L_pair}

    ref_year = {(int(r["year"]), int(r["sector_id"])): r
                for r in csv.DictReader(open(PROC / "sector_year_table.csv", encoding="utf-8"))}
    ref_change = {int(r["sector_id"]): r for r in csv.DictReader(open(PROC / "sector_change_table.csv", encoding="utf-8"))}
    summary = load(PROC / "run_summary.json")
    with rasterio.open(PROC / f"class_{FINAL_YEAR}.tif") as s:
        cls25 = s.read(1)
    ref_class_counts = {int(v): int((cls25 == v).sum()) for v in (1, 2, 3)}
    del cls25

    def per_sector(key_fn):
        return {int(sid): key_fn(int(sid)) for sid in sectors.sector_id}

    expected = {  # pixel counts from the reference run
        "Q2": per_sector(lambda sid: int(ref_year[(FINAL_YEAR, sid)]["water_px"])),
        "Q3": per_sector(lambda sid: int(ref_year[(FINAL_YEAR, sid)]["salt_px"])),
        "Q4": per_sector(lambda sid: int(ref_change[sid]["water_lost_px"])),
        "Q6": per_sector(lambda sid: int(ref_change[sid]["water_to_salt_px"])),
    }
    bodies = summary["water_bodies"][str(FINAL_YEAR)]

    runs, checks = [], []

    def check(qid, name, ok, got, want):
        checks.append({"qid": qid, "check": name, "pass": bool(ok), "got": got, "expected": want})

    for qid, question in QUESTIONS.items():
        print(f"{qid} ...", flush=True)
        run = ask(qid, question, layers[qid], mode=mode)
        runs.append(run.summary())
        print(f"   ok={run.ok} {run.summary()['operations']} {run.error or ''}"[:400], flush=True)
        if not run.ok:
            check(qid, "executed", False, run.error, "success")
            continue
        out = run.output
        if qid == "Q1":
            data = getattr(out, "data", None)
            arr = np.asarray(data, dtype="float64") if data is not None else None
            got = {v: int((arr == v).sum()) for v in (1, 2, 3)} if arr is not None else None
            check(qid, "class pixel counts == reference", got == ref_class_counts, got, ref_class_counts)
        elif qid in expected:
            got = zonal_counts(out)
            want = {k: round(v) for k, v in expected[qid].items()}
            ok = got is not None and all(abs(got.get(k, -1) - v) <= 0.5 for k, v in want.items())
            check(qid, "per-sector pixel counts == reference", ok,
                  {k: round(v) for k, v in (got or {}).items()}, want)
            if got:
                check(qid, "top sector == reference", max(got, key=got.get) == max(want, key=want.get),
                      max(got, key=got.get), max(want, key=want.get))
        elif qid == "Q5":
            vals = []
            for f in features_of(out):
                vals += [v for v in f["properties"].values() if isinstance(v, (int, float)) and not isinstance(v, bool)]
            tot, big = bodies["total_km2"] * 1e6, bodies["largest_km2"] * 1e6
            check(qid, "total water area in answer (±0.1%)", any(abs(v - tot) <= 1e-3 * tot for v in vals),
                  None, round(tot))
            check(qid, "largest body area in answer (±0.1%)", any(abs(v - big) <= 1e-3 * big for v in vals),
                  None, round(big))

    RESULTS.mkdir(parents=True, exist_ok=True)
    for name, rows in (("runs", runs), ("checks", checks)):
        with open(RESULTS / f"{name}_{mode}.csv", "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows[0]))
            w.writeheader()
            for r in rows:
                w.writerow({k: (json.dumps(v) if isinstance(v, dict) else v) for k, v in r.items()})
    s = {"mode": mode, "llm": {k: v for k, v in llm_config().items() if k != "api_key_set"},
         "questions": len(QUESTIONS), "executed": sum(r["ok"] for r in runs),
         "first_attempt": sum(1 for r in runs if r["ok"] and r["llm_attempts"] == 1),
         "checks": len(checks), "checks_passed": sum(c["pass"] for c in checks)}
    dump(s, RESULTS / f"summary_{mode}.json")
    print(json.dumps(s, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
