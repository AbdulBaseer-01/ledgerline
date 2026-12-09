"""Candidate models of the three specialised engines.

All candidates share one interface so the training pipeline, the Super Model
and the inference service can treat them the same way:

    fit(data: SeriesData, end: int, log)      learn from days < end only
    predict(Y, dates, horizon, known=None)     (n_series, horizon) forecast for the days after dates[-1]

``known`` (optional) is the known-in-advance covariate for history plus the
forecast days; without it no planned event is assumed.
"""

from __future__ import annotations

import time
import warnings

import numpy as np
import pandas as pd

from ..features import calendar_frame
from .data import SeriesData
from .estimators import ESTIMATORS
from .features import CATEGORICAL, MIN_ANCHOR, DirectFeatureBuilder

ES_DAYS = 56            # final weeks before the cut-off used for early stopping
HORIZON = 90


class EngineModel:
    engine = ""
    key = ""
    algorithm = ""
    description = ""

    def fit(self, data: SeriesData, end: int, log=print):
        raise NotImplementedError

    def predict(self, Y, dates, horizon: int, known=None) -> np.ndarray:
        raise NotImplementedError

    def info(self) -> dict:
        return {"key": self.key, "algorithm": self.algorithm, "description": self.description}


# ---------------------------------------------------------------------------------------------
# Direct multi-horizon machine-learning models
# ---------------------------------------------------------------------------------------------
class DirectModel(EngineModel):
    """A global model over all series predicting y[t] / (level_91 + 1) from features of days < anchor."""

    def __init__(self, engine: str, key: str, estimator: str, features: list[str], algorithm: str,
                 description: str, params: dict | None = None, stride: int = 7, per_anchor: int = 6,
                 n_estimators: int | None = None):
        self.engine, self.key, self.algorithm, self.description = engine, key, algorithm, description
        self.estimator_key = estimator
        self.requested = list(features)
        self.params = params or {}
        self.stride, self.per_anchor = stride, per_anchor
        self.fixed_rounds = n_estimators
        self.est = None
        self.features: list[str] = []
        self.best_iteration: int | None = None
        self.train_rows = 0

    def _builder(self, Y, dates, known, category, horizon=HORIZON) -> DirectFeatureBuilder:
        return DirectFeatureBuilder(Y, dates, self.store_ids, self.item_ids, known, category, horizon)

    def fit(self, data: SeriesData, end: int, log=print):
        t0 = time.time()
        self.store_ids, self.item_ids = data.store_ids, data.item_ids
        self.category = data.category
        # the builder only ever sees days < end (plus the known covariate up to end)
        fb = self._builder(data.Y[:, :end], data.dates[:end], data.known_until(end), data.category)
        self.features = fb.available(self.requested)
        self.uses_known = fb.has_known
        rng = np.random.default_rng(1000 + end)
        X, y, norm, tday, _ = fb.training_rows(self.features, end, rng, self.stride, self.per_anchor)
        target = y / norm
        cat = [i for i, f in enumerate(self.features) if f in CATEGORICAL]
        self.est = ESTIMATORS[self.estimator_key](self.params, categorical=cat)
        self.train_rows = int(len(y))
        if self.fixed_rounds:
            self.est.fit(X, target, n_estimators=self.fixed_rounds)
        else:
            ev = tday >= end - ES_DAYS
            self.est.fit(X[~ev], target[~ev], X[ev], target[ev])
        self.best_iteration = self.est.best_iteration
        log(f"    {self.engine}/{self.key}: {len(y):,} rows, {len(self.features)} features, "
            f"{self.best_iteration} rounds, {time.time() - t0:.0f}s")
        return self

    def predict(self, Y, dates, horizon, known=None):
        if self.est is None:
            raise RuntimeError("model is not fitted")
        if horizon > HORIZON:
            raise ValueError(f"engines forecast at most {HORIZON} days")
        if self.uses_known and known is None:
            known = np.zeros((Y.shape[0], Y.shape[1] + horizon))  # no planned events
        fb = self._builder(Y, dates, known if self.uses_known else None, self.category, horizon)
        X, norm = fb.forecast_rows(self.features, horizon)
        pred = np.maximum(self.est.predict(X) * norm, 0.0)
        return pred.reshape(horizon, Y.shape[0]).T

    def importance(self) -> dict[str, float]:
        return self.est.importance(self.features) if self.est else {}

    def refit_spec(self) -> dict:
        return {"n_estimators": self.best_iteration}


# ---------------------------------------------------------------------------------------------
# Statistical models, fitted on product totals and split to locations by recent share
# ---------------------------------------------------------------------------------------------
def _item_totals(Y, item_ids):
    items, idx = np.unique(item_ids, return_inverse=True)
    onehot = np.zeros((len(items), len(item_ids)))
    onehot[idx, np.arange(len(item_ids))] = 1.0
    return items, idx, onehot @ Y, onehot


def _shares(Y, idx, onehot, window=91):
    recent = Y[:, -window:].sum(axis=1)
    item_sum = (onehot @ recent)[idx]
    n_per_item = onehot.sum(axis=1)[idx]
    return np.where(item_sum > 0, recent / np.maximum(item_sum, 1e-9), 1.0 / n_per_item)


def _fourier(dates: pd.DatetimeIndex, k: int = 3) -> np.ndarray:
    doy = dates.day_of_year.to_numpy()
    cols = []
    for j in range(1, k + 1):
        cols += [np.sin(2 * np.pi * j * doy / 365.25), np.cos(2 * np.pi * j * doy / 365.25)]
    return np.column_stack(cols)


class SarimaxTopDown(EngineModel):
    engine, key = "seasonal", "sarimax"
    algorithm = "SARIMAX (product totals, split by location share)"
    description = ("Seasonal ARIMA (2,0,1)x(0,1,1)7 on log product totals with annual Fourier terms, holiday "
                   "and known-event regressors; forecasts are split across locations by their 91-day share.")
    ORDER, SEASONAL = (2, 0, 1), (0, 1, 1, 7)
    WINDOW = 730

    def __init__(self, n_jobs: int = -1):
        self.n_jobs = n_jobs
        self.params: dict[int, np.ndarray] = {}

    def _exog(self, dates, known_item):
        cal = calendar_frame(dates)
        X = np.column_stack([_fourier(dates), cal["is_holiday"].to_numpy(), cal["near_holiday"].to_numpy()])
        return X if known_item is None else np.column_stack([X, known_item])

    def _model(self, z, exog):
        from statsmodels.tsa.statespace.sarimax import SARIMAX
        return SARIMAX(z, exog=exog, order=self.ORDER, seasonal_order=self.SEASONAL, trend="c",
                       enforce_stationarity=True, enforce_invertibility=True)

    def _known_item(self, known, idx, onehot):
        if known is None:
            return None
        counts = onehot.sum(axis=1, keepdims=True)
        return (onehot @ known) / counts                       # mean event intensity across locations

    def fit(self, data: SeriesData, end: int, log=print):
        from joblib import Parallel, delayed, parallel_config
        t0 = time.time()
        self.store_ids, self.item_ids = data.store_ids, data.item_ids
        Y = data.Y[:, :end]
        items, idx, YI, onehot = _item_totals(Y, data.item_ids)
        self.uses_known = data.known is not None
        ki = self._known_item(data.known_until(end), idx, onehot)
        w = min(self.WINDOW, end)
        dates = data.dates[end - w:end]
        jobs = [(k, np.log1p(YI[k, -w:]), self._exog(dates, None if ki is None else ki[k, -w:]))
                for k in range(len(items))]
        with parallel_config(backend="loky", inner_max_num_threads=1):
            res = Parallel(n_jobs=self.n_jobs)(delayed(_fit_sarimax)(self, z, ex) for _, z, ex in jobs)
        self.params = {int(items[k]): p for k, p in zip(range(len(items)), res)}
        failed = sum(p is None for p in res)
        log(f"    seasonal/sarimax: {len(items)} product models on {w} days ({failed} failed to fit), "
            f"{time.time() - t0:.0f}s")
        return self

    def predict(self, Y, dates, horizon, known=None):
        dates = pd.DatetimeIndex(dates)
        items, idx, YI, onehot = _item_totals(Y, self.item_ids)
        if self.uses_known and known is None:
            known = np.zeros((Y.shape[0], Y.shape[1] + horizon))
        ki = self._known_item(known, idx, onehot) if self.uses_known else None
        T = Y.shape[1]
        w = min(self.WINDOW, T)
        fut = pd.date_range(dates[-1] + pd.Timedelta(days=1), periods=horizon, freq="D")
        out_item = np.zeros((len(items), horizon))
        self.fallbacks = 0
        for k, item in enumerate(items):
            params = self.params.get(int(item))
            f_k = None
            if params is not None:
                ex_h = self._exog(dates[-w:], None if ki is None else ki[k, T - w:T])
                ex_f = self._exog(fut, None if ki is None else ki[k, T:T + horizon])
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")
                    try:
                        res = self._model(np.log1p(YI[k, -w:]), ex_h).filter(params)
                        f = res.get_forecast(horizon, exog=ex_f)
                        mean, var = np.asarray(f.predicted_mean), np.asarray(f.var_pred_mean)
                        f_k = np.maximum(np.expm1(mean + 0.5 * np.clip(var, 0, 1.0)), 0)  # log-normal mean
                    except (ValueError, np.linalg.LinAlgError):
                        f_k = None
            if f_k is None or not np.all(np.isfinite(f_k)) or f_k.max() > 5 * max(YI[k, -365:].max(), 1):
                f_k = _weekday_profile(YI[k], dates, fut)   # guard against a degenerate fit
                self.fallbacks += 1
            out_item[k] = f_k
        return out_item[idx] * _shares(Y, idx, onehot)[:, None]


def _fit_sarimax(model: SarimaxTopDown, z, exog):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            p = np.asarray(model._model(z, exog).fit(disp=False, maxiter=50).params)
        except (ValueError, np.linalg.LinAlgError):
            return None
    return p if np.all(np.isfinite(p)) else None


def _weekday_profile(x: np.ndarray, dates: pd.DatetimeIndex, fut: pd.DatetimeIndex) -> np.ndarray:
    """Mean of the last 4 weeks by weekday: the fallback when a statistical fit is unusable."""
    tail, td = x[-28:], dates[-28:].day_of_week.to_numpy()
    prof = np.array([tail[td == d].mean() if (td == d).any() else tail.mean() for d in range(7)])
    return prof[fut.day_of_week.to_numpy()]


class EtsTopDown(EngineModel):
    engine, key = "seasonal", "ets"
    algorithm = "Exponential smoothing (Holt-Winters, product totals)"
    description = ("Holt-Winters with damped additive trend and multiplicative weekly season, on product totals "
                   "adjusted by a month-of-year index from previous years; split across locations by 91-day share.")
    WINDOW = 365

    def __init__(self):
        self.params: dict[int, dict] = {}

    @staticmethod
    def _month_index(series: np.ndarray, dates: pd.DatetimeIndex) -> np.ndarray:
        """Month-of-year index from full calendar years, each year normalised by its own mean."""
        frame = pd.Series(series, index=dates)
        idx = []
        for y in frame.index.year.unique():
            fy = frame[frame.index.year == y]
            if len(fy) >= 365 and fy.mean() > 0:
                idx.append((fy.groupby(fy.index.month).mean() / fy.mean()).reindex(range(1, 13)).to_numpy())
        if not idx:
            return np.ones(12)
        m = np.nanmean(idx, axis=0)
        return np.where(np.isfinite(m) & (m > 0), m, 1.0)

    def _fit_one(self, x, dates, fixed=None):
        from statsmodels.tsa.holtwinters import ExponentialSmoothing
        mi = self._month_index(x, dates)
        adj = x / mi[dates.month.to_numpy() - 1] + 1.0          # +1 keeps the multiplicative season valid
        w = min(self.WINDOW, len(adj))
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            m = ExponentialSmoothing(adj[-w:], trend="add", damped_trend=True, seasonal="mul", seasonal_periods=7,
                                     initialization_method="estimated" if fixed is None else "heuristic")
            res = m.fit() if fixed is None else m.fit(optimized=False, **fixed)
        return res, mi

    def fit(self, data: SeriesData, end: int, log=print):
        t0 = time.time()
        self.store_ids, self.item_ids = data.store_ids, data.item_ids
        items, idx, YI, _ = _item_totals(data.Y[:, :end], data.item_ids)
        dates = data.dates[:end]
        for k, item in enumerate(items):
            res, _ = self._fit_one(YI[k], dates)
            p = res.params
            self.params[int(item)] = {"smoothing_level": float(p["smoothing_level"]),
                                      "smoothing_trend": float(p["smoothing_trend"]),
                                      "smoothing_seasonal": float(p["smoothing_seasonal"]),
                                      "damping_trend": float(p["damping_trend"])}
        log(f"    seasonal/ets: {len(items)} product models, {time.time() - t0:.0f}s")
        return self

    def predict(self, Y, dates, horizon, known=None):
        dates = pd.DatetimeIndex(dates)
        items, idx, YI, onehot = _item_totals(Y, self.item_ids)
        fut = pd.date_range(dates[-1] + pd.Timedelta(days=1), periods=horizon, freq="D")
        out_item = np.zeros((len(items), horizon))
        self.fallbacks = 0
        for k, item in enumerate(items):
            try:
                res, mi = self._fit_one(YI[k], dates, self.params[int(item)])
                f_k = np.maximum(np.asarray(res.forecast(horizon)) - 1.0, 0) * mi[fut.month.to_numpy() - 1]
            except (ValueError, np.linalg.LinAlgError):
                f_k = None
            if f_k is None or not np.all(np.isfinite(f_k)) or f_k.max() > 5 * max(YI[k, -365:].max(), 1):
                f_k = _weekday_profile(YI[k], dates, fut)
                self.fallbacks += 1
            out_item[k] = f_k
        return out_item[idx] * _shares(Y, idx, onehot)[:, None]


# ---------------------------------------------------------------------------------------------
# The original model, wrapped so it can be re-evaluated under the same protocol
# ---------------------------------------------------------------------------------------------
class BaselineXGBRecursive(EngineModel):
    engine, key = "baseline", "xgboost_global"
    algorithm = "XGBoost gradient boosting (global, recursive)"
    description = "The platform's original single model, retrained with its original settings for comparison."

    def __init__(self, X=None, day_index=None, n_estimators: int | None = None):
        self._X, self._day_index = X, day_index
        self.n_estimators = n_estimators
        self.model = None

    def fit(self, data: SeriesData, end: int, log=print):
        from ..features import MIN_HISTORY
        from ..models import XGBRecursive
        Y = data.Y
        if self.n_estimators:
            self.model = XGBRecursive(n_estimators=self.n_estimators)
            self.model.fit(Y, data.dates, data.store_ids, data.item_ids,
                           X=self._X, day_index=self._day_index, train_days=np.arange(MIN_HISTORY, end), log=log)
        else:
            self.model = XGBRecursive()
            self.model.fit(Y, data.dates, data.store_ids, data.item_ids, X=self._X, day_index=self._day_index,
                           train_days=np.arange(MIN_HISTORY, end - ES_DAYS), eval_days=np.arange(end - ES_DAYS, end),
                           log=log)
        self.best_iteration = self.model.best_iteration
        return self

    def predict(self, Y, dates, horizon, known=None):
        return self.model.predict(Y, dates, horizon)


# ---------------------------------------------------------------------------------------------
# Engine definitions
# ---------------------------------------------------------------------------------------------
SEASONAL_FEATURES = ["h", "dayofweek", "month", "dayofyear", "weekofyear", "dom", "is_weekend", "is_holiday",
                     "near_holiday", "doy_sin", "doy_cos", "level_91", "level_365", "yoy_growth_365",
                     "ly_same_day", "ly_week_mean", "ly_ratio", "item_ly_ratio", "item_month_index", "dow_index",
                     "known_t"]
TREND_FEATURES = ["h", "dayofweek", "is_holiday", "dow_index", "level_91", "lag_1", "lag_7", "mean_7", "mean_14",
                  "mean_28", "mean_56", "mean_182", "mean_364", "ewm_7", "ewm_28", "ratio_7_28", "ratio_28_91",
                  "ratio_91_364", "yoy_91", "slope_91", "std_28", "cv_28", "dow_mean_8w", "known_t"]
PRODUCT_FEATURES = ["h", "dayofweek", "month", "is_holiday", "level_91", "dow_index", "item_id", "store_id",
                    "category", "item_level_365", "store_level_365", "series_share", "item_rank_pct", "cv_28",
                    "zero_frac_91", "item_trend_28_91", "store_trend_28_91", "age_days", "known_t", "known_lift",
                    "item_known_lift"]

ENGINES = {
    "seasonal": {
        "title": "Seasonal Demand Intelligence",
        "summary": "Calendar-driven demand: weekly rhythm, annual season, holidays and last year's pattern.",
        "features": SEASONAL_FEATURES,
    },
    "trend": {
        "title": "Sales Trend Intelligence",
        "summary": "Momentum and trajectory: recent levels, growth and decline, smoothed trends and volatility.",
        "features": TREND_FEATURES,
    },
    "product": {
        "title": "Product Demand Intelligence",
        "summary": "Product and location profile: popularity, share, lifecycle, intermittency and event response.",
        "features": PRODUCT_FEATURES,
    },
}


def candidates(engine: str, budget: dict | None = None) -> dict[str, callable]:
    """Factories for each engine's candidate algorithms."""
    b = {"stride": 7, "per_anchor": 6, **(budget or {})}

    def direct(key, est, algorithm, description, features):
        return lambda n_estimators=None: DirectModel(engine, key, est, features, algorithm, description,
                                                     stride=b["stride"], per_anchor=b["per_anchor"],
                                                     n_estimators=n_estimators)
    f = ENGINES[engine]["features"]
    if engine == "seasonal":
        return {
            "sarimax": lambda n_estimators=None: SarimaxTopDown(),
            "ets": lambda n_estimators=None: EtsTopDown(),
            "xgboost_calendar": direct("xgboost_calendar", "xgboost", "XGBoost with calendar and seasonal features",
                                       "Direct multi-horizon XGBoost on calendar, holiday and last-year features.", f),
        }
    if engine == "trend":
        return {
            "lightgbm": direct("lightgbm", "lightgbm", "LightGBM on trend features",
                               "Direct multi-horizon LightGBM on lags, rolling means, momentum and growth.", f),
            "xgboost": direct("xgboost", "xgboost", "XGBoost on trend features",
                              "Direct multi-horizon XGBoost on lags, rolling means, momentum and growth.", f),
            "random_forest": direct("random_forest", "random_forest", "Random forest on trend features",
                                    "Direct multi-horizon random forest on lags, rolling means, momentum and growth.", f),
        }
    if engine == "product":
        return {
            "catboost": direct("catboost", "catboost", "CatBoost on product features",
                               "Direct multi-horizon CatBoost with product, location and category as categories.", f),
            "random_forest": direct("random_forest", "random_forest", "Random forest on product features",
                                    "Direct multi-horizon random forest on product and location profile features.", f),
            "gradient_boosting": direct("gradient_boosting", "gradient_boosting",
                                        "Gradient boosting on product features",
                                        "Direct multi-horizon histogram gradient boosting (scikit-learn) on product "
                                        "and location profile features.", f),
        }
    raise KeyError(engine)


__all__ = ["BaselineXGBRecursive", "DirectModel", "ENGINES", "EngineModel", "EtsTopDown", "MIN_ANCHOR",
           "SarimaxTopDown", "candidates"]
