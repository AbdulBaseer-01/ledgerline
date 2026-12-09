"""Inference: load a trained artifact and forecast every series from fresh history."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

from . import metrics as M
from .features import MIN_HISTORY
from .panel import build_panel
ARTIFACT_FILE = "model.joblib"


@dataclass
class Forecaster:
    version: str
    model: object
    store_ids: np.ndarray
    item_ids: np.ndarray
    intervals: dict
    metadata: dict

    @property
    def keys(self) -> list[tuple[int, int]]:
        return list(zip(self.store_ids.tolist(), self.item_ids.tolist()))

    def forecast(self, history: pd.DataFrame, horizon: int, origin: pd.Timestamp | None = None) -> pd.DataFrame:
        """Forecast ``horizon`` days for every (store, item) series the model was trained on.

        ``history`` is a long table (date, store, item, sales). Only days before
        ``origin`` are used; by default origin is the day after the last history day.
        Returns one row per series and day with point forecast and interval bounds.
        """
        Y, dates = self.prepare(history, origin)
        return self.frame(self.model.predict(Y, dates, horizon), dates)

    def frame(self, pred: np.ndarray, dates: pd.DatetimeIndex) -> pd.DataFrame:
        """Long forecast table from an (n_series, horizon) matrix produced from history ending at dates[-1]."""
        horizon = pred.shape[1]
        bands = M.apply_daily_intervals(pred, self.intervals)
        fdates = pd.date_range(dates[-1] + pd.Timedelta(days=1), periods=horizon, freq="D")
        n = len(self.keys)
        return pd.DataFrame({
            "store": np.repeat(self.store_ids, horizon),
            "item": np.repeat(self.item_ids, horizon),
            "date": np.tile(fdates, n),
            "step": np.tile(np.arange(1, horizon + 1), n),
            "yhat": pred.ravel(),
            **{k: v.ravel() for k, v in bands.items()},
        })

    def prepare(self, history: pd.DataFrame, origin: pd.Timestamp | None = None) -> tuple[np.ndarray, pd.DatetimeIndex]:
        """History as an (n_series, days) matrix in the model's series order, ending the day before origin."""
        hist = history.copy()
        hist["date"] = pd.to_datetime(hist["date"])
        if origin is not None:
            hist = hist[hist["date"] < pd.Timestamp(origin)]
        panel = build_panel(hist)
        if origin is not None and panel.dates[-1] < pd.Timestamp(origin) - pd.Timedelta(days=1):
            # extend with zero-sales days up to the origin (no sales recorded)
            extra = pd.date_range(panel.dates[-1] + pd.Timedelta(days=1), pd.Timestamp(origin) - pd.Timedelta(days=1))
            panel.Y = np.concatenate([panel.Y, np.zeros((panel.n_series, len(extra)))], axis=1)
            panel.dates = panel.dates.append(extra)
        if panel.n_days < MIN_HISTORY + 1:
            raise ValueError(f"forecasting needs at least {MIN_HISTORY + 1} days of history")
        index = {k: i for i, k in enumerate(zip(panel.store_ids.tolist(), panel.item_ids.tolist()))}
        missing = [k for k in self.keys if k not in index]
        if missing:
            raise ValueError(f"history is missing {len(missing)} trained series, e.g. store/item {missing[0]}")
        return panel.Y[[index[k] for k in self.keys]], panel.dates

    def total_interval(self, total: float, window: int) -> dict[str, float]:
        return M.total_interval(total, window, self.intervals)


def load_holdout(artifact_dir: str | Path) -> dict | None:
    """Out-of-sample backtest predictions saved by training (None for older artifacts)."""
    f = Path(artifact_dir) / "holdout.npz"
    if not f.exists():
        return None
    z = np.load(f, allow_pickle=False)
    return {k: z[k] for k in z.files}


def load_forecaster(artifact_dir: str | Path) -> Forecaster:
    d = Path(artifact_dir)
    bundle = joblib.load(d / ARTIFACT_FILE)
    meta_path = d / "metadata.json"
    meta = json.loads(meta_path.read_text()) if meta_path.exists() else {}
    # a Super Model artifact references its engines' artifacts instead of embedding them
    for name, rel in (bundle.get("components") or {}).items():
        part = load_forecaster((d / rel).resolve())
        if not (np.array_equal(part.store_ids, bundle["store_ids"]) and np.array_equal(part.item_ids, bundle["item_ids"])):
            raise ValueError(f"engine {name} was trained on different series than the Super Model")
        bundle["forecaster"].engines[name] = part.model
    return Forecaster(bundle["version"], bundle["forecaster"], np.asarray(bundle["store_ids"]),
                      np.asarray(bundle["item_ids"]), bundle["intervals"], meta)
