"""Candidate forecasting models sharing one interface.

``fit(Y, dates, store_ids, item_ids)`` learns from history; ``predict(Y, dates,
horizon)`` returns an (n_series, horizon) array of daily forecasts for the days
right after ``dates[-1]``, using nothing but the history passed in.
"""

from __future__ import annotations

import time

import numpy as np
import pandas as pd
import xgboost as xgb

from .features import FEATURE_NAMES, MIN_HISTORY, FeatureBuilder, calendar_frame


class BaseForecaster:
    name = "base"
    algorithm = "base"
    params: dict = {}

    def fit(self, Y, dates, store_ids, item_ids, **kw):
        self.store_ids, self.item_ids = np.asarray(store_ids), np.asarray(item_ids)
        return self

    def predict(self, Y: np.ndarray, dates: pd.DatetimeIndex, horizon: int) -> np.ndarray:
        raise NotImplementedError


class SeasonalNaive(BaseForecaster):
    """Same weekday one year earlier (t - 364 days)."""

    name, algorithm = "seasonal_naive", "Seasonal naive (t-364)"

    def predict(self, Y, dates, horizon):
        T = Y.shape[1]
        if horizon > 364:
            raise ValueError("seasonal naive supports horizons up to 364 days")
        return Y[:, T - 364:T - 364 + horizon].astype(float)


class MovingAverage(BaseForecaster):
    """Flat forecast equal to the mean of the last ``window`` days."""

    name, algorithm = "moving_average_30", "Moving average (30 days)"

    def __init__(self, window: int = 30):
        self.window = window
        self.params = {"window": window}

    def predict(self, Y, dates, horizon):
        level = Y[:, -self.window:].mean(axis=1)
        return np.repeat(level[:, None], horizon, axis=1)


class SeasonalProfile(BaseForecaster):
    """Classical multiplicative decomposition.

    forecast = level x annual growth x weekday index (per series)
               x month index (per product, pooled across stores, detrended by year)
    """

    name, algorithm = "seasonal_profile", "Multiplicative seasonal decomposition"

    def predict(self, Y, dates, horizon):
        dates = pd.DatetimeIndex(dates)
        _, item_idx = np.unique(self.item_ids, return_inverse=True)
        n_items = item_idx.max() + 1
        last = Y[:, -365:].mean(axis=1)
        prev = Y[:, -730:-365].mean(axis=1) if Y.shape[1] >= 730 else last
        growth = np.clip(np.where(prev > 0, last / np.maximum(prev, 1e-9), 1.0), 0.5, 2.0)
        # weekday index over the last 52 weeks
        recent = Y[:, -364:]
        rdates = dates[-364:]
        dow = np.stack([recent[:, rdates.day_of_week == d].mean(axis=1) for d in range(7)], axis=1)
        dow_idx = dow / np.maximum(recent.mean(axis=1, keepdims=True), 1e-9)
        # month index per item, each year normalised by its own mean (removes trend)
        item_daily = np.zeros((n_items, Y.shape[1]))
        np.add.at(item_daily, item_idx, Y)
        frame = pd.DataFrame(item_daily.T, index=dates)
        full_years = [y for y in frame.index.year.unique() if (frame.index.year == y).sum() >= 365]
        mi = []
        for y in full_years:
            fy = frame[frame.index.year == y]
            mi.append((fy.groupby(fy.index.month).mean() / fy.mean()).to_numpy())
        month_idx = np.mean(mi, axis=0) if mi else np.ones((12, n_items))  # (12, n_items)
        # level 'last' is centred ~182 days before the origin
        fut = pd.date_range(dates[-1] + pd.Timedelta(days=1), periods=horizon, freq="D")
        steps = np.arange(1, horizon + 1)
        g = growth[:, None] ** ((182.5 + steps[None, :]) / 365.0)
        d_term = dow_idx[:, fut.day_of_week]
        m_term = month_idx[fut.month.to_numpy() - 1][:, item_idx].T
        return last[:, None] * g * d_term * m_term


class XGBRecursive(BaseForecaster):
    """Global gradient-boosted tree model over all series, applied recursively.

    The target is daily units divided by the series' previous 90-day mean, which
    puts high- and low-volume products on one scale. Each forecast day is
    appended to the history before the next day's features are computed.
    """

    name, algorithm = "xgboost_global", "XGBoost gradient boosting (global, recursive)"

    DEFAULT_PARAMS = dict(
        n_estimators=1500, learning_rate=0.05, max_depth=7, min_child_weight=50,
        subsample=0.8, colsample_bytree=0.8, reg_lambda=1.0, tree_method="hist",
        objective="reg:squarederror", n_jobs=-1, random_state=42,
    )

    def __init__(self, **params):
        self.params = {**self.DEFAULT_PARAMS, **params}
        self.model: xgb.XGBRegressor | None = None
        self.best_iteration: int | None = None
        self.feature_names = list(FEATURE_NAMES)
        self._level_col = FEATURE_NAMES.index("rmean_90")

    def _level(self, X):
        return X[:, self._level_col] + 1.0

    def fit(self, Y, dates, store_ids, item_ids, *, X=None, day_index=None,
            train_days=None, eval_days=None, early_stopping_rounds=100, log=print):
        super().fit(Y, dates, store_ids, item_ids)
        fb = FeatureBuilder(store_ids, item_ids)
        if X is None:
            day_index = list(range(MIN_HISTORY, Y.shape[1]))
            X = fb.build(Y, dates, day_index)
        day_index = np.asarray(day_index)
        y_all = Y[:, day_index].T.ravel()  # day-major, matches FeatureBuilder.build
        row_day = np.repeat(day_index, len(store_ids))
        tr = np.isin(row_day, train_days) if train_days is not None else np.ones(len(row_day), bool)
        Xtr, ytr = X[tr], y_all[tr] / self._level(X[tr])
        params = dict(self.params)
        fit_kw = {}
        if eval_days is not None:
            ev = np.isin(row_day, eval_days)
            params["early_stopping_rounds"] = early_stopping_rounds
            fit_kw["eval_set"] = [(X[ev], y_all[ev] / self._level(X[ev]))]
        t0 = time.time()
        self.model = xgb.XGBRegressor(**params)
        self.model.fit(Xtr, ytr, verbose=False, **fit_kw)
        if eval_days is not None:
            self.best_iteration = int(self.model.best_iteration) + 1
        log(f"  xgboost fit on {len(ytr):,} rows in {time.time() - t0:.0f}s"
            + (f", best iteration {self.best_iteration}" if self.best_iteration else ""))
        return self

    def predict(self, Y, dates, horizon):
        if self.model is None:
            raise RuntimeError("model is not fitted")
        dates = pd.DatetimeIndex(dates)
        T = Y.shape[1]
        fb = FeatureBuilder(self.store_ids, self.item_ids)
        all_dates = dates.append(pd.date_range(dates[-1] + pd.Timedelta(days=1), periods=horizon, freq="D"))
        cal = calendar_frame(all_dates).to_numpy()
        Yx = np.concatenate([Y.astype(float), np.zeros((Y.shape[0], horizon))], axis=1)
        out = np.zeros((Y.shape[0], horizon))
        for h in range(horizon):
            t = T + h
            X = fb.build_one(Yx, cal[t], t)
            pred = np.maximum(self.model.predict(X) * self._level(X), 0.0)
            Yx[:, t] = pred
            out[:, h] = pred
        return out

    def feature_importance(self) -> dict[str, float]:
        if self.model is None:
            return {}
        imp = self.model.get_booster().get_score(importance_type="gain")
        total = sum(imp.values()) or 1.0
        named = {self.feature_names[int(k[1:])]: v / total for k, v in imp.items()}
        return dict(sorted(named.items(), key=lambda kv: -kv[1]))


CANDIDATES = {
    "seasonal_naive": SeasonalNaive,
    "moving_average_30": MovingAverage,
    "seasonal_profile": SeasonalProfile,
    "xgboost_global": XGBRecursive,
}
