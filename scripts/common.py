"""Shared constants and small I/O helpers (no analysis logic lives here)."""
from __future__ import annotations

import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
PROC = ROOT / "data" / "processed"
FIG = ROOT / "paper" / "figures"
for _d in (RAW, PROC, FIG):
    _d.mkdir(parents=True, exist_ok=True)

WORK_CRS = "EPSG:32638"  # UTM 38N - all six MGRS tiles over the lake are native 38N
RES_M = float(os.environ.get("URMIA_RES_M", "20"))
DOMAIN_BUFFER_M = 1000.0  # lake-bed domain = ADM2 lake hole + 1 km

# geoBoundaries gbOpen IRN ADM2 (2017 boundaries, OSM/Wambacher, ODbL 1.0).
# The geoboundaries.org API is not reachable from the build environment, so the
# release file is read from the project's GitHub LFS media mirror (same bytes).
GB_BASE = ("https://media.githubusercontent.com/media/wmgeolab/geoBoundaries/main/"
           "releaseData/gbOpen/IRN/ADM2/")
GB_FILES = ["geoBoundaries-IRN-ADM2.geojson", "geoBoundaries-IRN-ADM2-metaData.json"]

STAC_URL = "https://earth-search.aws.element84.com/v1/search"
STAC_COLLECTION = "sentinel-2-l2a"
TILES = ["38SMF", "38SNF", "38SMG", "38SNG", "38SMH", "38SNH"]
# No single Sentinel-2 pass covers the lake: one west-orbit and one east-orbit
# acquisition per late-summer season (low water, minimum cloud). First date is
# primary, second fills its gaps. 2017 lacks tile 38SNH in Aug-Oct on Earth
# Search -> partial coverage, used in the time series only.
PAIRS = {
    2017: ("2017-08-25", "2017-09-01"),
    2018: ("2018-08-30", "2018-08-22"),
    2019: ("2019-09-19", "2019-09-16"),
    2020: ("2020-09-08", "2020-09-05"),
    2021: ("2021-08-29", "2021-08-31"),
    2022: ("2022-09-28", "2022-09-30"),
    2023: ("2023-08-24", "2023-08-21"),
    2024: ("2024-09-02", "2024-09-04"),
    2025: ("2025-08-30", "2025-08-20"),
}
BASELINE_YEAR, FINAL_YEAR = 2018, 2025
BANDS = {"B03": "green", "B08": "nir", "B11": "swir16", "SCL": "scl"}
# Sen2Cor SCL classes treated as invalid: no data, saturated/defective, cloud
# shadow, cloud medium/high probability, thin cirrus.
SCL_INVALID = [0, 1, 3, 8, 9, 10]

# Surface classes (see paper section 2.3). Water = MNDWI > 0 AND NIR < 0.30;
# MNDWI > 0 alone also fires on brine-saturated salt crust, which is bright in NIR.
# Salt = not water AND (green >= 0.40 OR MNDWI > 0). Thresholds = pooled Otsu
# (0.286 NIR, 0.392 green), rounded.
NIR_WATER_MAX = 0.30
GREEN_SALT_MIN = 0.40
CLASS_CODES = {1: "water", 2: "salt", 3: "other"}

USER_AGENT = "smart-spatial-urmia-lake-shrinkage/0.1 (research case study)"


def dump(obj, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False, default=str), encoding="utf-8")


def load(path: Path):
    return json.loads(Path(path).read_text(encoding="utf-8"))
