# 001 — Raster plugins cannot process a real scene (pure-python per-pixel loops)

**Plugins:** band_math, zonal_statistics, raster_to_vector (s3geo 0.5.7)
**Fix branch:** `perf/raster-numpy-engine`
**Status:** fixed on the branch, not yet merged/released

## Symptom
The lake-bed grid is 4,445 × 6,868 pixels (20 m). Every raster plugin walks
nested python lists pixel by pixel; one band_math call on this grid was
estimated at hours, and the nested-list representation alone needs several GB
of RAM (python float objects), which does not fit an 8 GB machine together
with the inputs.

## Decision
Fix in s3geo rather than coarsen the grid (coarsening to 60 m+ would blur the
narrow causeway channel and the southern shoreline, which is where the change
is). See PROGRESS decisions.

## Fix
`engine="numpy"` (default `auto` = numpy when installed) in band_math,
zonal_statistics and raster_to_vector. Same results as the python engine:
`tests/test_raster_numpy_engine.py` runs both engines on random rasters with
None/NaN/nodata and compares outputs, counts and geometries exactly. ndarray
in → ndarray out; nested lists still give nested lists.

## Effect here
Whole reference pipeline (9 years, 9 sectors, transitions, vectorization):
minutes instead of days. Timings per step are in
`data/processed/run_summary.json`.
