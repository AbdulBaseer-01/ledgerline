from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from ..deps import DB, CurrentUser, get_or_404
from ..models import POStatus, Product, PurchaseOrder, PurchaseOrderItem, Supplier, User
from ..schemas import FromRecommendationsIn, POCreate, POOut, POReceiveIn, POStatusIn, POUpdate
from ..services import purchasing
from ..services.inventory import InventoryError

router = APIRouter(prefix="/purchase-orders", tags=["purchase orders"], dependencies=[CurrentUser])


def po_out(po: PurchaseOrder) -> dict:
    items = [{"id": i.id, "product_id": i.product_id, "sku": i.product.sku, "product_name": i.product.name,
              "quantity_ordered": i.quantity_ordered, "quantity_received": i.quantity_received,
              "unit_cost": float(i.unit_cost), "line_total": round(float(i.unit_cost) * i.quantity_ordered, 2)}
             for i in po.items]
    allowed = [s.value for s in purchasing.TRANSITIONS[po.status]]
    if po.status in (POStatus.approved, POStatus.ordered):
        allowed.append("received")
    return {"id": po.id, "po_number": po.po_number, "supplier_id": po.supplier_id, "supplier_name": po.supplier.name,
            "warehouse_id": po.warehouse_id, "warehouse_name": po.warehouse.name, "status": po.status.value,
            "order_date": po.order_date, "expected_date": po.expected_date, "received_date": po.received_date,
            "notes": po.notes, "source": po.source, "data_origin": po.data_origin.value,
            "total_cost": round(sum(i["line_total"] for i in items), 2),
            "total_units": sum(i["quantity_ordered"] for i in items), "items": items,
            "allowed_transitions": allowed, "created_at": po.created_at, "updated_at": po.updated_at}


def _load(db: Session, po_id: int) -> PurchaseOrder:
    return get_or_404(db, PurchaseOrder, po_id, "Purchase order")


def _bad(e: InventoryError):
    raise HTTPException(400, str(e))


@router.get("")
def list_orders(status: str | None = None, supplier_id: int | None = None, warehouse_id: int | None = None,
                q: str | None = None, db: Session = DB,
                page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=200)):
    stmt = select(PurchaseOrder).options(selectinload(PurchaseOrder.items).selectinload(PurchaseOrderItem.product),
                                         selectinload(PurchaseOrder.supplier), selectinload(PurchaseOrder.warehouse))
    if status:
        statuses = [s for s in status.split(",") if s]
        bad = [s for s in statuses if s not in POStatus.__members__]
        if bad:
            raise HTTPException(422, f"unknown status {bad[0]}")
        stmt = stmt.where(PurchaseOrder.status.in_([POStatus(s) for s in statuses]))
    if supplier_id:
        stmt = stmt.where(PurchaseOrder.supplier_id == supplier_id)
    if warehouse_id:
        stmt = stmt.where(PurchaseOrder.warehouse_id == warehouse_id)
    if q:
        stmt = stmt.join(Supplier).where(or_(PurchaseOrder.po_number.ilike(f"%{q}%"), Supplier.name.ilike(f"%{q}%")))
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = db.scalars(stmt.order_by(PurchaseOrder.id.desc()).offset((page - 1) * page_size).limit(page_size)).all()
    counts = dict(db.execute(select(PurchaseOrder.status, func.count()).group_by(PurchaseOrder.status)).all())
    return {"items": [po_out(o) for o in rows], "total": total, "page": page, "page_size": page_size,
            "status_counts": {s.value: counts.get(s, 0) for s in POStatus}}


@router.get("/{po_id}", response_model=POOut)
def get_order(po_id: int, db: Session = DB):
    return po_out(_load(db, po_id))


@router.post("", response_model=POOut, status_code=201)
def create_order(body: POCreate, db: Session = DB, user: User = CurrentUser):
    try:
        po = purchasing.create_order(db, supplier_id=body.supplier_id, warehouse_id=body.warehouse_id,
                                     items=[i.model_dump() for i in body.items], notes=body.notes,
                                     expected_date=body.expected_date, status=POStatus(body.status), user_id=user.id)
    except InventoryError as e:
        _bad(e)
    db.commit()
    return po_out(po)


@router.put("/{po_id}", response_model=POOut)
def update_order(po_id: int, body: POUpdate, db: Session = DB):
    po = _load(db, po_id)
    try:
        purchasing.update_order(db, po, items=[i.model_dump() for i in body.items] if body.items is not None else None,
                                notes=body.notes, expected_date=body.expected_date,
                                supplier_id=body.supplier_id, warehouse_id=body.warehouse_id)
    except InventoryError as e:
        _bad(e)
    db.commit()
    db.refresh(po)
    return po_out(po)


@router.post("/{po_id}/status", response_model=POOut)
def set_status(po_id: int, body: POStatusIn, db: Session = DB):
    po = _load(db, po_id)
    try:
        purchasing.change_status(db, po, POStatus(body.status))
    except InventoryError as e:
        _bad(e)
    db.commit()
    return po_out(po)


@router.post("/{po_id}/receive", response_model=POOut)
def receive(po_id: int, body: POReceiveIn, db: Session = DB, user: User = CurrentUser):
    po = _load(db, po_id)
    try:
        purchasing.receive(db, po, body.quantities, user.id)
    except InventoryError as e:
        db.rollback()
        _bad(e)
    db.commit()
    return po_out(po)


@router.delete("/{po_id}", status_code=204)
def delete_order(po_id: int, db: Session = DB):
    po = _load(db, po_id)
    if po.status != POStatus.draft:
        raise HTTPException(409, "only draft purchase orders can be deleted; cancel it instead")
    db.delete(po)
    db.commit()


@router.post("/from-recommendations", response_model=list[POOut], status_code=201)
def from_recommendations(body: FromRecommendationsIn, db: Session = DB, user: User = CurrentUser):
    """Group recommended lines by supplier and destination into one purchase order each."""
    groups: dict[tuple[int, int], list[dict]] = {}
    for line in body.lines:
        product = db.get(Product, line.product_id)
        if product is None:
            raise HTTPException(404, f"product {line.product_id} not found")
        if product.supplier_id is None:
            raise HTTPException(400, f"{product.sku} has no supplier; assign one before ordering")
        groups.setdefault((product.supplier_id, line.warehouse_id), []).append(
            {"product_id": line.product_id, "quantity_ordered": line.quantity})
    created = []
    try:
        for (sid, wid), items in groups.items():
            merged: dict[int, int] = {}
            for it in items:
                merged[it["product_id"]] = merged.get(it["product_id"], 0) + it["quantity_ordered"]
            created.append(purchasing.create_order(
                db, supplier_id=sid, warehouse_id=wid, source="recommendation", status=POStatus(body.status),
                items=[{"product_id": k, "quantity_ordered": v} for k, v in merged.items()],
                notes="Created from replenishment recommendations", user_id=user.id))
    except InventoryError as e:
        db.rollback()
        _bad(e)
    db.commit()
    return [po_out(o) for o in created]
