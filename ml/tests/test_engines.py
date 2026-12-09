"""Tests for the four-engine architecture: synthetic generators, direct features, every engine,
candidate selection, chronological stacking (no leakage), the suite protocol and its artifacts."""

import dataclasses
import json

import numpy as np
import pandas as pd
import pytest

from forecasting import load_forecaster
from forecasting import metrics as M
from forecasting.datasets import GENERATORS, generate_to, load_dataset
from forecasting.datasets.common import SYNTHETIC_LABEL
from forecasting.datasets.synthetic_retail import RetailConfig, generate_retail
from forecasting.datasets.synthetic_urban import UrbanConfig, generate_urban
from forecasting.engines import ENGINES, META_LEARNERS
from forecasting.engines.data import from_frame
from forecasting.engines.features import MIN_ANCHOR, DirectFeatureBuilder
from forecasting.engines.models import SEASONAL_FEATURES, TREND_FEATURES, candidates
from forecasting.engines.suite import H, meta_training_origins, plan_origins, run_suite
from forecasting.engines.super import ElasticNetStack, RidgeStack, WeightedAverage

SMALL_RETAIL = dict(seed=3, n_stores=2, n_items=5, years=3)


@pytest.fixture(scope="module")
def retail():
    df, meta, _ = generate_retail(RetailConfig(**SMALL_RETAIL).validate())
    return df, meta


@pytest.fixture(scope="module")
def series(retail):
    return from_frame(*retail)


# ---------------------------------------------------------------------------------------------
# synthetic generators
def test_retail_generator_is_reproducible_and_labelled():
    a, ma, _ = generate_retail(RetailConfig(**SMALL_RETAIL).validate())
    b, mb, _ = generate_retail(RetailConfig(**SMALL_RETAIL).validate())
    pd.testing.assert_frame_equal(a, b)
    c, _, _ = generate_retail(RetailConfig(**{**SMALL_RETAIL, "seed": 4}).validate())
    assert not a["sales"].equals(c["sales"])
    assert ma["config"]["seed"] == 3 and ma["kind"] == "synthetic_retail" and "Synthetic" in ma["name"]
    assert {"date", "store", "item", "sales", "known_event"} <= set(a.columns)
    assert (a["sales"] >= 0).all() and a["sales"].dtype.kind in "iu"
    days = pd.to_datetime(a["date"]).nunique()
    assert days == len(pd.date_range("2022-01-01", periods=days)) and days >= 3 * 365
    cats = {it["category_id"] for it in ma["entities"]["items"]}
    assert len(cats) > 1


def test_urban_generator_is_reproducible_and_separate_from_retail(tmp_path):
    cfg = dict(seed=11, n_warehouses=2, n_materials=6, years=2)
    a, ma, extra_a = generate_urban(UrbanConfig(**cfg).validate())
    b, _, extra_b = generate_urban(UrbanConfig(**cfg).validate())
    pd.testing.assert_frame_equal(a, b)
    pd.testing.assert_frame_equal(extra_a["procurement.csv"], extra_b["procurement.csv"])
    assert "stockout" in a.columns and "price" not in a.columns
    assert ma["generator"] != generate_retail(RetailConfig(**SMALL_RETAIL).validate())[1]["generator"]
    meta = generate_to("synthetic_urban", tmp_path / "u", **cfg)
    df, loaded = load_dataset(tmp_path / "u")
    assert loaded["label"] == SYNTHETIC_LABEL and len(df) == meta["summary"]["rows"]
    assert set(GENERATORS) == {"synthetic_retail", "synthetic_urban"}


@pytest.mark.parametrize("bad", [{"n_stores": 1}, {"n_items": 500}, {"years": 9}, {"start_date": "not a date"}])
def test_generator_rejects_invalid_config(bad):
    with pytest.raises((ValueError, TypeError)):
        RetailConfig(**{**SMALL_RETAIL, **bad}).validate()


def test_generate_to_rejects_unknown_fields(tmp_path):
    with pytest.raises((TypeError, ValueError)):
        generate_to("synthetic_retail", tmp_path / "x", not_a_field=1)


# ---------------------------------------------------------------------------------------------
# direct multi-horizon features
def test_direct_features_never_read_the_future(series):
    a = MIN_ANCHOR + 100
    names = sorted(set(SEASONAL_FEATURES) | set(TREND_FEATURES))
    fb = DirectFeatureBuilder(series.Y, series.dates, series.store_ids, series.item_ids, series.known, series.category)
    X1, y1 = fb.block(a, np.array([1, 7, 30, 90]), fb.available(names))
    Y2 = series.Y.copy()
    Y2[:, a:] = 10_000.0                                   # corrupt everything from the anchor on
    fb2 = DirectFeatureBuilder(Y2, series.dates, series.store_ids, series.item_ids, series.known, series.category)
    X2, _ = fb2.block(a, np.array([1, 7, 30, 90]), fb2.available(names))
    np.testing.assert_array_equal(np.nan_to_num(X1, nan=-1), np.nan_to_num(X2, nan=-1))
    # targets are the actual sales h-1 days after the anchor, normalised by the series level
    assert y1.shape[0] == 4 * series.n_series


def test_training_rows_only_target_days_before_the_cutoff(series):
    fb = DirectFeatureBuilder(series.Y, series.dates, series.store_ids, series.item_ids, series.known, series.category)
    end = series.n_days - 200
    names = fb.available(TREND_FEATURES)
    X, y, norm, t, h = fb.training_rows(names, end, np.random.default_rng(0), stride=14, per_anchor=4)
    assert t.max() < end and h.min() >= 1 and h.max() <= H
    assert X.shape[0] == y.shape[0] == t.shape[0] and np.isfinite(y).all()


# ---------------------------------------------------------------------------------------------
# the engines
def test_engines_offer_the_specified_candidates():
    assert set(candidates("seasonal")) == {"sarimax", "ets", "xgboost_calendar"}
    assert set(candidates("trend")) == {"lightgbm", "xgboost", "random_forest"}
    assert set(candidates("product")) == {"catboost", "random_forest", "gradient_boosting"}
    assert set(META_LEARNERS) == {"ridge", "elasticnet", "weighted_average"}
    assert set(ENGINES) == {"seasonal", "trend", "product"}


ALL_CANDIDATES = [(e, k) for e in ("seasonal", "trend", "product") for k in candidates(e)]


@pytest.mark.parametrize("engine,key", ALL_CANDIDATES)
def test_every_candidate_forecasts_without_seeing_the_future(series, engine, key):
    """Fit at an origin, forecast 90 days; corrupting days >= origin must change nothing."""
    o = series.n_days - H
    budget = {"stride": 28, "per_anchor": 3}
    factory = candidates(engine, budget)[key]
    known = None if series.known is None else series.known[:, :o + H]
    m1 = factory().fit(series, o, log=lambda *_: None)
    p1 = m1.predict(series.Y[:, :o], series.dates[:o], H, known=known)
    assert p1.shape == (series.n_series, H) and np.isfinite(p1).all() and (p1 >= 0).all()

    Y2 = series.Y.copy()
    Y2[:, o:] = 10_000.0
    corrupted = dataclasses.replace(series, Y=Y2)
    m2 = factory().fit(corrupted, o, log=lambda *_: None)
    p2 = m2.predict(Y2[:, :o], series.dates[:o], H, known=known)
    np.testing.assert_allclose(p1, p2, rtol=1e-6, atol=1e-6)
    # sanity: a real forecast, not a constant, and in the right range
    actual = series.Y[:, o:o + H]
    assert M.wape(actual, p1) < 80


def test_original_model_in_the_suite_never_sees_the_future(series):
    """The suite builds the original model's feature matrix once over the whole panel (test windows included)
    and trains it per origin. Corrupting days >= origin, in that matrix too, must change nothing."""
    from forecasting.engines.models import BaselineXGBRecursive
    from forecasting.features import MIN_HISTORY, FeatureBuilder

    o = series.n_days - H
    days = list(range(MIN_HISTORY, series.n_days))

    def run(Y):
        X = FeatureBuilder(series.store_ids, series.item_ids).build(Y, series.dates, days)
        data = dataclasses.replace(series, Y=Y)
        return BaselineXGBRecursive(X, days).fit(data, o, log=lambda *_: None).predict(Y[:, :o], series.dates[:o], H)

    p1 = run(series.Y)
    Y2 = series.Y.copy()
    Y2[:, o:] = 10_000.0
    np.testing.assert_allclose(p1, run(Y2), rtol=1e-6, atol=1e-6)
    assert M.wape(series.Y[:, o:o + H], p1) < 80


def test_wape_counts_forecasts_on_zero_demand_days_and_is_undefined_without_demand():
    # pooled WAPE: a forecast on a day without demand is all error; only an all-zero actual is undefined
    assert M.wape(np.array([0.0, 10.0]), np.array([2.0, 10.0])) == pytest.approx(20.0)
    assert np.isnan(M.wape(np.zeros(3), np.ones(3))) and np.isnan(M.bias(np.zeros(3), np.ones(3)))
    assert M.smape(np.zeros(2), np.zeros(2)) == 0.0


def test_meta_learners_recover_a_known_combination():
    rng = np.random.default_rng(0)
    truth = rng.gamma(4, 5, size=6000)
    P = np.column_stack([truth * rng.normal(1, s, truth.size) for s in (0.05, 0.3, 0.6)]).clip(0)
    h = np.tile(np.arange(1, 91), truth.size // 90 + 1)[: truth.size]
    for cls in (RidgeStack, ElasticNetStack, WeightedAverage):
        m = cls().fit(P, truth, h)
        pred = m.predict(P, h)
        assert pred.shape == truth.shape and np.isfinite(pred).all()
        w = m.weights()
        assert w["seasonal"]["base"] > w["product"]["base"]          # trusts the most accurate input most
        assert M.wape(truth, pred) <= M.wape(truth, P[:, 2]) + 1e-9
    wa = WeightedAverage().fit(P, truth, h).weights()
    assert sum(v["base"] for v in wa.values()) == pytest.approx(1.0)
    en = ElasticNetStack().fit(P, truth, h).weights()
    assert all(v["base"] >= -1e-12 for v in en.values())             # positive weights only


# ---------------------------------------------------------------------------------------------
# chronology
def test_origins_are_chronological_with_meta_validation_test_order():
    plan = plan_origins(1826)                                  # the public dataset's length
    assert [r for _, r in plan] == ["meta", "meta", "validation", "validation", "test", "test"]
    os_ = [o for o, _ in plan]
    assert all(b - a == H for a, b in zip(os_, os_[1:])) and os_[-1] + H == 1826
    assert plan_origins(1095)[-1][0] + H == 1095
    with pytest.raises(ValueError):
        plan_origins(700)


def test_meta_learner_only_sees_windows_that_ended_before_the_origin():
    os_ = [o for o, _ in plan_origins(1826)]
    for o in os_:
        prior = meta_training_origins(os_, o)
        assert all(q + H <= o for q in prior)
        assert o not in prior and all(q < o for q in prior)
    assert meta_training_origins(os_, os_[0]) == []


# ---------------------------------------------------------------------------------------------
# a complete (small, fast) suite run
@pytest.fixture(scope="module")
def suite(tmp_path_factory, retail):
    df, meta = retail
    out = tmp_path_factory.mktemp("suite")
    s = run_suite(df, out, {"name": "test retail", "key": "test", "source": "unit test"}, meta,
                  benchmark="synthetic", version="test", budget="fast", log=lambda *_: None)
    return s, out / s["suite"]


def test_suite_selects_candidates_and_production_on_validation_only(suite):
    s, _ = suite
    for e, info in s["engines"].items():
        val = {k: v["validation"]["wape"] for k, v in info["candidates"].items()}
        assert info["selected"] == min(val, key=val.get)
        assert len(val) == 3
    meta_val = {k: v["validation"]["wape"] for k, v in s["super"]["candidates"].items()}
    assert s["super"]["selected"] == min(meta_val, key=meta_val.get)
    ev = s["evaluation"]
    assert set(ev) == {"baseline", "seasonal", "trend", "product", "super"}
    assert s["production"]["selected"] == min(ev, key=lambda m: ev[m]["validation"]["wape"])
    assert s["ranking_by_validation"][0] == s["production"]["selected"]


def test_suite_verdict_matches_test_metrics(suite):
    s, _ = suite
    ev, v = s["evaluation"], s["verdict"]
    singles = {m: ev[m]["test"]["wape"] for m in ev if m != "super"}
    assert v["best_individual_on_test"] == min(singles, key=singles.get)
    assert v["super_is_better"] == (ev["super"]["test"]["wape"] < min(singles.values()))
    assert ("lower than" in v["statement"]) == v["super_is_better"]


def test_suite_windows_are_chronological_and_disjoint(suite):
    s, _ = suite
    roles = [o["role"] for o in s["origins"]]
    assert roles == sorted(roles, key=["meta", "validation", "test"].index)
    for o in s["origins"]:
        assert o["train_end"] < o["test_start"] <= o["test_end"]
    assert s["validation_period"]["end"] < s["test_period"]["start"]
    starts = [o["test_start"] for o in s["origins"]]
    for origin, prior in s["super"]["training_windows"].items():
        assert all(p < origin for p in prior)
        ends = {o["test_start"]: o["test_end"] for o in s["origins"]}
        assert all(ends[p] < origin for p in prior), "a meta-learner saw a window overlapping its origin"
    assert starts == sorted(starts)


def test_stacked_holdout_reproduces_the_reported_metrics(suite):
    s, d = suite
    z = np.load(d / "stack_holdout.npz")
    test = z["roles"] == "test"
    for m in ("baseline", "seasonal", "trend", "product", "super"):
        w = M.wape(z["truth"][test].transpose(1, 0, 2).reshape(z["truth"].shape[1], -1),
                   z[m][test].transpose(1, 0, 2).reshape(z["truth"].shape[1], -1))
        assert w == pytest.approx(s["evaluation"][m]["test"]["wape"], abs=0.02)


def test_saved_engines_load_and_super_combines_its_specialists(suite, retail):
    s, d = suite
    df, _ = retail
    sup = load_forecaster(d / "super")
    Y, dates = sup.prepare(df[["date", "store", "item", "sales"]])
    known = None
    parts = sup.model.specialist_forecasts(Y, dates, H, known)
    combined = sup.model.combine(parts)
    assert combined.shape == (Y.shape[0], H) and np.isfinite(combined).all()
    np.testing.assert_allclose(combined, sup.model.predict(Y, dates, H), rtol=1e-6)
    for e in ("seasonal", "trend", "product"):
        f = load_forecaster(d / e)
        assert f.version == f"{e}-test"
        meta = json.loads((d / e / "metadata.json").read_text())
        assert meta["engine"] == e and meta["benchmark"] == "synthetic"
        assert {"validation_metrics", "test_metrics", "metrics_by_horizon", "comparison"} <= set(meta)
        np.testing.assert_allclose(parts[e], f.model.predict(Y, dates, H), rtol=1e-6)
    frame = sup.frame(combined, dates)
    assert {"yhat", "lo80", "hi80", "lo95", "hi95"} <= set(frame.columns)
    assert (frame["lo95"] <= frame["yhat"]).all() and (frame["yhat"] <= frame["hi95"]).all()
