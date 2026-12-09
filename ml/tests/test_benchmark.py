"""The independent benchmark's protocol, its leakage guarantees and the promotion policy."""

import json

import numpy as np
import pandas as pd
import pytest

from forecasting import benchmark as B
from forecasting.engines.data import SeriesData
from forecasting.engines.models import candidates
from forecasting.engines.policy import PolicyConfig, decide
from forecasting.engines.super import ENGINE_ORDER


def _data(days=1460, n_stores=2, n_items=3, seed=0):
    dates = pd.date_range("2014-01-01", periods=days, freq="D")
    rng = np.random.default_rng(seed)
    n = n_stores * n_items
    level = rng.uniform(5, 40, size=(n, 1))
    season = 1 + 0.3 * np.sin(2 * np.pi * dates.day_of_year.to_numpy() / 365.25)
    Y = rng.poisson(level * season[None, :]).astype(float)
    store_ids = np.repeat(np.arange(1, n_stores + 1), n_items)
    item_ids = np.tile(np.arange(1, n_items + 1), n_stores)
    return SeriesData(Y, dates, store_ids, item_ids)


class FakeCache:
    """Forecasts fixed in advance, independent of the actuals the test corrupts later."""

    def __init__(self, data, tests):
        rng = np.random.default_rng(1)
        lvl = data.Y[:, :B.MIN_ANCHOR].mean(axis=1, keepdims=True)
        self.p = {}
        for o, ids in B.needed(tests).items():
            for mid in sorted(ids):
                self.p[(o, mid)] = np.maximum(lvl * rng.uniform(0.7, 1.3, size=(data.n_series, B.H)), 0)

    def get(self, o, mid):
        return self.p[(o, mid)]


def test_quarter_origins_and_nesting_keep_every_window_before_its_test_window():
    data = _data()
    grid = B.quarter_origins(data.dates)
    assert all(data.dates[o].day == 1 and data.dates[o].month in (1, 4, 7, 10) for o in grid)
    assert grid[0] >= B.MIN_ANCHOR + B.MIN_TRAIN_DAYS and grid[-1] + B.H <= data.n_days
    tests = B.plan(grid)
    B.check_plan(tests)
    for s in tests:
        assert len(s["validation"]) == 2
        assert max(s["meta_test"]) + B.H <= s["test"]
        assert set(s["validation"]) <= set(s["meta_test"])
    assert len({data.dates[s["test"]].month for s in tests}) == 4      # every season is a test window


def test_plan_needs_enough_history():
    data = _data(days=900)
    with pytest.raises(ValueError):
        B.plan(B.quarter_origins(data.dates))


def test_simple_baselines():
    Y = np.arange(400, dtype=float)[None, :].repeat(2, axis=0)
    assert np.all(B.simple_forecast(Y, "naive", None, 5) == 399)
    assert list(B.simple_forecast(Y, "seasonal_naive", 7, 9)[0]) == [393, 394, 395, 396, 397, 398, 399, 393, 394]
    assert list(B.simple_forecast(Y, "seasonal_naive", 364, 3)[0]) == [36, 37, 38]
    assert np.allclose(B.simple_forecast(Y, "moving_average", 4, 3), 397.5)


def test_needed_covers_every_candidate_at_every_meta_origin():
    data = _data()
    tests = B.plan(B.quarter_origins(data.dates))
    need = B.needed(tests)
    every = {f"{e}/{k}" for e in ENGINE_ORDER for k in candidates(e, B.BUDGET)}
    for s in tests:
        for o in s["meta_test"] + [s["test"]]:
            assert every <= need[o]
        for o in s["validation"] + [s["test"]]:
            assert "baseline/xgboost_recursive" in need[o] and "moving_average/w28" in need[o]


@pytest.mark.parametrize("k", [0, 2, -1])
def test_choices_for_a_test_window_never_depend_on_it_or_later_days(k):
    data = _data()
    tests = B.plan(B.quarter_origins(data.dates))
    cache = FakeCache(data, tests)
    before, fc_before = B.select_and_forecast(data, tests, cache)
    t = tests[k]["test"]
    corrupted = SeriesData(data.Y.copy(), data.dates, data.store_ids, data.item_ids)
    corrupted.Y[:, t:] = corrupted.Y[:, t:] * 7 + 100           # every actual from the test window on
    after, fc_after = B.select_and_forecast(corrupted, tests, cache)
    upto = len(tests) if k == -1 else k + 1
    assert json.dumps(before[:upto], default=str) == json.dumps(after[:upto], default=str)
    for m in fc_before:
        for s in tests[:upto]:
            assert np.array_equal(fc_before[m][s["test"]], fc_after[m][s["test"]])


def test_policy_choice_is_a_validation_decision_and_scores_are_consistent():
    data = _data()
    tests = B.plan(B.quarter_origins(data.dates))
    records, fc = B.select_and_forecast(data, tests, FakeCache(data, tests), PolicyConfig(0.25))
    ev = B.evaluate(data, tests, fc)
    inc = "baseline"
    for r, s in zip(records, tests):
        d = r["policy_decision"]
        assert d["incumbent"] == inc and set(r["validation"]) == set(B.PRODUCTION_CANDIDATES)
        assert np.array_equal(fc["policy"][s["test"]], fc[d["selected"]][s["test"]])
        inc = d["selected"]
        lo = min(r["validation"], key=lambda m: r["validation"][m]["wape"])
        assert r["lowest_validation_choice"] == lo
    # pooled WAPE equals the definition, recomputed from the raw arrays
    y = np.concatenate([data.Y[:, s["test"]:s["test"] + B.H] for s in tests], axis=1)
    p = np.concatenate([fc["super"][s["test"]] for s in tests], axis=1)
    assert ev["pooled"]["super"]["wape"] == pytest.approx(100 * np.abs(y - p).sum() / y.sum())
    assert set(ev["by_season"]["super"]) == set(B.SEASONS.values())
    assert list(ev["by_horizon"]["naive"]) == ["d1-7", "d8-14", "d15-30", "d31-60", "d61-90"]


def test_series_without_demand_have_undefined_wape_and_are_reported():
    data = _data()
    tests = B.plan(B.quarter_origins(data.dates))
    data.Y[0, tests[0]["test"]:] = 0
    records, fc = B.select_and_forecast(data, tests, FakeCache(data, tests))
    ev = B.evaluate(data, tests, fc)
    z = ev["zero_demand"]
    assert z["series_with_undefined_wape"] == 1
    assert z["series_windows_with_no_demand"] == len(tests)
    assert np.isfinite(ev["pooled"]["naive"]["wape"])
    assert ev["paired"]["super-vs-baseline"]["series_compared"] == data.n_series - 1


def _val(w, a, b):
    return {"wape": w, "windows": [a, b]}


def test_policy_promotes_only_a_clear_consistent_validation_improvement():
    cfg = PolicyConfig(margin_wape_points=0.25, require_every_window=True)
    base = {"baseline": _val(10.0, 11.0, 9.0)}
    assert decide({**base, "super": _val(9.9, 10.9, 8.9)}, "baseline", cfg)["outcome"] == "retain"   # below margin
    d = decide({**base, "super": _val(9.6, 11.2, 8.0)}, "baseline", cfg)                               # one window worse
    assert d["outcome"] == "retain" and "every validation window" in d["reason"]
    d = decide({**base, "super": _val(9.6, 10.6, 8.6)}, "baseline", cfg)
    assert d["outcome"] == "promote" and d["selected"] == "super"
    assert d["improvement_points"] == pytest.approx(0.4) and d["window_improvements"] == pytest.approx([0.4, 0.4])
    assert decide({**base, "super": _val(9.6, 11.2, 8.0)}, "baseline",
                  PolicyConfig(0.25, require_every_window=False))["outcome"] == "promote"
    assert decide({**base, "super": _val(10.5, 1, 1)}, "baseline", cfg)["reason"].startswith("The production model")
    assert decide({"super": _val(9.0, 9, 9)}, "trend", cfg)["outcome"] == "retain"      # incumbent not scored
    d = decide({**base, "super": _val(9.9, 10, 10)}, None, cfg)
    assert d["outcome"] == "promote" and d["selected"] == "super"
    with pytest.raises(ValueError):
        decide({"super": _val(float("nan"), 1, 1)}, None, cfg)
