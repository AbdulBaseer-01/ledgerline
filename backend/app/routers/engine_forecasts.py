"""/api/forecast: forecasts from the production model and from each engine of the four-engine suite.

The older /api/forecasts/* routes (production run series, backtest, runs, top) are unchanged.
"""

from datetime import timedelta

import numpy as np
import pandas as pd
from fastapi import APIRouter, HTTPException, Query
from sqlalchemy.orm import Session

from ..deps import DB, CurrentUser, get_or_404
from ..models import Product, Warehouse
from ..services import analytics
from ..services import engines as eng_svc
from ..services import forecasting as fc_svc
from ..services import registry
from ..services import settings as settings_svc

router = APIRouter(prefix="/forecast", tags=["four-engine forecasting"], dependencies=[CurrentUser])
HORIZONS = (7, 14, 30, 60, 90)
LABELS = {"baseline": "Original model", "seasonal": "Seasonal engine", "trend": "Trend engine",
          "product": "Product engine", "super": "Super Model"}


def _check(db, product_id, warehouse_id, horizon):
    if horizon not in HORIZONS:
        raise HTTPException(422, f"horizon must be one of {list(HORIZONS)}")
    if product_id is not None:
        get_or_404(db, Product, product_id, "Product")
    if warehouse_id is not None:
        get_or_404(db, Warehouse, warehouse_id, "Warehouse")


def _suite(db, suite):
    try:
        return eng_svc.suite_forecast(db, suite)
    except LookupError as e:
        raise HTTPException(409, str(e))


def _mask(db, sf, product_id, warehouse_id):
    try:
        return eng_svc.select_series(db, sf, product_id, warehouse_id)
    except KeyError as e:
        raise HTTPException(404, e.args[0])


def _history(db, product_id, warehouse_id, days: int):
    bdate = settings_svc.business_date(db)
    hist = analytics.sales(db, start=bdate - timedelta(days=days), end=bdate - timedelta(days=1),
                           product_id=product_id, warehouse_id=warehouse_id)
    daily = hist.groupby("date")["units"].sum().reindex(
        pd.date_range(bdate - timedelta(days=days), bdate - timedelta(days=1)), fill_value=0)
    return [{"date": d.date().isoformat(), "actual": int(v)} for d, v in daily.items()]


def production_payload(db: Session, product_id, warehouse_id, horizon) -> dict:
    run, frame = fc_svc.current_frame(db)
    if run is None:
        raise HTTPException(409, "no production forecast has been generated yet")
    f = frame
    if product_id is not None:
        f = f[f["product_id"] == product_id]
    if warehouse_id is not None:
        f = f[f["warehouse_id"] == warehouse_id]
    f = f[f["step"] <= horizon]
    agg = f.groupby("date")[["yhat", "lo80", "hi80", "lo95", "hi95"]].sum()
    points = [{"date": d.date().isoformat(), "step": i + 1, "predicted_units": round(float(r.yhat), 2),
               "lo80": round(float(r.lo80), 2), "hi80": round(float(r.hi80), 2), "lo95": round(float(r.lo95), 2),
               "hi95": round(float(r.hi95), 2)} for i, (d, r) in enumerate(agg.iterrows())]
    mv = run.model_version
    methods = sorted(f["method"].unique().tolist()) if len(f) else []
    totals = [{"days": w, "units": round(float(f[f["step"] <= w]["yhat"].sum()), 1)} for w in HORIZONS if w <= horizon]
    info = {**eng_svc.model_info(mv), **eng_svc.db_history_info(db)} if mv else None
    return {"engine": "production", "points": points, "totals": totals, "model": info, "methods": methods,
            "run": {"id": run.id, "origin_date": run.origin_date, "created_at": run.created_at},
            "interval_note": "Stored production forecast run; replenishment uses exactly these numbers."}


@router.get("")
def forecast(product_id: int | None = None, warehouse_id: int | None = None, horizon: int = 30,
             model: str = Query("production", pattern="^(production|seasonal|trend|product|super)$"),
             suite: str | None = None, db: Session = DB):
    """Daily forecast for a product and/or location from the production model (default) or one engine."""
    _check(db, product_id, warehouse_id, horizon)
    if model == "production":
        out = production_payload(db, product_id, warehouse_id, horizon)
    else:
        sf = _suite(db, suite)
        out = eng_svc.series_payload(sf, model, _mask(db, sf, product_id, warehouse_id), horizon)
    return {"business_date": settings_svc.business_date(db), "horizon": horizon, "product_id": product_id,
            "warehouse_id": warehouse_id, **out}


def _engine_route(engine: str):
    def handler(product_id: int | None = None, warehouse_id: int | None = None, horizon: int = 30,
                suite: str | None = None, db: Session = DB):
        _check(db, product_id, warehouse_id, horizon)
        sf = _suite(db, suite)
        out = eng_svc.series_payload(sf, engine, _mask(db, sf, product_id, warehouse_id), horizon)
        return {"business_date": settings_svc.business_date(db), "horizon": horizon, "product_id": product_id,
                "warehouse_id": warehouse_id, **out}
    handler.__name__ = f"forecast_{engine}"
    handler.__doc__ = f"Daily forecast from the {LABELS[engine]} of the deployed (or given) suite."
    return handler


for _e in ("seasonal", "trend", "product", "super"):
    router.add_api_route(f"/{_e}", _engine_route(_e), methods=["GET"], name=f"forecast_{_e}")


@router.get("/compare")
def compare(product_id: int | None = None, warehouse_id: int | None = None, horizon: int = 30,
            history_days: int = Query(120, ge=14, le=730), suite: str | None = None, db: Session = DB):
    """All four engines and the production forecast side by side, with recent actuals."""
    _check(db, product_id, warehouse_id, horizon)
    sf = _suite(db, suite)
    mask = _mask(db, sf, product_id, warehouse_id)
    engines = {e: eng_svc.series_payload(sf, e, mask, horizon) for e in eng_svc.ENGINES}
    prod = production_payload(db, product_id, warehouse_id, horizon)
    sup = sf.versions["super"].details or {}
    return {"business_date": settings_svc.business_date(db), "horizon": horizon, "suite": sf.suite,
            "series": int(mask.sum()), "compute_seconds": sf.seconds,
            "history": _history(db, product_id, warehouse_id, history_days),
            "engines": engines, "production": prod, "weights": sup.get("weights"),
            "meta_learner": sf.versions["super"].candidate}


@router.get("/backtest")
def backtest(product_id: int | None = None, warehouse_id: int | None = None, suite: str | None = None,
             role: str = Query("test", pattern="^(test|validation)$"), db: Session = DB):
    """Out-of-sample forecasts of every model vs actual demand on the suite's validation or test windows."""
    suite = suite or eng_svc.deployed_suite(db)
    if suite is None:
        raise HTTPException(409, "no four-engine suite is registered")
    meta = registry.read_suite(suite)
    path = registry.get_settings().artifacts_dir / suite / "stack_holdout.npz"
    if meta is None or not path.exists():
        raise HTTPException(404, "this suite has no stored out-of-sample forecasts")
    z = np.load(path, allow_pickle=False)
    mask = np.ones(len(z["store_ids"]), bool)
    if meta["benchmark"] in ("public", "business"):
        items, stores = fc_svc.id_maps(db)
        p2i = {p: i for i, p in items.items()}
        w2s = {w: s for s, w in stores.items()}
        if product_id is not None:
            if product_id not in p2i:
                raise HTTPException(404, "this product is not part of the suite's dataset")
            mask &= z["item_ids"] == p2i[product_id]
        if warehouse_id is not None:
            if warehouse_id not in w2s:
                raise HTTPException(404, "this location is not part of the suite's dataset")
            mask &= z["store_ids"] == w2s[warehouse_id]
    elif product_id is not None or warehouse_id is not None:
        raise HTTPException(400, "product and location filters apply to suites trained on the application's data")
    models = [m for m in ("baseline", "seasonal", "trend", "product", "super") if m in z.files]
    windows = []
    for k, (start, r) in enumerate(zip(z["origins"], z["roles"])):
        if r != role:
            continue
        truth = z["truth"][k][mask]
        dates = pd.date_range(str(start), periods=truth.shape[1])
        t = truth.sum(axis=0)
        per = {m: z[m][k][mask] for m in models}
        windows.append({
            "start": str(start), "end": dates[-1].date().isoformat(),
            "metrics": {m: eng_svc.json_metrics(truth, per[m]) for m in models},
            "points": [{"date": d.date().isoformat(), "actual": round(float(t[i]), 1),
                        **{m: round(float(per[m][:, i].sum()), 1) for m in models}} for i, d in enumerate(dates)],
        })
    pooled = {}
    sel = [k for k, r in enumerate(z["roles"]) if r == role]
    if sel:
        truth = np.concatenate([z["truth"][k][mask] for k in sel], axis=1)
        pooled = {m: eng_svc.json_metrics(truth, np.concatenate([z[m][k][mask] for k in sel], axis=1)) for m in models}
    return {"suite": suite, "benchmark": meta["benchmark"], "role": role, "series": int(mask.sum()),
            "models": models, "labels": {m: LABELS[m] for m in models}, "pooled": pooled, "windows": windows,
            "note": "Every model forecast these windows from an origin it was not trained past; the Super Model's "
                    "meta-learner was fitted on earlier origins only."}
