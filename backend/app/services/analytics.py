"""Sales analytics computed from the daily sales history in the database."""

from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Category, Product
from . import cube
from . import settings as settings_svc


def product_frame(db: Session) -> pd.DataFrame:
    rows = db.execute(select(Product.id, Product.sku, Product.name, Product.selling_price, Product.purchase_price,
                             Category.name, Product.is_active).outerjoin(Category)).all()
    return pd.DataFrame(rows, columns=["product_id", "sku", "name", "price", "cost", "category", "is_active"]) \
        .astype({"price": float, "cost": float}).fillna({"category": "Uncategorised"})


def sales(db: Session, start: date | None = None, end: date | None = None,
          product_id: int | None = None, warehouse_id: int | None = None) -> pd.DataFrame:
    """Daily rows with revenue, restricted to [start, end] and to days before the business date."""
    df = cube.combined(db)  # sorted by date
    bdate = settings_svc.business_date(db)
    last = pd.Timestamp(bdate)
    if end is not None:
        last = min(last, pd.Timestamp(end))
    dates = df["date"].to_numpy()
    lo = int(dates.searchsorted(np.datetime64(pd.Timestamp(start)), side="left")) if start else 0
    hi = int(dates.searchsorted(np.datetime64(last), side="right"))
    df = df.iloc[lo:hi]
    mask = np.ones(len(df), dtype=bool)
    if product_id is not None:
        mask &= df["product_id"] == product_id
    if warehouse_id is not None:
        mask &= df["warehouse_id"] == warehouse_id
    out = df[mask]
    prods = product_frame(db).set_index("product_id")
    out = out.assign(revenue=out["units"] * out["product_id"].map(prods["price"]).fillna(0.0),
                     category=out["product_id"].map(prods["category"]).fillna("Uncategorised"))
    return out


def default_range(db: Session, days: int = 365) -> tuple[date, date]:
    bdate = settings_svc.business_date(db)
    return bdate - timedelta(days=days), bdate - timedelta(days=1)


def monthly(df: pd.DataFrame) -> list[dict]:
    if df.empty:
        return []
    m = df.groupby(df["date"].dt.to_period("M")).agg(units=("units", "sum"), revenue=("revenue", "sum"))
    return [{"month": str(k), "units": int(r.units), "revenue": round(float(r.revenue), 2)} for k, r in m.iterrows()]


def weekly(df: pd.DataFrame) -> list[dict]:
    if df.empty:
        return []
    w = df.groupby(df["date"].dt.to_period("W-SUN").dt.start_time)["units"].sum()
    return [{"week": k.date().isoformat(), "units": int(v)} for k, v in w.items()]


def by_category(df: pd.DataFrame) -> list[dict]:
    if df.empty:
        return []
    c = df.groupby("category").agg(units=("units", "sum"), revenue=("revenue", "sum")).sort_values("revenue", ascending=False)
    total = c["revenue"].sum() or 1
    return [{"category": k, "units": int(r.units), "revenue": round(float(r.revenue), 2),
             "share": round(100 * float(r.revenue) / total, 1)} for k, r in c.iterrows()]


def weekday_profile(df: pd.DataFrame) -> list[dict]:
    names = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    if df.empty:
        return [{"weekday": n, "index": 0.0, "avg_units": 0.0} for n in names]
    daily = df.groupby("date")["units"].sum()
    by = daily.groupby(daily.index.day_of_week).mean()
    mean = daily.mean() or 1
    return [{"weekday": names[i], "avg_units": round(float(by.get(i, 0)), 1),
             "index": round(float(by.get(i, 0)) / mean, 3)} for i in range(7)]


def month_of_year_profile(df: pd.DataFrame) -> list[dict]:
    """Seasonal index per calendar month, each year normalised by its own mean (removes growth)."""
    names = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    if df.empty:
        return []
    daily = df.groupby("date")["units"].sum()
    frame = daily.to_frame("u")
    frame["y"], frame["m"] = frame.index.year, frame.index.month
    full = [y for y, n in frame.groupby("y").size().items() if n >= 360]
    if not full:
        return []
    f = frame[frame["y"].isin(full)]
    idx = f.groupby(["y", "m"])["u"].mean() / f.groupby("y")["u"].mean()
    avg = idx.groupby(level="m").mean()
    return [{"month": names[m - 1], "index": round(float(avg.get(m, np.nan)), 3)} for m in range(1, 13)]


def product_stats(db: Session, window_days: int = 90) -> pd.DataFrame:
    """Per-product velocity, growth, volatility, seasonality and ABC class (all locations combined)."""
    bdate = pd.Timestamp(settings_svc.business_date(db))
    df = cube.combined(db)
    df = df[df["date"] < bdate]
    prods = product_frame(db)
    prods = prods[prods["is_active"]]
    if df.empty:
        return prods.assign(units_window=0, revenue_window=0.0, avg_daily=0.0, growth_30=np.nan, yoy=np.nan,
                            cv=np.nan, seasonal_amplitude=np.nan, peak_month=None, spikes_365=0,
                            abc="C", velocity="slow", rank=0)
    daily = df.groupby(["product_id", "date"])["units"].sum().unstack(fill_value=0)
    daily = daily.reindex(columns=pd.date_range(daily.columns.min(), bdate - pd.Timedelta(days=1)), fill_value=0)
    def win(a, b):  # mean daily units over [bdate-a, bdate-b)
        cols = daily.columns[(daily.columns >= bdate - pd.Timedelta(days=a)) & (daily.columns < bdate - pd.Timedelta(days=b))]
        return daily[cols].mean(axis=1) if len(cols) else pd.Series(np.nan, index=daily.index)
    recent, prev30 = win(30, 0), win(60, 30)
    prev90avg = win(120, 30)
    w, wly = win(window_days, 0), win(365 + window_days, 365)
    last = daily[daily.columns[-window_days:]]
    stats = pd.DataFrame({
        "units_window": last.sum(axis=1), "avg_daily": w,
        "avg_daily_30": recent, "growth_30": (recent / prev30 - 1) * 100,
        "vs_prior_quarter": (recent / prev90avg - 1) * 100,
        "yoy": (w / wly - 1) * 100,
        "cv": last.std(axis=1) / last.mean(axis=1).replace(0, np.nan),
    })
    # seasonality: monthly index over full years
    month_tot = daily.T.groupby([daily.columns.year, daily.columns.month]).mean().T
    years = sorted({y for y, _ in month_tot.columns if sum(1 for yy, _ in month_tot.columns if yy == y) == 12})
    if years:
        idx = []
        for y in years:
            block = month_tot.loc[:, [(y, m) for m in range(1, 13)]]
            idx.append(block.div(block.mean(axis=1).replace(0, np.nan), axis=0).to_numpy())
        mi = np.nanmean(np.stack(idx), axis=0)
        stats["seasonal_amplitude"] = (np.nanmax(mi, axis=1) - np.nanmin(mi, axis=1))
        stats["peak_month"] = np.nanargmax(np.nan_to_num(mi, nan=-1), axis=1) + 1
        stats["low_month"] = np.nanargmin(np.nan_to_num(mi, nan=99), axis=1) + 1
    else:
        stats["seasonal_amplitude"], stats["peak_month"], stats["low_month"] = np.nan, np.nan, np.nan
    # spikes: days > rolling 28-day mean + 3 sd within the last year
    yr = daily[daily.columns[-393:]]
    rm = yr.T.rolling(28).mean().shift(1).T
    rs = yr.T.rolling(28).std().shift(1).T
    spikes = (yr > rm + 3 * rs).iloc[:, -365:]
    stats["spikes_365"] = spikes.sum(axis=1)
    out = prods.merge(stats, left_on="product_id", right_index=True, how="left")
    out["revenue_window"] = out["units_window"].fillna(0) * out["price"]
    out = out.sort_values("revenue_window", ascending=False)
    cum = out["revenue_window"].cumsum() / (out["revenue_window"].sum() or 1)
    out["abc"] = np.where(cum <= 0.8, "A", np.where(cum <= 0.95, "B", "C"))
    out["rank"] = np.arange(1, len(out) + 1)
    q = out["avg_daily"].rank(pct=True)
    out["velocity"] = np.where(out["avg_daily"].fillna(0) <= 0, "no sales",
                               np.where(q >= 0.75, "fast", np.where(q <= 0.25, "slow", "medium")))
    amp = out["seasonal_amplitude"]
    out["seasonal"] = amp >= amp.quantile(0.75) if amp.notna().any() else False
    return out.reset_index(drop=True)


def records(df: pd.DataFrame) -> list[dict]:
    """JSON-safe rows (NaN -> None, numpy -> python)."""
    clean = df.replace([np.inf, -np.inf], np.nan).astype(object).where(df.notna(), None)
    return [{k: (v.item() if hasattr(v, "item") else v) for k, v in r.items()} for r in clean.to_dict("records")]
