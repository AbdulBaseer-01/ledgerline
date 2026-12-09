"""Insights engine: converts forecasts, stock positions and sales history into plain statements.

Every insight is built from computed facts (kept in ``facts``) and a template.
The ``Narrator`` interface is the seam for an optional LLM: a different narrator
could rephrase the same facts, but it never invents the numbers.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Protocol

import numpy as np
import pandas as pd
from sqlalchemy.orm import Session

from . import analytics
from . import forecasting as fc_svc
from . import replenishment as repl
from . import settings as settings_svc

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


@dataclass
class Insight:
    kind: str           # demand_increase | demand_decrease | low_coverage | replenish | declining | overstock
    severity: str       # info | warning | critical | positive
    title: str
    message: str
    product_id: int | None = None
    facts: dict = field(default_factory=dict)
    score: float = 0.0


class Narrator(Protocol):
    def narrate(self, insight: Insight) -> Insight: ...


class TemplateNarrator:
    """Default narrator: messages are already written from templates."""

    def narrate(self, insight: Insight) -> Insight:
        return insight


def _product_level(recs: list[repl.Recommendation]) -> pd.DataFrame:
    if not recs:
        return pd.DataFrame()
    df = pd.DataFrame(repl.as_dicts(recs))
    g = df.groupby(["product_id", "product_name"]).agg(
        on_hand=("on_hand", "sum"), incoming=("incoming", "sum"), demand_lt=("demand_lead_time", "sum"),
        avg_daily=("avg_daily_demand", "sum"), lead=("lead_time_days", "max"),
        excess_value=("excess_value", "sum"), critical=("status", lambda s: int((s == "critical").sum())),
        locations=("warehouse_id", "nunique"), to_order=("recommended_qty", "sum")).reset_index()
    g["cover"] = np.where(g["avg_daily"] > 0, g["on_hand"] / g["avg_daily"].replace(0, np.nan), np.nan)
    return g


def generate(db: Session, limit: int = 12, product_id: int | None = None,
             narrator: Narrator | None = None) -> list[Insight]:
    narrator = narrator or TemplateNarrator()
    bdate = pd.Timestamp(settings_svc.business_date(db))
    run, frame = fc_svc.current_frame(db)
    recs = repl.compute(db, product_id=product_id)
    prod = _product_level(recs)
    stats = analytics.product_stats(db)
    if product_id is not None:
        stats = stats[stats["product_id"] == product_id]
    out: list[Insight] = []

    hist = analytics.cube.combined(db)
    hist = hist[hist["date"] < bdate]
    last30 = hist[hist["date"] >= bdate - pd.Timedelta(days=30)].groupby("product_id")["units"].sum()
    ly_now = hist[(hist["date"] >= bdate - pd.Timedelta(days=395)) & (hist["date"] < bdate - pd.Timedelta(days=365))] \
        .groupby("product_id")["units"].sum()
    ly_next = hist[(hist["date"] >= bdate - pd.Timedelta(days=365)) & (hist["date"] < bdate - pd.Timedelta(days=335))] \
        .groupby("product_id")["units"].sum()
    if len(frame):
        f30 = frame[frame["step"] <= 30].groupby("product_id")["yhat"].sum()
        names = stats.set_index("product_id")["name"].to_dict()
        for pid, fsum in f30.items():
            if product_id is not None and pid != product_id:
                continue
            a = float(last30.get(pid, 0))
            if a <= 0:
                continue
            change = (fsum / a - 1) * 100
            ly = (float(ly_next.get(pid, 0)) / float(ly_now.get(pid, 1) or 1) - 1) * 100 if pid in ly_now else None
            seasonal = ly is not None and np.sign(ly) == np.sign(change) and abs(ly) >= 5
            if abs(change) < 10:
                continue
            up = change > 0
            basis = (f"Last year demand moved {ly:+.0f}% over the same weeks, so this follows its seasonal pattern."
                     if seasonal else "The change is driven by recent trend rather than last year's pattern.")
            out.append(Insight(
                kind="demand_increase" if up else "demand_decrease", severity="positive" if up else "info",
                title=f"{names.get(pid, pid)}: demand expected to {'rise' if up else 'fall'} {abs(change):.0f}%",
                message=(f"{names.get(pid, pid)} is forecast to sell {fsum:,.0f} units over the next 30 days, "
                         f"{abs(change):.0f}% {'more' if up else 'less'} than the {a:,.0f} units sold in the last 30 days. {basis}"),
                product_id=int(pid), score=abs(change) / 10,
                facts={"forecast_30d": round(float(fsum), 1), "actual_last_30d": a, "change_pct": round(change, 1),
                       "last_year_change_pct": None if ly is None else round(ly, 1), "seasonal": bool(seasonal)}))

    for r in prod.itertuples() if len(prod) else []:
        if r.avg_daily <= 0:
            continue
        if r.on_hand + r.incoming < r.demand_lt:
            out.append(Insight(
                kind="replenish", severity="critical",
                title=f"{r.product_name} needs replenishment",
                message=(f"Forecast demand during the {r.lead}-day lead time is {r.demand_lt:,.0f} units, but only "
                         f"{r.on_hand:,} are on hand and {r.incoming:,} are on order across {r.locations} locations. "
                         f"Recommended order: {r.to_order:,} units."),
                product_id=int(r.product_id), score=10 + (r.demand_lt - r.on_hand - r.incoming) / max(r.avg_daily, 1),
                facts={"demand_lead_time": round(r.demand_lt, 1), "on_hand": int(r.on_hand), "incoming": int(r.incoming),
                       "lead_time_days": int(r.lead), "recommended_qty": int(r.to_order)}))
        elif not np.isnan(r.cover) and r.cover < 21:
            out.append(Insight(
                kind="low_coverage", severity="warning",
                title=f"{r.product_name}: about {r.cover:.0f} days of stock",
                message=(f"{r.product_name} has sufficient inventory for approximately {r.cover:.0f} days based on "
                         f"forecast demand of {r.avg_daily:,.0f} units per day across all locations."),
                product_id=int(r.product_id), score=5 + (21 - r.cover) / 3,
                facts={"days_of_cover": round(float(r.cover), 1), "avg_daily_forecast": round(r.avg_daily, 1),
                       "on_hand": int(r.on_hand)}))
        if r.excess_value > 0 and r.cover > 120:
            out.append(Insight(
                kind="overstock", severity="warning",
                title=f"{r.product_name} is overstocked",
                message=(f"{r.product_name} holds {r.on_hand:,} units, about {r.cover:.0f} days of forecast demand. "
                         f"Excess stock is valued at {r.excess_value:,.0f} at cost; consider pausing orders."),
                product_id=int(r.product_id), score=3 + r.excess_value / 5000,
                facts={"on_hand": int(r.on_hand), "days_of_cover": round(float(r.cover), 1),
                       "excess_value": round(float(r.excess_value), 2)}))

    for s in stats.itertuples():
        v = getattr(s, "vs_prior_quarter", np.nan)
        if v is not None and not pd.isna(v) and v <= -10:
            out.append(Insight(
                kind="declining", severity="info",
                title=f"{s.name}: sales below recent average",
                message=(f"{s.name} sold {abs(v):.0f}% less over the last 30 days than its average over the "
                         f"previous three months ({s.avg_daily_30:,.1f} vs {s.avg_daily_30 / (1 + v / 100):,.1f} units per day)."
                         + (f" Its seasonal low is usually {MONTHS[int(s.low_month) - 1]}."
                            if not pd.isna(getattr(s, 'low_month', np.nan)) else "")),
                product_id=int(s.product_id), score=abs(v) / 15,
                facts={"vs_prior_quarter_pct": round(float(v), 1), "avg_daily_30": round(float(s.avg_daily_30), 2)}))

    out.sort(key=lambda i: -i.score)
    # keep variety: at most 4 of one kind in the general feed
    if product_id is None:
        per_kind: dict[str, int] = {}
        varied = []
        for i in out:
            if per_kind.get(i.kind, 0) < 4:
                varied.append(i)
                per_kind[i.kind] = per_kind.get(i.kind, 0) + 1
        out = varied
    return [narrator.narrate(i) for i in out[:limit]]


def as_dicts(items: list[Insight]) -> list[dict]:
    return [asdict(i) for i in items]
