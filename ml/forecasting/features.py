"""Feature engineering.

Every feature for day ``t`` is computed from ``Y[:, :t]`` only: values strictly
before the forecast day. The same function is used to build the training
matrix and, step by step, during recursive multi-day inference, so training and
serving cannot drift apart and future values cannot leak into a feature.
"""

from __future__ import annotations

from functools import lru_cache

import holidays as holidays_lib
import numpy as np
import pandas as pd

LAGS = (1, 7, 14, 30, 60, 90, 364)
ROLL_WINDOWS = (7, 30, 90, 365)
# Days of history needed before the first day that can be featurised:
# year-over-year window (t-395 .. t-365) is the deepest look-back.
MIN_HISTORY = 395

CALENDAR_FEATURES = [
    "day", "week", "month", "quarter", "year", "dayofweek", "dayofyear",
    "is_weekend", "is_month_start", "is_month_end", "season",
    "is_holiday", "near_holiday",
]
SERIES_FEATURES = (
    [f"lag_{k}" for k in LAGS]
    + [f"rmean_{w}" for w in ROLL_WINDOWS]
    + ["rstd_30", "cv_30", "dow_mean_4w", "dow_index_52w",
       "trend_30_90", "yoy_30", "seas_ly", "seas_ly_ahead"]
)
GROUP_FEATURES = ["item_id", "store_id", "item_level_365", "store_level_365", "series_share"]
FEATURE_NAMES = CALENDAR_FEATURES + SERIES_FEATURES + GROUP_FEATURES

FEATURE_DESCRIPTIONS = {
    "day": "Day of month", "week": "ISO week number", "month": "Month (1-12)",
    "quarter": "Quarter (1-4)", "year": "Calendar year", "dayofweek": "Day of week (0=Mon)",
    "dayofyear": "Day of year", "is_weekend": "Saturday or Sunday",
    "is_month_start": "First day of month", "is_month_end": "Last day of month",
    "season": "Meteorological season (0=winter .. 3=autumn, northern hemisphere)",
    "is_holiday": "US federal holiday (dataset country is not published; US used as proxy)",
    "near_holiday": "Within 3 days of a US federal holiday",
    "lag_1": "Sales 1 day before", "lag_7": "Sales 7 days before", "lag_14": "Sales 14 days before",
    "lag_30": "Sales 30 days before", "lag_60": "Sales 60 days before", "lag_90": "Sales 90 days before",
    "lag_364": "Sales 364 days before (same weekday last year)",
    "rmean_7": "Mean of previous 7 days", "rmean_30": "Mean of previous 30 days",
    "rmean_90": "Mean of previous 90 days", "rmean_365": "Mean of previous 365 days",
    "rstd_30": "Std. deviation of previous 30 days (volatility)",
    "cv_30": "Coefficient of variation of previous 30 days",
    "dow_mean_4w": "Mean of the same weekday over the previous 4 weeks",
    "dow_index_52w": "Same-weekday mean over 52 weeks divided by the 364-day mean",
    "trend_30_90": "30-day mean divided by 90-day mean (short-term trend)",
    "yoy_30": "30-day mean divided by the same 30 days one year earlier (growth)",
    "seas_ly": "Item seasonal index around the same date last year",
    "seas_ly_ahead": "Item seasonal index for the 4 weeks after the same date last year",
    "item_id": "Product identifier", "store_id": "Store identifier",
    "item_level_365": "Product-level mean daily demand across stores, previous 365 days",
    "store_level_365": "Store-level mean daily demand across products, previous 365 days",
    "series_share": "This store's share of the product's demand, previous 365 days",
}


@lru_cache(maxsize=8)
def _holiday_dates(start_year: int, end_year: int) -> frozenset:
    us = holidays_lib.country_holidays("US", years=range(start_year, end_year + 1))
    return frozenset(pd.Timestamp(d) for d in us.keys())


def calendar_frame(dates: pd.DatetimeIndex) -> pd.DataFrame:
    dates = pd.DatetimeIndex(dates)
    hol = _holiday_dates(int(dates.year.min()) - 1, int(dates.year.max()) + 1)
    is_hol = np.array([d in hol for d in dates])
    near = np.zeros(len(dates), dtype=bool)
    for off in range(-3, 4):
        shifted = dates + pd.Timedelta(days=off)
        near |= np.array([d in hol for d in shifted])
    month = dates.month.to_numpy()
    return pd.DataFrame({
        "day": dates.day, "week": dates.isocalendar().week.to_numpy().astype(int),
        "month": month, "quarter": dates.quarter, "year": dates.year,
        "dayofweek": dates.day_of_week, "dayofyear": dates.day_of_year,
        "is_weekend": (dates.day_of_week >= 5).astype(int),
        "is_month_start": dates.is_month_start.astype(int),
        "is_month_end": dates.is_month_end.astype(int),
        "season": (month % 12) // 3,
        "is_holiday": is_hol.astype(int), "near_holiday": near.astype(int),
    }, index=dates).astype(np.float32)


def _safe_div(a: np.ndarray, b: np.ndarray, default: float = 1.0) -> np.ndarray:
    out = np.full_like(a, default, dtype=np.float64)
    np.divide(a, b, out=out, where=b > 1e-9)
    return out


class FeatureBuilder:
    """Builds the feature matrix for given days from a (series x days) panel."""

    def __init__(self, store_ids: np.ndarray, item_ids: np.ndarray):
        self.store_ids = np.asarray(store_ids)
        self.item_ids = np.asarray(item_ids)
        _, self.item_idx = np.unique(self.item_ids, return_inverse=True)
        _, self.store_idx = np.unique(self.store_ids, return_inverse=True)
        self.n = len(self.store_ids)

    def _group_mean(self, values: np.ndarray, idx: np.ndarray) -> np.ndarray:
        sums = np.bincount(idx, weights=values)
        counts = np.bincount(idx)
        return (sums / np.maximum(counts, 1))[idx]

    def _group_sum(self, values: np.ndarray, idx: np.ndarray) -> np.ndarray:
        return np.bincount(idx, weights=values)[idx]

    def series_block(self, Y: np.ndarray, C: np.ndarray, C2: np.ndarray, t: int) -> np.ndarray:
        """Series and group features for day t, reading only Y[:, :t] (via C[:, :t+1])."""
        if t < MIN_HISTORY:
            raise ValueError(f"day index {t} has less than {MIN_HISTORY} days of history")

        def wsum(a: int, b: int, M=C) -> np.ndarray:  # sum of Y[:, a:b], requires b <= t
            return M[:, b] - M[:, a]

        cols: list[np.ndarray] = [Y[:, t - k] for k in LAGS]
        rm = {w: wsum(t - w, t) / w for w in ROLL_WINDOWS}
        cols += [rm[w] for w in ROLL_WINDOWS]
        var30 = np.maximum(wsum(t - 30, t, C2) / 30 - rm[30] ** 2, 0)
        std30 = np.sqrt(var30)
        dow4 = Y[:, [t - 7 * k for k in range(1, 5)]].mean(axis=1)
        dow52 = Y[:, [t - 7 * k for k in range(1, 53)]].mean(axis=1)
        rm364 = wsum(t - 364, t) / 364
        ly30 = wsum(t - 395, t - 365) / 30
        # item-level seasonality from last year (aggregated over stores for stability)
        item_ly = self._group_sum(wsum(t - 378, t - 350) / 28, self.item_idx)
        item_ly_ahead = self._group_sum(wsum(t - 350, t - 322) / 28, self.item_idx)
        item_365 = self._group_sum(rm[365], self.item_idx)
        cols += [
            std30, _safe_div(std30, rm[30], 0.0), dow4, _safe_div(dow52, rm364),
            _safe_div(rm[30], rm[90]), _safe_div(rm[30], ly30),
            _safe_div(item_ly, item_365), _safe_div(item_ly_ahead, item_365),
        ]
        cols += [
            self.item_ids.astype(np.float64), self.store_ids.astype(np.float64),
            self._group_mean(rm[365], self.item_idx), self._group_mean(rm[365], self.store_idx),
            _safe_div(rm[365], item_365, 0.0),
        ]
        return np.column_stack(cols)

    @staticmethod
    def cumsums(Y: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        n = Y.shape[0]
        C = np.concatenate([np.zeros((n, 1)), np.cumsum(Y, axis=1)], axis=1)
        C2 = np.concatenate([np.zeros((n, 1)), np.cumsum(Y ** 2, axis=1)], axis=1)
        return C, C2

    def build(self, Y: np.ndarray, dates: pd.DatetimeIndex, days: range | list[int]) -> np.ndarray:
        """Feature matrix for the given day indices, rows ordered day-major then series."""
        C, C2 = self.cumsums(Y)
        cal = calendar_frame(dates).to_numpy()
        blocks = []
        for t in days:
            cal_block = np.repeat(cal[t][None, :], self.n, axis=0)
            blocks.append(np.hstack([cal_block, self.series_block(Y, C, C2, t)]))
        return np.vstack(blocks).astype(np.float32)

    def build_one(self, Y: np.ndarray, cal_row: np.ndarray, t: int) -> np.ndarray:
        """Features for a single day using the panel up to (not including) t."""
        C, C2 = self.cumsums(Y[:, :t])
        cal_block = np.repeat(cal_row[None, :], self.n, axis=0)
        return np.hstack([cal_block, self.series_block(Y, C, C2, t)]).astype(np.float32)
