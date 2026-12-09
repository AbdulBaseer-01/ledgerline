from datetime import date, timedelta

import pandas as pd
from fastapi import APIRouter, HTTPException, Query
from sqlalchemy.orm import Session

from ..deps import DB, CurrentUser
from ..services import analytics, insights
from ..services import settings as settings_svc

router = APIRouter(prefix="/analytics", tags=["analytics"], dependencies=[CurrentUser])


def _range(db: Session, start: date | None, end: date | None) -> tuple[date, date]:
    d_start, d_end = analytics.default_range(db)
    start, end = start or d_start, end or d_end
    if start > end:
        raise HTTPException(422, "start date must be on or before end date")
    return start, end


@router.get("/overview")
def overview(start: date | None = None, end: date | None = None, warehouse_id: int | None = None,
             db: Session = DB):
    start, end = _range(db, start, end)
    df = analytics.sales(db, start, end, warehouse_id=warehouse_id)
    span = (end - start).days + 1
    prev = analytics.sales(db, start - timedelta(days=span), start - timedelta(days=1), warehouse_id=warehouse_id)
    history = analytics.sales(db, warehouse_id=warehouse_id)
    return {
        "start": start, "end": end,
        "totals": {"units": int(df["units"].sum()), "revenue": round(float(df["revenue"].sum()), 2),
                   "prev_units": int(prev["units"].sum()), "prev_revenue": round(float(prev["revenue"].sum()), 2),
                   "days": span},
        "monthly": analytics.monthly(df),
        "weekly": analytics.weekly(df),
        "by_category": analytics.by_category(df),
        "weekday": analytics.weekday_profile(df),
        "seasonality": analytics.month_of_year_profile(history),
        "yearly": _yearly(history),
    }


def _yearly(history: pd.DataFrame) -> list[dict]:
    """Units per calendar year, with the number of days that have sales so partial years are visible."""
    if history.empty:
        return []
    g = history.groupby(history["date"].dt.year)
    out = []
    for y, frame in g:
        days = int(frame["date"].nunique())
        full = 366 if pd.Timestamp(year=int(y), month=12, day=31).day_of_year == 366 else 365
        out.append({"year": int(y), "units": int(frame["units"].sum()), "days": days, "partial": days < full - 3,
                    "avg_daily": round(float(frame["units"].sum()) / max(days, 1), 1)})
    return out


@router.get("/products")
def product_table(window_days: int = Query(90, ge=7, le=365), db: Session = DB):
    stats = analytics.product_stats(db, window_days=window_days)
    return {"window_days": window_days, "business_date": settings_svc.business_date(db),
            "items": analytics.records(stats.drop(columns=["is_active"], errors="ignore"))}


@router.get("/compare")
def compare(product_ids: str = Query(..., description="comma-separated product ids (max 5)"),
            start: date | None = None, end: date | None = None, freq: str = Query("W", pattern="^(D|W|M)$"),
            db: Session = DB):
    ids = [int(x) for x in product_ids.split(",") if x.strip().isdigit()][:5]
    if not ids:
        raise HTTPException(422, "provide at least one product id")
    start, end = _range(db, start, end)
    df = analytics.sales(db, start, end)
    df = df[df["product_id"].isin(ids)]
    rule = {"D": "D", "W": "W-SUN", "M": "MS"}[freq]
    names = analytics.product_frame(db).set_index("product_id")["name"].to_dict()
    pivot = df.groupby(["product_id", pd.Grouper(key="date", freq=rule)])["units"].sum().unstack(0).fillna(0)
    lo, hi = pd.Timestamp(start), pd.Timestamp(end)
    points, dropped = [], 0
    for d, row in pivot.iterrows():
        b_start = d - pd.Timedelta(days=6) if freq == "W" else d
        b_end = d if freq == "W" else (d + pd.offsets.MonthEnd(0) if freq == "M" else d)
        if b_start < lo or b_end > hi:  # incomplete bucket at the range edge would look like a drop
            dropped += 1
            continue
        points.append({"date": b_start.date().isoformat(), **{str(pid): int(row.get(pid, 0)) for pid in ids}})
    return {"series": [{"product_id": pid, "name": names.get(pid, str(pid))} for pid in ids], "points": points,
            "dropped_partial_buckets": dropped}


@router.get("/insights")
def insight_feed(limit: int = Query(12, ge=1, le=50), product_id: int | None = None, db: Session = DB):
    return insights.as_dicts(insights.generate(db, limit=limit, product_id=product_id))
