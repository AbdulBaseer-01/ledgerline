"""/api/intelligence: the views behind the Seasonal, Trend and Product intelligence pages.

Each view combines observed history from the database with the live forecast of
the matching engine of the deployed suite. Nothing here is precomputed or static.
"""

from datetime import timedelta

import numpy as np
import pandas as pd
from fastapi import APIRouter, HTTPException, Query
from forecasting.features import calendar_frame
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..deps import DB, CurrentUser, get_or_404
from ..models import Product, Warehouse
from ..services import analytics
from ..services import engines as eng_svc
from ..services import forecasting as fc_svc
from ..services import settings as settings_svc

router = APIRouter(prefix="/intelligence", tags=["intelligence"], dependencies=[CurrentUser])
WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def _suite(db):
    try:
        return eng_svc.suite_forecast(db)
    except LookupError as e:
        raise HTTPException(409, str(e))


def _mask(db, sf, product_id, warehouse_id):
    try:
        return eng_svc.select_series(db, sf, product_id, warehouse_id)
    except KeyError as e:
        raise HTTPException(404, e.args[0])


def _pct(a, b):
    return round((a / b - 1) * 100, 1) if b else None


def _filters(db, product_id, warehouse_id):
    if product_id is not None:
        get_or_404(db, Product, product_id, "Product")
    if warehouse_id is not None:
        get_or_404(db, Warehouse, warehouse_id, "Warehouse")


def _daily(df: pd.DataFrame, start, end) -> pd.Series:
    return df.groupby("date")["units"].sum().reindex(pd.date_range(start, end), fill_value=0).astype(float)


def _model_block(sf, engine):
    return {**eng_svc.model_info(sf.versions[engine]), "suite": sf.suite, **eng_svc.history_info(sf)}


# ---------------------------------------------------------------------------------------------
@router.get("/seasonal")
def seasonal(product_id: int | None = None, warehouse_id: int | None = None, db: Session = DB):
    """Seasonal patterns from history and the seasonal engine's forecast against last year."""
    _filters(db, product_id, warehouse_id)
    sf = _suite(db)
    bdate = pd.Timestamp(settings_svc.business_date(db))
    start = bdate - pd.Timedelta(days=730)
    hist = analytics.sales(db, start=start.date(), end=(bdate - pd.Timedelta(days=1)).date(),
                           product_id=product_id, warehouse_id=warehouse_id)
    daily = _daily(hist, start, bdate - pd.Timedelta(days=1))
    mean = daily.mean() or 1.0
    weekday = [{"day": WEEKDAYS[d], "index": round(float(daily[daily.index.day_of_week == d].mean() / mean), 3)}
               for d in range(7)]
    # month index: each year normalised by its own mean so growth does not look like seasonality
    years = [y for y in daily.index.year.unique() if (daily.index.year == y).sum() >= 365]
    idx = []
    for y in years:
        dy = daily[daily.index.year == y]
        idx.append((dy.groupby(dy.index.month).mean() / (dy.mean() or 1)).reindex(range(1, 13)).to_numpy())
    month_idx = np.nanmean(idx, axis=0) if idx else np.full(12, np.nan)
    months = [{"month": MONTHS[m], "index": None if np.isnan(month_idx[m]) else round(float(month_idx[m]), 3)}
              for m in range(12)]
    cal = calendar_frame(daily.index)
    hol = cal["is_holiday"].to_numpy() > 0
    holiday = {"holiday_days": int(hol.sum()),
               "holiday_index": round(float(daily[hol].mean() / mean), 3) if hol.any() else None,
               "note": "US federal holidays are used as the calendar (the dataset's country is not published)."}

    mask = _mask(db, sf, product_id, warehouse_id)
    pred = sf.preds["seasonal"][mask].sum(axis=0)
    fdates = sf.dates
    ly = _daily(analytics.sales(db, start=(fdates[0] - pd.Timedelta(days=364)).date(),
                                end=(fdates[-1] - pd.Timedelta(days=364)).date(),
                                product_id=product_id, warehouse_id=warehouse_id),
                fdates[0] - pd.Timedelta(days=364), fdates[-1] - pd.Timedelta(days=364))
    recent = daily[-90:]
    series = ([{"date": d.date().isoformat(), "actual": int(v)} for d, v in recent.items()]
              + [{"date": d.date().isoformat(), "forecast": round(float(p), 1), "last_year": int(ly.iloc[i])}
                 for i, (d, p) in enumerate(zip(fdates, pred))])
    outlook = []
    fm = pd.Series(pred, index=fdates).groupby(fdates.to_period("M"))
    for per, vals in fm:
        days = len(vals)
        same = daily[daily.index.to_period("M") == per - 12]   # the same calendar month last year
        ly_units = float(same.sum()) * days / max(len(same), 1) if len(same) else None
        outlook.append({"month": str(per), "days": days, "forecast": round(float(vals.sum()), 1),
                        "last_year": None if ly_units is None else round(ly_units, 1),
                        "change_vs_last_year_pct": _pct(float(vals.sum()), ly_units) if ly_units else None})

    # per product: next 30/90 days vs the same days last year and vs the last 30 days
    per = eng_svc.per_product(db, sf, "seasonal", warehouse_id, windows=(30, 90))
    hist_all = analytics.sales(db, start=(bdate - pd.Timedelta(days=455)).date(),
                               end=(bdate - pd.Timedelta(days=1)).date(), warehouse_id=warehouse_id)
    names = analytics.product_frame(db).set_index("product_id")
    rows = []
    for _, r in per.iterrows():
        h = hist_all[hist_all["product_id"] == r.product_id]
        d = _daily(h, bdate - pd.Timedelta(days=455), bdate - pd.Timedelta(days=1))
        ly30 = float(d[(d.index >= bdate - pd.Timedelta(days=364)) & (d.index < bdate - pd.Timedelta(days=334))].sum())
        ly90 = float(d[(d.index >= bdate - pd.Timedelta(days=364)) & (d.index < bdate - pd.Timedelta(days=274))].sum())
        last30 = float(d[-30:].sum())
        dm = d[-365:]
        mi = dm.groupby(dm.index.month).mean() / (dm.mean() or 1)
        rows.append({"product_id": int(r.product_id), "name": names.loc[r.product_id, "name"],
                     "category": names.loc[r.product_id, "category"],
                     "forecast_30": round(float(r.f30), 1), "forecast_90": round(float(r.f90), 1),
                     "last_year_30": ly30, "last_year_90": ly90, "last_30": last30,
                     "change_vs_last_year_pct": _pct(float(r.f90), ly90),
                     "change_vs_last_30_pct": _pct(float(r.f30), last30),
                     "peak_month": MONTHS[int(mi.idxmax()) - 1] if len(mi) else None,
                     "low_month": MONTHS[int(mi.idxmin()) - 1] if len(mi) else None,
                     "seasonality_strength": round(float(mi.max() / mi.min()), 2) if len(mi) and mi.min() > 0 else None})
    rows.sort(key=lambda x: -(x["change_vs_last_30_pct"] or 0))
    return {"business_date": bdate.date(), "model": _model_block(sf, "seasonal"), "weekday": weekday,
            "months": months, "holiday": holiday, "series": series, "outlook": outlook, "products": rows,
            "history_window": {"start": start.date(), "end": (bdate - pd.Timedelta(days=1)).date(),
                               "full_years": [int(y) for y in years]}}


# ---------------------------------------------------------------------------------------------
@router.get("/trend")
def trend(product_id: int | None = None, warehouse_id: int | None = None,
          threshold: float = Query(5.0, ge=0.5, le=50), db: Session = DB):
    """Growth and decline: history vs a year earlier and the trend engine's forecast vs the same days last year."""
    _filters(db, product_id, warehouse_id)
    sf = _suite(db)
    bdate = pd.Timestamp(settings_svc.business_date(db))
    start = bdate - pd.Timedelta(days=728)
    hist = analytics.sales(db, start=start.date(), end=(bdate - pd.Timedelta(days=1)).date(),
                           warehouse_id=warehouse_id)
    per = eng_svc.per_product(db, sf, "trend", warehouse_id, windows=(30, 90))
    names = analytics.product_frame(db).set_index("product_id")
    rows = []
    for _, r in per.iterrows():
        d = _daily(hist[hist["product_id"] == r.product_id], start, bdate - pd.Timedelta(days=1))
        last91, ly91 = float(d[-91:].sum()), float(d[-91 - 364:-364].sum())
        last28, prev28 = float(d[-28:].sum()), float(d[-56:-28].sum())
        f_ly90 = float(d[-364:-364 + 90].sum())   # the 90 days that follow the same date last year
        w = d[-364:].resample("W").sum().to_numpy()[1:-1]
        slope = float(np.polyfit(np.arange(len(w)), w, 1)[0]) if len(w) > 4 else 0.0
        change = _pct(float(r.f90), f_ly90)
        cls = ("growing" if change is not None and change >= threshold else
               "declining" if change is not None and change <= -threshold else "stable")
        rows.append({"product_id": int(r.product_id), "name": names.loc[r.product_id, "name"],
                     "category": names.loc[r.product_id, "category"],
                     "last_28": last28, "previous_28": prev28, "momentum_28_pct": _pct(last28, prev28),
                     "last_91": last91, "same_91_last_year": ly91, "yoy_91_pct": _pct(last91, ly91),
                     "weekly_slope_units": round(slope, 2),
                     "forecast_90": round(float(r.f90), 1), "same_90_last_year": f_ly90,
                     "forecast_vs_last_year_pct": change, "trend": cls})
    rows.sort(key=lambda x: -(x["forecast_vs_last_year_pct"] or 0))
    counts = {c: sum(1 for x in rows if x["trend"] == c) for c in ("growing", "stable", "declining")}

    mask = _mask(db, sf, product_id, warehouse_id)
    sel = hist if product_id is None else hist[hist["product_id"] == product_id]
    d = _daily(sel, start, bdate - pd.Timedelta(days=1))
    wk = d.resample("W-SUN").sum()
    full = d.resample("W-SUN").count() == 7
    wk = wk[full]
    roll = wk.rolling(13, min_periods=13).mean()
    pred = pd.Series(sf.preds["trend"][mask].sum(axis=0), index=sf.dates).resample("W-SUN")
    fw = pred.sum()[pred.count() == 7]
    weekly = ([{"week": k.date().isoformat(), "actual": int(v),
                "rolling_13w": None if np.isnan(roll[k]) else round(float(roll[k]), 1)} for k, v in wk.items()]
              + [{"week": k.date().isoformat(), "forecast": round(float(v), 1)} for k, v in fw.items()])
    yearly = d.groupby(d.index.year).agg(["sum", "count"])
    years = [{"year": int(y), "units": int(r["sum"]), "days": int(r["count"]),
              "avg_daily": round(float(r["sum"] / r["count"]), 2)} for y, r in yearly.iterrows()]
    return {"business_date": bdate.date(), "model": _model_block(sf, "trend"), "threshold_pct": threshold,
            "counts": counts, "products": rows, "weekly": weekly, "years": years,
            "note": "Trend compares like-for-like periods (vs the same days last year) so seasonal swings are not "
                    "mistaken for growth or decline. Partial weeks are left out of the weekly chart."}


# ---------------------------------------------------------------------------------------------
@router.get("/product")
def product(product_id: int | None = None, warehouse_id: int | None = None,
            horizon: int = 30, db: Session = DB):
    """Product-wise predictions and rankings from the product engine, with location breakdown."""
    if horizon not in (7, 14, 30, 60, 90):
        raise HTTPException(422, "horizon must be one of 7, 14, 30, 60, 90")
    _filters(db, product_id, warehouse_id)
    sf = _suite(db)
    bdate = pd.Timestamp(settings_svc.business_date(db))
    per = eng_svc.per_product(db, sf, "product", warehouse_id, windows=sorted({7, 30, 90, horizon}))
    hist = analytics.sales(db, start=(bdate - pd.Timedelta(days=91)).date(), end=(bdate - pd.Timedelta(days=1)).date(),
                           warehouse_id=warehouse_id)
    pf = analytics.product_frame(db).set_index("product_id")
    total = float(per[f"f{horizon}"].sum()) or 1.0
    rows = []
    for _, r in per.iterrows():
        d = _daily(hist[hist["product_id"] == r.product_id], bdate - pd.Timedelta(days=91), bdate - pd.Timedelta(days=1))
        recent = float(d[-horizon:].sum()) if horizon <= 91 else None
        f = float(r[f"f{horizon}"])
        price = float(pf.loc[r.product_id, "price"])
        rows.append({"product_id": int(r.product_id), "name": pf.loc[r.product_id, "name"],
                     "sku": pf.loc[r.product_id, "sku"], "category": pf.loc[r.product_id, "category"],
                     "forecast_7": round(float(r.f7), 1), "forecast_30": round(float(r.f30), 1),
                     "forecast_90": round(float(r.f90), 1), "forecast": round(f, 1),
                     "forecast_revenue": round(f * price, 2), "share_pct": round(100 * f / total, 2),
                     "recent": recent, "change_vs_recent_pct": _pct(f, recent) if recent else None,
                     "volatility_cv": round(float(d.std() / d.mean()), 3) if d.mean() > 0 else None,
                     "zero_days_pct": round(100 * float((d == 0).mean()), 1)})
    rows.sort(key=lambda x: -x["forecast"])
    for i, x in enumerate(rows, start=1):
        x["rank"] = i
    locations = None
    if product_id is not None:
        items, stores = fc_svc.id_maps(db)
        p2i = {p: i for i, p in items.items()}
        if product_id not in p2i:
            raise HTTPException(404, "this product is not part of the dataset the engines were trained on")
        m = sf.item_ids == p2i[product_id]
        wh = dict(db.execute(select(Warehouse.id, Warehouse.name)).all())
        ph = analytics.sales(db, start=(bdate - pd.Timedelta(days=30)).date(), end=(bdate - pd.Timedelta(days=1)).date(),
                             product_id=product_id).groupby("warehouse_id")["units"].sum()
        preds = sf.preds["product"][m]
        tot = float(preds[:, :horizon].sum()) or 1.0
        locations = sorted([{"warehouse_id": stores.get(int(s)), "name": wh.get(stores.get(int(s))),
                             "forecast": round(float(p[:horizon].sum()), 1),
                             "share_pct": round(100 * float(p[:horizon].sum()) / tot, 1),
                             "last_30": int(ph.get(stores.get(int(s)), 0))}
                            for s, p in zip(sf.store_ids[m], preds)], key=lambda x: -x["forecast"])
    return {"business_date": bdate.date(), "horizon": horizon, "model": _model_block(sf, "product"),
            "products": rows, "locations": locations, "total_forecast": round(total, 1)}
