"""Engine 04, the Super Model: a stacking ensemble over the three specialised engines.

The meta-learner sees, for each (series, forecast day), the three specialists'
predictions and the horizon, and learns how much to trust each one. It is only
ever trained on out-of-fold predictions: forecasts each engine made from an
origin it had not been trained past, scored against days after that origin.
The training pipeline (suite.py) enforces that the meta-learner for an origin is
fitted on earlier origins only.
"""

from __future__ import annotations

import numpy as np

ENGINE_ORDER = ("seasonal", "trend", "product")


def stack_features(P: np.ndarray, h: np.ndarray) -> np.ndarray:
    """[p_seasonal, p_trend, p_product, p_e * h/90 ...]: weights may drift with the horizon."""
    hs = (np.asarray(h, float) / 90.0)[:, None]
    return np.hstack([P, P * hs])


class MetaLearner:
    key = ""
    algorithm = ""
    description = ""

    def fit(self, P: np.ndarray, y: np.ndarray, h: np.ndarray):
        raise NotImplementedError

    def predict(self, P: np.ndarray, h: np.ndarray) -> np.ndarray:
        raise NotImplementedError

    def weights(self) -> dict:
        return {}


class WeightedAverage(MetaLearner):
    key = "weighted_average"
    algorithm = "Weighted average (inverse WAPE)"
    description = "Each engine weighted by the inverse of its WAPE on the meta-training forecasts."

    def fit(self, P, y, h):
        err = np.abs(P - y[:, None]).sum(axis=0) / max(np.abs(y).sum(), 1e-9)
        inv = 1.0 / np.maximum(err, 1e-9)
        self.w = inv / inv.sum()
        return self

    def predict(self, P, h):
        return np.maximum(P @ self.w, 0.0)

    def weights(self):
        return {e: {"base": float(w), "per_90_days": 0.0} for e, w in zip(ENGINE_ORDER, self.w)}


class _LinearStack(MetaLearner):
    """Linear combination without intercept, fitted on a common scale (divide by mean demand)."""

    def _model(self):
        raise NotImplementedError

    def fit(self, P, y, h):
        self.scale = float(max(np.mean(y), 1e-9))
        Z = stack_features(P, h) / self.scale
        self.m = self._model().fit(Z, y / self.scale)
        self.coef = np.asarray(self.m.coef_, float)
        return self

    def predict(self, P, h):
        return np.maximum(stack_features(P, h) @ self.coef, 0.0)

    def weights(self):
        k = len(ENGINE_ORDER)
        return {e: {"base": float(self.coef[i]), "per_90_days": float(self.coef[k + i])}
                for i, e in enumerate(ENGINE_ORDER)}


class RidgeStack(_LinearStack):
    key = "ridge"
    algorithm = "Ridge regression"
    description = ("Ridge regression on the three engine forecasts and their horizon interactions, "
                   "no intercept; the penalty is chosen by efficient leave-one-out cross-validation.")

    def _model(self):
        from sklearn.linear_model import RidgeCV
        return RidgeCV(alphas=np.logspace(-3, 3, 13), fit_intercept=False)


class ElasticNetStack(_LinearStack):
    key = "elasticnet"
    algorithm = "ElasticNet (non-negative)"
    description = ("ElasticNet with non-negative weights on the engine forecasts and horizon interactions; "
                   "penalty and L1 ratio chosen by time-ordered cross-validation.")

    def _model(self):
        from sklearn.linear_model import ElasticNetCV
        from sklearn.model_selection import TimeSeriesSplit
        return ElasticNetCV(l1_ratio=[0.1, 0.5, 0.9], alphas=30, cv=TimeSeriesSplit(4), positive=True,
                            fit_intercept=False, max_iter=5000, random_state=42)


META_LEARNERS = {cls.key: cls for cls in (RidgeStack, ElasticNetStack, WeightedAverage)}


class SuperForecaster:
    """Runs the three engines and combines their forecasts with the fitted meta-learner.

    The engines are stored in their own artifact folders; ``inference.load_forecaster``
    attaches them to ``self.engines`` when the Super Model is loaded.
    """

    engine = "super"

    def __init__(self, meta: MetaLearner, components: dict[str, str]):
        self.meta = meta
        self.components = components
        self.engines: dict = {}
        self.key = meta.key
        self.algorithm = f"Stacking ensemble ({meta.algorithm})"

    def __getstate__(self):
        s = dict(self.__dict__)
        s["engines"] = {}  # engines live in their own artifacts
        return s

    def specialist_forecasts(self, Y, dates, horizon, known=None) -> dict[str, np.ndarray]:
        if set(self.engines) != set(ENGINE_ORDER):
            raise RuntimeError("Super Model loaded without its engines")
        return {e: self.engines[e].predict(Y, dates, horizon, known=known) for e in ENGINE_ORDER}

    def combine(self, preds: dict[str, np.ndarray]) -> np.ndarray:
        n, H = preds[ENGINE_ORDER[0]].shape
        P = np.column_stack([preds[e].ravel() for e in ENGINE_ORDER])
        h = np.tile(np.arange(1, H + 1), n)
        return self.meta.predict(P, h).reshape(n, H)

    def predict(self, Y, dates, horizon, known=None) -> np.ndarray:
        return self.combine(self.specialist_forecasts(Y, dates, horizon, known))
