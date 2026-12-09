"""Replenishment engine: turns forecasts + stock positions into reorder recommendations.

For every product at every location:

  demand during lead time  D_L  = sum of daily forecasts over the next L days
  safety stock             SS   = z(service level) x sigma_L          (service_level method)
                                 or safety_days x average daily forecast (days_of_cover method)
                                 never below the product's minimum stock
  reorder point            ROP  = D_L + SS   (never below the product's reorder threshold)
  order-up-to level        S    = forecast demand over L + review period + SS (capped at max stock)
  inventory position       IP   = on hand + outstanding quantity on open purchase orders
  recommended order        Q    = S - IP when IP <= ROP, rounded up to the order multiple

sigma_L comes from the model's empirical error quantiles for multi-day totals,
so the buffer reflects how wrong the forecaster has actually been on holdout data.

  stockout risk   P(demand during lead time > inventory position), if nothing is ordered today
  overstock risk  P(on-hand stock left after the overstock window > safety stock)
Both use a normal approximation with the same forecast mean and sigma. The forecast
is whatever the production model (selected in the model registry) produced for the
latest forecast run: the original model, one of the engines or the Super Model.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from datetime import date, timedelta
from statistics import NormalDist

import numpy as np
import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from ..models import Inventory, ModelVersion, Notification, Product
from . import forecasting as fc_svc
from . import settings as settings_svc
from .purchasing import incoming_by_product_warehouse

DEFAULT_LEAD_TIME = 7
STATUSES = ("critical", "low", "healthy", "overstocked")


@dataclass
class Recommendation:
    product_id: int
    warehouse_id: int
    sku: str
    product_name: str
    category: str | None
    supplier_id: int | None
    supplier_name: str | None
    warehouse_name: str
    on_hand: int
    incoming: int
    inventory_position: int
    lead_time_days: int
    review_period_days: int
    forecast_method: str
    avg_daily_demand: float
    demand_lead_time: float
    demand_30d: float
    safety_stock: float
    reorder_point: float
    order_up_to: float
    recommended_qty: int
    recommended_cost: float
    days_of_cover: float | None
    days_to_stockout: int | None
    stockout_date: date | None
    reorder_by: date | None
    excess_units: float
    excess_value: float
    stockout_risk: float | None
    overstock_risk: float | None
    status: str
    reason: str
    unit_cost: float


def _z(service_level: float) -> float:
    return NormalDist().inv_cdf(min(max(service_level, 0.5), 0.999))


def _sigma_total(mv: ModelVersion | None, method: str, daily: np.ndarray, hi80: np.ndarray, days: int) -> float:
    total = float(daily[:days].sum())
    if method == "model" and mv is not None:
        band = fc_svc.total_band(mv, total, days)
        if band:
            return max((band["hi80"] - total) / 1.2816, 0.0)
    # fallback: independent daily errors
    sd_day = np.maximum(hi80[:days] - daily[:days], 0) / 1.2816
    return float(np.sqrt(np.sum(sd_day ** 2)))


def _prob_above(threshold: float, mean: float, sigma: float) -> float | None:
    """P(X > threshold) for X ~ Normal(mean, sigma); a step function when sigma is 0."""
    if mean <= 0 and threshold >= 0:
        return 0.0
    if sigma <= 1e-9:
        return 1.0 if mean > threshold else 0.0
    return float(1 - NormalDist(mean, sigma).cdf(threshold))


def _extend(arr: np.ndarray, n: int) -> np.ndarray:
    if len(arr) >= n:
        return arr
    tail = arr[-30:].mean() if len(arr) else 0.0
    return np.concatenate([arr, np.full(n - len(arr), tail)])


def _round_up(q: float, multiple: int) -> int:
    if q <= 0:
        return 0
    m = max(int(multiple or 1), 1)
    return int(math.ceil(q / m) * m)


def compute(db: Session, product_id: int | None = None, warehouse_id: int | None = None) -> list[Recommendation]:
    cfg = settings_svc.get_all(db)
    origin = settings_svc.business_date(db)
    review = int(cfg["review_period_days"])
    z = _z(float(cfg["service_level"]))
    run, frame = fc_svc.current_frame(db)
    mv = db.get(ModelVersion, run.model_version_id) if run and run.model_version_id else None
    incoming = incoming_by_product_warehouse(db, bool(cfg["include_draft_po_as_incoming"]))

    q = (select(Inventory).join(Product).where(Product.is_active.is_(True))
         .options(joinedload(Inventory.product).joinedload(Product.supplier),
                  joinedload(Inventory.product).joinedload(Product.category),
                  joinedload(Inventory.warehouse)))
    if product_id is not None:
        q = q.where(Inventory.product_id == product_id)
    if warehouse_id is not None:
        q = q.where(Inventory.warehouse_id == warehouse_id)
    rows = db.scalars(q).all()

    groups = {k: g for k, g in frame.sort_values("step").groupby(["product_id", "warehouse_id"])} if len(frame) else {}
    out: list[Recommendation] = []
    for inv in rows:
        p = inv.product
        L = int(p.lead_time_days or (p.supplier.lead_time_days if p.supplier else DEFAULT_LEAD_TIME))
        g = groups.get((inv.product_id, inv.warehouse_id))
        horizon_needed = max(L + review, int(cfg["overstock_days"]), 30)
        if g is not None and len(g):
            method = str(g["method"].iloc[0])
            daily = _extend(g["yhat"].to_numpy(float), horizon_needed)
            hi80 = _extend(g["hi80"].to_numpy(float), horizon_needed)
        else:
            method = "none"
            daily = np.zeros(horizon_needed)
            hi80 = np.zeros(horizon_needed)
        avg30 = float(daily[:30].mean())
        d_lt = float(daily[:L].sum())
        sigma_l = _sigma_total(mv, method, daily, hi80, max(L, 1))
        if cfg["safety_stock_method"] == "days_of_cover":
            ss = float(cfg["safety_stock_days"]) * avg30
        else:
            ss = z * sigma_l
        ss = max(ss, float(p.min_stock or 0))
        rop = max(d_lt + ss, float(p.reorder_threshold or 0))
        target = float(daily[:L + review].sum()) + ss
        if p.max_stock:
            target = max(min(target, float(p.max_stock)), rop)
        inc = int(incoming.get((inv.product_id, inv.warehouse_id), 0))
        position = inv.on_hand + inc
        qty = _round_up(target - position, p.order_multiple) if position <= rop else 0

        cum = np.cumsum(daily)
        hit = np.nonzero(cum >= inv.on_hand)[0] if avg30 > 0 else np.array([])
        if inv.on_hand <= 0:
            dts: int | None = 0
        else:
            dts = int(hit[0]) if len(hit) else None  # index = full days of stock left
        cover = round(inv.on_hand / avg30, 1) if avg30 > 0 else None
        # date when the inventory position falls to the reorder point
        below = np.nonzero(position - cum <= rop)[0]
        reorder_by = origin if position <= rop else (origin + timedelta(days=int(below[0])) if len(below) else None)

        od = int(cfg["overstock_days"])
        excess = inv.on_hand - float(daily[:od].sum()) - ss
        if method == "none":
            stockout_risk = overstock_risk = None
        else:
            stockout_risk = _prob_above(position, d_lt, sigma_l)
            sigma_od = _sigma_total(mv, method, daily, hi80, od)
            # stock left after od days exceeds the buffer  <=>  demand over od days < on_hand - ss
            if inv.on_hand > ss:
                overstock_risk = 1.0 - (_prob_above(inv.on_hand - ss, float(daily[:od].sum()), sigma_od) or 0.0)
            else:
                overstock_risk = 0.0
        over_max = bool(p.max_stock) and inv.on_hand > p.max_stock
        unit_cost = float(p.purchase_price or 0)

        if method == "none" and inv.on_hand > 0 and position > rop:
            status = "healthy"
            reason = "No forecast is available for this item; stock is above its reorder threshold."
        elif inv.on_hand <= 0 or (dts is not None and dts < L and position < d_lt):
            status = "critical"
            when = "is out of stock" if inv.on_hand <= 0 else f"runs out in about {dts} days"
            reason = (f"{p.name} {when} at {inv.warehouse.name}, sooner than the {L}-day supplier lead time"
                      + (f"; {inc} units already on order do not cover lead-time demand." if inc else "."))
        elif position <= rop * (1 + float(cfg["low_stock_buffer_pct"]) / 100):
            status = "low"
            reason = (f"Stock position {position} is at or below the reorder point of {rop:.0f}."
                      if position <= rop else
                      f"Stock position {position} is approaching the reorder point of {rop:.0f}.")
        elif (excess > 0 and avg30 > 0) or over_max:
            status = "overstocked"
            reason = (f"On-hand stock exceeds {od} days of forecast demand plus safety stock by {max(excess, 0):.0f} units."
                      if excess > 0 else f"On-hand stock is above the maximum of {p.max_stock}.")
        else:
            status = "healthy"
            reason = f"Stock covers about {cover:.0f} days of forecast demand." if cover else "Stock is sufficient."

        out.append(Recommendation(
            product_id=p.id, warehouse_id=inv.warehouse_id, sku=p.sku, product_name=p.name,
            category=p.category.name if p.category else None, supplier_id=p.supplier_id,
            supplier_name=p.supplier.name if p.supplier else None, warehouse_name=inv.warehouse.name,
            on_hand=inv.on_hand, incoming=inc, inventory_position=position, lead_time_days=L,
            review_period_days=review, forecast_method=method, avg_daily_demand=round(avg30, 2),
            demand_lead_time=round(d_lt, 1), demand_30d=round(float(daily[:30].sum()), 1),
            safety_stock=round(ss, 1), reorder_point=round(rop, 1), order_up_to=round(target, 1),
            recommended_qty=qty, recommended_cost=round(qty * unit_cost, 2), days_of_cover=cover,
            days_to_stockout=dts, stockout_date=(origin + timedelta(days=dts)) if dts is not None else None,
            reorder_by=reorder_by, excess_units=round(max(excess, 0.0), 1),
            excess_value=round(max(excess, 0.0) * unit_cost, 2),
            stockout_risk=None if stockout_risk is None else round(stockout_risk, 4),
            overstock_risk=None if overstock_risk is None else round(overstock_risk, 4),
            status=status, reason=reason,
            unit_cost=unit_cost,
        ))
    return out


def as_dicts(recs: list[Recommendation]) -> list[dict]:
    return [asdict(r) for r in recs]


def sync_notifications(db: Session, recs: list[Recommendation]) -> int:
    """Create one alert per critical product/location per business date (deduplicated)."""
    bdate = settings_svc.business_date(db)
    created = 0
    existing = set(db.scalars(select(Notification.dedupe_key).where(Notification.kind == "stock_critical")).all())
    for r in recs:
        if r.status != "critical":
            continue
        key = f"critical:{r.product_id}:{r.warehouse_id}:{bdate.isoformat()}"
        if key in existing:
            continue
        db.add(Notification(kind="stock_critical", severity="critical", dedupe_key=key,
                            title=f"Critical stock: {r.product_name} at {r.warehouse_name}",
                            message=r.reason, link=f"/replenishment?status=critical&product={r.product_id}"))
        created += 1
    db.flush()
    return created


def summarize(recs: list[Recommendation]) -> dict:
    df = pd.DataFrame(as_dicts(recs)) if recs else pd.DataFrame(columns=["status"])
    counts = {s: int((df["status"] == s).sum()) for s in STATUSES}
    return {
        "counts": counts,
        "to_order_lines": int((df.get("recommended_qty", pd.Series(dtype=int)) > 0).sum()),
        "to_order_units": int(df.get("recommended_qty", pd.Series(dtype=int)).sum()),
        "to_order_cost": float(df.get("recommended_cost", pd.Series(dtype=float)).sum()),
        "excess_value": float(df.get("excess_value", pd.Series(dtype=float)).sum()),
    }
