from datetime import date, timedelta

import pandas as pd
from fastapi import APIRouter, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..deps import DB, CurrentUser
from ..models import Inventory, Product
from ..services import analytics, insights, replenishment
from ..services import forecasting as fc_svc
from ..services import settings as settings_svc

router = APIRouter(prefix="/dashboard", tags=["dashboard"], dependencies=[CurrentUser])


@router.get("")
def dashboard(start: date | None = None, end: date | None = None, db: Session = DB):
    bdate = settings_svc.business_date(db)
    d_start, d_end = analytics.default_range(db, 365)
    start, end = start or d_start, end or d_end
    if start > end:
        raise HTTPException(422, "start date must be on or before end date")
    span = (end - start).days + 1
    sales = analytics.sales(db, start, end)
    prev = analytics.sales(db, start - timedelta(days=span), start - timedelta(days=1))

    n_products = db.scalar(select(func.count()).select_from(Product).where(Product.is_active.is_(True)))
    units, value, retail = db.execute(
        select(func.coalesce(func.sum(Inventory.on_hand), 0),
               func.coalesce(func.sum(Inventory.on_hand * Product.purchase_price), 0),
               func.coalesce(func.sum(Inventory.on_hand * Product.selling_price), 0))
        .join(Product).where(Product.is_active.is_(True))).one()

    recs = replenishment.compute(db)
    summary = replenishment.summarize(recs)
    run, frame = fc_svc.current_frame(db)
    f30 = float(frame[frame["step"] <= 30]["yhat"].sum()) if len(frame) else 0.0
    last30 = analytics.sales(db, bdate - timedelta(days=30), bdate - timedelta(days=1))["units"].sum()

    # historical (last 120 days, weekly) vs forecast (next 90 days)
    hist = analytics.sales(db, bdate - timedelta(days=364), bdate - timedelta(days=1))
    # whole weeks only: a partial week would draw a false drop at either end
    daily_hist = hist.groupby("date")["units"].sum()
    hw = daily_hist.groupby(pd.Grouper(freq="W-SUN")).agg(["sum", "count"])
    hw = hw[hw["count"] == 7]["sum"]
    trend = [{"week": (d - pd.Timedelta(days=6)).date().isoformat(), "actual": int(v)} for d, v in hw.items()]
    if len(frame):
        daily_fc = frame.groupby("date")[["yhat", "lo80", "hi80"]].sum()
        fw = daily_fc.groupby(pd.Grouper(freq="W-SUN")).sum()
        fw = fw[daily_fc.groupby(pd.Grouper(freq="W-SUN")).size() == 7]
        for d, r in fw.iterrows():
            trend.append({"week": (d - pd.Timedelta(days=6)).date().isoformat(), "forecast": round(float(r.yhat)),
                          "lo80": round(float(r.lo80)), "hi80": round(float(r.hi80))})

    at_risk = sorted([r for r in recs if r.status in ("critical", "low")],
                     key=lambda r: (r.status != "critical",
                                    r.days_to_stockout if r.days_to_stockout is not None else 999))
    top = sales.groupby("product_id").agg(units=("units", "sum"), revenue=("revenue", "sum")) \
        .sort_values("revenue", ascending=False).head(8)
    names = analytics.product_frame(db).set_index("product_id")
    return {
        "business_date": bdate, "start": start, "end": end,
        "kpis": {
            "total_products": n_products, "stock_units": int(units), "inventory_value": round(float(value), 2),
            "inventory_retail_value": round(float(retail), 2),
            "sales_units": int(sales["units"].sum()), "sales_revenue": round(float(sales["revenue"].sum()), 2),
            "prev_sales_units": int(prev["units"].sum()), "prev_sales_revenue": round(float(prev["revenue"].sum()), 2),
            "critical": summary["counts"]["critical"], "low": summary["counts"]["low"],
            "overstocked": summary["counts"]["overstocked"], "healthy": summary["counts"]["healthy"],
            "forecast_30d_units": round(f30), "last_30d_units": int(last30),
            "to_order_lines": summary["to_order_lines"], "to_order_cost": round(summary["to_order_cost"], 2),
            "excess_value": round(summary["excess_value"], 2),
        },
        "trend": trend,
        "monthly": analytics.monthly(sales),
        "by_category": analytics.by_category(sales),
        "top_products": [{"product_id": int(pid), "name": names.loc[pid, "name"] if pid in names.index else str(pid),
                          "units": int(r.units), "revenue": round(float(r.revenue), 2)} for pid, r in top.iterrows()],
        "health": [{"status": s, "count": summary["counts"][s]} for s in replenishment.STATUSES],
        "at_risk": replenishment.as_dicts(at_risk[:8]),
        "recommendations": replenishment.as_dicts(sorted([r for r in recs if r.recommended_qty > 0],
                                                         key=lambda r: -r.recommended_cost)[:6]),
        "insights": insights.as_dicts(insights.generate(db, limit=6)),
        "forecast_run": {"id": run.id, "origin_date": run.origin_date,
                         "model_version": run.model_version.version if run.model_version else None} if run else None,
    }
