"""Categories, suppliers and warehouses."""

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..deps import DB, CurrentUser, get_or_404
from ..models import (OPEN_PO_STATUSES, Category, DataOrigin, Inventory, POStatus, Product, PurchaseOrder,
                      PurchaseOrderItem, StockMovement, Supplier, Warehouse)
from ..schemas import CategoryIn, CategoryOut, SupplierIn, SupplierOut, WarehouseIn, WarehouseOut
from .purchase_orders import po_out

router = APIRouter(tags=["catalog"], dependencies=[CurrentUser])


# ---------------- categories ----------------
def _category_out(db: Session, c: Category) -> CategoryOut:
    n = db.scalar(select(func.count()).select_from(Product).where(Product.category_id == c.id,
                                                                  Product.is_active.is_(True)))
    return CategoryOut(id=c.id, name=c.name, description=c.description, product_count=n or 0)


@router.get("/categories", response_model=list[CategoryOut])
def list_categories(db: Session = DB):
    return [_category_out(db, c) for c in db.scalars(select(Category).order_by(Category.name)).all()]


@router.post("/categories", response_model=CategoryOut, status_code=201)
def create_category(body: CategoryIn, db: Session = DB):
    if db.scalars(select(Category).where(func.lower(Category.name) == body.name.strip().lower())).first():
        raise HTTPException(409, f"category '{body.name}' already exists")
    c = Category(name=body.name.strip(), description=body.description)
    db.add(c)
    db.commit()
    return _category_out(db, c)


@router.put("/categories/{category_id}", response_model=CategoryOut)
def update_category(category_id: int, body: CategoryIn, db: Session = DB):
    c = get_or_404(db, Category, category_id, "Category")
    clash = db.scalars(select(Category).where(func.lower(Category.name) == body.name.strip().lower(),
                                              Category.id != category_id)).first()
    if clash:
        raise HTTPException(409, f"category '{body.name}' already exists")
    c.name, c.description = body.name.strip(), body.description
    db.commit()
    return _category_out(db, c)


@router.delete("/categories/{category_id}", status_code=204)
def delete_category(category_id: int, db: Session = DB):
    c = get_or_404(db, Category, category_id, "Category")
    db.delete(c)  # products keep existing with no category (FK ON DELETE SET NULL)
    db.commit()


# ---------------- suppliers ----------------
def _supplier_out(db: Session, s: Supplier) -> SupplierOut:
    out = SupplierOut.model_validate(s)
    out.data_origin = s.data_origin.value
    out.product_count = db.scalar(select(func.count()).select_from(Product)
                                  .where(Product.supplier_id == s.id, Product.is_active.is_(True))) or 0
    out.open_po_count = db.scalar(select(func.count()).select_from(PurchaseOrder)
                                  .where(PurchaseOrder.supplier_id == s.id,
                                         PurchaseOrder.status.in_(OPEN_PO_STATUSES))) or 0
    out.total_purchased = float(db.scalar(
        select(func.coalesce(func.sum(PurchaseOrderItem.quantity_received * PurchaseOrderItem.unit_cost), 0))
        .join(PurchaseOrder).where(PurchaseOrder.supplier_id == s.id)) or 0)
    return out


@router.get("/suppliers", response_model=list[SupplierOut])
def list_suppliers(q: str | None = None, include_inactive: bool = True, db: Session = DB):
    stmt = select(Supplier).order_by(Supplier.name)
    if q:
        stmt = stmt.where(Supplier.name.ilike(f"%{q}%") | Supplier.contact_name.ilike(f"%{q}%"))
    if not include_inactive:
        stmt = stmt.where(Supplier.is_active.is_(True))
    return [_supplier_out(db, s) for s in db.scalars(stmt).all()]


@router.get("/suppliers/{supplier_id}")
def get_supplier(supplier_id: int, db: Session = DB):
    s = get_or_404(db, Supplier, supplier_id, "Supplier")
    products = db.scalars(select(Product).where(Product.supplier_id == s.id).order_by(Product.name)).all()
    orders = db.scalars(select(PurchaseOrder).where(PurchaseOrder.supplier_id == s.id)
                        .order_by(PurchaseOrder.id.desc())).all()
    received = [o for o in orders if o.status == POStatus.received and o.received_date]
    on_time = [o for o in received if o.expected_date and o.received_date <= o.expected_date]
    return {
        "supplier": _supplier_out(db, s),
        "products": [{"id": p.id, "sku": p.sku, "name": p.name, "purchase_price": float(p.purchase_price),
                      "is_active": p.is_active} for p in products],
        "purchase_orders": [po_out(o) for o in orders],
        "stats": {"orders": len(orders), "received": len(received),
                  "on_time_rate": round(100 * len(on_time) / len(received), 1) if received else None},
    }


@router.post("/suppliers", response_model=SupplierOut, status_code=201)
def create_supplier(body: SupplierIn, db: Session = DB):
    if db.scalars(select(Supplier).where(func.lower(Supplier.name) == body.name.strip().lower())).first():
        raise HTTPException(409, f"supplier '{body.name}' already exists")
    s = Supplier(**body.model_dump(), data_origin=DataOrigin.user)
    s.name = s.name.strip()
    db.add(s)
    db.commit()
    return _supplier_out(db, s)


@router.put("/suppliers/{supplier_id}", response_model=SupplierOut)
def update_supplier(supplier_id: int, body: SupplierIn, db: Session = DB):
    s = get_or_404(db, Supplier, supplier_id, "Supplier")
    clash = db.scalars(select(Supplier).where(func.lower(Supplier.name) == body.name.strip().lower(),
                                              Supplier.id != supplier_id)).first()
    if clash:
        raise HTTPException(409, f"supplier '{body.name}' already exists")
    for k, v in body.model_dump().items():
        setattr(s, k, v)
    db.commit()
    return _supplier_out(db, s)


@router.delete("/suppliers/{supplier_id}", status_code=204)
def delete_supplier(supplier_id: int, db: Session = DB):
    s = get_or_404(db, Supplier, supplier_id, "Supplier")
    if db.scalar(select(func.count()).select_from(PurchaseOrder).where(PurchaseOrder.supplier_id == s.id)):
        raise HTTPException(409, "this supplier has purchase orders; mark it inactive instead of deleting it")
    db.delete(s)
    db.commit()


# ---------------- warehouses ----------------
def _warehouse_out(db: Session, w: Warehouse) -> WarehouseOut:
    out = WarehouseOut.model_validate(w)
    out.data_origin = w.data_origin.value
    units, value = db.execute(
        select(func.coalesce(func.sum(Inventory.on_hand), 0),
               func.coalesce(func.sum(Inventory.on_hand * Product.purchase_price), 0))
        .join(Product).where(Inventory.warehouse_id == w.id)).one()
    out.stock_units, out.stock_value = int(units), round(float(value), 2)
    return out


@router.get("/warehouses", response_model=list[WarehouseOut])
def list_warehouses(include_inactive: bool = Query(True), db: Session = DB):
    stmt = select(Warehouse).order_by(Warehouse.code)
    if not include_inactive:
        stmt = stmt.where(Warehouse.is_active.is_(True))
    return [_warehouse_out(db, w) for w in db.scalars(stmt).all()]


@router.post("/warehouses", response_model=WarehouseOut, status_code=201)
def create_warehouse(body: WarehouseIn, db: Session = DB):
    if db.scalars(select(Warehouse).where(func.upper(Warehouse.code) == body.code.strip().upper())).first():
        raise HTTPException(409, f"warehouse code '{body.code}' already exists")
    w = Warehouse(**body.model_dump(), data_origin=DataOrigin.user)
    w.code = w.code.strip().upper()
    db.add(w)
    db.commit()
    return _warehouse_out(db, w)


@router.put("/warehouses/{warehouse_id}", response_model=WarehouseOut)
def update_warehouse(warehouse_id: int, body: WarehouseIn, db: Session = DB):
    w = get_or_404(db, Warehouse, warehouse_id, "Warehouse")
    code = body.code.strip().upper()
    clash = db.scalars(select(Warehouse).where(func.upper(Warehouse.code) == code, Warehouse.id != warehouse_id)).first()
    if clash:
        raise HTTPException(409, f"warehouse code '{body.code}' already exists")
    for k, v in body.model_dump().items():
        setattr(w, k, v)
    w.code = code
    db.commit()
    return _warehouse_out(db, w)


@router.delete("/warehouses/{warehouse_id}", status_code=204)
def delete_warehouse(warehouse_id: int, db: Session = DB):
    w = get_or_404(db, Warehouse, warehouse_id, "Warehouse")
    used = db.scalar(select(func.count()).select_from(StockMovement).where(StockMovement.warehouse_id == w.id)) \
        or db.scalar(select(func.count()).select_from(PurchaseOrder).where(PurchaseOrder.warehouse_id == w.id)) \
        or w.dataset_store_id is not None
    if used:
        raise HTTPException(409, "this location has stock history or orders; mark it inactive instead of deleting it")
    db.query(Inventory).filter(Inventory.warehouse_id == w.id).delete()
    db.delete(w)
    db.commit()
