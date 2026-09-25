# CLAUDE.md — smart-spatial-urmia-lake-shrinkage

Case study that **uses** s3geo (`smart-spatial-system`) to measure how Lake
Urmia's open water and salt crust changed 2018 → 2025, per shore sector, from
Sentinel-2, and writes it up as a paper.

## Rules

- Every analytical step calls an s3geo plugin capability (`plugins.<id>.<fn>`)
  or `s3geo.query()`. numpy/rasterio/geopandas are for I/O, grid preparation,
  the sector partition, calibration and the independent cross-check (06) only.
- Upstream defects are fixed **in s3geo** (one branch per defect, with a
  regression test), never worked around here. Each has a report in `bugs/`.
- Numbered scripts are idempotent; every number in `paper/paper.md` must be
  regenerable from `scripts/`.
- Work in UTM 38N (EPSG:32638), 20 m grid snapped to the Sentinel-2 lattice.
- LLM runs: avalai (OpenAI-compatible), `gpt-4o-mini`; key in the environment
  (`LLM_API_KEY`, `LLM_BASE_URL`), never in the repo.

## Pipeline

```
scripts/01_boundaries.py        lake-bed domain (ADM2 lake hole + 1 km), coastal counties, grid
scripts/02_fetch_sentinel2.py   west+east pass mosaics per year (Earth Search, SCL-masked)
scripts/03_prepare_inputs.py    shore sectors (nearest county), threshold calibration
scripts/04_run_s3geo_pipeline.py  reference analysis with s3geo plugins
scripts/05_run_s3geo_queries.py   the same questions asked of s3geo.query() (LLM)
scripts/06_crosscheck.py        independent numpy/rasterio recomputation
scripts/07_figures.py           figures and tables for the paper
```
