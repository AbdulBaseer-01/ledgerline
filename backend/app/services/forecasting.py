"""Bridge between the database and the ML forecasting engine."""

from __future__ import annotations

import logging
import threading
import time
from pathlib import Path

import numpy as np
import pandas as pd
from forecasting import Forecaster, load_forecaster
from sqlalchemy import delete, insert, select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import Forecast, ForecastRun, Inventory, ModelStatus, ModelVersion, Product, Warehouse
from . import cube
from . import settings as settings_svc

log = logging.getLogger("ims.forecasting")
MAX_HORIZON = 90
FALLBACK_WINDOW = 28
KEEP_RUNS_WITH_ROWS = 3

_lock = threading.Lock()
_forecasters: dict[str, Forecaster] = {}
_run_frames: dict[int, pd.DataFrame] = {}


def resolve_artifact(path: str) -> Path:
    p = Path(path)
    return p if p.is_absolute() else get_settings().artifacts_dir / p


def active_model(db: Session) -> ModelVersion | None:
    return db.scalars(select(ModelVersion).where(ModelVersion.status == ModelStatus.active)
                      .order_by(ModelVersion.trained_at.desc())).first()


def get_forecaster(mv: ModelVersion) -> Forecaster:
    key = mv.artifact_path or ""
    with _lock:
        if key not in _forecasters:
            _forecasters[key] = load_forecaster(resolve_artifact(key))
        return _forecasters[key]


def id_maps(db: Session) -> tuple[dict[int, int], dict[int, int]]:
    """dataset item -> product id, dataset store -> warehouse id."""
    items = {i: p for p, i in db.execute(select(Product.id, Product.dataset_item_id)
                                         .where(Product.dataset_item_id.is_not(None))).all()}
    stores = {s: w for w, s in db.execute(select(Warehouse.id, Warehouse.dataset_store_id)
                                          .where(Warehouse.dataset_store_id.is_not(None))).all()}
    return items, stores


def model_history(db: Session) -> pd.DataFrame:
    """Daily history of every dataset-linked product/location as (date, store, item, sales)."""
    items, stores = id_maps(db)
    p2i = {p: i for i, p in items.items()}
    w2s = {w: s for s, w in stores.items()}
    df = cube.combined(db)
    df = df[df["product_id"].isin(p2i) & df["warehouse_id"].isin(w2s)]
    return pd.DataFrame({"date": df["date"], "store": df["warehouse_id"].map(w2s),
                         "item": df["product_id"].map(p2i), "sales": df["units"]})


def _fallback_rows(db: Session, covered: set[tuple[int, int]], origin, horizon: int) -> pd.DataFrame:
    """Recent-average forecast for stocked product/locations the model was not trained on."""
    pairs = [(p, w) for p, w in db.execute(select(Inventory.product_id, Inventory.warehouse_id)
                                           .join(Product).where(Product.is_active.is_(True))).all()
             if (p, w) not in covered]
    if not pairs:
        return pd.DataFrame()
    hist = cube.combined(db)
    start = pd.Timestamp(origin) - pd.Timedelta(days=FALLBACK_WINDOW)
    recent = hist[(hist["date"] >= start) & (hist["date"] < pd.Timestamp(origin))]
    by_pair = recent.groupby(["product_id", "warehouse_id"])["units"]
    sums, sq = by_pair.sum(), recent.assign(u2=recent["units"] ** 2).groupby(["product_id", "warehouse_id"])["u2"].sum()
    dates = pd.date_range(pd.Timestamp(origin), periods=horizon, freq="D")
    frames = []
    for p, w in pairs:
        s = float(sums.get((p, w), 0.0))
        mean = s / FALLBACK_WINDOW
        var = max(float(sq.get((p, w), 0.0)) / FALLBACK_WINDOW - mean ** 2, mean)  # at least Poisson
        sd = var ** 0.5
        frames.append(pd.DataFrame({
            "product_id": p, "warehouse_id": w, "forecast_date": dates, "step": np.arange(1, horizon + 1),
            "method": "recent_average", "yhat": mean,
            "lo80": max(mean - 1.2816 * sd, 0), "hi80": mean + 1.2816 * sd,
            "lo95": max(mean - 1.96 * sd, 0), "hi95": mean + 1.96 * sd,
        }))
    return pd.concat(frames, ignore_index=True)


def generate_run(db: Session, horizon: int = MAX_HORIZON) -> ForecastRun:
    """Forecast every stocked product/location from the business date and store the result."""
    t0 = time.time()
    origin = settings_svc.business_date(db)
    mv = active_model(db)
    run = ForecastRun(model_version_id=mv.id if mv else None, origin_date=origin, horizon_days=horizon,
                      status="running")
    db.add(run)
    db.flush()
    frames = []
    covered: set[tuple[int, int]] = set()
    if mv is not None:
        fc = get_forecaster(mv)
        items, stores = id_maps(db)
        out = fc.forecast(model_history(db), horizon, origin=pd.Timestamp(origin))
        out = out[out["item"].isin(items) & out["store"].isin(stores)]
        out = out.assign(product_id=out["item"].map(items), warehouse_id=out["store"].map(stores),
                         method="model").rename(columns={"date": "forecast_date"})
        covered = set(zip(out["product_id"], out["warehouse_id"]))
        frames.append(out[["product_id", "warehouse_id", "forecast_date", "step", "method",
                           "yhat", "lo80", "hi80", "lo95", "hi95"]])
    fb = _fallback_rows(db, covered, origin, horizon)
    if not fb.empty:
        frames.append(fb)
    all_rows = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
    if not all_rows.empty:
        all_rows["forecast_date"] = pd.to_datetime(all_rows["forecast_date"]).dt.date
        all_rows["run_id"] = run.id
        for c in ("yhat", "lo80", "hi80", "lo95", "hi95"):
            all_rows[c] = all_rows[c].astype(float).round(3)
        all_rows["product_id"] = all_rows["product_id"].astype(int)
        all_rows["warehouse_id"] = all_rows["warehouse_id"].astype(int)
        all_rows["step"] = all_rows["step"].astype(int)
        db.execute(insert(Forecast), all_rows.to_dict("records"))
    run.series_count = int(all_rows.groupby(["product_id", "warehouse_id"]).ngroups) if not all_rows.empty else 0
    run.status = "completed"
    run.duration_seconds = round(time.time() - t0, 2)
    # keep detailed rows only for the most recent runs; run metadata is kept forever
    old = db.scalars(select(ForecastRun.id).where(ForecastRun.status == "completed")
                     .order_by(ForecastRun.id.desc()).offset(KEEP_RUNS_WITH_ROWS)).all()
    if old:
        db.execute(delete(Forecast).where(Forecast.run_id.in_(old)))
    db.flush()
    log.info("forecast run %s: %s series from %s in %.1fs", run.id, run.series_count, origin, run.duration_seconds)
    return run


def latest_run(db: Session) -> ForecastRun | None:
    return db.scalars(select(ForecastRun).where(ForecastRun.status == "completed")
                      .order_by(ForecastRun.id.desc())).first()


def run_frame(db: Session, run: ForecastRun) -> pd.DataFrame:
    with _lock:
        if run.id in _run_frames:
            return _run_frames[run.id]
    rows = db.execute(select(Forecast.product_id, Forecast.warehouse_id, Forecast.forecast_date, Forecast.step,
                             Forecast.method, Forecast.yhat, Forecast.lo80, Forecast.hi80, Forecast.lo95,
                             Forecast.hi95).where(Forecast.run_id == run.id)).all()
    df = pd.DataFrame(rows, columns=["product_id", "warehouse_id", "date", "step", "method",
                                     "yhat", "lo80", "hi80", "lo95", "hi95"])
    df["date"] = pd.to_datetime(df["date"])
    with _lock:
        if len(_run_frames) > 4:
            _run_frames.clear()
        _run_frames[run.id] = df
    return df


def current_frame(db: Session) -> tuple[ForecastRun | None, pd.DataFrame]:
    run = latest_run(db)
    if run is None:
        return None, pd.DataFrame(columns=["product_id", "warehouse_id", "date", "step", "method",
                                           "yhat", "lo80", "hi80", "lo95", "hi95"])
    return run, run_frame(db, run)


def total_band(mv: ModelVersion | None, total: float, window: int) -> dict[str, float]:
    """Interval for a multi-day total using the model's window-level error quantiles."""
    if mv is None or not mv.details or "intervals" not in mv.details:
        return {}
    from forecasting.metrics import total_interval
    return total_interval(total, window, mv.details["intervals"])
