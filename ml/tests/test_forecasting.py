"""Tests for the forecasting engine: cleaning, leakage safety, metrics, models, artifacts."""

import json

import numpy as np
import pandas as pd
import pytest

from forecasting import load_forecaster
from forecasting import metrics as M
from forecasting.features import FEATURE_NAMES, MIN_HISTORY, FeatureBuilder, calendar_frame
from forecasting.models import MovingAverage, SeasonalNaive, SeasonalProfile, XGBRecursive
from forecasting.panel import build_panel, clean_sales
from forecasting.train import run_training


def synthetic(n_days=900, stores=(1, 2), items=(1, 2, 3), seed=0):
    """Weekly + yearly seasonality with noise; deterministic."""
    rng = np.random.default_rng(seed)
    dates = pd.date_range("2015-01-01", periods=n_days, freq="D")
    rows = []
    for s in stores:
        for i in items:
            base = 10 * i + 5 * s
            dow = 1 + 0.3 * (dates.day_of_week >= 5)
            yearly = 1 + 0.25 * np.sin(2 * np.pi * dates.day_of_year / 365.25)
            y = rng.poisson(base * dow * yearly)
            rows.append(pd.DataFrame({"date": dates, "store": s, "item": i, "sales": y}))
    return pd.concat(rows, ignore_index=True)


def test_cleaning_handles_missing_duplicates_negatives_and_gaps():
    df = pd.DataFrame({
        "date": ["2020-01-01", "2020-01-01", "2020-01-03", "bad", "2020-01-04"],
        "store": [1, 1, 1, 1, 1], "item": [1, 1, 1, 1, 1], "sales": [5, 3, -2, 4, None],
    })
    clean, rep = clean_sales(df)
    assert rep.missing_values_dropped == 2           # unparseable date + missing sales
    assert rep.duplicate_rows_merged == 1
    assert rep.negative_sales_clipped == 1
    assert clean.loc[clean["date"] == "2020-01-01", "sales"].item() == 8
    panel = build_panel(df)
    assert panel.n_days == 3                          # 01, 02 (filled), 03
    assert panel.report.missing_dates_filled == 1
    assert panel.Y.tolist() == [[8.0, 0.0, 0.0]]


def test_features_never_read_the_future():
    p = build_panel(synthetic())
    fb = FeatureBuilder(p.store_ids, p.item_ids)
    t = MIN_HISTORY + 50
    a = fb.build(p.Y, p.dates, [t])
    Y2 = p.Y.copy()
    Y2[:, t:] = 9999.0                                # corrupt the target day and everything after
    b = fb.build(Y2, p.dates, [t])
    assert np.array_equal(a, b)
    assert a.shape == (p.n_series, len(FEATURE_NAMES))


def test_training_and_inference_features_are_identical():
    p = build_panel(synthetic())
    fb = FeatureBuilder(p.store_ids, p.item_ids)
    t = MIN_HISTORY + 120
    batch = fb.build(p.Y, p.dates, [t])
    single = fb.build_one(p.Y, calendar_frame(p.dates).to_numpy()[t], t)
    assert np.allclose(batch, single)


def test_features_require_enough_history():
    p = build_panel(synthetic(n_days=MIN_HISTORY + 5))
    fb = FeatureBuilder(p.store_ids, p.item_ids)
    with pytest.raises(ValueError):
        fb.build(p.Y, p.dates, [MIN_HISTORY - 1])


def test_metrics_known_values():
    y = np.array([10.0, 20.0, 0.0])
    p = np.array([12.0, 15.0, 0.0])
    assert M.mae(y, p) == pytest.approx(7 / 3)
    assert M.rmse(y, p) == pytest.approx(np.sqrt((4 + 25) / 3))
    assert M.wape(y, p) == pytest.approx(100 * 7 / 30)
    assert M.smape(y, p) == pytest.approx(100 * (2 * 2 / 22 + 2 * 5 / 35 + 0) / 3)
    assert M.bias(y, p) == pytest.approx(100 * (-3) / 30)


def test_baselines():
    p = build_panel(synthetic())
    naive = SeasonalNaive().fit(p.Y, p.dates, p.store_ids, p.item_ids).predict(p.Y, p.dates, 30)
    assert np.array_equal(naive, p.Y[:, p.n_days - 364:p.n_days - 334])
    ma = MovingAverage(30).fit(p.Y, p.dates, p.store_ids, p.item_ids).predict(p.Y, p.dates, 10)
    assert np.allclose(ma, p.Y[:, -30:].mean(axis=1, keepdims=True))
    prof = SeasonalProfile().fit(p.Y, p.dates, p.store_ids, p.item_ids).predict(p.Y, p.dates, 30)
    assert prof.shape == (p.n_series, 30) and (prof > 0).all()


def test_intervals_widen_and_cover():
    rng = np.random.default_rng(1)
    pred = np.full((50, 30), 20.0)
    truth = pred * (1 + rng.normal(0, 0.1, pred.shape))
    iv = M.fit_intervals([(truth, pred)])
    bands = M.apply_daily_intervals(pred, iv)
    assert (bands["lo95"] <= bands["lo80"]).all() and (bands["hi80"] <= bands["hi95"]).all()
    cov = M.interval_coverage([(truth, pred)], iv)
    assert 75 <= cov["coverage80"] <= 85


@pytest.fixture(scope="module")
def trained(tmp_path_factory):
    out = tmp_path_factory.mktemp("artifacts")
    meta = run_training(synthetic(n_days=MIN_HISTORY + 56 + 2 * 60 + 60), out, {"name": "synthetic"},
                        version="test-v1", n_folds=2, horizon=60,
                        xgb_params={"n_estimators": 200}, log=lambda *_: None)
    return out / "test-v1", meta


def test_training_writes_complete_artifact(trained):
    path, meta = trained
    for f in ("model.joblib", "metadata.json", "features.json", "preprocessing.json",
              "evaluation_report.md", "holdout.npz"):
        assert (path / f).exists(), f
    saved = json.loads((path / "metadata.json").read_text())
    assert saved["selected_candidate"] in saved["comparison"]
    best = min(saved["comparison"].values(), key=lambda c: c["overall"]["wape"])
    assert saved["metrics"] == best["overall"]          # reported metrics are the selected model's
    assert set(saved["comparison"]) == {"seasonal_naive", "moving_average_30", "seasonal_profile", "xgboost_global"}
    v = saved["validation"]["folds"]
    assert v[0]["train_end"] < v[0]["test_start"] and v[0]["test_end"] < v[1]["test_start"]


def test_loaded_model_forecasts_all_series(trained):
    path, _ = trained
    fc = load_forecaster(path)
    hist = synthetic(n_days=MIN_HISTORY + 56 + 2 * 60 + 60)
    out = fc.forecast(hist, horizon=14)
    assert len(out) == 6 * 14
    assert (out["yhat"] >= 0).all()
    assert (out["lo80"] <= out["yhat"] + 1e-9).all() and (out["yhat"] <= out["hi80"] + 1e-9).all()
    assert out["date"].min() == pd.Timestamp(hist["date"].max()) + pd.Timedelta(days=1)
    # forecasts change when history changes: the model really reads the history
    hist2 = hist.copy()
    hist2.loc[hist2["date"] >= hist2["date"].max() - pd.Timedelta(days=60), "sales"] *= 3
    assert fc.forecast(hist2, horizon=14)["yhat"].sum() > out["yhat"].sum() * 1.1


def test_xgb_recursive_is_deterministic():
    df = synthetic(n_days=MIN_HISTORY + 200)
    p = build_panel(df)
    m1 = XGBRecursive(n_estimators=50).fit(p.Y, p.dates, p.store_ids, p.item_ids, log=lambda *_: None)
    m2 = XGBRecursive(n_estimators=50).fit(p.Y, p.dates, p.store_ids, p.item_ids, log=lambda *_: None)
    assert np.allclose(m1.predict(p.Y, p.dates, 7), m2.predict(p.Y, p.dates, 7))
