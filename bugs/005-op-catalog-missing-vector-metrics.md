# 005 — No planner operation for polygon area or attribute totals

**Module:** orchestrator/planning/op_catalog.py (s3geo 0.5.7)
**Fix branch:** `fix/op-catalog-vector-metrics`
**Status:** fixed on the branch, regression test `tests/test_op_catalog_vector_metrics.py`

## Symptom
`calculate_area_perimeter` and `calculate_attribute_statistics` are registered
capabilities but OP_CATALOG maps no logical op to them, so "how large is the
largest water body?" / "total water area" cannot be planned after
raster_to_vector.

## Fix
New ops `area_perimeter` and `attribute_statistics` with param maps, notes for
the LLM and worked value shapes for `fields` / `group_by`.
