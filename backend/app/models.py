"""Database models."""

from __future__ import annotations

import enum
from datetime import date, datetime, timezone

from sqlalchemy import (JSON, Boolean, CheckConstraint, Date, DateTime, Enum, Float, ForeignKey,
                        Index, Integer, Numeric, String, Text, UniqueConstraint)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow,
                                                 nullable=False)


class DataOrigin(str, enum.Enum):
    """Where a record came from. Keeps real source data apart from simulated demo data."""
    dataset = "dataset"   # documented public dataset (real observations)
    demo = "demo"         # simulated operational demo data created by the seed script
    user = "user"         # entered through the application


class MovementType(str, enum.Enum):
    opening_balance = "opening_balance"
    addition = "addition"
    reduction = "reduction"
    adjustment = "adjustment"
    sale = "sale"
    purchase_receipt = "purchase_receipt"


class POStatus(str, enum.Enum):
    draft = "draft"
    pending = "pending"
    approved = "approved"
    ordered = "ordered"
    received = "received"
    cancelled = "cancelled"


OPEN_PO_STATUSES = (POStatus.draft, POStatus.pending, POStatus.approved, POStatus.ordered)


class ModelStatus(str, enum.Enum):
    training = "training"
    active = "active"
    archived = "archived"
    failed = "failed"


def _enum(e):
    return Enum(e, native_enum=False, length=32, validate_strings=True)


class User(TimestampMixin, Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(120))
    hashed_password: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(32), default="admin")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class Category(TimestampMixin, Base):
    __tablename__ = "categories"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80), unique=True)
    description: Mapped[str | None] = mapped_column(Text)
    products: Mapped[list[Product]] = relationship(back_populates="category")


class Supplier(TimestampMixin, Base):
    __tablename__ = "suppliers"
    __table_args__ = (CheckConstraint("lead_time_days >= 0", name="ck_supplier_lead_time"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True)
    contact_name: Mapped[str | None] = mapped_column(String(120))
    email: Mapped[str | None] = mapped_column(String(255))
    phone: Mapped[str | None] = mapped_column(String(40))
    address: Mapped[str | None] = mapped_column(Text)
    lead_time_days: Mapped[int] = mapped_column(Integer, default=7)
    notes: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    data_origin: Mapped[DataOrigin] = mapped_column(_enum(DataOrigin), default=DataOrigin.user)
    products: Mapped[list[Product]] = relationship(back_populates="supplier")


class Warehouse(TimestampMixin, Base):
    __tablename__ = "warehouses"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(20), unique=True)
    name: Mapped[str] = mapped_column(String(120))
    city: Mapped[str | None] = mapped_column(String(120))
    # Store number in the source dataset; links this location to model forecasts.
    dataset_store_id: Mapped[int | None] = mapped_column(Integer, unique=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    data_origin: Mapped[DataOrigin] = mapped_column(_enum(DataOrigin), default=DataOrigin.user)


class Product(TimestampMixin, Base):
    __tablename__ = "products"
    __table_args__ = (
        CheckConstraint("selling_price >= 0", name="ck_product_selling_price"),
        CheckConstraint("purchase_price >= 0", name="ck_product_purchase_price"),
        CheckConstraint("min_stock >= 0", name="ck_product_min_stock"),
        CheckConstraint("max_stock IS NULL OR max_stock >= min_stock", name="ck_product_max_stock"),
        CheckConstraint("order_multiple >= 1", name="ck_product_order_multiple"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    sku: Mapped[str] = mapped_column(String(40), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(160), index=True)
    description: Mapped[str | None] = mapped_column(Text)
    category_id: Mapped[int | None] = mapped_column(ForeignKey("categories.id", ondelete="SET NULL"), index=True)
    supplier_id: Mapped[int | None] = mapped_column(ForeignKey("suppliers.id", ondelete="SET NULL"), index=True)
    default_warehouse_id: Mapped[int | None] = mapped_column(ForeignKey("warehouses.id", ondelete="SET NULL"))
    selling_price: Mapped[float] = mapped_column(Numeric(12, 2), default=0)
    purchase_price: Mapped[float] = mapped_column(Numeric(12, 2), default=0)
    min_stock: Mapped[int] = mapped_column(Integer, default=0)
    max_stock: Mapped[int | None] = mapped_column(Integer)
    reorder_threshold: Mapped[int] = mapped_column(Integer, default=0)
    lead_time_days: Mapped[int | None] = mapped_column(Integer)  # overrides supplier lead time
    order_multiple: Mapped[int] = mapped_column(Integer, default=1)
    # Item number in the source dataset; links this product to model forecasts.
    dataset_item_id: Mapped[int | None] = mapped_column(Integer, unique=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    data_origin: Mapped[DataOrigin] = mapped_column(_enum(DataOrigin), default=DataOrigin.user)

    category: Mapped[Category | None] = relationship(back_populates="products")
    supplier: Mapped[Supplier | None] = relationship(back_populates="products")
    default_warehouse: Mapped[Warehouse | None] = relationship()
    inventory: Mapped[list[Inventory]] = relationship(back_populates="product", cascade="all, delete-orphan")


class Inventory(Base):
    __tablename__ = "inventory"
    __table_args__ = (UniqueConstraint("product_id", "warehouse_id", name="uq_inventory_product_warehouse"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"), index=True)
    warehouse_id: Mapped[int] = mapped_column(ForeignKey("warehouses.id", ondelete="RESTRICT"), index=True)
    on_hand: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    product: Mapped[Product] = relationship(back_populates="inventory")
    warehouse: Mapped[Warehouse] = relationship()


class StockMovement(Base):
    """Immutable ledger. Every change to Inventory.on_hand writes exactly one row."""
    __tablename__ = "stock_movements"
    __table_args__ = (
        CheckConstraint("quantity <> 0", name="ck_movement_nonzero"),
        Index("ix_movement_product_wh_created", "product_id", "warehouse_id", "created_at"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"), index=True)
    warehouse_id: Mapped[int] = mapped_column(ForeignKey("warehouses.id", ondelete="RESTRICT"), index=True)
    movement_type: Mapped[MovementType] = mapped_column(_enum(MovementType), index=True)
    quantity: Mapped[int] = mapped_column(Integer)  # signed: + into stock, - out of stock
    balance_after: Mapped[int] = mapped_column(Integer)
    unit_cost: Mapped[float | None] = mapped_column(Numeric(12, 2))
    reference_type: Mapped[str | None] = mapped_column(String(40))
    reference_id: Mapped[int | None] = mapped_column(Integer)
    reason: Mapped[str | None] = mapped_column(Text)
    business_date: Mapped[date] = mapped_column(Date, index=True)
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    data_origin: Mapped[DataOrigin] = mapped_column(_enum(DataOrigin), default=DataOrigin.user)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)

    product: Mapped[Product] = relationship()
    warehouse: Mapped[Warehouse] = relationship()
    created_by: Mapped[User | None] = relationship()


class SalesTransaction(Base):
    """A sale recorded through the application (creates a stock movement)."""
    __tablename__ = "sales_transactions"
    __table_args__ = (CheckConstraint("quantity > 0", name="ck_sale_quantity"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"), index=True)
    warehouse_id: Mapped[int] = mapped_column(ForeignKey("warehouses.id", ondelete="RESTRICT"), index=True)
    quantity: Mapped[int] = mapped_column(Integer)
    unit_price: Mapped[float] = mapped_column(Numeric(12, 2))
    total: Mapped[float] = mapped_column(Numeric(14, 2))
    sale_date: Mapped[date] = mapped_column(Date, index=True)
    customer_ref: Mapped[str | None] = mapped_column(String(120))
    stock_movement_id: Mapped[int | None] = mapped_column(ForeignKey("stock_movements.id", ondelete="SET NULL"))
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    data_origin: Mapped[DataOrigin] = mapped_column(_enum(DataOrigin), default=DataOrigin.user)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    product: Mapped[Product] = relationship()
    warehouse: Mapped[Warehouse] = relationship()


class DailySales(Base):
    """Daily units per product and location: the history the forecaster learns from.

    source=dataset rows are the real observations from the documented dataset;
    source=user rows are aggregates of sales recorded in the application.
    """
    __tablename__ = "daily_sales"
    __table_args__ = (
        UniqueConstraint("sale_date", "product_id", "warehouse_id", "source", name="uq_daily_sales_key"),
        CheckConstraint("units >= 0", name="ck_daily_units"),
        Index("ix_daily_sales_product_date", "product_id", "sale_date"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    sale_date: Mapped[date] = mapped_column(Date, index=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"))
    warehouse_id: Mapped[int] = mapped_column(ForeignKey("warehouses.id", ondelete="RESTRICT"), index=True)
    units: Mapped[int] = mapped_column(Integer)
    source: Mapped[DataOrigin] = mapped_column(_enum(DataOrigin))


class PurchaseOrder(TimestampMixin, Base):
    __tablename__ = "purchase_orders"
    id: Mapped[int] = mapped_column(primary_key=True)
    po_number: Mapped[str] = mapped_column(String(30), unique=True)
    supplier_id: Mapped[int] = mapped_column(ForeignKey("suppliers.id", ondelete="RESTRICT"), index=True)
    warehouse_id: Mapped[int] = mapped_column(ForeignKey("warehouses.id", ondelete="RESTRICT"), index=True)
    status: Mapped[POStatus] = mapped_column(_enum(POStatus), default=POStatus.draft, index=True)
    order_date: Mapped[date] = mapped_column(Date)
    expected_date: Mapped[date | None] = mapped_column(Date)
    received_date: Mapped[date | None] = mapped_column(Date)
    notes: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(32), default="manual")  # manual | recommendation
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    data_origin: Mapped[DataOrigin] = mapped_column(_enum(DataOrigin), default=DataOrigin.user)

    supplier: Mapped[Supplier] = relationship()
    warehouse: Mapped[Warehouse] = relationship()
    items: Mapped[list[PurchaseOrderItem]] = relationship(back_populates="order", cascade="all, delete-orphan",
                                                          order_by="PurchaseOrderItem.id")


class PurchaseOrderItem(Base):
    __tablename__ = "purchase_order_items"
    __table_args__ = (
        CheckConstraint("quantity_ordered > 0", name="ck_poi_qty"),
        CheckConstraint("quantity_received >= 0", name="ck_poi_received"),
        UniqueConstraint("order_id", "product_id", name="uq_poi_order_product"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("purchase_orders.id", ondelete="CASCADE"), index=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id", ondelete="RESTRICT"), index=True)
    quantity_ordered: Mapped[int] = mapped_column(Integer)
    quantity_received: Mapped[int] = mapped_column(Integer, default=0)
    unit_cost: Mapped[float] = mapped_column(Numeric(12, 2))

    order: Mapped[PurchaseOrder] = relationship(back_populates="items")
    product: Mapped[Product] = relationship()


class ModelVersion(Base):
    __tablename__ = "model_versions"
    id: Mapped[int] = mapped_column(primary_key=True)
    version: Mapped[str] = mapped_column(String(40), unique=True)
    name: Mapped[str] = mapped_column(String(120))
    algorithm: Mapped[str | None] = mapped_column(String(120))
    candidate: Mapped[str | None] = mapped_column(String(60))
    status: Mapped[ModelStatus] = mapped_column(_enum(ModelStatus), index=True)
    dataset_name: Mapped[str | None] = mapped_column(String(255))
    dataset_source: Mapped[str | None] = mapped_column(Text)
    training_records: Mapped[int | None] = mapped_column(Integer)
    train_start: Mapped[date | None] = mapped_column(Date)
    train_end: Mapped[date | None] = mapped_column(Date)
    validation_start: Mapped[date | None] = mapped_column(Date)
    validation_end: Mapped[date | None] = mapped_column(Date)
    artifact_path: Mapped[str | None] = mapped_column(Text)
    params: Mapped[dict | None] = mapped_column(JSON)
    details: Mapped[dict | None] = mapped_column(JSON)  # comparison, intervals, importance, folds
    duration_seconds: Mapped[float | None] = mapped_column(Float)
    trigger: Mapped[str] = mapped_column(String(32), default="cli")  # cli | api
    error: Mapped[str | None] = mapped_column(Text)
    trained_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    # four-engine architecture: which engine this version is, the training suite that produced it,
    # and which kind of data it was evaluated on (public | synthetic | business)
    engine: Mapped[str] = mapped_column(String(20), default="baseline", index=True)
    suite: Mapped[str | None] = mapped_column(String(40), index=True)
    benchmark: Mapped[str] = mapped_column(String(20), default="public")
    dataset_key: Mapped[str | None] = mapped_column(String(80))
    test_start: Mapped[date | None] = mapped_column(Date)
    test_end: Mapped[date | None] = mapped_column(Date)

    metrics: Mapped[list[ModelMetric]] = relationship(back_populates="model_version", cascade="all, delete-orphan")


class ModelMetric(Base):
    __tablename__ = "model_metrics"
    __table_args__ = (Index("ix_metric_version_candidate", "model_version_id", "candidate"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    model_version_id: Mapped[int] = mapped_column(ForeignKey("model_versions.id", ondelete="CASCADE"))
    candidate: Mapped[str] = mapped_column(String(60))
    scope: Mapped[str] = mapped_column(String(40))  # overall | fold1 | d1-7 ...
    metric: Mapped[str] = mapped_column(String(20))  # mae | rmse | wape | smape | bias
    value: Mapped[float] = mapped_column(Float)
    is_selected: Mapped[bool] = mapped_column(Boolean, default=False)

    model_version: Mapped[ModelVersion] = relationship(back_populates="metrics")


class ForecastRun(Base):
    __tablename__ = "forecast_runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    model_version_id: Mapped[int | None] = mapped_column(ForeignKey("model_versions.id", ondelete="SET NULL"))
    origin_date: Mapped[date] = mapped_column(Date)
    horizon_days: Mapped[int] = mapped_column(Integer)
    series_count: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(20), default="completed")
    error: Mapped[str | None] = mapped_column(Text)
    duration_seconds: Mapped[float | None] = mapped_column(Float)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)

    model_version: Mapped[ModelVersion | None] = relationship()


class Forecast(Base):
    __tablename__ = "forecasts"
    __table_args__ = (Index("ix_forecast_run_product_wh", "run_id", "product_id", "warehouse_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("forecast_runs.id", ondelete="CASCADE"))
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"), index=True)
    warehouse_id: Mapped[int] = mapped_column(ForeignKey("warehouses.id", ondelete="CASCADE"))
    forecast_date: Mapped[date] = mapped_column(Date)
    step: Mapped[int] = mapped_column(Integer)
    method: Mapped[str] = mapped_column(String(24), default="model")  # model | recent_average
    yhat: Mapped[float] = mapped_column(Float)
    lo80: Mapped[float] = mapped_column(Float)
    hi80: Mapped[float] = mapped_column(Float)
    lo95: Mapped[float] = mapped_column(Float)
    hi95: Mapped[float] = mapped_column(Float)


class Notification(Base):
    __tablename__ = "notifications"
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(40), index=True)  # stock_critical | po_received | model_trained ...
    severity: Mapped[str] = mapped_column(String(16), default="info")  # info | warning | critical | success
    title: Mapped[str] = mapped_column(String(200))
    message: Mapped[str] = mapped_column(Text)
    link: Mapped[str | None] = mapped_column(String(200))
    dedupe_key: Mapped[str | None] = mapped_column(String(120), index=True)
    is_read: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class Dataset(Base):
    """A dataset models can be trained on: the public benchmark, the app's own history, or generated data."""

    __tablename__ = "datasets"
    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String(80), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(32))  # public | business | synthetic_retail | synthetic_urban
    synthetic: Mapped[bool] = mapped_column(Boolean, default=False)
    path: Mapped[str | None] = mapped_column(Text)
    seed: Mapped[int | None] = mapped_column(Integer)
    config: Mapped[dict | None] = mapped_column(JSON)
    summary: Mapped[dict | None] = mapped_column(JSON)
    provenance: Mapped[dict | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class TrainingJob(Base):
    """A background training run of the four-engine suite."""

    __tablename__ = "training_jobs"
    id: Mapped[int] = mapped_column(primary_key=True)
    dataset_key: Mapped[str] = mapped_column(String(80))
    benchmark: Mapped[str] = mapped_column(String(20))
    budget: Mapped[str] = mapped_column(String(20), default="standard")
    status: Mapped[str] = mapped_column(String(20), default="running", index=True)  # running | completed | failed
    stage: Mapped[str | None] = mapped_column(String(200))
    progress: Mapped[float] = mapped_column(Float, default=0.0)
    suite: Mapped[str | None] = mapped_column(String(40))
    production: Mapped[str | None] = mapped_column(String(20))
    message: Mapped[str | None] = mapped_column(Text)
    error: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PromotionDecision(Base):
    """A production-model decision: what was compared, on which validation scores, and why."""

    __tablename__ = "promotion_decisions"
    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    trigger: Mapped[str] = mapped_column(String(20))            # suite | retrain | manual
    outcome: Mapped[str] = mapped_column(String(20))            # promote | retain | manual | ineligible
    suite: Mapped[str | None] = mapped_column(String(40))
    benchmark: Mapped[str | None] = mapped_column(String(20))
    incumbent_version: Mapped[str | None] = mapped_column(String(40))
    incumbent_engine: Mapped[str | None] = mapped_column(String(20))
    challenger_version: Mapped[str | None] = mapped_column(String(40))
    challenger_engine: Mapped[str | None] = mapped_column(String(20))
    selected_version: Mapped[str | None] = mapped_column(String(40))
    margin_wape: Mapped[float | None] = mapped_column(Float)
    require_every_window: Mapped[bool | None] = mapped_column(Boolean)
    improvement_wape: Mapped[float | None] = mapped_column(Float)
    validation: Mapped[dict | None] = mapped_column(JSON)       # {model: {wape, windows}} on validation only
    reason: Mapped[str] = mapped_column(Text)
    actor: Mapped[str | None] = mapped_column(String(255))


class AppSetting(Base):
    __tablename__ = "app_settings"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[dict | list | str | int | float | bool | None] = mapped_column(JSON)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
