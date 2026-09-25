# 002 — raster_to_vector(mode="components") returns bounding boxes

**Plugin:** raster_to_vector (s3geo 0.5.7)
**Fix branch:** `fix/raster-to-vector-exact-component-geometry`
**Status:** fixed on the branch, regression test `tests/test_raster_to_vector_exact_components.py`

## Symptom
Each connected component's geometry was its bounding box
(`properties.bbox_mode = True`). Any area computed from the polygons is the
bbox area: the 2018 main water body (an irregular lake with islands and a
causeway gap) came back as one rectangle several times its real area.

## Minimal reproduction
```python
from plugins.raster_to_vector import raster_to_vector
from shapely.geometry import shape
out = raster_to_vector({"data": [[1,0,0],[1,0,0],[1,1,1]], "metadata": {"transform": [10,0,0,0,-10,0]}},
                       mode="components", include_values=[1])
shape(out["features"][0]["geometry"]).area   # 0.5.7: 900.0 (bbox) - correct: 500.0
```

## Fix
Exact outline traced along cell edges (holes included, rings split at
corner-only contacts so every geometry is valid; exteriors CCW, holes CW).
