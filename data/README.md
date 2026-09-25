# Data provenance

| Input | Source | Licence | Script |
|---|---|---|---|
| County boundaries (ADM2, 2017) | geoBoundaries gbOpen IRN ADM2 (OSM/Wambacher), read from the GitHub LFS media mirror `media.githubusercontent.com/media/wmgeolab/geoBoundaries/main/releaseData/gbOpen/IRN/ADM2/` (the geoboundaries.org API was not reachable) | ODbL 1.0 | 01 |
| Sentinel-2 L2A, bands B03, B08, B11, SCL | AWS Earth Search STAC, collection `sentinel-2-l2a`; only the COG blocks intersecting the grid are read | Copernicus open licence | 02 |

Per-scene provenance (item ids, tiles, processing baselines, offsets, cloud
cover, fill counts, domain coverage per year) is written by 02 to
`data/raw/scenes.json`.

Lake-bed domain: the interior ring (hole) of the union of ADM2 units around
the lake (4,976.5 km²) buffered by 1 km → 5,466.1 km². Grid: EPSG:32638,
20 m, 4,445 × 6,868 pixels, origin snapped to the Sentinel-2 20 m lattice.

Not used (host not reachable from the build environment): Copernicus DEM,
ESA WorldCover.
