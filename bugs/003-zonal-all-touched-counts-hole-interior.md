# 003 — zonal_statistics(all_touched=True) counts pixels inside a polygon's hole

**Plugin:** zonal_statistics (s3geo 0.5.7, after the 0.5.7 fix #002)
**Fix branch:** `fix/zonal-all-touched-holes`
**Status:** fixed on the branch, regression test `tests/test_zonal_all_touched_hole_interior.py`

## Symptom
With `all_touched=True`, every pixel lying *entirely inside* a hole of the zone
polygon was counted as part of the zone. `_polygon_intersects_square` skips a
hole when `_ring_intersects_square(hole, pixel)` is True - but that helper is
also True when the pixel lies inside the ring, exactly the case to exclude.

Relevance here: the union of the coastal counties has the lake as a hole; a
zonal query over counties with all_touched=True counted the whole lake bed.

## Minimal reproduction
10 × 10 raster of ones, zone = square 0..10 with hole 2.5..7.5:
`all_touched=True` gives 100 pixels (0.5.7) instead of 84.

## Fix
The hole test looks only at the hole's boundary line; with no boundary contact
the pixel centre decides.

## Effect here
The analysis itself uses `all_touched=False` on pixel-aligned sector polygons,
so the reported numbers are unaffected; the bug was found while testing the
county-based alternative.
