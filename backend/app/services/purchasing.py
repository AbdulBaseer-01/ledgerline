"""Purchase order lifecycle. Receiving goods writes stock movements through the ledger."""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy.orm import Session

from ..models import (OPEN_PO_STATUSES, MovementType, Notification, POStatus, Product, PurchaseOrder,
                      PurchaseOrderItem, Supplier, Warehouse)
from . import settings as settings_svc
from .inventory import InventoryError, apply_movement

TRANSITIONS: dict[POStatus, set[POStatus]] = {
    POStatus.draft: {POStatus.pending, POStatus.cancelled},
    POStatus.pending: {POStatus.approved, POStatus.draft, POStatus.cancelled},
    POStatus.approved: {POStatus.ordered, POStatus.cancelled},
    POStatus.ordered: {POStatus.cancelled},  # -> received only through receive()
    POStatus.received: set(),
    POStatus.cancelled: set(),
}
EDITABLE = {POStatus.draft, POStatus.pending}


def _validate_items(db: Session, items: list[dict]) -> None:
    if not items:
        raise InventoryError("a purchase order needs at least one item")
    seen = set()
    for it in items:
        if it["product_id"] in seen:
            raise InventoryError("each product can appear only once per purchase order")
        seen.add(it["product_id"])
        if db.get(Product, it["product_id"]) is None:
            raise InventoryError(f"product {it['product_id']} does not exist")
        if it["quantity_ordered"] <= 0:
            raise InventoryError("ordered quantity must be positive")


def create_order(db: Session, *, supplier_id: int, warehouse_id: int, items: list[dict], notes: str | None,
                 expected_date=None, status: POStatus = POStatus.draft, source: str = "manual",
                 user_id: int | None = None) -> PurchaseOrder:
    supplier = db.get(Supplier, supplier_id)
    if supplier is None:
        raise InventoryError(f"supplier {supplier_id} does not exist")
    if db.get(Warehouse, warehouse_id) is None:
        raise InventoryError(f"warehouse {warehouse_id} does not exist")
    if status not in EDITABLE:
        raise InventoryError("new purchase orders start as draft or pending")
    _validate_items(db, items)
    bdate = settings_svc.business_date(db)
    po = PurchaseOrder(po_number="PENDING", supplier_id=supplier_id, warehouse_id=warehouse_id, status=status,
                       order_date=bdate,
                       expected_date=expected_date or bdate + timedelta(days=supplier.lead_time_days),
                       notes=notes, source=source, created_by_id=user_id)
    for it in items:
        product = db.get(Product, it["product_id"])
        cost = it.get("unit_cost")
        po.items.append(PurchaseOrderItem(product_id=it["product_id"], quantity_ordered=it["quantity_ordered"],
                                          unit_cost=float(product.purchase_price) if cost is None else cost))
    db.add(po)
    db.flush()
    po.po_number = f"PO-{bdate.year}-{po.id:05d}"
    db.flush()
    return po


def update_order(db: Session, po: PurchaseOrder, *, items: list[dict] | None, notes: str | None,
                 expected_date=None, supplier_id: int | None = None, warehouse_id: int | None = None) -> PurchaseOrder:
    if po.status not in EDITABLE:
        raise InventoryError(f"a {po.status.value} purchase order can no longer be edited")
    if supplier_id is not None:
        if db.get(Supplier, supplier_id) is None:
            raise InventoryError(f"supplier {supplier_id} does not exist")
        po.supplier_id = supplier_id
    if warehouse_id is not None:
        if db.get(Warehouse, warehouse_id) is None:
            raise InventoryError(f"warehouse {warehouse_id} does not exist")
        po.warehouse_id = warehouse_id
    if notes is not None:
        po.notes = notes
    if expected_date is not None:
        po.expected_date = expected_date
    if items is not None:
        _validate_items(db, items)
        po.items.clear()
        db.flush()
        for it in items:
            product = db.get(Product, it["product_id"])
            cost = it.get("unit_cost")
            po.items.append(PurchaseOrderItem(product_id=it["product_id"], quantity_ordered=it["quantity_ordered"],
                                              unit_cost=float(product.purchase_price) if cost is None else cost))
    db.flush()
    return po


def change_status(db: Session, po: PurchaseOrder, new_status: POStatus) -> PurchaseOrder:
    if new_status == POStatus.received:
        raise InventoryError("use the receive action to mark goods as received")
    if new_status not in TRANSITIONS[po.status]:
        raise InventoryError(f"cannot move a purchase order from {po.status.value} to {new_status.value}")
    if new_status == POStatus.cancelled and any(i.quantity_received for i in po.items):
        raise InventoryError("cannot cancel an order that has already been partly received")
    po.status = new_status
    db.flush()
    return po


def receive(db: Session, po: PurchaseOrder, quantities: dict[int, int] | None, user_id: int | None) -> PurchaseOrder:
    """Receive goods. quantities maps item id -> units received now; None receives everything outstanding."""
    if po.status not in (POStatus.approved, POStatus.ordered):
        raise InventoryError(f"only approved or ordered purchase orders can be received (status: {po.status.value})")
    bdate = settings_svc.business_date(db)
    received_any = False
    for item in po.items:
        outstanding = item.quantity_ordered - item.quantity_received
        qty = outstanding if quantities is None else int(quantities.get(item.id, 0))
        if qty < 0:
            raise InventoryError("received quantity cannot be negative")
        if qty > outstanding:
            raise InventoryError(f"cannot receive {qty} of {item.product.sku}: only {outstanding} outstanding")
        if qty == 0:
            continue
        apply_movement(db, product_id=item.product_id, warehouse_id=po.warehouse_id, quantity=qty,
                       movement_type=MovementType.purchase_receipt, business_date=bdate,
                       reason=f"Received on {po.po_number}", reference_type="purchase_order",
                       reference_id=po.id, unit_cost=float(item.unit_cost), user_id=user_id)
        item.quantity_received += qty
        received_any = True
    if not received_any:
        raise InventoryError("nothing to receive")
    if all(i.quantity_received >= i.quantity_ordered for i in po.items):
        po.status = POStatus.received
        po.received_date = bdate
        db.add(Notification(kind="po_received", severity="success", title=f"{po.po_number} received",
                            message=f"{sum(i.quantity_received for i in po.items):,} units from "
                                    f"{po.supplier.name} added to {po.warehouse.name}.",
                            link=f"/purchase-orders?id={po.id}"))
    else:
        po.status = POStatus.ordered
    db.flush()
    return po


def incoming_by_product_warehouse(db: Session, include_draft: bool) -> dict[tuple[int, int], int]:
    """Outstanding units on open purchase orders, keyed by (product_id, warehouse_id)."""
    statuses = [s for s in OPEN_PO_STATUSES if include_draft or s != POStatus.draft]
    rows = (db.query(PurchaseOrderItem.product_id, PurchaseOrder.warehouse_id,
                     PurchaseOrderItem.quantity_ordered, PurchaseOrderItem.quantity_received)
            .join(PurchaseOrder).filter(PurchaseOrder.status.in_(statuses)).all())
    out: dict[tuple[int, int], int] = {}
    for pid, wid, q, r in rows:
        out[(pid, wid)] = out.get((pid, wid), 0) + max(q - r, 0)
    return out
