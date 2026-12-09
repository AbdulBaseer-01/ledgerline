from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from ..deps import DB, CurrentUser, get_or_404
from ..models import (Category, DataOrigin, Inventory, MovementType, POStatus, Product, PurchaseOrder,
                      PurchaseOrderItem, SalesTransaction, StockMovement, Supplier, User, Warehouse)
from ..schemas import ProductCreate, ProductOut, ProductUpdate
from ..services import analytics, insights, replenishment
from ..services import settings as settings_svc
from ..services.forecasting import current_frame, total_band, active_model
from ..services.inventory import apply_movement

router = APIRouter(prefix="/products", tags=["products"], dependencies=[CurrentUser])
SEVERITY = {"critical": 0, "low": 1, "overstocked": 2, "healthy": 3}


def product_status_map(db: Session) -> dict[int, str]:
    worst: dict[int, str] = {}
    for r in replenishment.compute(db):
        cur = worst.get(r.product_id)
        if cur is None or SEVERITY[r.status] < SEVERITY[cur]:
            worst[r.product_id] = r.status
    return worst


def product_out(p: Product, status: str | None = None) -> ProductOut:
    out = ProductOut.model_validate(p)
    out.data_origin = p.data_origin.value
    out.category_name = p.category.name if p.category else None
    out.supplier_name = p.supplier.name if p.supplier else None
    out.default_warehouse_name = p.default_warehouse.name if p.default_warehouse else None
    out.effective_lead_time = p.lead_time_days or (p.supplier.lead_time_days if p.supplier else None)
    out.on_hand = sum(i.on_hand for i in p.inventory)
    out.stock_value = round(out.on_hand * float(p.purchase_price), 2)
    out.status = status
    return out


def _check_refs(db: Session, body) -> None:
    if body.category_id and db.get(Category, body.category_id) is None:
        raise HTTPException(400, f"category {body.category_id} does not exist")
    if body.supplier_id and db.get(Supplier, body.supplier_id) is None:
        raise HTTPException(400, f"supplier {body.supplier_id} does not exist")
    if body.default_warehouse_id and db.get(Warehouse, body.default_warehouse_id) is None:
        raise HTTPException(400, f"warehouse {body.default_warehouse_id} does not exist")


@router.get("")
def list_products(q: str | None = None, category_id: int | None = None, supplier_id: int | None = None,
                  status: str | None = None, include_inactive: bool = False,
                  sort: str = Query("name", pattern="^-?(name|sku|selling_price|on_hand|stock_value|updated_at)$"),
                  page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=500), db: Session = DB):
    stmt = select(Product).options(selectinload(Product.category), selectinload(Product.supplier),
                                   selectinload(Product.inventory), selectinload(Product.default_warehouse))
    if q:
        stmt = stmt.where(or_(Product.name.ilike(f"%{q}%"), Product.sku.ilike(f"%{q}%")))
    if category_id:
        stmt = stmt.where(Product.category_id == category_id)
    if supplier_id:
        stmt = stmt.where(Product.supplier_id == supplier_id)
    if not include_inactive:
        stmt = stmt.where(Product.is_active.is_(True))
    statuses = product_status_map(db)
    items = [product_out(p, statuses.get(p.id)) for p in db.scalars(stmt).all()]
    if status:
        wanted = set(status.split(","))
        items = [i for i in items if i.status in wanted]
    key = sort.lstrip("-")
    items.sort(key=lambda i: (getattr(i, key) is None, getattr(i, key) if not isinstance(getattr(i, key), str)
                              else getattr(i, key).lower()), reverse=sort.startswith("-"))
    total = len(items)
    start = (page - 1) * page_size
    return {"items": items[start:start + page_size], "total": total, "page": page, "page_size": page_size}


@router.get("/{product_id}", response_model=ProductOut)
def get_product(product_id: int, db: Session = DB):
    p = get_or_404(db, Product, product_id, "Product")
    return product_out(p, product_status_map(db).get(p.id))


@router.post("", response_model=ProductOut, status_code=201)
def create_product(body: ProductCreate, db: Session = DB, user: User = CurrentUser):
    _check_refs(db, body)
    if db.scalars(select(Product).where(func.upper(Product.sku) == body.sku.upper())).first():
        raise HTTPException(409, f"SKU '{body.sku}' already exists")
    data = body.model_dump(exclude={"initial_stock"})
    p = Product(**data, data_origin=DataOrigin.user)
    db.add(p)
    db.flush()
    if body.initial_stock > 0 and not body.default_warehouse_id:
        raise HTTPException(400, "choose a default location to receive the initial stock")
    if body.default_warehouse_id:
        if body.initial_stock > 0:
            apply_movement(db, product_id=p.id, warehouse_id=body.default_warehouse_id, quantity=body.initial_stock,
                           movement_type=MovementType.opening_balance, business_date=settings_svc.business_date(db),
                           reason="Initial stock on product creation", unit_cost=body.purchase_price, user_id=user.id)
        else:
            db.add(Inventory(product_id=p.id, warehouse_id=body.default_warehouse_id, on_hand=0))
    db.commit()
    db.refresh(p)
    return product_out(p)


@router.put("/{product_id}", response_model=ProductOut)
def update_product(product_id: int, body: ProductUpdate, db: Session = DB):
    p = get_or_404(db, Product, product_id, "Product")
    _check_refs(db, body)
    clash = db.scalars(select(Product).where(func.upper(Product.sku) == body.sku.upper(), Product.id != p.id)).first()
    if clash:
        raise HTTPException(409, f"SKU '{body.sku}' already exists")
    for k, v in body.model_dump().items():
        setattr(p, k, v)
    if body.default_warehouse_id and not any(i.warehouse_id == body.default_warehouse_id for i in p.inventory):
        db.add(Inventory(product_id=p.id, warehouse_id=body.default_warehouse_id, on_hand=0))
    db.commit()
    db.refresh(p)
    return product_out(p, product_status_map(db).get(p.id))


@router.delete("/{product_id}")
def delete_product(product_id: int, db: Session = DB):
    """Delete a product. Products with stock history, sales or orders are archived instead,
    so the ledger and the forecasting history stay intact."""
    p = get_or_404(db, Product, product_id, "Product")
    has_history = any(db.scalar(select(func.count()).select_from(m).where(col == p.id)) for m, col in (
        (StockMovement, StockMovement.product_id), (SalesTransaction, SalesTransaction.product_id),
        (PurchaseOrderItem, PurchaseOrderItem.product_id))) or p.dataset_item_id is not None
    if has_history:
        p.is_active = False
        db.commit()
        return {"deleted": False, "archived": True,
                "message": f"{p.name} has transaction history, so it was archived instead of deleted."}
    db.delete(p)
    db.commit()
    return {"deleted": True, "archived": False, "message": "Product deleted."}


@router.post("/{product_id}/restore", response_model=ProductOut)
def restore_product(product_id: int, db: Session = DB):
    p = get_or_404(db, Product, product_id, "Product")
    p.is_active = True
    db.commit()
    return product_out(p)


@router.get("/{product_id}/profile")
def product_profile(product_id: int, db: Session = DB):
    p = get_or_404(db, Product, product_id, "Product")
    recs = replenishment.compute(db, product_id=p.id)
    hist = analytics.sales(db, product_id=p.id)
    stats = analytics.product_stats(db)
    row = stats[stats["product_id"] == p.id]
    run, frame = current_frame(db)
    pf = frame[frame["product_id"] == p.id] if len(frame) else frame
    mv = active_model(db)
    horizons = []
    for h in (7, 14, 30, 60, 90):
        total = float(pf[pf["step"] <= h]["yhat"].sum()) if len(pf) else 0.0
        band = total_band(mv, total, h) if len(pf) and (pf["method"] == "model").all() else {}
        horizons.append({"days": h, "units": round(total, 1), **{k: round(v, 1) for k, v in band.items()}})
    movements = db.scalars(select(StockMovement).where(StockMovement.product_id == p.id)
                           .order_by(StockMovement.id.desc()).limit(15)).all()
    open_pos = db.scalars(select(PurchaseOrder).join(PurchaseOrderItem)
                          .where(PurchaseOrderItem.product_id == p.id,
                                 PurchaseOrder.status.notin_([POStatus.received, POStatus.cancelled]))
                          .order_by(PurchaseOrder.id.desc())).all()
    bdate = settings_svc.business_date(db)
    return {
        "product": product_out(p, min((r.status for r in recs), key=lambda s: SEVERITY[s], default=None)),
        "business_date": bdate,
        "locations": replenishment.as_dicts(recs),
        "stats": analytics.records(row)[0] if len(row) else None,
        "monthly": analytics.monthly(hist),
        "seasonality": analytics.month_of_year_profile(hist),
        "weekday": analytics.weekday_profile(hist),
        "forecast_horizons": horizons,
        "forecast_method": (pf["method"].iloc[0] if len(pf) else None),
        "insights": insights.as_dicts(insights.generate(db, limit=6, product_id=p.id)),
        "movements": [{"id": m.id, "type": m.movement_type.value, "quantity": m.quantity,
                       "balance_after": m.balance_after, "warehouse": m.warehouse.name,
                       "business_date": m.business_date, "reason": m.reason, "created_at": m.created_at}
                      for m in movements],
        "open_purchase_orders": [{"id": o.id, "po_number": o.po_number, "status": o.status.value,
                                  "expected_date": o.expected_date, "warehouse": o.warehouse.name,
                                  "quantity": sum(i.quantity_ordered - i.quantity_received
                                                  for i in o.items if i.product_id == p.id)} for o in open_pos],
    }
