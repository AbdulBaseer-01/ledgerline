"""Forecast accuracy metrics and empirical prediction intervals."""

from __future__ import annotations

import numpy as np

HORIZON_BUCKETS = ((1, 7), (8, 14), (15, 30), (31, 60), (61, 90))
TOTAL_WINDOWS = (7, 14, 30, 60, 90)
QUANTILES = {"lo95": 0.025, "lo80": 0.10, "hi80": 0.90, "hi95": 0.975}


def mae(y, p) -> float:
    return float(np.mean(np.abs(y - p)))


def rmse(y, p) -> float:
    return float(np.sqrt(np.mean((y - p) ** 2)))


def wape(y, p) -> float:
    """Weighted absolute percentage error: sum|e| / sum|y|, in percent."""
    denom = np.sum(np.abs(y))
    return float(100 * np.sum(np.abs(y - p)) / denom) if denom > 0 else float("nan")


def smape(y, p) -> float:
    """Symmetric MAPE in percent; days where both actual and forecast are 0 count as 0 error."""
    denom = np.abs(y) + np.abs(p)
    ratio = np.where(denom > 0, 2 * np.abs(y - p) / np.where(denom > 0, denom, 1), 0.0)
    return float(100 * np.mean(ratio))


def bias(y, p) -> float:
    """Mean forecast error as a percentage of actual volume (positive = over-forecast)."""
    s = np.sum(y)
    return float(100 * np.sum(p - y) / s) if s > 0 else float("nan")


def all_metrics(y, p) -> dict[str, float]:
    y, p = np.asarray(y, float).ravel(), np.asarray(p, float).ravel()
    return {"mae": mae(y, p), "rmse": rmse(y, p), "wape": wape(y, p),
            "smape": smape(y, p), "bias": bias(y, p)}


def bucket_metrics(Y_true: np.ndarray, Y_pred: np.ndarray) -> dict[str, dict]:
    out = {}
    for a, b in HORIZON_BUCKETS:
        if Y_true.shape[1] >= b:
            out[f"d{a}-{b}"] = all_metrics(Y_true[:, a - 1:b], Y_pred[:, a - 1:b])
    return out


def _rel_err(actual, pred):
    return (actual - pred) / np.maximum(pred, 1e-6)


def fit_intervals(folds: list[tuple[np.ndarray, np.ndarray]]) -> dict:
    """Empirical relative-error quantiles from holdout folds.

    Daily intervals are bucketed by horizon; totals (e.g. the next 30 days) get
    their own quantiles from window sums, because daily errors are correlated
    and do not simply add up.
    """
    daily, last = {}, None
    for a, b in HORIZON_BUCKETS:
        parts = [_rel_err(t[:, a - 1:b], p[:, a - 1:b]).ravel() for t, p in folds if t.shape[1] >= a]
        if parts:
            last = {k: float(np.quantile(np.concatenate(parts), q)) for k, q in QUANTILES.items()}
        if last is not None:  # buckets beyond the validated horizon reuse the longest one fitted
            daily[f"{a}-{b}"] = last
    totals, last = {}, None
    for w in TOTAL_WINDOWS:
        parts = [_rel_err(t[:, :w].sum(1), p[:, :w].sum(1)) for t, p in folds if t.shape[1] >= w]
        if parts:
            last = {k: float(np.quantile(np.concatenate(parts), q)) for k, q in QUANTILES.items()}
        if last is not None:
            totals[str(w)] = last
    if not daily:
        raise ValueError("no holdout errors to fit intervals from")
    return {"daily": daily, "totals": totals,
            "method": "Empirical quantiles of relative holdout error (actual - forecast) / forecast"}


def daily_bucket(step: int) -> str:
    for a, b in HORIZON_BUCKETS:
        if a <= step <= b:
            return f"{a}-{b}"
    return f"{HORIZON_BUCKETS[-1][0]}-{HORIZON_BUCKETS[-1][1]}"


def apply_daily_intervals(pred: np.ndarray, intervals: dict) -> dict[str, np.ndarray]:
    """Turn an (n, H) point forecast into interval bounds using the fitted quantiles."""
    H = pred.shape[1]
    out = {k: np.zeros_like(pred) for k in QUANTILES}
    for h in range(H):
        q = intervals["daily"][daily_bucket(h + 1)]
        for k in QUANTILES:
            out[k][:, h] = np.maximum(pred[:, h] * (1 + q[k]), 0.0)
    return out


def total_interval(total: float, window: int, intervals: dict) -> dict[str, float]:
    keys = sorted(int(k) for k in intervals["totals"])
    w = min(keys, key=lambda k: abs(k - window))
    q = intervals["totals"][str(w)]
    return {k: max(total * (1 + q[k]), 0.0) for k in QUANTILES}


def interval_coverage(folds, intervals) -> dict[str, float]:
    """Share of holdout actuals that fall inside the 80% and 95% bands (in-sample check)."""
    inside80 = inside95 = n = 0
    for t, p in folds:
        b = apply_daily_intervals(p, intervals)
        inside80 += np.sum((t >= b["lo80"]) & (t <= b["hi80"]))
        inside95 += np.sum((t >= b["lo95"]) & (t <= b["hi95"]))
        n += t.size
    return {"coverage80": float(100 * inside80 / n), "coverage95": float(100 * inside95 / n)}
