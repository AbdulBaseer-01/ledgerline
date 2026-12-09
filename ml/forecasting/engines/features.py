"""Direct multi-horizon features for the specialised engines.

A training or prediction row is (series s, anchor a, horizon h). The anchor is
the first day being forecast, so the model may use sales on days < a only, and
the row's target is the sales on day t = a + h - 1. Every feature is a function
of ``Y[:, :a]`` (history before the anchor), of the calendar of day t, and of
the known-in-advance covariate on day t. Nothing reads Y at or after the anchor,
which is what makes the same rows valid for training and for forecasting
(tests/test_engines.py checks this by corrupting the future).

Because a row carries its horizon, one model forecasts days 1..90 at once
("direct" strategy): no recursion, no compounding of its own errors.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from ..features import calendar_frame

MIN_ANCHOR = 365          # earliest anchor with a full year of history
LEVEL_WINDOW = 91

FEATURE_DESCRIPTIONS = {
    "h": "Days ahead of the forecast origin (1-90)",
    "dayofweek": "Weekday of the target day (0 = Monday)", "month": "Month of the target day",
    "dayofyear": "Day of year of the target day", "weekofyear": "ISO week of the target day",
    "dom": "Day of month of the target day", "is_weekend": "Target day is Saturday or Sunday",
    "is_holiday": "Target day is a US federal holiday (proxy calendar)",
    "near_holiday": "Target day is within 3 days of a US federal holiday",
    "doy_sin": "Annual cycle, sine of the day of year", "doy_cos": "Annual cycle, cosine of the day of year",
    "level_91": "Mean daily units over the 91 days before the origin (the scale every row is divided by)",
    "level_365": "Mean daily units over the 365 days before the origin",
    "yoy_growth_365": "Last 365 days vs the 365 days before that (annual growth)",
    "ly_same_day": "Units on the same weekday one year before the target day (relative to level)",
    "ly_week_mean": "Mean units in the week around the same date last year (relative to level)",
    "ly_ratio": "Last year: week around the target date vs the 91 days before the same origin (seasonal swing)",
    "item_ly_ratio": "Same seasonal swing for the product across all locations",
    "item_month_index": "Product's demand in the target month vs its annual mean, last 12 months",
    "dow_index": "This series' demand on the target weekday vs its mean, last 52 weeks",
    "dow_mean_8w": "Mean units on the target weekday over the last 8 weeks (relative to level)",
    "lag_1": "Units on the day before the origin (relative to level)",
    "lag_7": "Units 7 days before the origin (relative to level)",
    "mean_7": "Mean of the last 7 days (relative)", "mean_14": "Mean of the last 14 days (relative)",
    "mean_28": "Mean of the last 28 days (relative)", "mean_56": "Mean of the last 56 days (relative)",
    "mean_182": "Mean of the last 182 days (relative)", "mean_364": "Mean of the last 364 days (relative)",
    "ewm_7": "Exponentially weighted mean, span 7 days (relative)",
    "ewm_28": "Exponentially weighted mean, span 28 days (relative)",
    "ratio_7_28": "Last 7 days vs last 28 days (short-term momentum)",
    "ratio_28_91": "Last 28 days vs last 91 days (medium-term momentum)",
    "ratio_91_364": "Last 91 days vs last 364 days (long-term momentum)",
    "yoy_91": "Last 91 days vs the same 91 days one year earlier",
    "slope_91": "Least-squares slope over the last 91 days, as a share of the level per 91 days",
    "std_28": "Standard deviation of the last 28 days (relative)",
    "cv_28": "Coefficient of variation of the last 28 days",
    "zero_frac_91": "Share of days without sales in the last 91 days (intermittency)",
    "item_id": "Product identifier (categorical)", "store_id": "Location identifier (categorical)",
    "category": "Product category (categorical; only when the dataset has categories)",
    "item_level_365": "Product's mean daily units per location, last 365 days",
    "store_level_365": "Location's mean daily units per product, last 365 days",
    "series_share": "This location's share of the product's total demand, last 365 days",
    "item_rank_pct": "Product popularity percentile among all products (1 = best seller)",
    "item_trend_28_91": "Product's 28-day vs 91-day demand across all locations",
    "store_trend_28_91": "Location's 28-day vs 91-day demand across all products",
    "age_days": "Days since the series' first sale (capped at 730; lifecycle stage)",
    "known_t": "Known-in-advance covariate on the target day (promotion depth / planned work)",
    "known_lift": "Series' mean units on event days vs other days, last 365 days",
    "item_known_lift": "Product's mean units on event days vs other days across locations, last 365 days",
}

# unit-valued features are divided by (level_91 + 1) so one model serves large and small series
RELATIVE = {"ly_same_day", "ly_week_mean", "dow_mean_8w", "lag_1", "lag_7", "mean_7", "mean_14", "mean_28",
            "mean_56", "mean_182", "mean_364", "ewm_7", "ewm_28", "std_28"}
CATEGORICAL = ("item_id", "store_id", "category")
KNOWN_FEATURES = ("known_t", "known_lift", "item_known_lift")


def _div(a, b, default=np.nan):
    a = np.asarray(a, float)
    b = np.asarray(b, float)
    out = np.full(np.broadcast(a, b).shape, default, dtype=float)
    np.divide(a, b, out=out, where=np.abs(b) > 1e-9)
    return out


def _cumsum0(M: np.ndarray) -> np.ndarray:
    return np.concatenate([np.zeros((M.shape[0], 1)), np.cumsum(M, axis=1)], axis=1)


class DirectFeatureBuilder:
    """Feature rows for any (anchor, horizon) from a panel; reads only Y[:, :anchor]."""

    def __init__(self, Y, dates, store_ids, item_ids, known=None, category=None, horizon: int = 90):
        self.Y = np.asarray(Y, dtype=np.float64)
        self.n, self.T = self.Y.shape
        self.horizon = horizon
        self.dates = pd.DatetimeIndex(dates)
        self.store_ids = np.asarray(store_ids)
        self.item_ids = np.asarray(item_ids)
        _, self.item_idx = np.unique(self.item_ids, return_inverse=True)
        _, self.store_idx = np.unique(self.store_ids, return_inverse=True)
        self.n_items = int(self.item_idx.max()) + 1
        self.category = None if category is None else np.asarray(category, dtype=float)
        Y = self.Y
        self.C, self.C2, self.CZ = _cumsum0(Y), _cumsum0(Y ** 2), _cumsum0((Y == 0).astype(float))
        onehot = np.zeros((self.n_items, self.n))
        onehot[self.item_idx, np.arange(self.n)] = 1.0
        self.YI = onehot @ Y                                  # product totals across locations
        self.CI = _cumsum0(self.YI)
        s_onehot = np.zeros((int(self.store_idx.max()) + 1, self.n))
        s_onehot[self.store_idx, np.arange(self.n)] = 1.0
        self.CS = _cumsum0(s_onehot @ Y)
        self.items_per_store = np.bincount(self.store_idx)
        self.stores_per_item = np.bincount(self.item_idx)
        ext = self.dates.append(pd.date_range(self.dates[-1] + pd.Timedelta(days=1), periods=horizon, freq="D"))
        cal = calendar_frame(ext)
        doy = ext.day_of_year.to_numpy()
        self.cal = {
            "dayofweek": cal["dayofweek"].to_numpy(), "month": cal["month"].to_numpy(),
            "dayofyear": cal["dayofyear"].to_numpy(), "weekofyear": cal["week"].to_numpy(),
            "dom": cal["day"].to_numpy(), "is_weekend": cal["is_weekend"].to_numpy(),
            "is_holiday": cal["is_holiday"].to_numpy(), "near_holiday": cal["near_holiday"].to_numpy(),
            "doy_sin": np.sin(2 * np.pi * doy / 365.25), "doy_cos": np.cos(2 * np.pi * doy / 365.25),
        }
        self.dow = self.cal["dayofweek"].astype(int)
        self.month = self.cal["month"].astype(int)
        self.has_known = known is not None
        self.known = np.zeros((self.n, self.T + horizon))
        if known is not None:
            k = np.asarray(known, dtype=float)[:, : self.T + horizon]
            self.known[:, : k.shape[1]] = k
            ev = (self.known[:, : self.T] > 0).astype(float)
            self.KE = _cumsum0(ev)
            self.KY = _cumsum0(Y * ev)
            self.KEI = _cumsum0(onehot @ ev)
            self.KYI = _cumsum0(onehot @ (Y * ev))
        has_sale = Y > 0
        self.first_sale = np.where(has_sale.any(axis=1), has_sale.argmax(axis=1), self.T + horizon)
        self.ewm = {}
        for span in (7, 28):
            alpha = 2 / (span + 1)
            E = np.full((self.n, self.T + 1), np.nan)
            e = Y[:, 0].copy()
            for t in range(1, self.T + 1):
                E[:, t] = e                                    # value at t uses days < t
                if t < self.T:
                    e = alpha * Y[:, t] + (1 - alpha) * e
            self.ewm[span] = E

    # ---------------------------------------------------------------------------------------
    def _mean(self, C, a: int, w: int, end_offset: int = 0) -> np.ndarray:
        """Mean over days [a - end_offset - w, a - end_offset); NaN when history is too short."""
        hi = a - end_offset
        lo = hi - w
        if lo < 0 or hi > C.shape[1] - 1:
            return np.full(C.shape[0], np.nan)
        return (C[:, hi] - C[:, lo]) / w

    def anchor_stats(self, a: int) -> dict:
        if a < MIN_ANCHOR or a > self.T:
            raise ValueError(f"anchor {a} outside [{MIN_ANCHOR}, {self.T}]")
        Y, C, n = self.Y, self.C, self.n
        st: dict = {}
        m = {w: self._mean(C, a, w) for w in (7, 14, 28, 56, 91, 182, 364, 365)}
        level = m[91]
        st["level_91"] = level
        st["norm"] = level + 1.0
        st["level_365"] = m[365]
        st["yoy_growth_365"] = _div(m[365], self._mean(C, a, 365, 365))
        for w in (7, 14, 28, 56, 182, 364):
            st[f"mean_{w}"] = m[w]
        st["lag_1"], st["lag_7"] = Y[:, a - 1], Y[:, a - 7]
        st["ewm_7"], st["ewm_28"] = self.ewm[7][:, a], self.ewm[28][:, a]
        st["ratio_7_28"] = _div(m[7], m[28], 1.0)
        st["ratio_28_91"] = _div(m[28], level, 1.0)
        st["ratio_91_364"] = _div(level, m[364], 1.0)
        st["yoy_91"] = _div(level, self._mean(C, a, 91, 364), 1.0)
        x = np.arange(91) - 45.0
        st["slope_91"] = _div((Y[:, a - 91:a] @ x) / (x @ x) * 91, level, 0.0)
        var28 = np.maximum(self._mean(self.C2, a, 28) - m[28] ** 2, 0)
        st["std_28"] = np.sqrt(var28)
        st["cv_28"] = _div(st["std_28"], m[28], 0.0)
        st["zero_frac_91"] = self._mean(self.CZ, a, 91)
        wk52 = Y[:, a - 364:a].reshape(n, 52, 7).mean(axis=1)
        wk8 = Y[:, a - 56:a].reshape(n, 8, 7).mean(axis=1)
        pos_dow = self.dow[a - 364:a - 357]                   # weekday of each column position
        st["dow_index"] = np.empty((n, 7))
        st["dow_mean_8w"] = np.empty((n, 7))
        pos8 = self.dow[a - 56:a - 49]
        st["dow_index"][:, pos_dow] = _div(wk52, m[364][:, None], 1.0)
        st["dow_mean_8w"][:, pos8] = wk8
        # product and location aggregates
        it365 = self._mean(self.CI, a, 365)
        st["item_level_365"] = (it365 / self.stores_per_item)[self.item_idx]
        st["store_level_365"] = (self._mean(self.CS, a, 365) / self.items_per_store)[self.store_idx]
        st["series_share"] = _div(m[365], it365[self.item_idx], 0.0)
        ranks = it365.argsort().argsort() / max(self.n_items - 1, 1)
        st["item_rank_pct"] = ranks[self.item_idx]
        st["item_trend_28_91"] = _div(self._mean(self.CI, a, 28), self._mean(self.CI, a, 91), 1.0)[self.item_idx]
        st["store_trend_28_91"] = _div(self._mean(self.CS, a, 28), self._mean(self.CS, a, 91), 1.0)[self.store_idx]
        st["age_days"] = np.clip(a - self.first_sale, -1, 730).astype(float)
        st["item_id"] = self.item_ids.astype(float)
        st["store_id"] = self.store_ids.astype(float)
        if self.category is not None:
            st["category"] = self.category
        # seasonal references from last year
        st["ly_level"] = self._mean(C, a, 91, 364)
        st["item_ly_level"] = self._mean(self.CI, a, 91, 364)
        months = self.month[a - 365:a] - 1
        YI = self.YI[:, a - 365:a]
        msum = np.zeros((self.n_items, 12))
        mcnt = np.bincount(months, minlength=12).astype(float)
        for k in range(12):
            if mcnt[k]:
                msum[:, k] = YI[:, months == k].sum(axis=1)
        mmean = _div(msum, mcnt[None, :], np.nan)
        st["item_month_index"] = _div(mmean, YI.mean(axis=1, keepdims=True), 1.0)
        if self.has_known:
            ev_days = self._mean(self.KE, a, 365) * 365
            ev_units = self._mean(self.KY, a, 365) * 365
            st["known_lift"] = _div(_div(ev_units, ev_days), _div(m[365] * 365 - ev_units, 365 - ev_days), np.nan)
            iev_days = self._mean(self.KEI, a, 365) * 365
            iev_units = self._mean(self.KYI, a, 365) * 365
            st["item_known_lift"] = _div(_div(iev_units, iev_days),
                                         _div(it365 * 365 - iev_units, self.stores_per_item * 365 - iev_days),
                                         np.nan)[self.item_idx]
        return st

    def block(self, a: int, hs, names: list[str], st: dict | None = None) -> tuple[np.ndarray, np.ndarray]:
        """Rows for anchor a and every horizon in hs (h-major), and their targets (NaN beyond the panel)."""
        st = st if st is not None else self.anchor_stats(a)
        hs = np.asarray(hs, dtype=int)
        if hs.min() < 1 or hs.max() > self.horizon:
            raise ValueError("horizon outside the builder's range")
        n = self.n
        norm = st["norm"]
        cols = []
        for name in names:
            parts = []
            for h in hs:
                t = a + h - 1
                parts.append(self._value(name, st, a, h, t, norm))
            cols.append(np.concatenate(parts))
        X = np.column_stack(cols) if cols else np.empty((n * len(hs), 0))
        targets = np.concatenate([self.Y[:, a + h - 1] if a + h - 1 < self.T else np.full(n, np.nan) for h in hs])
        return X.astype(np.float32), targets

    def _value(self, name, st, a, h, t, norm):
        n = self.n
        if name in self.cal:
            return np.full(n, self.cal[name][t], dtype=float)
        if name == "h":
            return np.full(n, float(h))
        if name == "dow_index":
            return st["dow_index"][:, self.dow[t]]
        if name == "dow_mean_8w":
            return st["dow_mean_8w"][:, self.dow[t]] / norm
        if name == "ly_same_day":
            return self.Y[:, t - 364] / norm
        if name in ("ly_week_mean", "ly_ratio", "item_ly_ratio"):
            lo, hi = t - 367, t - 360
            if lo < 0:
                return np.full(n, np.nan)
            if name == "ly_week_mean":
                return (self.C[:, hi] - self.C[:, lo]) / 7 / norm
            if name == "ly_ratio":
                return _div((self.C[:, hi] - self.C[:, lo]) / 7, st["ly_level"])
            return _div((self.CI[:, hi] - self.CI[:, lo]) / 7, st["item_ly_level"])[self.item_idx]
        if name == "item_month_index":
            return st["item_month_index"][self.item_idx, self.month[t] - 1]
        if name == "known_t":
            return self.known[:, t]
        v = st[name]
        return v / norm if name in RELATIVE else v

    def available(self, names: list[str]) -> list[str]:
        """Drop features the dataset cannot provide (no categories, no known covariate)."""
        out = []
        for f in names:
            if f == "category" and self.category is None:
                continue
            if f in KNOWN_FEATURES and not self.has_known:
                continue
            out.append(f)
        return out

    def training_rows(self, names: list[str], end: int, rng: np.random.Generator, stride: int = 7,
                      per_anchor: int = 6, min_anchor: int = MIN_ANCHOR):
        """Sampled rows whose target day is < end. Returns X, y, norm, target day, horizon."""
        Xs, ys, ns, ts, hh = [], [], [], [], []
        start = min_anchor + int(rng.integers(0, stride))
        for a in range(start, end, stride):
            max_h = min(self.horizon, end - a)
            if max_h < 1:
                continue
            k = min(per_anchor, max_h)
            hs = np.sort(rng.choice(np.arange(1, max_h + 1), size=k, replace=False))
            st = self.anchor_stats(a)
            X, y = self.block(a, hs, names, st)
            alive = np.tile(self.first_sale < a, len(hs))      # skip products not launched yet
            Xs.append(X[alive])
            ys.append(y[alive])
            ns.append(np.tile(st["norm"], len(hs))[alive])
            ts.append(np.repeat(a + hs - 1, self.n)[alive])
            hh.append(np.repeat(hs, self.n)[alive])
        if not Xs:
            raise ValueError("not enough history to build training rows")
        return (np.vstack(Xs), np.concatenate(ys), np.concatenate(ns), np.concatenate(ts), np.concatenate(hh))

    def forecast_rows(self, names: list[str], horizon: int):
        """Rows for forecasting days T .. T+horizon-1 from the end of the panel."""
        st = self.anchor_stats(self.T)
        X, _ = self.block(self.T, np.arange(1, horizon + 1), names, st)
        return X, np.tile(st["norm"], horizon)
