# s3geo changes made for this study

Five defects found while running this case study were fixed in
`arazshah/smart_spatial_system`, each on its own branch off `main` (1946a48,
0.5.7) with a regression test. The branches could not be pushed from the
build environment (GitHub push not authorised for the session), so they are
shipped here as patch series under `upstream-patches/` and as a git bundle.

| # | Branch | Bug report | Commit subject |
|---|---|---|---|
| 1 | `fix/raster-to-vector-exact-component-geometry` | bugs/002 | raster_to_vector components get their exact outline, not their bounding box |
| 2 | `fix/zonal-all-touched-holes` | bugs/003 | zonal_statistics all_touched no longer counts pixels inside a hole |
| 3 | `perf/raster-numpy-engine` (on top of 1 and 2) | bugs/001 | numpy engine for band_math, zonal_statistics, raster_to_vector |
| 4 | `fix/query-describe-input-layers` | bugs/004 | tell the planner the input layers; reject plans that read missing layers |
| 5 | `fix/op-catalog-vector-metrics` | bugs/005 | add area_perimeter and attribute_statistics to OP_CATALOG |
| – | `urmia-case-study-integration` | – | 3 + 4 + 5 merged; what this repo runs against |

Full test suite on the integration branch: see `upstream-patches/TESTS.txt`.

## Push them (from a machine with GitHub access)

```bash
cd smart_spatial_system
git fetch /path/to/smart-spatial-urmia-lake-shrinkage/upstream-patches/s3geo-urmia.bundle \
  'refs/heads/*:refs/heads/*'
git push origin fix/raster-to-vector-exact-component-geometry fix/zonal-all-touched-holes \
  perf/raster-numpy-engine fix/query-describe-input-layers fix/op-catalog-vector-metrics \
  urmia-case-study-integration
```
