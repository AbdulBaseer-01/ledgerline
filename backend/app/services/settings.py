"""Application settings stored in the database, with typed defaults."""

from datetime import date

from sqlalchemy.orm import Session

from ..models import AppSetting

DEFAULTS: dict = {
    "business_name": "Northwind Provisions",
    "currency": "USD",
    "timezone": "UTC",
    # The demo runs on the dataset's own timeline: the first day after the last real observation.
    "business_date": "2018-01-01",
    "default_forecast_horizon": 30,
    "forecast_interval": 80,          # 80 or 95: band shown by default
    "service_level": 0.95,            # target probability of not stocking out during lead time
    "safety_stock_method": "service_level",  # service_level | days_of_cover
    "safety_stock_days": 5,           # used by days_of_cover
    "review_period_days": 7,          # order-up-to covers lead time + review period
    "overstock_days": 90,             # stock beyond this many days of forecast demand is excess
    "low_stock_buffer_pct": 25,       # "Low" when position <= reorder point x (1 + buffer)
    "include_draft_po_as_incoming": True,
    "allow_negative_stock": False,
}

ALLOWED_KEYS = set(DEFAULTS)


def get_all(db: Session) -> dict:
    stored = {s.key: s.value for s in db.query(AppSetting).all()}
    return {**DEFAULTS, **{k: v for k, v in stored.items() if k in ALLOWED_KEYS}}


def get(db: Session, key: str):
    row = db.get(AppSetting, key)
    return row.value if row is not None else DEFAULTS[key]


def business_date(db: Session) -> date:
    return date.fromisoformat(str(get(db, "business_date")))


def update(db: Session, values: dict) -> dict:
    for k, v in values.items():
        if k not in ALLOWED_KEYS:
            raise KeyError(k)
        row = db.get(AppSetting, k)
        if row is None:
            db.add(AppSetting(key=k, value=v))
        else:
            row.value = v
    db.flush()
    return get_all(db)
