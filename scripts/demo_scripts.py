"""Video demo: give s3geo the data and one plain-language question, get a report.

    python scripts/demo_report.py              # Persian question, live LLM (needs LLM_API_KEY)
    python scripts/demo_report.py --lang en    # the same question in English
    python scripts/demo_report.py --replay     # re-run the plan saved by the last live run (no network)

What happens:
  1. two Sentinel-2 images (2018, 2025) and the 9 shore sectors are loaded as named layers;
  2. the question is sent to s3geo.query() - s3geo writes the plan, validates it and runs it;
  3. the plan s3geo chose and its answer are written to report/urmia_report.html (opened in the browser).

No analysis is done here: the numbers in the report are s3geo's output. This file only loads
the layers, asks, and formats the answer.
"""
from __future__ import annotations

import argparse
import base64
import html
import io
import json
import sys
import time
import webbrowser
from pathlib import Path

import geopandas as gpd
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import rasterio

from common import BASELINE_YEAR, FINAL_YEAR, PROC, RAW, ROOT, WORK_CRS, load
from s3geo_llm import ask, features_of, find_prop, llm_config

QUESTIONS = {
    "fa": ("کدام بخش‌های ساحلی دریاچه بین ۲۰۱۸ و ۲۰۲۵ بیشترین آب آزاد را از دست داده‌اند؟ "
           "لایه refl_2018_2025 باندهای ۱ تا ۳ تصویر ۲۰۱۸ (green, nir, swir16) و باندهای ۴ تا ۶ تصویر ۲۰۲۵ را دارد. "
           "آب آزاد یعنی MNDWI = (green - swir16) / (green + swir16) بزرگ‌تر از صفر و nir کمتر از 0.30. "
           "برای هر sector_id تعداد پیکسل‌هایی را بشمار که در ۲۰۱۸ آب بوده‌اند و در ۲۰۲۵ آب نیستند."),
    "en": ("refl_2018_2025 stacks late-summer 2018 (bands 1-3: green, nir, swir16) and 2025 (bands 4-6: green, "
           "nir, swir16). Open water in a year is MNDWI = (green - swir16) / (green + swir16) > 0 and nir < 0.30. "
           "Which shore sectors lost the most open water? Count, per sector_id, the pixels that were open water "
           "in 2018 but are not open water in 2025."),
}
BANDS = ["green", "nir", "swir16"]
PX_KM2 = 20 * 20 / 1e6
OUT_DIR = ROOT / "report"


def say(step: str, text: str = "") -> None:
    print(f"\n\033[1;34m== {step}\033[0m {text}", flush=True)


def build_layers():
    grid = load(PROC / "grid.json")
    sectors = gpd.read_file(PROC / "sectors.geojson")[["sector_id", "name", "geometry"]]
    with rasterio.open(RAW / f"refl_{BASELINE_YEAR}.tif") as s:
        r0 = s.read()
    with rasterio.open(RAW / f"refl_{FINAL_YEAR}.tif") as s:
        r1 = s.read()
    stack = np.concatenate([r0, r1])
    names = [f"{b}_{BASELINE_YEAR}" for b in BANDS] + [f"{b}_{FINAL_YEAR}" for b in BANDS]
    raster = {"data": stack, "metadata": {"transform": grid["transform"], "crs": WORK_CRS, "band_names": names}}
    return {"refl_2018_2025": raster, "sectors": sectors}, sectors, stack.shape


def answer_table(output, sectors) -> list[dict]:
    names = dict(zip(sectors.sector_id.astype(int), sectors.name))
    rows = []
    for f in features_of(output):
        p = f["properties"]
        sid = int(p.get("sector_id", p.get("zone_id")))
        k_sum = find_prop(p, "sum")
        if k_sum and p[k_sum] is not None:
            px = float(p[k_sum])
        else:
            k_mean, k_valid = find_prop(p, "mean"), find_prop(p, "valid_count")
            px = float(p[k_mean]) * float(p[k_valid])
        rows.append({"sector_id": sid, "name": names.get(sid, str(sid)), "pixels": int(round(px)),
                     "km2": round(px * PX_KM2, 1)})
    rows.sort(key=lambda r: r["pixels"], reverse=True)
    total = sum(r["pixels"] for r in rows) or 1
    for r in rows:
        r["share"] = round(100 * r["pixels"] / total, 1)
    return rows


def png(fig) -> str:
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=150, bbox_inches="tight")
    plt.close(fig)
    return base64.b64encode(buf.getvalue()).decode()


def charts(rows, sectors):
    fig, ax = plt.subplots(figsize=(6.4, 3.6))
    r = rows[::-1]
    ax.barh([x["name"] for x in r], [x["km2"] for x in r], color="#2a78d6")
    for i, x in enumerate(r):
        ax.text(x["km2"], i, f"  {x['km2']:,.1f}", va="center", fontsize=8)
    ax.set_xlabel("km2 of open water lost, 2018 -> 2025")
    ax.spines[["top", "right"]].set_visible(False)
    bar = png(fig)
    km = {x["sector_id"]: x["km2"] for x in rows}
    g = sectors.copy()
    g["km2"] = g.sector_id.astype(int).map(km).fillna(0)
    fig, ax = plt.subplots(figsize=(4.2, 5.6))
    g.plot(column="km2", cmap="Oranges", edgecolor="#444", linewidth=0.5, legend=True, ax=ax,
           legend_kwds={"label": "km2 lost", "shrink": 0.6})
    for _, row in g.iterrows():
        pt = row.geometry.representative_point()
        ax.annotate(row["name"], (pt.x, pt.y), ha="center", fontsize=7)
    ax.axis("off")
    return bar, png(fig)


def esc(x) -> str:
    return html.escape(str(x))


def report(question, run, rows, shape, bar, mapimg, seconds, mode) -> Path:
    spec_ops = (run.plan or {}).get("operations", [])
    steps = "".join(
        f"<li><b class='op'>{esc(o.get('op'))}</b> <span class='io'>{esc(json.dumps(o.get('inputs', {}), ensure_ascii=False))}"
        f" &rarr; {esc(o.get('output'))}</span><pre>{esc(json.dumps(o.get('params', {}), indent=1, ensure_ascii=False))}</pre></li>"
        for o in spec_ops)
    trs = "".join(f"<tr><td>{i}</td><td>{esc(r['name'])}</td><td>{r['sector_id']}</td><td class='n'>{r['pixels']:,}</td>"
                  f"<td class='n'>{r['km2']:,.1f}</td><td class='n'>{r['share']}%</td></tr>"
                  for i, r in enumerate(rows, 1))
    top = rows[0]
    total_km2 = sum(r["km2"] for r in rows)
    model = run.model or llm_config()["model"]
    page = f"""<!doctype html><html lang="fa" dir="rtl"><head><meta charset="utf-8">
<title>گزارش s3geo — دریاچه ارومیه</title>
<link href="https://fonts.googleapis.com/css2?family=Vazirmatn:wght@400;700;900&display=swap" rel="stylesheet">
<style>
body{{font-family:Vazirmatn,Tahoma,sans-serif;margin:0;background:#f4f6fa;color:#1d2433;line-height:1.8}}
header{{background:#16325c;color:#fff;padding:22px 36px}} header h1{{margin:0;font-size:24px}} header p{{margin:4px 0 0;color:#c7d3e6}}
main{{max-width:1100px;margin:0 auto;padding:20px 28px}}
.card{{background:#fff;border:1px solid #dfe3ea;border-radius:12px;padding:16px 22px;margin-bottom:18px}}
h2{{color:#16325c;font-size:18px;margin:0 0 8px}}
.q{{background:#eef4fd;border-right:5px solid #2a78d6;padding:10px 14px;border-radius:6px}}
.stats{{display:flex;gap:14px}} .stat{{flex:1;background:#fff;border:1px solid #dfe3ea;border-radius:12px;padding:12px;text-align:center}}
.stat .v{{font-size:28px;font-weight:900;color:#2a78d6}} .stat.o .v{{color:#eb6834}} .stat .l{{color:#5b6475;font-size:13px}}
ol li{{margin-bottom:10px}} .op{{color:#eb6834;font-family:monospace;font-size:15px}} .io{{direction:ltr;unicode-bidi:embed;font-family:monospace;font-size:12px;color:#5b6475}}
pre{{direction:ltr;text-align:left;background:#0f1b2d;color:#e6edf6;padding:8px 12px;border-radius:6px;font-size:12px;white-space:pre-wrap;margin:6px 0 0}}
table{{width:100%;border-collapse:collapse}} th{{background:#16325c;color:#fff;padding:6px 8px;text-align:right}} td{{padding:5px 8px;border-bottom:1px solid #e4e7ee}}
td.n{{direction:ltr;text-align:left;font-variant-numeric:tabular-nums}} tr:first-child td{{background:#fdeee7;font-weight:700}}
.two{{display:flex;gap:18px;align-items:flex-start}} .two>div{{flex:1}} img{{max-width:100%}} .muted{{color:#5b6475;font-size:13px}}
</style></head><body>
<header><h1>گزارش تحلیل مکانی s3geo — کاهش آب دریاچه ارومیه</h1>
<p>Smart Spatial System (s3geo) · تولید خودکار از یک پرسش به زبان طبیعی · {time.strftime('%Y-%m-%d %H:%M')}</p></header>
<main>
<div class="card"><h2>پرسش</h2><div class="q" dir="auto">{esc(question)}</div></div>
<div class="stats">
 <div class="stat"><div class="v">{esc(top['name'])}</div><div class="l">بخش با بیشترین کاهش آب</div></div>
 <div class="stat o"><div class="v">{top['km2']:,.1f}</div><div class="l">کیلومترمربع آب ازدست‌رفته در این بخش ({top['share']}%)</div></div>
 <div class="stat"><div class="v">{total_km2:,.1f}</div><div class="l">کل آب ازدست‌رفته (km²)</div></div>
 <div class="stat o"><div class="v">{seconds:.0f}s</div><div class="l">زمان کل: برنامه‌ریزی + اجرا</div></div>
</div>
<div class="card" style="margin-top:18px"><h2>داده‌های ورودی</h2>
<ul><li><b>refl_2018_2025</b> — رستر Sentinel-2 با {shape[0]} باند (۲۰۱۸ و ۲۰۲۵: green, nir, swir16)، {shape[1]:,} × {shape[2]:,} پیکسل ۲۰ متری، EPSG:32638</li>
<li><b>sectors</b> — لایه برداری ۹ بخش ساحلی دریاچه (فیلدهای sector_id و name)</li></ul></div>
<div class="card"><h2>پلنی که s3geo ساخت و اجرا کرد</h2>
<p class="muted">هدف: {esc(run.goal)} · عملیات: {esc(' ← '.join(run.operations))} · تلاش‌های برنامه‌ریزی: {run.attempts or 1} · مدل: {esc(model)} · حالت: {mode}</p>
<ol>{steps}</ol></div>
<div class="card"><h2>نتیجه به تفکیک بخش ساحلی</h2><div class="two">
<div><table><tr><th>رتبه</th><th>بخش</th><th>sector_id</th><th>پیکسل</th><th>km²</th><th>سهم</th></tr>{trs}</table></div>
<div><img src="data:image/png;base64,{mapimg}"></div></div>
<img src="data:image/png;base64,{bar}" style="margin-top:10px;width:70%"></div>
<p class="muted">همه اعداد این گزارش خروجی مستقیم s3geo است. کد: github.com/arazshah/smart_spatial_system · مطالعه: github.com/arazshah/smart-spatial-urmia-lake-shrinkage</p>
</main></body></html>"""
    OUT_DIR.mkdir(exist_ok=True)
    path = OUT_DIR / "urmia_report.html"
    path.write_text(page, encoding="utf-8")
    return path


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--lang", choices=["fa", "en"], default="fa")
    ap.add_argument("--replay", action="store_true", help="re-run the plan saved by the last live run")
    ap.add_argument("--qid", default=None, help=argparse.SUPPRESS)
    ap.add_argument("--no-browser", action="store_true")
    a = ap.parse_args()
    question = QUESTIONS[a.lang]
    qid = a.qid or f"DEMO_{a.lang.upper()}"
    mode = "replay" if a.replay else "live"

    say("1/4  داده‌ها", "Sentinel-2 2018 + 2025, 9 shore sectors")
    layers, sectors, shape = build_layers()
    print(f"   refl_2018_2025: {shape[0]} bands x {shape[1]} x {shape[2]} px   |   sectors: {len(sectors)} polygons")

    say("2/4  پرسش", "")
    print("   " + question)

    say("3/4  s3geo.query()", f"[{mode}] planning + executing ...")
    t1 = time.time()
    run = ask(qid, question, layers, mode=mode)
    if not run.ok:
        print(f"\n   FAILED: {run.error}")
        return 1
    print(f"   goal:       {run.goal}")
    print(f"   operations: {' -> '.join(run.operations)}")
    print(f"   done in {time.time() - t1:.1f} s")

    say("4/4  گزارش", "")
    rows = answer_table(run.output, sectors)
    for r in rows[:4]:
        print(f"   {r['name']:<11} {r['km2']:>8,.1f} km2  ({r['share']}%)")
    bar, mapimg = charts(rows, sectors)
    path = report(question, run, rows, shape, bar, mapimg, time.time() - t1, mode)
    print(f"\n   report: {path}")
    if not a.no_browser:
        webbrowser.open(path.as_uri())
    return 0


if __name__ == "__main__":
    sys.exit(main())