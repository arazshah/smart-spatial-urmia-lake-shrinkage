# Lake Urmia shrinkage 2018 → 2025 with s3geo

Case study for [s3geo](https://github.com/arazshah/smart_spatial_system)
(`smart-spatial-system`): how much open water and salt crust did Lake Urmia
gain or lose between late summer 2018 and late summer 2025, and along which
shore? Sentinel-2 L2A at 20 m, every analytical step an s3geo plugin call, and
the same questions asked of `s3geo.query()` in plain language.

**Status:** data pipeline, reference analysis, independent cross-check
(197/197 numbers match) and figures done (01–04, 06, 07). The six questions
for `s3geo.query()` (05) are written and all six are expressible (hand-written
reference plans: 6/6 executed, 11/11 checks pass, `llm/reference_results/`);
the live LLM run is waiting for access to `api.avalai.ir`. Paper not started.
Five s3geo defects found and fixed upstream (see `UPSTREAM.md`, `bugs/`).

## Headline numbers (reference run, `data/processed/run_summary.json`)

| | 2018 | 2025 |
|---|---:|---:|
| Open water in the lake-bed domain (km²) | 1,497.3 | 293.0 |
| Salt crust / brine-saturated flats (km²) | 1,663.8 | 2,430.9 |
| Largest single water body (km²) | 1,439.3 | 198.8 |

1,220 km² of 2018 open water is no longer water in 2025, 1,192 km² of it now
salt; 63 % of that loss is on the Urmia (west) shore.

## Reproduce

```bash
pip install -r requirements.txt
cd scripts
python 01_boundaries.py && python 02_fetch_sentinel2.py && python 03_prepare_inputs.py
python 04_run_s3geo_pipeline.py
MODE=live python 05_run_s3geo_queries.py     # LLM_API_KEY=... (avalai)
python 06_crosscheck.py && python 07_figures.py
```
