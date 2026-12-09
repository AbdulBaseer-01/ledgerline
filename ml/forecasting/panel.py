"""Loading, cleaning and reshaping sales data into a dense series x day panel."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

REQUIRED_COLUMNS = ("date", "store", "item", "sales")


@dataclass
class CleaningReport:
    input_rows: int = 0
    missing_values_dropped: int = 0
    duplicate_rows_merged: int = 0
    negative_sales_clipped: int = 0
    zero_sales_rows: int = 0
    missing_dates_filled: int = 0
    series: int = 0
    date_start: str | None = None
    date_end: str | None = None
    outliers_flagged: int = 0
    outlier_rule: str = "value > Q3 + 3*IQR of the series (flagged, not removed)"
    output_rows: int = 0

    def as_dict(self) -> dict:
        return dict(self.__dict__)


@dataclass
class Panel:
    """Dense daily sales matrix.

    Y[s, t] is units sold by series s on dates[t]. Each series is one
    (store, item) pair. Missing days are filled with zero sales.
    """

    Y: np.ndarray
    dates: pd.DatetimeIndex
    store_ids: np.ndarray
    item_ids: np.ndarray
    report: CleaningReport = field(default_factory=CleaningReport)

    @property
    def n_series(self) -> int:
        return self.Y.shape[0]

    @property
    def n_days(self) -> int:
        return self.Y.shape[1]

    def slice_until(self, end_exclusive: int) -> "Panel":
        return Panel(self.Y[:, :end_exclusive].copy(), self.dates[:end_exclusive],
                     self.store_ids, self.item_ids, self.report)

    def to_long(self) -> pd.DataFrame:
        s, t = np.meshgrid(np.arange(self.n_series), np.arange(self.n_days), indexing="ij")
        return pd.DataFrame({
            "date": self.dates[t.ravel()],
            "store": self.store_ids[s.ravel()],
            "item": self.item_ids[s.ravel()],
            "sales": self.Y.ravel(),
        })


def load_csv(path: str | Path) -> pd.DataFrame:
    df = pd.read_csv(path)
    missing = [c for c in REQUIRED_COLUMNS if c not in df.columns]
    if missing:
        raise ValueError(f"dataset is missing columns: {missing}")
    return df[list(REQUIRED_COLUMNS)]


def clean_sales(df: pd.DataFrame) -> tuple[pd.DataFrame, CleaningReport]:
    """Validate and clean a long sales table. Returns the clean frame and a report."""
    rep = CleaningReport(input_rows=len(df))
    df = df.copy()
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    df["sales"] = pd.to_numeric(df["sales"], errors="coerce")
    before = len(df)
    df = df.dropna(subset=list(REQUIRED_COLUMNS))
    rep.missing_values_dropped = before - len(df)
    df["store"] = df["store"].astype(int)
    df["item"] = df["item"].astype(int)
    df["date"] = df["date"].dt.normalize()

    neg = df["sales"] < 0
    rep.negative_sales_clipped = int(neg.sum())
    df.loc[neg, "sales"] = 0

    # Duplicate (date, store, item) keys are summed: a key can legitimately be
    # reported in several transactions (the in-app source writes one row per day).
    dup = df.duplicated(["date", "store", "item"], keep=False)
    if dup.any():
        n_extra = int(df.duplicated(["date", "store", "item"]).sum())
        df = df.groupby(["date", "store", "item"], as_index=False)["sales"].sum()
        rep.duplicate_rows_merged = n_extra
    rep.zero_sales_rows = int((df["sales"] == 0).sum())

    q = df.groupby(["store", "item"])["sales"].quantile([0.25, 0.75]).unstack()
    q.columns = ["q1", "q3"]
    q["upper"] = q["q3"] + 3 * (q["q3"] - q["q1"])
    joined = df.join(q["upper"], on=["store", "item"])
    rep.outliers_flagged = int((joined["sales"] > joined["upper"]).sum())
    return df.sort_values(["store", "item", "date"]).reset_index(drop=True), rep


def build_panel(df: pd.DataFrame, end_date: pd.Timestamp | None = None) -> Panel:
    """Turn a long sales table into a dense panel. Missing days become zero sales."""
    clean, rep = clean_sales(df)
    if end_date is not None:
        clean = clean[clean["date"] <= pd.Timestamp(end_date)]
    if clean.empty:
        raise ValueError("no sales rows to build a panel from")
    dates = pd.date_range(clean["date"].min(), clean["date"].max(), freq="D")
    keys = clean[["store", "item"]].drop_duplicates().sort_values(["store", "item"]).to_numpy()
    wide = clean.pivot_table(index=["store", "item"], columns="date", values="sales", aggfunc="sum")
    wide = wide.reindex(index=pd.MultiIndex.from_arrays([keys[:, 0], keys[:, 1]]), columns=dates)
    rep.missing_dates_filled = int(wide.isna().sum().sum())
    Y = wide.fillna(0.0).to_numpy(dtype=np.float64)
    rep.series = len(keys)
    rep.date_start = str(dates[0].date())
    rep.date_end = str(dates[-1].date())
    rep.output_rows = int(Y.size)
    return Panel(Y, dates, keys[:, 0].astype(int), keys[:, 1].astype(int), rep)


def aggregate(df: pd.DataFrame, freq: str, by: list[str] | None = None) -> pd.DataFrame:
    """Daily/weekly/monthly aggregation helper ('D', 'W-MON', 'MS')."""
    by = by or []
    g = df.set_index("date").groupby(by + [pd.Grouper(freq=freq)]) if by else \
        df.set_index("date").groupby(pd.Grouper(freq=freq))
    return g["sales"].sum().reset_index()


def profile_dataset(df: pd.DataFrame) -> dict:
    """Summary statistics used in the dataset documentation and model metadata."""
    clean, rep = clean_sales(df)
    yearly = clean.groupby(clean["date"].dt.year)["sales"].sum()
    monthly = aggregate(clean, "MS")
    return {
        "records": int(len(df)),
        "date_start": str(clean["date"].min().date()),
        "date_end": str(clean["date"].max().date()),
        "days": int(clean["date"].nunique()),
        "stores": int(clean["store"].nunique()),
        "items": int(clean["item"].nunique()),
        "series": int(clean[["store", "item"]].drop_duplicates().shape[0]),
        "columns": list(REQUIRED_COLUMNS),
        "total_units": int(clean["sales"].sum()),
        "daily_sales_mean": float(clean["sales"].mean()),
        "daily_sales_std": float(clean["sales"].std()),
        "daily_sales_min": float(clean["sales"].min()),
        "daily_sales_max": float(clean["sales"].max()),
        "yearly_units": {int(k): int(v) for k, v in yearly.items()},
        "monthly_points": len(monthly),
        "cleaning": rep.as_dict(),
    }
