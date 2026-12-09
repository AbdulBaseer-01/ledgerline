from datetime import date

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, joinedload

from ..deps import DB, CurrentUser
from ..models import (Inventory, MovementType, Product, SalesTransaction, StockMovement, User)
from ..schemas import AdjustIn, MovementOut, SaleIn, SaleOut
from ..services import replenishment
from ..services.inventory import InsufficientStock, InventoryError, adjust_stock, record_sale

router = APIRouter(tags=["inventory"], dependencies=[CurrentUser])


@router.get("/inventory")
def list_inventory(q: str | None = None, warehouse_id: int | None = None, category_id: int | None = None,
                   status: str | None = None,
                   sort: str = Query("product_name", pattern="^-?(product_name|sku|warehouse_name|on_hand|stock_value|days_of_cover|status)$"),
                   page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=500), db: Session = DB):
    recs = {(r.product_id, r.warehouse_id): r for r in replenishment.compute(db, warehouse_id=warehouse_id)}
    stmt = (select(Inventory).join(Product).where(Product.is_active.is_(True))
            .options(joinedload(Inventory.product).joinedload(Product.category), joinedload(Inventory.warehouse)))
    if warehouse_id:
        stmt = stmt.where(Inventory.warehouse_id == warehouse_id)
    if category_id:
        stmt = stmt.where(Product.category_id == category_id)
    if q:
        stmt = stmt.where(or_(Product.name.ilike(f"%{q}%"), Product.sku.ilike(f"%{q}%")))
    rows = []
    for inv in db.scalars(stmt).all():
        r = recs.get((inv.product_id, inv.warehouse_id))
        cost = float(inv.product.purchase_price)
        rows.append({"product_id": inv.product_id, "warehouse_id": inv.warehouse_id, "sku": inv.product.sku,
                     "product_name": inv.product.name,
                     "category": inv.product.category.name if inv.product.category else None,
                     "warehouse_name": inv.warehouse.name, "on_hand": inv.on_hand,
                     "incoming": r.incoming if r else 0, "unit_cost": cost,
                     "stock_value": round(inv.on_hand * cost, 2),
                     "reorder_point": r.reorder_point if r else None, "days_of_cover": r.days_of_cover if r else None,
                     "status": r.status if r else None, "updated_at": inv.updated_at})
    counts = {s: sum(1 for x in rows if x["status"] == s) for s in replenishment.STATUSES}
    if status:
        wanted = set(status.split(","))
        rows = [x for x in rows if x["status"] in wanted]
    key = sort.lstrip("-")
    order = {"critical": 0, "low": 1, "overstocked": 2, "healthy": 3}
    rows.sort(key=lambda x: (x[key] is None, order.get(x[key], 9) if key == "status" else
                             (x[key].lower() if isinstance(x[key], str) else x[key])), reverse=sort.startswith("-"))
    total = len(rows)
    totals = {"units": sum(x["on_hand"] for x in rows), "value": round(sum(x["stock_value"] for x in rows), 2)}
    start = (page - 1) * page_size
    return {"items": rows[start:start + page_size], "total": total, "page": page, "page_size": page_size,
            "status_counts": counts, "totals": totals}


@router.post("/inventory/adjust", response_model=MovementOut, status_code=201)
def adjust(body: AdjustIn, db: Session = DB, user: User = CurrentUser):
    try:
        mv = adjust_stock(db, product_id=body.product_id, warehouse_id=body.warehouse_id, kind=body.kind,
                          quantity=body.quantity, reason=body.reason, user_id=user.id)
    except InsufficientStock as e:
        db.rollback()
        raise HTTPException(409, str(e))
    except InventoryError as e:
        db.rollback()
        raise HTTPException(400, str(e))
    db.commit()
    return movement_out(mv)


def movement_out(m: StockMovement) -> dict:
    return {"id": m.id, "product_id": m.product_id, "sku": m.product.sku, "product_name": m.product.name,
            "warehouse_id": m.warehouse_id, "warehouse_name": m.warehouse.name,
            "movement_type": m.movement_type.value, "quantity": m.quantity, "balance_after": m.balance_after,
            "unit_cost": float(m.unit_cost) if m.unit_cost is not None else None,
            "reference_type": m.reference_type, "reference_id": m.reference_id, "reason": m.reason,
            "business_date": m.business_date, "created_by": m.created_by.full_name if m.created_by else None,
            "data_origin": m.data_origin.value, "created_at": m.created_at}


@router.get("/stock-movements")
def list_movements(product_id: int | None = None, warehouse_id: int | None = None, movement_type: str | None = None,
                   q: str | None = None, start: date | None = None, end: date | None = None,
                   page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=500), db: Session = DB):
    stmt = select(StockMovement).join(Product).options(joinedload(StockMovement.product),
                                                        joinedload(StockMovement.warehouse),
                                                        joinedload(StockMovement.created_by))
    if product_id:
        stmt = stmt.where(StockMovement.product_id == product_id)
    if warehouse_id:
        stmt = stmt.where(StockMovement.warehouse_id == warehouse_id)
    if movement_type:
        types = movement_type.split(",")
        if any(t not in MovementType.__members__ for t in types):
            raise HTTPException(422, "unknown movement type")
        stmt = stmt.where(StockMovement.movement_type.in_([MovementType(t) for t in types]))
    if q:
        stmt = stmt.where(or_(Product.name.ilike(f"%{q}%"), Product.sku.ilike(f"%{q}%")))
    if start:
        stmt = stmt.where(StockMovement.business_date >= start)
    if end:
        stmt = stmt.where(StockMovement.business_date <= end)
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = db.scalars(stmt.order_by(StockMovement.id.desc()).offset((page - 1) * page_size).limit(page_size)).all()
    return {"items": [movement_out(m) for m in rows], "total": total, "page": page, "page_size": page_size}


def sale_out(s: SalesTransaction, on_hand: int | None = None) -> dict:
    return {"id": s.id, "product_id": s.product_id, "sku": s.product.sku, "product_name": s.product.name,
            "warehouse_id": s.warehouse_id, "warehouse_name": s.warehouse.name, "quantity": s.quantity,
            "unit_price": float(s.unit_price), "total": float(s.total), "sale_date": s.sale_date,
            "customer_ref": s.customer_ref, "created_at": s.created_at, "on_hand_after": on_hand}


@router.get("/sales")
def list_sales(product_id: int | None = None, warehouse_id: int | None = None,
               page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=500), db: Session = DB):
    stmt = select(SalesTransaction).options(joinedload(SalesTransaction.product), joinedload(SalesTransaction.warehouse))
    if product_id:
        stmt = stmt.where(SalesTransaction.product_id == product_id)
    if warehouse_id:
        stmt = stmt.where(SalesTransaction.warehouse_id == warehouse_id)
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = db.scalars(stmt.order_by(SalesTransaction.id.desc()).offset((page - 1) * page_size).limit(page_size)).all()
    return {"items": [sale_out(s) for s in rows], "total": total, "page": page, "page_size": page_size}


@router.post("/sales", response_model=SaleOut, status_code=201)
def create_sale(body: SaleIn, db: Session = DB, user: User = CurrentUser):
    try:
        sale = record_sale(db, product_id=body.product_id, warehouse_id=body.warehouse_id, quantity=body.quantity,
                           unit_price=body.unit_price, sale_date=None, customer_ref=body.customer_ref, user_id=user.id)
    except InsufficientStock as e:
        db.rollback()
        raise HTTPException(409, str(e))
    except InventoryError as e:
        db.rollback()
        raise HTTPException(400, str(e))
    db.commit()
    inv = db.scalars(select(Inventory).where(Inventory.product_id == body.product_id,
                                             Inventory.warehouse_id == body.warehouse_id)).first()
    return sale_out(sale, inv.on_hand if inv else None)
