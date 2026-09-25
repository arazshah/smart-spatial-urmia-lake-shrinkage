# 004 — s3geo.query() does not tell the planner what the input layers are

**Module:** s3geo.query / LLMQuerySpecGenerator (s3geo 0.5.7)
**Fix branch:** `fix/query-describe-input-layers`
**Status:** fixed on the branch, regression test `tests/test_query_input_layer_facts.py`

## Symptom
The LLM receives the question and the vector layers' extent/CRS, but not the
layer names, raster vs vector, a raster's bands or a vector layer's fields.
It guessed refs ("sentinel2_image", "districts") and band numbers (B4/B8
numbering for a 3-band green/NIR/SWIR stack). Such plans passed validation and
failed in DagExecutor ("Reference '$inputs.<guess>' could not be resolved"),
after planning, where the repair loop cannot help.

## Fix
`orchestrator/planning/input_layers.py` describes every layer (raster: bands,
band names from `metadata["band_names"]`, size, pixel size, CRS, nodata;
vector: count, geometry types, fields, CRS) in the system prompt, and the
generator rejects (→ repair) plans that read a layer that does not exist or
feed a vector layer to a raster role.

This also covers the second half of the problem: an unknown layer ref used to
fail at execution rather than at generation.
