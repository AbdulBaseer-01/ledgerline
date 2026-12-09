"""Thin, uniform wrappers around the gradient-boosting and forest libraries.

``fit(X, y, X_eval, y_eval)`` trains with early stopping on the evaluation rows
when the algorithm supports it; ``fit(X, y, n_estimators=k)`` trains a fixed
number of rounds (used for the final refit on all data). All randomness is seeded.
"""

from __future__ import annotations

import numpy as np

SEED = 42
EARLY_STOP = 100


class Estimator:
    key = "base"
    label = "base"
    library = ""
    early_stopping = True

    def __init__(self, params: dict | None = None, categorical: list[int] | None = None):
        self.params = {**self.default_params(), **(params or {})}
        self.categorical = categorical or []
        self.model = None
        self.best_iteration: int | None = None

    @staticmethod
    def default_params() -> dict:
        return {}

    def fit(self, X, y, X_eval=None, y_eval=None, n_estimators: int | None = None):
        raise NotImplementedError

    def predict(self, X) -> np.ndarray:
        return np.asarray(self.model.predict(X), dtype=float)

    def importance(self, names: list[str]) -> dict[str, float]:
        imp = getattr(self.model, "feature_importances_", None)
        if imp is None:
            return {}
        imp = np.asarray(imp, float)
        total = imp.sum() or 1.0
        return dict(sorted(((n, float(v / total)) for n, v in zip(names, imp)), key=lambda kv: -kv[1]))


class XGBoostEstimator(Estimator):
    key, label, library = "xgboost", "XGBoost", "xgboost"

    @staticmethod
    def default_params():
        return dict(n_estimators=2000, learning_rate=0.05, max_depth=7, min_child_weight=50, subsample=0.8,
                    colsample_bytree=0.8, reg_lambda=1.0, tree_method="hist", n_jobs=-1, random_state=SEED)

    def fit(self, X, y, X_eval=None, y_eval=None, n_estimators=None):
        import xgboost as xgb
        p = dict(self.params)
        kw = {}
        if n_estimators:
            p["n_estimators"] = n_estimators
        elif X_eval is not None:
            p["early_stopping_rounds"] = EARLY_STOP
            kw["eval_set"] = [(X_eval, y_eval)]
        self.model = xgb.XGBRegressor(**p)
        self.model.fit(X, y, verbose=False, **kw)
        self.best_iteration = int(self.model.best_iteration) + 1 if "eval_set" in kw else p["n_estimators"]
        return self


class LightGBMEstimator(Estimator):
    key, label, library = "lightgbm", "LightGBM", "lightgbm"

    @staticmethod
    def default_params():
        return dict(n_estimators=2000, learning_rate=0.05, num_leaves=63, min_child_samples=100, subsample=0.8,
                    subsample_freq=1, colsample_bytree=0.8, reg_lambda=1.0, n_jobs=-1, random_state=SEED,
                    deterministic=True, force_row_wise=True, verbose=-1)

    def fit(self, X, y, X_eval=None, y_eval=None, n_estimators=None):
        import lightgbm as lgb
        p = dict(self.params)
        kw = {}
        if n_estimators:
            p["n_estimators"] = n_estimators
        elif X_eval is not None:
            kw["eval_X"], kw["eval_y"] = X_eval, y_eval
            kw["callbacks"] = [lgb.early_stopping(EARLY_STOP, verbose=False)]
        self.model = lgb.LGBMRegressor(**p)
        self.model.fit(X, y, **kw)
        self.best_iteration = int(self.model.best_iteration_ or p["n_estimators"]) if "eval_X" in kw \
            else p["n_estimators"]
        return self

    def importance(self, names):
        imp = self.model.booster_.feature_importance(importance_type="gain")
        total = imp.sum() or 1.0
        return dict(sorted(((n, float(v / total)) for n, v in zip(names, imp)), key=lambda kv: -kv[1]))


class CatBoostEstimator(Estimator):
    key, label, library = "catboost", "CatBoost", "catboost"

    @staticmethod
    def default_params():
        return dict(iterations=1500, learning_rate=0.08, depth=6, loss_function="RMSE", random_seed=SEED,
                    thread_count=-1, allow_writing_files=False, verbose=False, border_count=128)

    def _pool(self, X, y=None):
        import pandas as pd
        from catboost import Pool
        df = pd.DataFrame(X)
        for c in self.categorical:
            df[c] = df[c].fillna(-1).astype(np.int64)
        return Pool(df, y, cat_features=self.categorical or None)

    def fit(self, X, y, X_eval=None, y_eval=None, n_estimators=None):
        from catboost import CatBoostRegressor
        p = dict(self.params)
        kw = {}
        if n_estimators:
            p["iterations"] = n_estimators
        elif X_eval is not None:
            kw["eval_set"] = self._pool(X_eval, y_eval)
            kw["early_stopping_rounds"] = EARLY_STOP
            kw["use_best_model"] = True
        self.model = CatBoostRegressor(**p)
        self.model.fit(self._pool(X, y), **kw)
        self.best_iteration = int(self.model.get_best_iteration()) + 1 if "eval_set" in kw else p["iterations"]
        return self

    def predict(self, X):
        return np.asarray(self.model.predict(self._pool(X)), dtype=float)


class RandomForestEstimator(Estimator):
    key, label, library = "random_forest", "Random forest", "scikit-learn"
    early_stopping = False

    @staticmethod
    def default_params():
        return dict(n_estimators=120, max_depth=16, min_samples_leaf=40, max_features=0.5, max_samples=0.35,
                    n_jobs=-1, random_state=SEED)

    def fit(self, X, y, X_eval=None, y_eval=None, n_estimators=None):
        from sklearn.ensemble import RandomForestRegressor
        if X_eval is not None:  # no early stopping: use every row that is before the cut-off
            X, y = np.vstack([X, X_eval]), np.concatenate([y, y_eval])
        self.model = RandomForestRegressor(**self.params)
        self.model.fit(X, y)
        self.best_iteration = self.params["n_estimators"]
        return self


class GradientBoostingEstimator(Estimator):
    """scikit-learn's histogram gradient boosting (the scalable GradientBoostingRegressor)."""

    key, label, library = "gradient_boosting", "Gradient boosting (scikit-learn, histogram)", "scikit-learn"

    @staticmethod
    def default_params():
        return dict(max_iter=1500, learning_rate=0.06, max_leaf_nodes=63, min_samples_leaf=100,
                    l2_regularization=1.0, early_stopping=False, random_state=SEED)

    def _make(self, max_iter):
        from sklearn.ensemble import HistGradientBoostingRegressor
        p = {**self.params, "max_iter": max_iter}
        mask = None
        if self.categorical:
            mask = [i in self.categorical for i in range(self._n_features)]
        return HistGradientBoostingRegressor(categorical_features=mask, **p)

    def fit(self, X, y, X_eval=None, y_eval=None, n_estimators=None):
        self._n_features = X.shape[1]
        if n_estimators:
            self.model = self._make(n_estimators).fit(X, y)
            self.best_iteration = n_estimators
            return self
        self.model = self._make(self.params["max_iter"]).fit(X, y)
        if X_eval is not None:
            # chronological early stopping: score every stage on the held-out final weeks
            best, best_i = np.inf, self.params["max_iter"]
            for i, p in enumerate(self.model.staged_predict(X_eval), start=1):
                if i % 10:
                    continue
                e = float(np.mean((p - y_eval) ** 2))
                if e < best:
                    best, best_i = e, i
            self.best_iteration = best_i
            self.model = self._make(best_i).fit(X, y)
        else:
            self.best_iteration = self.params["max_iter"]
        return self

    def importance(self, names):
        return {}  # no impurity importance for histogram boosting; permutation importance is too costly here


ESTIMATORS = {cls.key: cls for cls in (XGBoostEstimator, LightGBMEstimator, CatBoostEstimator,
                                       RandomForestEstimator, GradientBoostingEstimator)}
