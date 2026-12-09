"""Model registry: records trained artifacts and runs training in the background.

Two kinds of entries share the model_versions table:
  * the original single model (engine 'baseline'), one artifact folder per version;
  * four-engine suites: one training run produces a seasonal, trend, product and
    Super Model version (engine = that name, suite = the run id), each with its own
    artifact folder inside ml/artifacts/<suite>/.
Exactly one version is 'active': the production model that fills the forecast runs
used by replenishment. Only versions trained on public or business data can be active.
"""

from __future__ import annotations

import json
import logging
import threading
import traceback
from datetime import date, datetime
from pathlib import Path

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import SessionLocal
from ..models import (Dataset, ModelMetric, ModelStatus, ModelVersion, Notification, PromotionDecision, TrainingJob,
                      utcnow)
from . import forecasting as fc_svc
from . import settings as settings_svc

log = logging.getLogger("ims.registry")
_train_lock = threading.Lock()


# ---------------------------------------------------------------------------------------------
# Promotion policy: validation-only, with a minimum improvement margin (forecasting.engines.policy)
# ---------------------------------------------------------------------------------------------
def policy_config():
    from forecasting.engines.policy import PolicyConfig
    s = get_settings()
    return PolicyConfig(margin_wape_points=float(s.promotion_margin_wape),
                        require_every_window=bool(s.promotion_require_every_window))


def record_decision(db: Session, *, trigger: str, outcome: str, reason: str, incumbent: ModelVersion | None = None,
                    challenger: ModelVersion | None = None, challenger_engine: str | None = None,
                    selected: ModelVersion | None = None, decision: dict | None = None,
                    validation: dict | None = None, suite: str | None = None, benchmark: str | None = None,
                    actor: str | None = None) -> PromotionDecision:
    cfg = policy_config()
    d = PromotionDecision(
        trigger=trigger, outcome=outcome, reason=reason, suite=suite, benchmark=benchmark,
        incumbent_version=incumbent.version if incumbent else None,
        incumbent_engine=incumbent.engine if incumbent else None,
        challenger_version=challenger.version if challenger else None,
        challenger_engine=challenger_engine or (challenger.engine if challenger else None),
        selected_version=selected.version if selected else (incumbent.version if incumbent else None),
        margin_wape=cfg.margin_wape_points, require_every_window=cfg.require_every_window,
        improvement_wape=(decision or {}).get("improvement_points"),
        validation=validation, actor=actor, created_at=utcnow())
    db.add(d)
    db.flush()
    return d


def _baseline_validation(mv: ModelVersion) -> dict | None:
    """Pooled and per-window holdout WAPE of an original-model version's selected candidate."""
    c = ((mv.details or {}).get("comparison") or {}).get(mv.candidate) if mv.candidate else None
    if not c:
        return None
    return {"wape": c["overall"]["wape"], "windows": [f["wape"] for f in c.get("folds") or []]}


def _d(s: str | None) -> date | None:
    return date.fromisoformat(s) if s else None


def apply_metadata(mv: ModelVersion, meta: dict, artifact_path: str) -> None:
    """Fill a version from an original-model (baseline) artifact's metadata.json."""
    mv.engine = "baseline"
    retrieved = str(meta["dataset"].get("retrieved_from", ""))
    mv.benchmark = "business" if retrieved.startswith("Application database") else "public"
    mv.dataset_key = mv.benchmark
    mv.test_start, mv.test_end = _d(meta["validation"]["start"]), _d(meta["validation"]["end"])
    mv.version = meta["version"]
    mv.name = meta.get("model_name", meta["version"])
    mv.algorithm = meta.get("algorithm")
    mv.candidate = meta.get("selected_candidate")
    mv.dataset_name = meta["dataset"].get("name")
    mv.dataset_source = meta["dataset"].get("source")
    mv.training_records = meta["training"]["records"]
    mv.train_start, mv.train_end = _d(meta["training"]["train_start"]), _d(meta["training"]["train_end"])
    mv.validation_start, mv.validation_end = _d(meta["validation"]["start"]), _d(meta["validation"]["end"])
    mv.artifact_path = artifact_path
    mv.params = meta.get("params")
    mv.duration_seconds = meta.get("duration_seconds")
    mv.trained_at = datetime.fromisoformat(meta["trained_at"])
    mv.details = {k: meta.get(k) for k in ("comparison", "intervals", "interval_coverage", "feature_importance",
                                            "validation", "training", "metrics_by_horizon", "environment",
                                            "horizon_days", "selected_candidate")}
    mv.details["dataset"] = {k: v for k, v in meta["dataset"].items() if k != "profile"}
    mv.details["dataset_profile"] = meta["dataset"].get("profile")
    prep = fc_svc.resolve_artifact(artifact_path) / "preprocessing.json" if artifact_path else None
    if prep and prep.exists() and mv.details["dataset_profile"] is not None:
        report = json.loads(prep.read_text()).get("cleaning_report")
        if report:
            mv.details["dataset_profile"]["cleaning"] = report
    feats = fc_svc.resolve_artifact(artifact_path) / "features.json" if artifact_path else None
    if feats and feats.exists():
        f = json.loads(feats.read_text())
        mv.details["feature_descriptions"] = f.get("descriptions", {})
        mv.details["leakage_guard"] = f.get("leakage_guard")
    mv.metrics.clear()
    for cand, c in meta["comparison"].items():
        sel = cand == meta["selected_candidate"]
        for m, v in c["overall"].items():
            mv.metrics.append(ModelMetric(candidate=cand, scope="overall", metric=m, value=float(v), is_selected=sel))
        for i, fold in enumerate(c["folds"], start=1):
            for m, v in fold.items():
                mv.metrics.append(ModelMetric(candidate=cand, scope=f"fold{i}", metric=m, value=float(v),
                                              is_selected=sel))
        if sel:
            for b, ms in c["by_horizon"].items():
                for m, v in ms.items():
                    mv.metrics.append(ModelMetric(candidate=cand, scope=b, metric=m, value=float(v), is_selected=True))


def activate(db: Session, mv: ModelVersion) -> None:
    if mv.status in (ModelStatus.training, ModelStatus.failed):
        raise ValueError(f"a {mv.status.value} model cannot be activated")
    if mv.benchmark not in ("public", "business"):
        raise ValueError("models trained on synthetic benchmark data do not cover the application's products "
                         "and cannot serve production forecasts")
    for other in db.scalars(select(ModelVersion).where(ModelVersion.status == ModelStatus.active)).all():
        if other.id != mv.id:
            other.status = ModelStatus.archived
    mv.status = ModelStatus.active
    db.flush()


def register_artifact(db: Session, artifact_dir: Path, trigger: str = "cli", make_active: bool = True) -> ModelVersion:
    meta = json.loads((artifact_dir / "metadata.json").read_text())
    mv = db.scalars(select(ModelVersion).where(ModelVersion.version == meta["version"])).first()
    if mv is None:
        mv = ModelVersion(version=meta["version"], name=meta["version"], status=ModelStatus.archived, trigger=trigger)
        db.add(mv)
    rel = artifact_dir.relative_to(get_settings().artifacts_dir).as_posix() \
        if artifact_dir.is_relative_to(get_settings().artifacts_dir) else str(artifact_dir)
    apply_metadata(mv, meta, rel)
    db.flush()
    if make_active:
        activate(db, mv)
    return mv


def latest_artifact_dir() -> Path | None:
    root = get_settings().artifacts_dir
    dirs = sorted([p for p in root.glob("*") if (p / "metadata.json").exists()], key=lambda p: p.name)
    return dirs[-1] if dirs else None


def is_training(db: Session) -> bool:
    return (db.scalars(select(ModelVersion).where(ModelVersion.status == ModelStatus.training)).first() is not None
            or db.scalars(select(TrainingJob).where(TrainingJob.status == "running")).first() is not None)


def decide_retrained(db: Session, mv: ModelVersion) -> tuple[str, str]:
    """Apply the promotion policy to a retrained original model; returns (message, severity).

    The new version's holdout windows are the windows its own candidate choice was made on, so they
    are validation data. A like-for-like comparison exists only when the production model is an
    original-model version scored on exactly the same windows; otherwise the incumbent stays.
    """
    from forecasting.engines.policy import decide
    cfg = policy_config()
    current = fc_svc.active_model(db)
    new = _baseline_validation(mv)
    wape = f"{mv.algorithm}: validation WAPE {new['wape']:.2f}%" if new else mv.algorithm
    if current is None:
        dec = {"outcome": "promote", "reason": "No production model yet."}
    elif current.engine != "baseline":
        dec = {"outcome": "retain",
               "reason": f"{current.name} ({current.engine}) is in production, chosen by its suite. This version was "
                         "not scored on that suite's validation windows, so no like-for-like improvement can be "
                         "shown. Train the engines again to re-run the comparison."}
    elif (current.validation_start, current.validation_end) != (mv.validation_start, mv.validation_end) \
            or _baseline_validation(current) is None:
        dec = {"outcome": "retain",
               "reason": f"{current.version} was scored on different validation windows "
                         f"({current.validation_start} .. {current.validation_end}) than this version "
                         f"({mv.validation_start} .. {mv.validation_end}), so their WAPEs are not comparable. "
                         f"{current.version} stays in production."}
    else:
        dec = decide({"incumbent": _baseline_validation(current), "challenger": new}, "incumbent", cfg)
        dec["reason"] = dec["reason"].replace("incumbent", current.version).replace("challenger", mv.version)
    validation = {"incumbent": _baseline_validation(current) if current is not None and current.engine == "baseline"
                  else None, "challenger": new}
    record_decision(db, trigger="retrain", outcome=dec["outcome"], reason=dec["reason"], incumbent=current,
                    challenger=mv, selected=mv if dec["outcome"] == "promote" else current, decision=dec,
                    validation=validation, benchmark=mv.benchmark)
    if dec["outcome"] == "promote":
        # activation and the new forecasts become visible together, in one commit
        activate(db, mv)
        fc_svc.generate_run(db)
        return f"{wape}. {dec['reason']} Activated and forecasts regenerated.", "success"
    return (f"{wape}. Kept as an archived version: {dec['reason']} You can activate it manually.",
            "info" if current is not None and current.engine != "baseline" else "warning")


def start_retrain(db: Session, n_folds: int = 2) -> ModelVersion:
    from forecasting.train import new_version
    if is_training(db) or _train_lock.locked():
        raise RuntimeError("a training job is already running")
    version = new_version()
    mv = ModelVersion(version=version, name=f"Demand forecaster {version}", status=ModelStatus.training,
                      trigger="api", created_at=utcnow())
    db.add(mv)
    db.commit()
    threading.Thread(target=_train_job, args=(mv.id, version, n_folds), daemon=True, name=f"train-{version}").start()
    return mv


def _train_job(mv_id: int, version: str, n_folds: int) -> None:
    from forecasting.train import run_training
    with _train_lock:
        db = SessionLocal()
        try:
            bdate = settings_svc.business_date(db)
            hist = fc_svc.model_history(db)
            hist = hist[hist["date"] < pd.Timestamp(bdate)]  # complete days only
            info = {"name": "Store Item Demand Forecasting Challenge + in-app sales",
                    "retrieved_from": "Application database (daily_sales: dataset rows plus sales recorded in the app)",
                    "history_end": str((pd.Timestamp(bdate) - pd.Timedelta(days=1)).date())}
            meta = run_training(hist, get_settings().artifacts_dir, info, version=version, n_folds=n_folds,
                                log=lambda m: log.info(m))
            mv = db.get(ModelVersion, mv_id)
            apply_metadata(mv, meta, version)
            mv.status = ModelStatus.archived
            msg, sev = decide_retrained(db, mv)
            db.add(Notification(kind="model_trained", severity=sev, title=f"Model {version} trained",
                                message=msg, link="/models"))
            db.commit()
        except Exception as exc:  # noqa: BLE001 - recorded on the model version
            db.rollback()
            log.error("training %s failed: %s", version, exc)
            mv = db.get(ModelVersion, mv_id)
            if mv is not None:
                mv.status = ModelStatus.failed
                mv.error = "".join(traceback.format_exception_only(type(exc), exc)).strip()
                db.add(Notification(kind="model_failed", severity="critical", title=f"Model {version} failed",
                                    message=mv.error[:500], link="/models"))
                db.commit()
        finally:
            db.close()


# ---------------------------------------------------------------------------------------------
# Four-engine suites
# ---------------------------------------------------------------------------------------------
ENGINE_DETAIL_KEYS = ("comparison", "intervals", "interval_coverage", "feature_importance", "validation", "training",
                      "metrics_by_horizon", "metrics_by_window", "folds_metrics", "validation_metrics", "test_metrics",
                      "environment", "horizon_days", "supported_horizons", "selected_candidate", "title", "summary",
                      "description", "features", "feature_descriptions", "weights", "components", "verdict", "fit",
                      "leakage_guard", "production_rank", "production_selected")


def apply_engine_metadata(mv: ModelVersion, meta: dict, artifact_path: str) -> None:
    mv.version = meta["version"]
    mv.name = meta.get("model_name", meta["version"])
    mv.engine, mv.suite, mv.benchmark = meta["engine"], meta["suite"], meta["benchmark"]
    ds = meta["dataset"]
    mv.dataset_key = ds.get("key") or (mv.benchmark if mv.benchmark in ("public", "business")
                                       else Path(str(ds.get("retrieved_from", ""))).name or None)
    mv.algorithm = meta.get("algorithm")
    mv.candidate = meta.get("selected_candidate")
    mv.dataset_name = meta["dataset"].get("name")
    mv.dataset_source = meta["dataset"].get("source")
    mv.training_records = meta["training"]["records"]
    mv.train_start, mv.train_end = _d(meta["training"]["train_start"]), _d(meta["training"]["train_end"])
    v = meta["validation"]
    mv.validation_start, mv.validation_end = _d(v["start"]), _d(v["end"])
    mv.test_start, mv.test_end = _d(v["test_start"]), _d(v["test_end"])
    mv.artifact_path = artifact_path
    mv.params = meta.get("params")
    mv.duration_seconds = meta.get("duration_seconds")
    mv.trained_at = datetime.fromisoformat(meta["trained_at"])
    mv.details = {k: meta.get(k) for k in ENGINE_DETAIL_KEYS}
    mv.details["dataset"] = {k: v for k, v in meta["dataset"].items() if k != "profile"}
    mv.details["dataset_profile"] = meta["dataset"].get("profile")
    mv.metrics.clear()
    sel = meta.get("selected_candidate")
    for cand, c in (meta.get("comparison") or {}).items():
        is_sel = cand == sel
        for m, val in c["overall"].items():
            mv.metrics.append(ModelMetric(candidate=cand, scope="validation", metric=m, value=float(val),
                                          is_selected=is_sel))
        for i, fold in enumerate(c.get("folds") or [], start=1):
            for m, val in fold.items():
                if isinstance(val, (int, float)):
                    mv.metrics.append(ModelMetric(candidate=cand, scope=f"val{i}", metric=m, value=float(val),
                                                  is_selected=is_sel))
    # 'overall' = test windows, the same scope the original model reports
    for scope, block in (("overall", meta["test_metrics"]), ("test", meta["test_metrics"])):
        for m, val in block.items():
            mv.metrics.append(ModelMetric(candidate=sel, scope=scope, metric=m, value=float(val), is_selected=True))
    for b, ms in (meta.get("metrics_by_horizon") or {}).items():
        for m, val in ms.items():
            mv.metrics.append(ModelMetric(candidate=sel, scope=b, metric=m, value=float(val), is_selected=True))


def read_suite(suite: str) -> dict | None:
    f = get_settings().artifacts_dir / suite / "suite.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else None


def suite_dirs() -> list[Path]:
    root = get_settings().artifacts_dir
    return sorted((p for p in root.glob("suite-*") if (p / "suite.json").exists()), key=lambda p: p.name)


def register_suite(db: Session, suite_dir: Path, trigger: str = "cli", apply_production: bool = True) -> dict:
    """Record a suite's four versions; for public/business suites, put its production choice live.

    Returns {versions, production, activated, message}.
    """
    from forecasting.engines import ENGINE_ORDER
    suite = json.loads((suite_dir / "suite.json").read_text(encoding="utf-8"))
    rel_root = suite_dir.relative_to(get_settings().artifacts_dir).as_posix() \
        if suite_dir.is_relative_to(get_settings().artifacts_dir) else str(suite_dir)
    versions = {}
    for engine in (*ENGINE_ORDER, "super"):
        meta = json.loads((suite_dir / engine / "metadata.json").read_text(encoding="utf-8"))
        mv = db.scalars(select(ModelVersion).where(ModelVersion.version == meta["version"])).first()
        if mv is None:
            mv = ModelVersion(version=meta["version"], name=meta["version"], status=ModelStatus.archived,
                              trigger=trigger)
            db.add(mv)
        apply_engine_metadata(mv, meta, f"{rel_root}/{engine}")
        versions[engine] = mv
    db.flush()
    from forecasting.engines.policy import decide
    lowest = suite["production"]["selected"]
    validation = suite_validation(suite)
    current = fc_svc.active_model(db)
    result = {"versions": versions, "production": lowest, "activated": None, "message": "", "decision": None}
    if suite["benchmark"] not in ("public", "business"):
        result["message"] = ("Synthetic benchmark: results are recorded for comparison only; production forecasts "
                             "are unchanged.")
        result["decision"] = record_decision(
            db, trigger="suite", outcome="ineligible", reason=result["message"], incumbent=current,
            challenger=versions.get(lowest), challenger_engine=lowest, validation=validation, suite=suite["suite"],
            benchmark=suite["benchmark"])
        return result
    if not apply_production:
        return result
    # the incumbent's model type, refitted in this suite under the same protocol, stands for it
    dec = decide(validation, current.engine if current is not None else None, policy_config())
    chosen = dec["selected"]
    target = None
    if dec["outcome"] == "promote":
        if chosen == "baseline":
            target = db.scalars(select(ModelVersion).where(ModelVersion.engine == "baseline",
                                                           ModelVersion.benchmark.in_(("public", "business")),
                                                           ModelVersion.status != ModelStatus.failed)
                                .order_by(ModelVersion.trained_at.desc())).first()
            if target is None:
                dec = {**dec, "outcome": "retain",
                       "reason": dec["reason"] + " No trained version of the original model is registered, so "
                                                 "production is unchanged."}
        else:
            target = versions[chosen]
    challenger = versions.get(dec["challenger"]) if dec["challenger"] != "baseline" else target
    result["decision"] = record_decision(
        db, trigger="suite", outcome=dec["outcome"], reason=dec["reason"], incumbent=current, challenger=challenger,
        challenger_engine=dec["challenger"], selected=target if dec["outcome"] == "promote" else current,
        decision=dec, validation=validation, suite=suite["suite"], benchmark=suite["benchmark"])
    if dec["outcome"] != "promote":
        result["message"] = dec["reason"]
        return result
    activate(db, target)
    fc_svc.generate_run(db)
    result["activated"] = target
    result["message"] = f"{target.name} ({target.engine}) is now the production model. {dec['reason']} " \
                        "Forecasts were regenerated."
    return result


def suite_validation(suite: dict) -> dict:
    """{model: {wape, windows}} on the suite's validation origins only; test metrics are not included."""
    out = {}
    for m, ev in suite["evaluation"].items():
        folds = sorted((d, f) for d, f in (ev.get("folds") or {}).items() if f.get("role") == "validation")
        out[m] = {"wape": ev["validation"]["wape"], "windows": [f["wape"] for _, f in folds]}
    return out


def start_suite_training(db: Session, dataset: Dataset, budget: str = "standard") -> TrainingJob:
    from forecasting.engines.suite import BUDGETS
    from . import datasets as ds_svc
    if budget not in BUDGETS:
        raise ValueError(f"budget must be one of {sorted(BUDGETS)}")
    if is_training(db) or _train_lock.locked():
        raise RuntimeError("a training job is already running")
    job = TrainingJob(dataset_key=dataset.key, benchmark=ds_svc.BENCHMARK_OF.get(dataset.kind, "synthetic"),
                      budget=budget, status="running", stage="Queued", progress=0.0)
    db.add(job)
    db.commit()
    threading.Thread(target=_suite_job, args=(job.id,), daemon=True, name=f"suite-job-{job.id}").start()
    return job


def _suite_job(job_id: int) -> None:
    import time as _time
    from forecasting.engines.suite import run_suite
    from . import datasets as ds_svc
    with _train_lock:
        db = SessionLocal()
        job = db.get(TrainingJob, job_id)
        last = [0.0]

        def progress(stage: str, frac: float) -> None:
            now = _time.time()
            if now - last[0] < 2 and frac < 1:
                return
            last[0] = now
            with SessionLocal() as s2:  # a separate session so progress is visible while the job runs
                j = s2.get(TrainingJob, job_id)
                j.stage, j.progress = stage[:200], round(float(frac), 4)
                s2.commit()

        try:
            dataset = db.scalar(select(Dataset).where(Dataset.key == job.dataset_key))
            df, gen_meta, info = ds_svc.load_for_training(db, dataset)
            meta = run_suite(df, get_settings().artifacts_dir, info, gen_meta, benchmark=job.benchmark,
                             budget=job.budget, log=lambda m: log.info(m), progress=progress)
            db.expire_all()
            job = db.get(TrainingJob, job_id)
            res = register_suite(db, get_settings().artifacts_dir / meta["suite"], trigger="api")
            job.status, job.progress, job.stage = "completed", 1.0, "Completed"
            job.suite, job.production = meta["suite"], meta["production"]["selected"]
            job.message = f"{meta['verdict']['statement']} {res['message']}".strip()
            job.finished_at = utcnow()
            db.add(Notification(kind="model_trained", severity="success", title=f"Four-engine suite {meta['suite']} trained",
                                message=job.message[:1000], link="/models"))
            db.commit()
        except Exception as exc:  # noqa: BLE001 - recorded on the job
            db.rollback()
            log.exception("suite job %s failed", job_id)
            job = db.get(TrainingJob, job_id)
            job.status, job.stage = "failed", "Failed"
            job.error = "".join(traceback.format_exception_only(type(exc), exc)).strip()[:2000]
            job.finished_at = utcnow()
            db.add(Notification(kind="model_failed", severity="critical", title="Four-engine training failed",
                                message=job.error[:500], link="/models"))
            db.commit()
        finally:
            db.close()
