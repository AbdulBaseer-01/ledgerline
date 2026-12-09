from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..deps import DB, CurrentUser, User, get_or_404
from ..models import Dataset, ModelStatus, ModelVersion, PromotionDecision, TrainingJob
from ..services import datasets as ds_svc
from ..services import engines as eng_svc
from ..services import forecasting as fc_svc
from ..services import registry

router = APIRouter(prefix="/models", tags=["model registry"], dependencies=[CurrentUser])
ENGINE_TITLES = {"baseline": "Original model (baseline)", "seasonal": "Engine 01: Seasonal Demand Intelligence",
                 "trend": "Engine 02: Sales Trend Intelligence", "product": "Engine 03: Product Demand Intelligence",
                 "super": "Engine 04: Super Model"}


def mv_out(mv: ModelVersion, detail: bool = False) -> dict:
    overall = {m.metric: m.value for m in mv.metrics if m.is_selected and m.scope == "overall"}
    validation = {m.metric: m.value for m in mv.metrics if m.is_selected and m.scope == "validation"}
    out = {"id": mv.id, "version": mv.version, "name": mv.name, "algorithm": mv.algorithm, "candidate": mv.candidate,
           "status": mv.status.value, "dataset_name": mv.dataset_name, "dataset_source": mv.dataset_source,
           "training_records": mv.training_records, "train_start": mv.train_start, "train_end": mv.train_end,
           "validation_start": mv.validation_start, "validation_end": mv.validation_end,
           "test_start": mv.test_start, "test_end": mv.test_end,
           "trained_at": mv.trained_at, "created_at": mv.created_at, "duration_seconds": mv.duration_seconds,
           "trigger": mv.trigger, "error": mv.error, "metrics": overall, "validation_metrics": validation or None,
           "engine": mv.engine, "engine_title": ENGINE_TITLES.get(mv.engine, mv.engine), "suite": mv.suite,
           "benchmark": mv.benchmark, "dataset_key": mv.dataset_key,
           "horizon_days": (mv.details or {}).get("horizon_days", 90),
           "deployable": mv.benchmark in ds_svc.DEPLOYABLE}
    if detail:
        out["params"] = mv.params
        out["details"] = mv.details
    return out


@router.get("")
def list_models(engine: str | None = None, benchmark: str | None = None, db: Session = DB):
    q = select(ModelVersion).order_by(ModelVersion.created_at.desc())
    if engine:
        q = q.where(ModelVersion.engine == engine)
    if benchmark:
        q = q.where(ModelVersion.benchmark == benchmark)
    rows = db.scalars(q).all()
    return {"items": [mv_out(m) for m in rows], "training": registry.is_training(db)}


@router.get("/active")
def active(db: Session = DB):
    mv = fc_svc.active_model(db)
    if mv is None:
        raise HTTPException(404, "no active model")
    return mv_out(mv, detail=True)


@router.get("/registry")
def registry_view(db: Session = DB):
    """Every engine with its latest version per benchmark, the suites, and the production model."""
    rows = db.scalars(select(ModelVersion).order_by(ModelVersion.trained_at.desc())).all()
    active_mv = fc_svc.active_model(db)
    engines = {}
    for e in ENGINE_TITLES:
        versions = [m for m in rows if m.engine == e]
        latest = {}
        for m in versions:
            latest.setdefault(m.dataset_key or m.benchmark, m)
        engines[e] = {"engine": e, "title": ENGINE_TITLES[e], "versions": len(versions),
                      "latest": {k: mv_out(m, detail=True) for k, m in latest.items()}}
    suites, datasets, baseline_eval = [], {}, {}
    for sd in reversed(registry.suite_dirs()):
        s = registry.read_suite(sd.name)
        if s is None or not any(m.suite == sd.name for m in rows):
            continue
        summary = _suite_summary(s)
        suites.append(summary)
        key = summary["dataset_key"] or summary["benchmark"]
        datasets.setdefault(key, {"key": key, "name": summary["dataset"], "benchmark": summary["benchmark"]})
        if "baseline" in s["evaluation"] and key not in baseline_eval:
            ev = s["evaluation"]["baseline"]
            baseline_eval[key] = {"suite": s["suite"], "validation": ev["validation"], "test": ev["test"],
                                  "validation_period": s["validation_period"], "test_period": s["test_period"],
                                  "records": s["training"]["records"], "trained_at": s["created_at"]}
    for m in rows:   # datasets with versions but no suite (the original model on public/business data)
        key = m.dataset_key or m.benchmark
        datasets.setdefault(key, {"key": key, "name": m.dataset_name, "benchmark": m.benchmark})
    order = {"public": 0, "business": 1, "synthetic": 2}
    return {"engines": engines, "suites": suites, "deployed_suite": eng_svc.deployed_suite(db),
            "datasets": sorted(datasets.values(), key=lambda d: (order.get(d["benchmark"], 3), d["key"])),
            "baseline_eval": baseline_eval,
            "active": mv_out(active_mv) if active_mv else None, "training": registry.is_training(db),
            "benchmarks": {"public": "Public dataset benchmark (Kaggle Store Item Demand)",
                           "business": "Business data (the application's own sales history)",
                           "synthetic": "Synthetic benchmark (generated data; never used for production)"}}


def _suite_summary(s: dict) -> dict:
    ev = s["evaluation"]
    return {"suite": s["suite"], "benchmark": s["benchmark"], "created_at": s["created_at"],
            "dataset": s["dataset"].get("name"), "dataset_key": s["dataset"].get("key"),
            "duration_seconds": s["duration_seconds"], "budget": s.get("budget"),
            "production": s["production"]["selected"], "verdict": s["verdict"],
            "validation_period": s["validation_period"], "test_period": s["test_period"],
            "versions": s.get("versions", {}),
            "test_wape": {m: v["test"]["wape"] for m, v in ev.items()},
            "validation_wape": {m: v["validation"]["wape"] for m, v in ev.items()}}


@router.get("/compare")
def compare(suite: str | None = None, db: Session = DB):
    """Every model of a suite (and the original model re-run under the same protocol) on identical windows."""
    suite = suite or eng_svc.deployed_suite(db)
    if suite is None:
        dirs = registry.suite_dirs()
        suite = dirs[-1].name if dirs else None
    if suite is None:
        raise HTTPException(404, "no four-engine suite has been trained yet")
    s = registry.read_suite(suite)
    if s is None:
        raise HTTPException(404, f"suite {suite} not found")
    versions = {m.engine: m for m in db.scalars(select(ModelVersion).where(ModelVersion.suite == suite)).all()}
    rows = []
    for m in ("baseline", "seasonal", "trend", "product", "super"):
        if m not in s["evaluation"]:
            continue
        ev = s["evaluation"][m]
        if m == "baseline":
            algo, cand = "XGBoost gradient boosting (global, recursive)", "xgboost_global"
        elif m == "super":
            algo, cand = f"Stacking ensemble ({s['super']['candidates'][s['super']['selected']]['algorithm']})", \
                s["super"]["selected"]
        else:
            info = s["engines"][m]
            algo, cand = info["candidates"][info["selected"]]["algorithm"], info["selected"]
        mv = versions.get(m)
        rows.append({"model": m, "title": ENGINE_TITLES[m], "algorithm": algo, "candidate": cand,
                     "version": mv.version if mv else None, "model_id": mv.id if mv else None,
                     "status": mv.status.value if mv else ("re-evaluated" if m == "baseline" else None),
                     "validation": ev["validation"], "test": ev["test"], "by_horizon": ev["by_horizon"],
                     "windows": ev["windows"], "folds": ev["folds"],
                     "rank": s["ranking_by_validation"].index(m) + 1})
    candidates = {e: {"selected": info["selected"],
                      "candidates": [{"key": k, "algorithm": v["algorithm"], "description": v["description"],
                                      "validation": v["validation"], "fit_seconds": v.get("fit_seconds")}
                                     for k, v in info["candidates"].items()]}
                  for e, info in s["engines"].items()}
    candidates["super"] = {"selected": s["super"]["selected"],
                           "candidates": [{"key": k, "algorithm": v["algorithm"], "description": v["description"],
                                           "validation": v["validation"], "test": v["test"]}
                                          for k, v in s["super"]["candidates"].items()]}
    current = fc_svc.active_model(db)
    deployed = None
    if current is not None and (current.suite == suite or current.engine == "baseline"):
        deployed = {"engine": current.engine, "version": current.version}
    cfg = registry.policy_config()
    return {**_suite_summary(s), "origins": s["origins"], "rows": rows, "candidates": candidates,
            "weights": s["super"]["weights"],
            "production_rule": f"{ENGINE_TITLES[s['production']['selected']]} has the lowest validation WAPE in this "
                               f"suite. It replaces the production model only if the promotion policy agrees: "
                               f"{cfg.describe()}. Test metrics are never used.",
            "deployed": deployed,
            "training": s["training"], "environment": s.get("environment"),
            "baseline_note": "The original model is retrained at the same origins with its original settings, so "
                             "its numbers here are directly comparable. Its deployed version is unchanged."}


class TrainIn(BaseModel):
    dataset: str = "public"
    budget: str = "standard"


@router.post("/train", status_code=202)
def train(body: TrainIn, db: Session = DB):
    """Train the four-engine suite in the background on a dataset (public, business or a synthetic key)."""
    ds_svc.ensure_builtin(db)
    db.commit()
    d = db.scalar(select(Dataset).where(Dataset.key == body.dataset))
    if d is None:
        raise HTTPException(404, "Dataset not found")
    try:
        job = registry.start_suite_training(db, d, body.budget)
    except ValueError as e:
        raise HTTPException(422, str(e))
    except RuntimeError as e:
        raise HTTPException(409, str(e))
    return job_out(job)


def job_out(j: TrainingJob) -> dict:
    return {"id": j.id, "dataset_key": j.dataset_key, "benchmark": j.benchmark, "budget": j.budget,
            "status": j.status, "stage": j.stage, "progress": j.progress, "suite": j.suite,
            "production": j.production, "message": j.message, "error": j.error, "started_at": j.started_at,
            "finished_at": j.finished_at}


@router.get("/jobs")
def jobs(db: Session = DB):
    rows = db.scalars(select(TrainingJob).order_by(TrainingJob.id.desc()).limit(20)).all()
    return {"items": [job_out(j) for j in rows], "training": registry.is_training(db)}


@router.get("/jobs/{job_id}")
def job(job_id: int, db: Session = DB):
    return job_out(get_or_404(db, TrainingJob, job_id, "Training job"))


def decision_out(d: PromotionDecision) -> dict:
    return {"id": d.id, "created_at": d.created_at, "trigger": d.trigger, "outcome": d.outcome, "suite": d.suite,
            "benchmark": d.benchmark, "incumbent_version": d.incumbent_version, "incumbent_engine": d.incumbent_engine,
            "challenger_version": d.challenger_version, "challenger_engine": d.challenger_engine,
            "selected_version": d.selected_version, "margin_wape": d.margin_wape,
            "require_every_window": d.require_every_window, "improvement_wape": d.improvement_wape,
            "validation": d.validation, "reason": d.reason, "actor": d.actor}


@router.get("/decisions")
def decisions(limit: int = 50, db: Session = DB):
    """Production-model decisions, newest first, with the policy that made them."""
    cfg = registry.policy_config()
    rows = db.scalars(select(PromotionDecision).order_by(PromotionDecision.id.desc()).limit(max(1, min(limit, 500))))
    return {"policy": {"margin_wape": cfg.margin_wape_points, "require_every_window": cfg.require_every_window,
                       "rule": cfg.describe(), "uses": "validation metrics only; test metrics are never an input"},
            "items": [decision_out(d) for d in rows]}


@router.get("/{model_id}")
def get_model(model_id: int, db: Session = DB):
    return mv_out(get_or_404(db, ModelVersion, model_id, "Model version"), detail=True)


@router.post("/retrain", status_code=202)
def retrain(db: Session = DB):
    """Retrain the original single model in the background on the history currently in the database."""
    try:
        mv = registry.start_retrain(db)
    except RuntimeError as e:
        raise HTTPException(409, str(e))
    return mv_out(mv)


@router.post("/{model_id}/activate")
def activate(model_id: int, db: Session = DB, user: User = CurrentUser):
    mv = get_or_404(db, ModelVersion, model_id, "Model version")
    if mv.status == ModelStatus.active:
        return mv_out(mv)
    current = fc_svc.active_model(db)
    try:
        registry.activate(db, mv)
    except ValueError as e:
        raise HTTPException(400, str(e))
    registry.record_decision(db, trigger="manual", outcome="manual", incumbent=current, challenger=mv, selected=mv,
                             benchmark=mv.benchmark, suite=mv.suite, actor=user.email,
                             reason=f"Activated manually by {user.email}; the promotion policy was not applied.")
    db.commit()
    fc_svc.generate_run(db)
    db.commit()
    return mv_out(mv)
