from fastapi import APIRouter, Query
from sqlalchemy.orm import Session

from ..deps import DB, CurrentUser
from ..services import engines as eng_svc
from ..services import forecasting as fc_svc
from ..services import replenishment
from ..services import settings as settings_svc

router = APIRouter(prefix="/replenishment", tags=["replenishment"], dependencies=[CurrentUser])
ORDER = {"critical": 0, "low": 1, "overstocked": 2, "healthy": 3}


@router.get("")
def recommendations(status: str | None = None, warehouse_id: int | None = None, supplier_id: int | None = None,
                    product_id: int | None = None, q: str | None = None, actionable: bool = False,
                    sort: str = Query("priority", pattern="^-?(priority|product_name|days_to_stockout|recommended_qty|recommended_cost|on_hand|excess_value)$"),
                    page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=500), db: Session = DB):
    recs = replenishment.compute(db, product_id=product_id, warehouse_id=warehouse_id)
    summary = replenishment.summarize(recs)
    rows = replenishment.as_dicts(recs)
    if supplier_id:
        rows = [r for r in rows if r["supplier_id"] == supplier_id]
    if q:
        ql = q.lower()
        rows = [r for r in rows if ql in r["product_name"].lower() or ql in r["sku"].lower()]
    if status:
        wanted = set(status.split(","))
        rows = [r for r in rows if r["status"] in wanted]
    if actionable:
        rows = [r for r in rows if r["recommended_qty"] > 0]
    key = sort.lstrip("-")
    if key == "priority":
        rows.sort(key=lambda r: (ORDER[r["status"]], r["days_to_stockout"] if r["days_to_stockout"] is not None else 999,
                                 -r["recommended_cost"]))
    else:
        rows.sort(key=lambda r: (r[key] is None, r[key].lower() if isinstance(r[key], str) else r[key]),
                  reverse=sort.startswith("-"))
    total = len(rows)
    start = (page - 1) * page_size
    cfg = settings_svc.get_all(db)
    return {"items": rows[start:start + page_size], "total": total, "page": page, "page_size": page_size,
            "summary": summary,
            "settings": {k: cfg[k] for k in ("service_level", "safety_stock_method", "safety_stock_days",
                                             "review_period_days", "overstock_days", "low_stock_buffer_pct",
                                             "include_draft_po_as_incoming")},
            "business_date": settings_svc.business_date(db), "forecast_model": forecast_model(db)}


def forecast_model(db: Session) -> dict | None:
    """The production model whose latest forecast run drives these recommendations."""
    run = fc_svc.latest_run(db)
    mv = run.model_version if run else None
    if mv is None:
        return None
    return {"id": mv.id, "version": mv.version, "engine": mv.engine, "algorithm": mv.algorithm,
            "run_id": run.id, "origin_date": run.origin_date, **eng_svc.db_history_info(db)}
