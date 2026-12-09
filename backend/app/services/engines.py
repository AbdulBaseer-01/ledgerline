"""Live forecasts from each engine of a four-engine suite.

The production forecast run (forecasting.generate_run) stores the output of the
one active model, and replenishment reads only that. This module additionally
runs every engine of a suite on the current history so the engines can be
compared side by side. The Super Model forecast is computed here by combining the
three engine forecasts with the Super Model's own fitted meta-learner, which is
exactly what the Super Model artifact does when it is the production model.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass

import numpy as np
import pandas as pd
from forecasting import metrics as M
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import ModelStatus, ModelVersion
from . import forecasting as fc_svc
from . import settings as settings_svc

ENGINES = ("seasonal", "trend", "product", "super")
HORIZON = 90
_lock = threading.Lock()
_cache: dict[tuple, "SuiteForecast"] = {}


@dataclass
class SuiteForecast:
    suite: str
    origin: pd.Timestamp
    dates: pd.DatetimeIndex                 # forecast days
    store_ids: np.ndarray
    item_ids: np.ndarray
    preds: dict[str, np.ndarray]            # engine -> (n_series, 90)
    versions: dict[str, ModelVersion]
    seconds: float
    last_sale: pd.Timestamp | None = None   # last day with any recorded sales before the origin


STALE_DAYS = 7


def history_status(origin: pd.Timestamp, last_sale: pd.Timestamp | None) -> dict:
    """How fresh the history behind a forecast from `origin` is. A long gap means any model extrapolates
    from empty days, whichever model is in production."""
    gap = None if last_sale is None else int((origin - last_sale).days) - 1
    warn = None
    if gap is None:
        warn = "No sales are recorded before the business date, so these forecasts have no history to learn from."
    elif gap > STALE_DAYS:
        warn = (f"The last recorded sale is {last_sale.date()}, {gap} days before the business date. Days "
                f"without records count as zero demand, so the forecasts are not meaningful. Move the business "
                f"date back to the end of the sales history in Settings, or record recent sales.")
    return {"last_sale_date": None if last_sale is None else last_sale.date(), "history_gap_days": gap,
            "history_warning": warn}


def history_info(sf: SuiteForecast) -> dict:
    return history_status(sf.origin, sf.last_sale)


def db_history_info(db: Session) -> dict:
    """history_status for the production forecast: the last day with sales of a dataset-linked product
    before the business date."""
    origin = pd.Timestamp(settings_svc.business_date(db))
    h = fc_svc.model_history(db)
    h = h[(h["date"] < origin) & (h["sales"] > 0)]
    return history_status(origin, pd.Timestamp(h["date"].max()) if len(h) else None)


def deployable_suites(db: Session) -> list[str]:
    rows = db.execute(select(ModelVersion.suite, ModelVersion.trained_at)
                      .where(ModelVersion.engine == "super", ModelVersion.suite.is_not(None),
                             ModelVersion.benchmark.in_(("public", "business")),
                             ModelVersion.status != ModelStatus.failed)
                      .order_by(ModelVersion.trained_at.desc())).all()
    return [r[0] for r in rows]


def deployed_suite(db: Session) -> str | None:
    """The suite of the active model if it is an engine, otherwise the newest deployable suite."""
    active = fc_svc.active_model(db)
    if active is not None and active.suite:
        return active.suite
    suites = deployable_suites(db)
    return suites[0] if suites else None


def suite_versions(db: Session, suite: str) -> dict[str, ModelVersion]:
    rows = db.scalars(select(ModelVersion).where(ModelVersion.suite == suite)).all()
    return {r.engine: r for r in rows}


def suite_forecast(db: Session, suite: str | None = None) -> SuiteForecast:
    suite = suite or deployed_suite(db)
    if suite is None:
        raise LookupError("no four-engine suite trained on public or business data is registered")
    versions = suite_versions(db, suite)
    if "super" not in versions:
        raise LookupError(f"suite {suite} is incomplete")
    if versions["super"].benchmark not in ("public", "business"):
        raise LookupError("synthetic benchmark suites do not cover the application's products")
    origin = pd.Timestamp(settings_svc.business_date(db))
    history = fc_svc.model_history(db)
    sig = (suite, origin, len(history), float(history["sales"].sum()) if len(history) else 0.0)
    with _lock:
        if sig in _cache:
            return _cache[sig]
    t0 = time.time()
    sup = fc_svc.get_forecaster(versions["super"])  # loads the three engines it references
    Y, dates = sup.prepare(history, origin)
    preds = sup.model.specialist_forecasts(Y, dates, HORIZON)
    preds["super"] = sup.model.combine(preds)
    nz = np.flatnonzero(Y.sum(axis=0) > 0)
    out = SuiteForecast(suite, origin, pd.date_range(origin, periods=HORIZON, freq="D"), sup.store_ids,
                        sup.item_ids, preds, versions, round(time.time() - t0, 2),
                        dates[nz[-1]] if len(nz) else None)
    with _lock:
        if len(_cache) > 3:
            _cache.clear()
        _cache[sig] = out
    return out


def select_series(db: Session, sf: SuiteForecast, product_id: int | None, warehouse_id: int | None) -> np.ndarray:
    """Boolean mask over the suite's series for an app product and/or location."""
    items, stores = fc_svc.id_maps(db)
    p2i = {p: i for i, p in items.items()}
    w2s = {w: s for s, w in stores.items()}
    mask = np.ones(len(sf.store_ids), bool)
    if product_id is not None:
        if product_id not in p2i:
            raise KeyError("this product is not part of the dataset the engines were trained on; production "
                           "forecasts use its recent average instead")
        mask &= sf.item_ids == p2i[product_id]
    if warehouse_id is not None:
        if warehouse_id not in w2s:
            raise KeyError("this location is not part of the dataset the engines were trained on")
        mask &= sf.store_ids == w2s[warehouse_id]
    return mask


def series_payload(sf: SuiteForecast, engine: str, mask: np.ndarray, horizon: int) -> dict:
    """Daily totals for the selected series with empirical intervals, plus model provenance."""
    mv = sf.versions[engine]
    pred = sf.preds[engine][mask][:, :horizon]
    intervals = (mv.details or {}).get("intervals")
    total = pred.sum(axis=0)
    points = []
    if intervals:
        bands = M.apply_daily_intervals(pred, intervals)
        sums = {k: v.sum(axis=0) for k, v in bands.items()}
    for i, d in enumerate(sf.dates[:horizon]):
        p = {"date": d.date().isoformat(), "step": i + 1, "predicted_units": round(float(total[i]), 2)}
        if intervals:
            p.update({k: round(float(sums[k][i]), 2) for k in ("lo80", "hi80", "lo95", "hi95")})
        points.append(p)
    totals = []
    for w in (7, 14, 30, 60, 90):
        if w > horizon:
            break
        t = float(pred[:, :w].sum())
        band = M.total_interval(t, w, intervals) if intervals and mask.sum() == 1 else {}
        totals.append({"days": w, "units": round(t, 1), **{k: round(v, 1) for k, v in band.items()}})
    return {"engine": engine, "points": points, "totals": totals, "model": {**model_info(mv), **history_info(sf)},
            "interval_note": ("Empirical bands from this engine's out-of-fold errors."
                              if mask.sum() == 1 else
                              "Daily bands are summed across series (assumes errors move together, so they are wide).")}


def json_metrics(y, p) -> dict:
    """all_metrics for an API response. WAPE and bias are undefined (NaN) when actual demand is zero, e.g. one
    product at one location over a window without sales; JSON has no NaN, so they are sent as null."""
    return {k: (v if np.isfinite(v) else None) for k, v in M.all_metrics(y, p).items()}


def model_info(mv: ModelVersion) -> dict:
    d = mv.details or {}
    return {"id": mv.id, "version": mv.version, "name": mv.name, "engine": mv.engine, "suite": mv.suite,
            "algorithm": mv.algorithm, "candidate": mv.candidate, "status": mv.status.value,
            "benchmark": mv.benchmark, "dataset": mv.dataset_name, "trained_at": mv.trained_at,
            "training_version": mv.suite or mv.version, "horizon_days": d.get("horizon_days", HORIZON),
            "supported_horizons": d.get("supported_horizons", [7, 14, 30, 60, 90]),
            "data_source": f"{mv.dataset_name} ({mv.benchmark})",
            "test_wape": (d.get("test_metrics") or {}).get("wape")}


def per_product(db: Session, sf: SuiteForecast, engine: str, warehouse_id: int | None, windows=(7, 30, 90)) -> pd.DataFrame:
    """Forecast totals per app product for an engine (optionally at one location)."""
    items, stores = fc_svc.id_maps(db)
    mask = np.ones(len(sf.store_ids), bool)
    if warehouse_id is not None:
        w2s = {w: s for s, w in stores.items()}
        if warehouse_id not in w2s:
            raise KeyError("this location is not part of the dataset the engines were trained on")
        mask &= sf.store_ids == w2s[warehouse_id]
    pred = sf.preds[engine][mask]
    item_ids = sf.item_ids[mask]
    rows = {}
    for w in windows:
        rows[f"f{w}"] = pd.Series(pred[:, :w].sum(axis=1)).groupby(item_ids).sum()
    df = pd.DataFrame(rows)
    df["product_id"] = df.index.map(items)
    return df.dropna(subset=["product_id"]).astype({"product_id": int}).reset_index(drop=True)
