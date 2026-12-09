"""Inventory ledger. All stock changes go through ``apply_movement``.

Inventory.on_hand is never written anywhere else, so the movement history always
explains the current balance: on_hand == sum(movement.quantity).
"""

from __future__ import annotations

from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import (AppSetting, DailySales, DataOrigin, Inventory, MovementType, Product,
                      SalesTransaction, StockMovement, Warehouse)
from . import settings as settings_svc


class InventoryError(ValueError):
    """Business-rule violation (maps to HTTP 400/409)."""


class InsufficientStock(InventoryError):
    pass


SALES_VERSION_KEY = "_sales_version"


def bump_sales_version(db: Session) -> None:
    row = db.get(AppSetting, SALES_VERSION_KEY)
    if row is None:
        db.add(AppSetting(key=SALES_VERSION_KEY, value=1))
    else:
        row.value = int(row.value or 0) + 1


def sales_version(db: Session) -> int:
    row = db.get(AppSetting, SALES_VERSION_KEY)
    return int(row.value) if row is not None else 0


def get_or_create_inventory(db: Session, product_id: int, warehouse_id: int, lock: bool = True) -> Inventory:
    stmt = select(Inventory).where(Inventory.product_id == product_id, Inventory.warehouse_id == warehouse_id)
    if lock and db.bind.dialect.name == "postgresql":
        stmt = stmt.with_for_update()
    inv = db.scalars(stmt).first()
    if inv is None:
        if db.get(Product, product_id) is None:
            raise InventoryError(f"product {product_id} does not exist")
        if db.get(Warehouse, warehouse_id) is None:
            raise InventoryError(f"warehouse {warehouse_id} does not exist")
        inv = Inventory(product_id=product_id, warehouse_id=warehouse_id, on_hand=0)
        db.add(inv)
        db.flush()
    return inv


def apply_movement(db: Session, *, product_id: int, warehouse_id: int, quantity: int,
                   movement_type: MovementType, business_date: date, reason: str | None = None,
                   reference_type: str | None = None, reference_id: int | None = None,
                   unit_cost: float | None = None, user_id: int | None = None,
                   origin: DataOrigin = DataOrigin.user) -> StockMovement:
    if quantity == 0:
        raise InventoryError("movement quantity must not be zero")
    inv = get_or_create_inventory(db, product_id, warehouse_id)
    new_balance = inv.on_hand + quantity
    if new_balance < 0 and not settings_svc.get(db, "allow_negative_stock"):
        raise InsufficientStock(
            f"insufficient stock: {inv.on_hand} on hand, movement needs {-quantity}")
    inv.on_hand = new_balance
    mv = StockMovement(product_id=product_id, warehouse_id=warehouse_id, movement_type=movement_type,
                       quantity=quantity, balance_after=new_balance, unit_cost=unit_cost,
                       reference_type=reference_type, reference_id=reference_id, reason=reason,
                       business_date=business_date, created_by_id=user_id, data_origin=origin)
    db.add(mv)
    db.flush()
    return mv


def adjust_stock(db: Session, *, product_id: int, warehouse_id: int, kind: str, quantity: int,
                 reason: str | None, user_id: int | None) -> StockMovement:
    """kind: addition (+qty), reduction (-qty) or set (count correction to an absolute level)."""
    bdate = settings_svc.business_date(db)
    if kind == "addition":
        if quantity <= 0:
            raise InventoryError("addition quantity must be positive")
        return apply_movement(db, product_id=product_id, warehouse_id=warehouse_id, quantity=quantity,
                              movement_type=MovementType.addition, business_date=bdate, reason=reason,
                              user_id=user_id)
    if kind == "reduction":
        if quantity <= 0:
            raise InventoryError("reduction quantity must be positive")
        return apply_movement(db, product_id=product_id, warehouse_id=warehouse_id, quantity=-quantity,
                              movement_type=MovementType.reduction, business_date=bdate, reason=reason,
                              user_id=user_id)
    if kind == "set":
        if quantity < 0:
            raise InventoryError("counted quantity cannot be negative")
        inv = get_or_create_inventory(db, product_id, warehouse_id)
        delta = quantity - inv.on_hand
        if delta == 0:
            raise InventoryError(f"stock is already {quantity}; nothing to adjust")
        return apply_movement(db, product_id=product_id, warehouse_id=warehouse_id, quantity=delta,
                              movement_type=MovementType.adjustment, business_date=bdate,
                              reason=reason or "Stock count correction", user_id=user_id)
    raise InventoryError(f"unknown adjustment kind '{kind}'")


def record_sale(db: Session, *, product_id: int, warehouse_id: int, quantity: int,
                unit_price: float | None, sale_date: date | None, customer_ref: str | None,
                user_id: int | None, origin: DataOrigin = DataOrigin.user) -> SalesTransaction:
    if quantity <= 0:
        raise InventoryError("sale quantity must be positive")
    product = db.get(Product, product_id)
    if product is None:
        raise InventoryError(f"product {product_id} does not exist")
    price = float(product.selling_price) if unit_price is None else float(unit_price)
    sdate = sale_date or settings_svc.business_date(db)
    mv = apply_movement(db, product_id=product_id, warehouse_id=warehouse_id, quantity=-quantity,
                        movement_type=MovementType.sale, business_date=sdate,
                        reason=f"Sale{' to ' + customer_ref if customer_ref else ''}", user_id=user_id,
                        origin=origin)
    sale = SalesTransaction(product_id=product_id, warehouse_id=warehouse_id, quantity=quantity,
                            unit_price=price, total=round(price * quantity, 2), sale_date=sdate,
                            customer_ref=customer_ref, stock_movement_id=mv.id, created_by_id=user_id,
                            data_origin=origin)
    db.add(sale)
    db.flush()
    mv.reference_type, mv.reference_id = "sale", sale.id
    # keep the daily history (which feeds forecasting and analytics) in step
    row = db.scalars(select(DailySales).where(
        DailySales.sale_date == sdate, DailySales.product_id == product_id,
        DailySales.warehouse_id == warehouse_id, DailySales.source == origin)).first()
    if row is None:
        db.add(DailySales(sale_date=sdate, product_id=product_id, warehouse_id=warehouse_id,
                          units=quantity, source=origin))
    else:
        row.units += quantity
    bump_sales_version(db)
    db.flush()
    return sale
