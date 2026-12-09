"""Request and response schemas."""

from __future__ import annotations

from datetime import date, datetime
from typing import Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

T = TypeVar("T")


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int
    page_size: int


# ---------- auth ----------
class LoginIn(BaseModel):
    email: str
    password: str


class UserOut(ORM):
    id: int
    email: str
    full_name: str
    role: str


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


# ---------- reference data ----------
class CategoryIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    description: str | None = None


class CategoryOut(ORM):
    id: int
    name: str
    description: str | None
    product_count: int = 0


class SupplierIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    contact_name: str | None = None
    email: EmailStr | None = None
    phone: str | None = Field(default=None, max_length=40)
    address: str | None = None
    lead_time_days: int = Field(default=7, ge=0, le=365)
    notes: str | None = None
    is_active: bool = True

    @field_validator("email", mode="before")
    @classmethod
    def blank_email(cls, v):
        return v or None


class SupplierOut(ORM):
    id: int
    name: str
    contact_name: str | None
    email: str | None
    phone: str | None
    address: str | None
    lead_time_days: int
    notes: str | None
    is_active: bool
    data_origin: str
    product_count: int = 0
    open_po_count: int = 0
    total_purchased: float = 0.0


class WarehouseIn(BaseModel):
    code: str = Field(min_length=1, max_length=20)
    name: str = Field(min_length=1, max_length=120)
    city: str | None = None
    is_active: bool = True


class WarehouseOut(ORM):
    id: int
    code: str
    name: str
    city: str | None
    dataset_store_id: int | None
    is_active: bool
    data_origin: str
    stock_units: int = 0
    stock_value: float = 0.0


# ---------- products ----------
class ProductBase(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    sku: str = Field(min_length=1, max_length=40, pattern=r"^[A-Za-z0-9][A-Za-z0-9\-_.]*$")
    description: str | None = None
    category_id: int | None = None
    supplier_id: int | None = None
    default_warehouse_id: int | None = None
    selling_price: float = Field(ge=0)
    purchase_price: float = Field(ge=0)
    min_stock: int = Field(default=0, ge=0)
    max_stock: int | None = Field(default=None, ge=0)
    reorder_threshold: int = Field(default=0, ge=0)
    lead_time_days: int | None = Field(default=None, ge=0, le=365)
    order_multiple: int = Field(default=1, ge=1)

    @model_validator(mode="after")
    def check_levels(self):
        if self.max_stock is not None and self.max_stock < self.min_stock:
            raise ValueError("maximum stock must be greater than or equal to minimum stock")
        return self


class ProductCreate(ProductBase):
    initial_stock: int = Field(default=0, ge=0)


class ProductUpdate(ProductBase):
    is_active: bool = True


class ProductOut(ORM):
    id: int
    sku: str
    name: str
    description: str | None
    category_id: int | None
    category_name: str | None = None
    supplier_id: int | None
    supplier_name: str | None = None
    default_warehouse_id: int | None
    default_warehouse_name: str | None = None
    selling_price: float
    purchase_price: float
    min_stock: int
    max_stock: int | None
    reorder_threshold: int
    lead_time_days: int | None
    effective_lead_time: int | None = None
    order_multiple: int
    dataset_item_id: int | None
    is_active: bool
    data_origin: str
    on_hand: int = 0
    stock_value: float = 0.0
    status: str | None = None
    created_at: datetime
    updated_at: datetime


# ---------- inventory ----------
class InventoryRow(BaseModel):
    product_id: int
    warehouse_id: int
    sku: str
    product_name: str
    category: str | None
    warehouse_name: str
    on_hand: int
    incoming: int
    unit_cost: float
    stock_value: float
    reorder_point: float | None
    days_of_cover: float | None
    status: str | None
    updated_at: datetime | None


class AdjustIn(BaseModel):
    product_id: int
    warehouse_id: int
    kind: Literal["addition", "reduction", "set"]
    quantity: int = Field(ge=0)
    reason: str | None = Field(default=None, max_length=500)


class MovementOut(BaseModel):
    id: int
    product_id: int
    sku: str
    product_name: str
    warehouse_id: int
    warehouse_name: str
    movement_type: str
    quantity: int
    balance_after: int
    unit_cost: float | None
    reference_type: str | None
    reference_id: int | None
    reason: str | None
    business_date: date
    created_by: str | None
    data_origin: str
    created_at: datetime


class SaleIn(BaseModel):
    product_id: int
    warehouse_id: int
    quantity: int = Field(gt=0)
    unit_price: float | None = Field(default=None, ge=0)
    customer_ref: str | None = Field(default=None, max_length=120)


class SaleOut(BaseModel):
    id: int
    product_id: int
    sku: str
    product_name: str
    warehouse_id: int
    warehouse_name: str
    quantity: int
    unit_price: float
    total: float
    sale_date: date
    customer_ref: str | None
    created_at: datetime
    on_hand_after: int | None = None


# ---------- purchase orders ----------
POStatusLit = Literal["draft", "pending", "approved", "ordered", "received", "cancelled"]


class POItemIn(BaseModel):
    product_id: int
    quantity_ordered: int = Field(gt=0)
    unit_cost: float | None = Field(default=None, ge=0)


class POCreate(BaseModel):
    supplier_id: int
    warehouse_id: int
    items: list[POItemIn] = Field(min_length=1)
    notes: str | None = None
    expected_date: date | None = None
    status: Literal["draft", "pending"] = "draft"


class POUpdate(BaseModel):
    supplier_id: int | None = None
    warehouse_id: int | None = None
    items: list[POItemIn] | None = None
    notes: str | None = None
    expected_date: date | None = None


class POStatusIn(BaseModel):
    status: POStatusLit


class POReceiveIn(BaseModel):
    # item id -> quantity received now; omit to receive everything outstanding
    quantities: dict[int, int] | None = None


class POItemOut(BaseModel):
    id: int
    product_id: int
    sku: str
    product_name: str
    quantity_ordered: int
    quantity_received: int
    unit_cost: float
    line_total: float


class POOut(BaseModel):
    id: int
    po_number: str
    supplier_id: int
    supplier_name: str
    warehouse_id: int
    warehouse_name: str
    status: str
    order_date: date
    expected_date: date | None
    received_date: date | None
    notes: str | None
    source: str
    data_origin: str
    total_cost: float
    total_units: int
    items: list[POItemOut]
    allowed_transitions: list[str]
    created_at: datetime
    updated_at: datetime


class FromRecommendationsIn(BaseModel):
    lines: list["RecLineIn"] = Field(min_length=1)
    status: Literal["draft", "pending"] = "draft"


class RecLineIn(BaseModel):
    product_id: int
    warehouse_id: int
    quantity: int = Field(gt=0)


FromRecommendationsIn.model_rebuild()


# ---------- settings ----------
class SettingsIn(BaseModel):
    business_name: str | None = Field(default=None, min_length=1, max_length=120)
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    timezone: str | None = None
    business_date: date | None = None
    default_forecast_horizon: Literal[7, 14, 30, 60, 90] | None = None
    forecast_interval: Literal[80, 95] | None = None
    service_level: float | None = Field(default=None, ge=0.5, le=0.999)
    safety_stock_method: Literal["service_level", "days_of_cover"] | None = None
    safety_stock_days: int | None = Field(default=None, ge=0, le=180)
    review_period_days: int | None = Field(default=None, ge=1, le=90)
    overstock_days: int | None = Field(default=None, ge=14, le=365)
    low_stock_buffer_pct: int | None = Field(default=None, ge=0, le=200)
    include_draft_po_as_incoming: bool | None = None
    allow_negative_stock: bool | None = None


class NotificationOut(ORM):
    id: int
    kind: str
    severity: str
    title: str
    message: str
    link: str | None
    is_read: bool
    created_at: datetime
