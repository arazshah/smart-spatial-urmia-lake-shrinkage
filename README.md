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

## The comparison at a glance

![Sentinel-2 surface-class maps for Lake Urmia in 2018 and 2025, distinguishing open water, salt crust and other surfaces](paper/figures/fig2_class_maps.png)

- **Deterministic analysis:** the imagery pipeline and independent numerical cross-check are complete. The statistics below are modelled surface classes inside the study's lake-bed domain, not a lake-wide hydrological measurement or an accuracy claim.
- **Hand-written plans:** six reference plans executed; those replays test whether the questions can be expressed in s3geo.
- **Live LLM comparison:** pending. The deterministic figures below do not demonstrate LLM accuracy.

## Headline numbers (reference run, `data/processed/run_summary.json`)

| | 2018 | 2025 |
|---|---:|---:|
| Open water in the lake-bed domain (km²) | 1,497.3 | 293.0 |
| Salt crust / brine-saturated flats (km²) | 1,663.8 | 2,430.9 |
| Largest single water body (km²) | 1,439.3 | 198.8 |

1,220 km² of 2018 open water is no longer water in 2025, 1,192 km² of it now
salt; 63 % of that loss is on the Urmia (west) shore.

## Reproduce the reference result

Run from the root of a fresh checkout. The raster dependencies and inputs can be large: the download step needs access to the imagery catalogue and the analysis needs local disk space. The s3geo integration branch is specified in [requirements.txt](requirements.txt).

```bash
python -m pip install -r requirements.txt
(cd scripts && \
  python 01_boundaries.py && python 02_fetch_sentinel2.py && python 03_prepare_inputs.py && \
  python 04_run_s3geo_pipeline.py && python 06_crosscheck.py && python 07_figures.py)
```

Compare [the stored run summary](data/processed/run_summary.json) and [the figures](paper/figures). These steps do not need an LLM key.

To replay the hand-written reference plans after generating the inputs:

```bash
MODE=replay S3GEO_PLANS_DIR=llm/reference_plans S3GEO_RESULTS_DIR=/tmp/urmia-reference \
  python scripts/05_run_s3geo_queries.py
```

Live LLM execution is separate and requires a configured provider; it is not part of the verified reference run. Before redistributing imagery, boundary inputs, or derived material, check their source-specific terms and attribution. See [the data-source definitions](scripts/common.py) and [upstream fixes](UPSTREAM.md).
