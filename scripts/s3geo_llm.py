"""Run one plain-language question through s3geo (no analysis logic lives here).

mode="live"   - s3geo.query(question, layers=...): the LLM (OpenAI-compatible
                endpoint from LLM_API_KEY / LLM_BASE_URL / LLM_MODEL) writes the
                plan; s3geo validates, repairs, plans and executes it. The
                accepted plan and every attempt are saved to <plans>/<qid>.json.
mode="replay" - re-executes a saved plan through the same public pipeline
                s3geo.query() wires up (LLMQuerySpecGenerator + StaticLLMClient ->
                DeterministicPlanner -> DagExecutor), with the same input-layer
                facts. No key needed; the plan is still whoever wrote it.

Only names exported by ``s3geo`` are used.
"""
from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import s3geo

ROOT = Path(__file__).resolve().parents[1]


def _dir(env: str, default: Path) -> Path:
    v = os.getenv(env)
    if not v:
        return default
    p = Path(v)
    return p if p.is_absolute() else ROOT / p


PLANS = _dir("S3GEO_PLANS_DIR", ROOT / "llm" / "plans")
RESULTS = _dir("S3GEO_RESULTS_DIR", ROOT / "llm" / "results")


@dataclass
class Run:
    qid: str
    question: str
    mode: str
    ok: bool
    seconds: float
    goal: str | None = None
    operations: list[str] = field(default_factory=list)
    plan: dict | None = None
    attempts: int = 0
    repaired: bool = False
    output: Any = None
    error: str | None = None
    model: str | None = None

    def summary(self) -> dict:
        return {"qid": self.qid, "mode": self.mode, "ok": self.ok, "seconds": round(self.seconds, 1),
                "goal": self.goal, "operations": " -> ".join(self.operations), "llm_attempts": self.attempts,
                "repaired": self.repaired, "model": self.model, "error": (self.error or "")[:300]}


def llm_config() -> dict:
    key = os.getenv("LLM_API_KEY") or os.getenv("AVALAI_API_KEY") or os.getenv("OPENAI_API_KEY")
    return {"api_key_set": bool(key),
            "base_url": os.getenv("LLM_BASE_URL") or "https://api.avalai.ir/v1 (s3geo default)",
            "model": os.getenv("LLM_MODEL") or "gpt-4o-mini (s3geo default)"}


def _version() -> str:
    try:
        from importlib.metadata import version
        return version("smart-spatial-system")
    except Exception:  # pragma: no cover
        return "unknown"


def _save(qid, question, plan, attempts, spec, ok, error) -> None:
    PLANS.mkdir(parents=True, exist_ok=True)
    rec = {"qid": qid, "question": question, "saved_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
           "s3geo_version": _version(), "llm": {k: v for k, v in llm_config().items() if k != "api_key_set"},
           "ok": ok, "error": error, "plan": plan, "query_spec": spec,
           "attempts": [{"number": getattr(a, "number", None), "plan": getattr(a, "plan", None),
                         "error": getattr(a, "error", None)} for a in (attempts or ())]}
    (PLANS / f"{qid}.json").write_text(json.dumps(rec, indent=2, ensure_ascii=False, default=str), encoding="utf-8")


def _replay(question: str, plan: dict, layers: dict):
    initial = {k: (json.loads(v.to_json(default=str)) if hasattr(v, "to_json") else v) for k, v in layers.items()}
    extent = s3geo.derive_input_data_extent(layers)
    described = s3geo.describe_input_layers(layers)
    gen = s3geo.LLMQuerySpecGenerator(s3geo.StaticLLMClient(json.dumps(plan)), max_repair_attempts=0)
    spec = gen.generate(question, context={}, system_hints="", input_data_extent=extent, input_layers=described)
    dag = s3geo.DeterministicPlanner(s3geo.PlannerConfig(strict_params=True)).build(spec)
    res = s3geo.DagExecutor(s3geo.RegistryCapabilityResolver(s3geo.registry())).execute(dag, initial_inputs=initial)
    if not res.success:
        raise s3geo.S3GeoExecutionError(str(res.error), plan=plan)
    return spec, res.outputs[spec.operations[-1].output]


def ask(qid: str, question: str, layers: dict, *, mode: str = "live", max_repair_attempts: int = 2) -> Run:
    t0 = time.time()
    cfg = llm_config()
    if mode == "live":
        try:
            r = s3geo.query(question, layers=layers, max_repair_attempts=max_repair_attempts)
            _save(qid, question, r.plan, r.generation_attempts, r.query_spec, True, None)
            return Run(qid, question, mode, True, time.time() - t0, r.goal, r.operations, r.plan,
                       r.attempt_count, r.repaired, r.output, None, cfg["model"])
        except Exception as e:  # the failure is a result of the evaluation
            plan = getattr(e, "plan", None)
            attempts = getattr(e, "generation_attempts", None) or getattr(e, "attempts", None) or ()
            _save(qid, question, plan, attempts, getattr(e, "query_spec", None), False, f"{type(e).__name__}: {e}")
            return Run(qid, question, mode, False, time.time() - t0, plan=plan, attempts=len(attempts),
                       error=f"{type(e).__name__}: {e}", model=cfg["model"])
    if mode == "replay":
        path = PLANS / f"{qid}.json"
        if not path.exists():
            return Run(qid, question, mode, False, 0.0, error=f"no saved plan {path}: run live first")
        rec = json.loads(path.read_text(encoding="utf-8"))
        if not rec.get("ok") or not rec.get("plan"):
            return Run(qid, question, mode, False, 0.0, plan=rec.get("plan"),
                       error=f"live run failed: {rec.get('error')}", model=rec["llm"].get("model"))
        try:
            spec, out = _replay(question, rec["plan"], layers)
            n = len(rec.get("attempts") or [])
            return Run(qid, question, mode, True, time.time() - t0, spec.goal, [o.op for o in spec.operations],
                       rec["plan"], n, n > 1, out, None, rec["llm"].get("model"))
        except Exception as e:
            return Run(qid, question, mode, False, time.time() - t0, plan=rec["plan"],
                       error=f"{type(e).__name__}: {e}", model=rec["llm"].get("model"))
    raise ValueError("mode must be 'live' or 'replay'")


def features_of(out: Any) -> list[dict]:
    if hasattr(out, "features"):
        return list(out.features)
    if isinstance(out, dict) and "features" in out:
        return list(out["features"])
    return []


def find_prop(props: dict, *needles: str) -> str | None:
    """First property name containing all needles (the LLM chooses stat prefixes)."""
    for k in props:
        if all(n in k for n in needles):
            return k
    return None
