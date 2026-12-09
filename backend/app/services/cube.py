"""In-process cache of daily sales history, invalidated whenever sales change.

Analytics, dashboards and forecasting read ~1M daily rows; loading them once per
change and aggregating with pandas is far faster than re-querying for every chart.
The cache key is a counter bumped in the same transaction as any sales write.
"""

from __future__ import annotations

import threading

import pandas as pd
from sqlalchemy.orm import Session

from ..models import DailySales
from .inventory import sales_version

_lock = threading.Lock()
_cache: dict = {"key": None, "raw": None, "combined": None}


def _load(db: Session, key) -> None:
    # DB-API cursor: plain tuples, no ORM/Row overhead (about 5x faster for ~1M rows)
    dbapi = db.connection().connection.dbapi_connection
    cur = dbapi.cursor()
    try:
        cur.execute(f"SELECT sale_date, product_id, warehouse_id, units, source FROM {DailySales.__tablename__}")
        rows = cur.fetchall()
    finally:
        cur.close()
    df = pd.DataFrame.from_records(rows, columns=["date", "product_id", "warehouse_id", "units", "source"])
    df["date"] = pd.to_datetime(df["date"].astype(str), format="ISO8601")
    df["units"] = df["units"].astype("int64")
    df["source"] = df["source"].astype(str)
    if df.empty or (df["source"] == "dataset").all():
        comb = df[["date", "product_id", "warehouse_id", "units"]]
    else:
        comb = df.groupby(["date", "product_id", "warehouse_id"], as_index=False)["units"].sum()
    comb = comb.sort_values("date", kind="stable").reset_index(drop=True)
    with _lock:
        _cache.update(key=key, raw=df, combined=comb)


def _ensure(db: Session) -> None:
    key = (str(db.bind.url), sales_version(db))
    with _lock:
        if _cache["key"] == key:
            return
    _load(db, key)


def daily_sales(db: Session) -> pd.DataFrame:
    """Columns: date (datetime64), product_id, warehouse_id, units, source. One row per source."""
    _ensure(db)
    return _cache["raw"]


def combined(db: Session) -> pd.DataFrame:
    """Daily units per product and location, all sources summed, sorted by date."""
    _ensure(db)
    return _cache["combined"]


def invalidate() -> None:
    with _lock:
        _cache.update(key=None, raw=None, combined=None)
