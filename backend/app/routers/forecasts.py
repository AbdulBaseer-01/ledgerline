from datetime import timedelta

import numpy as np
import pandas as pd
from fastapi import APIRouter, HTTPException, Query
from forecasting.inference import load_holdout
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..deps import DB, CurrentUser, get_or_404
from ..models import ForecastRun, ModelVersion, Product, Warehouse
from ..services import analytics
from ..services import engines as eng_svc
from ..services import forecasting as fc_svc
from ..services import settings as settings_svc

router = APIRouter(prefix="/forecasts", tags=["forecasting"], dependencies=[CurrentUser])
HORIZONS = (7, 14, 30, 60, 90)


def _run_out(r: ForecastRun) -> dict:
    return {"id": r.id, "origin_date": r.origin_date, "horizon_days": r.horizon_days, "series_count": r.series_count,
            "status": r.status, "duration_seconds": r.duration_seconds, "created_at": r.created_at,
            "model_version": r.model_version.version if r.model_version else None,
            "algorithm": r.model_version.algorithm if r.model_version else None}


@router.get("/series")
def forecast_series(product_id: int | None = None, warehouse_id: int | None = None,
                    horizon: int = Query(30, ge=1, le=90), history_days: int = Query(180, ge=14, le=1500),
                    db: Session = DB):
    """Daily history and forecast for one product (or all), at one location (or all)."""
    if product_id is not None:
        get_or_404(db, Product, product_id, "Product")
    if warehouse_id is not None:
        get_or_404(db, Warehouse, warehouse_id, "Warehouse")
    bdate = settings_svc.business_date(db)
    run, frame = fc_svc.current_frame(db)
    if run is None:
        raise HTTPException(409, "no forecast has been generated yet; generate forecasts first")
    f = frame
    if product_id is not None:
        f = f[f["product_id"] == product_id]
    if warehouse_id is not None:
        f = f[f["warehouse_id"] == warehouse_id]
    f = f[f["step"] <= horizon]
    hist = analytics.sales(db, start=bdate - timedelta(days=history_days), end=bdate - timedelta(days=1),
                           product_id=product_id, warehouse_id=warehouse_id)
    daily_hist = hist.groupby("date")["units"].sum()
    daily_hist = daily_hist.reindex(pd.date_range(bdate - timedelta(days=history_days), bdate - timedelta(days=1)),
                                    fill_value=0)
    # same days one year earlier (364 days keeps the weekday) for a seasonal reference line
    ly = analytics.sales(db, start=bdate - timedelta(days=364), end=bdate - timedelta(days=364 - horizon + 1),
                         product_id=product_id, warehouse_id=warehouse_id).groupby("date")["units"].sum()
    agg = f.groupby("date")[["yhat", "lo80", "hi80", "lo95", "hi95"]].sum() if len(f) else pd.DataFrame()
    points = [{"date": d.date().isoformat(), "actual": int(v)} for d, v in daily_hist.items()]
    for d, r in agg.iterrows():
        ly_d = d - pd.Timedelta(days=364)
        points.append({"date": d.date().isoformat(), "forecast": round(float(r.yhat), 2),
                       "lo80": round(float(r.lo80), 2), "hi80": round(float(r.hi80), 2),
                       "lo95": round(float(r.lo95), 2), "hi95": round(float(r.hi95), 2),
                       "last_year": int(ly.get(ly_d, 0)) if len(ly) else None})
    mv = run.model_version
    single_series = len(f.groupby(["product_id", "warehouse_id"])) == 1 if len(f) else False
    methods = sorted(f["method"].unique().tolist()) if len(f) else []
    totals = []
    full = frame
    if product_id is not None:
        full = full[full["product_id"] == product_id]
    if warehouse_id is not None:
        full = full[full["warehouse_id"] == warehouse_id]
    for h in HORIZONS:
        t = float(full[full["step"] <= h]["yhat"].sum()) if len(full) else 0.0
        band = fc_svc.total_band(mv, t, h) if methods == ["model"] and single_series else {}
        prev = analytics.sales(db, start=bdate - timedelta(days=h), end=bdate - timedelta(days=1),
                               product_id=product_id, warehouse_id=warehouse_id)["units"].sum()
        totals.append({"days": h, "units": round(t, 1), "previous_period": int(prev),
                       **{k: round(v, 1) for k, v in band.items()}})
    return {
        "business_date": bdate, "horizon": horizon, "run": _run_out(run), "methods": methods,
        "aggregated": not single_series,
        "interval_note": ("Daily bands are summed across series, which assumes errors move together "
                          "(a conservative, wide band)." if not single_series else
                          "Empirical bands from the model's holdout errors."),
        "points": points, "totals": totals,
    }


@router.get("/backtest")
def backtest(product_id: int | None = None, warehouse_id: int | None = None, db: Session = DB):
    """Out-of-sample predictions vs actuals from the active model's validation folds."""
    mv = fc_svc.active_model(db)
    if mv is None or not mv.artifact_path:
        raise HTTPException(409, "no active model")
    hold = load_holdout(fc_svc.resolve_artifact(mv.artifact_path))
    if hold is None:
        raise HTTPException(404, "this model version has no stored holdout predictions")
    items, stores = fc_svc.id_maps(db)
    p2i = {p: i for i, p in items.items()}
    w2s = {w: s for s, w in stores.items()}
    mask = np.ones(len(hold["store_ids"]), bool)
    if product_id is not None:
        if product_id not in p2i:
            raise HTTPException(404, "this product is not linked to the forecasting dataset")
        mask &= hold["item_ids"] == p2i[product_id]
    if warehouse_id is not None:
        if warehouse_id not in w2s:
            raise HTTPException(404, "this location is not linked to the forecasting dataset")
        mask &= hold["store_ids"] == w2s[warehouse_id]
    folds = []
    for k, start in enumerate(hold["fold_starts"]):
        t = hold["truth"][k][mask].sum(axis=0)
        p = hold["pred"][k][mask].sum(axis=0)
        dates = pd.date_range(str(start), periods=len(t))
        folds.append({"start": str(start), "end": dates[-1].date().isoformat(),
                      "metrics": eng_svc.json_metrics(t, p),
                      "points": [{"date": d.date().isoformat(), "actual": int(a), "predicted": round(float(b), 2)}
                                 for d, a, b in zip(dates, t, p)]})
    return {"model_version": mv.version, "series": int(mask.sum()), "folds": folds,
            "note": "Each fold's model was trained only on days before the fold start, so these are "
                    "genuine out-of-sample forecasts."}


@router.get("/runs")
def list_runs(limit: int = Query(20, ge=1, le=200), db: Session = DB):
    runs = db.scalars(select(ForecastRun).order_by(ForecastRun.id.desc()).limit(limit)).all()
    return [_run_out(r) for r in runs]


@router.post("/generate", status_code=201)
def generate(db: Session = DB):
    try:
        run = fc_svc.generate_run(db)
    except ValueError as e:
        db.rollback()
        raise HTTPException(400, str(e))
    db.commit()
    from ..services import replenishment
    replenishment.sync_notifications(db, replenishment.compute(db))
    db.commit()
    return _run_out(run)


@router.get("/top")
def top_forecasts(horizon: int = Query(30, ge=1, le=90), limit: int = Query(10, ge=1, le=50), db: Session = DB):
    """Products ranked by forecast demand over the horizon, with change vs the previous period."""
    bdate = settings_svc.business_date(db)
    run, frame = fc_svc.current_frame(db)
    if run is None:
        return []
    f = frame[frame["step"] <= horizon].groupby("product_id")["yhat"].sum()
    prev = analytics.sales(db, start=bdate - timedelta(days=horizon), end=bdate - timedelta(days=1)) \
        .groupby("product_id")["units"].sum()
    names = dict(db.execute(select(Product.id, Product.name)).all())
    out = [{"product_id": int(pid), "name": names.get(pid), "forecast": round(float(v), 1),
            "previous": int(prev.get(pid, 0)),
            "change_pct": round((float(v) / prev.get(pid) - 1) * 100, 1) if prev.get(pid) else None}
           for pid, v in f.sort_values(ascending=False).items()]
    return out[:limit]


@router.get("/models/{version_id}/intervals")
def intervals(version_id: int, db: Session = DB):
    mv = get_or_404(db, ModelVersion, version_id, "Model version")
    return (mv.details or {}).get("intervals")
