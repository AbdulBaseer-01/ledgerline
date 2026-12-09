"""Four-engine API: suite registration, registry, comparison, engine forecasts, intelligence views,
datasets, production selection and the replenishment integration.

A fast suite is trained once on the test slice (2 stores x 3 items of the public dataset) and
registered exactly as `seed` or a training job would register it.
"""

import pandas as pd
import pytest
from sqlalchemy import select

from app.config import get_settings
from app.models import ModelStatus, ModelVersion
from app.services import forecasting as fc_svc
from app.services import registry
from tests.conftest import first_location

HORIZONS = (7, 14, 30, 60, 90)


@pytest.fixture(scope="module")
def suite(client):
    from app.db import SessionLocal
    from forecasting.engines.suite import run_suite
    s = get_settings()
    df = pd.read_csv(s.dataset_path)
    meta = run_suite(df, s.artifacts_dir, {"name": "Test slice", "key": "public", "source": "unit test"},
                     benchmark="public", version="apitest", budget="fast", log=lambda *_: None)
    with SessionLocal() as db:
        result = registry.register_suite(db, s.artifacts_dir / meta["suite"], trigger="test", apply_production=True)
        d = result["decision"]
        result = {"production": result["production"], "message": result["message"],
                  "decision": {"outcome": d.outcome, "selected_version": d.selected_version,
                               "challenger_engine": d.challenger_engine, "validation": d.validation,
                               "incumbent_engine": d.incumbent_engine, "reason": d.reason}}
        db.commit()
    yield meta, result
    # leave the original model in production for any later test module
    with SessionLocal() as db:
        base = db.scalars(select(ModelVersion).where(ModelVersion.engine == "baseline")
                          .order_by(ModelVersion.trained_at.desc())).first()
        base_id = base.id if base is not None and base.status != ModelStatus.active else None
    if base_id is not None:
        client.post(f"/api/models/{base_id}/activate")


def test_suite_registers_four_versions_and_applies_the_promotion_policy(suite, db):
    meta, result = suite
    rows = db.scalars(select(ModelVersion).where(ModelVersion.suite == meta["suite"])).all()
    assert {m.engine for m in rows} == {"seasonal", "trend", "product", "super"}
    assert all(m.benchmark == "public" and m.dataset_key == "public" for m in rows)
    for m in rows:
        assert m.test_start is not None and m.validation_start < m.test_start
        assert {x.scope for x in m.metrics} >= {"overall", "test", "validation"}
    active = fc_svc.active_model(db)
    d = result["decision"]
    assert d["incumbent_engine"] == "baseline" and d["challenger_engine"] == meta["production"]["selected"]
    # the decision saw validation scores only, never test scores
    for m, v in d["validation"].items():
        assert v["wape"] == pytest.approx(meta["evaluation"][m]["validation"]["wape"])
        assert len(v["windows"]) == 2
    if d["outcome"] == "promote":
        assert active.version == d["selected_version"]
        assert d["challenger_engine"] == "baseline" or active.suite == meta["suite"]
    else:
        assert d["outcome"] == "retain" and active.engine == "baseline" and active.version == d["selected_version"]
    assert result["message"] == d["reason"] or d["reason"] in result["message"]


def test_promotion_policy_needs_a_clear_validation_margin(suite, db, monkeypatch):
    """Re-registering the suite with the margin moved either way: retained, then promoted."""
    meta, _ = suite
    current = fc_svc.active_model(db)
    s = get_settings()
    best = meta["ranking_by_validation"][0]
    inc = current.engine
    if best == inc:
        pytest.skip("the incumbent already has the lowest validation WAPE in this suite")
    monkeypatch.setattr(s, "promotion_margin_wape", 1000.0)
    res = registry.register_suite(db, s.artifacts_dir / meta["suite"], trigger="test")
    assert res["decision"].outcome == "retain" and "Inconclusive" in res["decision"].reason
    assert fc_svc.active_model(db).id == current.id
    monkeypatch.setattr(s, "promotion_margin_wape", -1000.0)
    monkeypatch.setattr(s, "promotion_require_every_window", False)
    res = registry.register_suite(db, s.artifacts_dir / meta["suite"], trigger="test")
    assert res["decision"].outcome == "promote" and fc_svc.active_model(db).engine == best
    db.rollback()                                       # leave production as the fixture set it
    assert fc_svc.active_model(db).id == current.id


def test_decisions_endpoint_lists_the_policy_and_records(client, suite):
    r = client.get("/api/models/decisions").json()
    assert r["policy"]["margin_wape"] == get_settings().promotion_margin_wape
    assert "validation" in r["policy"]["uses"] and "test" in r["policy"]["uses"]
    sd = [d for d in r["items"] if d["suite"] == suite[0]["suite"] and d["trigger"] == "suite"]
    assert sd and sd[-1]["outcome"] in ("promote", "retain") and sd[-1]["reason"]


def test_registry_lists_every_engine_with_metrics(client, suite):
    r = client.get("/api/models/registry").json()
    assert set(r["engines"]) == {"baseline", "seasonal", "trend", "product", "super"}
    for e in ("seasonal", "trend", "product", "super"):
        mv = r["engines"][e]["latest"]["public"]
        assert mv["algorithm"] and mv["dataset_name"] and mv["trained_at"] and mv["training_records"] > 0
        assert set(mv["metrics"]) >= {"mae", "rmse", "wape", "smape"}
        assert mv["validation_start"] and mv["test_start"] and mv["horizon_days"] == 90
        assert mv["version"].startswith(e) and mv["status"] in ("active", "archived")
    assert any(s["suite"] == suite[0]["suite"] for s in r["suites"])
    assert any(d["key"] == "public" and d["benchmark"] == "public" for d in r["datasets"])
    be = r["baseline_eval"]["public"]
    assert be["suite"] == suite[0]["suite"]
    assert be["test"]["wape"] == pytest.approx(suite[0]["evaluation"]["baseline"]["test"]["wape"])
    only = client.get("/api/models", params={"engine": "trend", "benchmark": "public"}).json()["items"]
    assert only and all(m["engine"] == "trend" for m in only)


def test_compare_reports_every_model_on_identical_windows(client, suite):
    c = client.get("/api/models/compare").json()
    assert [r["model"] for r in sorted(c["rows"], key=lambda r: r["rank"])][0] == c["production"]
    assert "promotion policy" in c["production_rule"] and c["deployed"]["engine"] == "baseline"
    assert {r["model"] for r in c["rows"]} == {"baseline", "seasonal", "trend", "product", "super"}
    best = min((r for r in c["rows"] if r["model"] != "super"), key=lambda r: r["test"]["wape"])
    sup = next(r for r in c["rows"] if r["model"] == "super")
    assert c["verdict"]["super_is_better"] == (sup["test"]["wape"] < best["test"]["wape"])
    assert set(c["candidates"]) == {"seasonal", "trend", "product", "super"}
    assert {k["key"] for k in c["candidates"]["super"]["candidates"]} == {"ridge", "elasticnet", "weighted_average"}
    assert client.get("/api/models/compare", params={"suite": "suite-nope"}).status_code == 404


@pytest.mark.parametrize("engine", ["seasonal", "trend", "product", "super"])
def test_engine_forecast_endpoints(client, suite, engine):
    pid = client.get("/api/products", params={"page_size": 1}).json()["items"][0]["id"]
    wid = first_location(client, pid)
    for h in HORIZONS:
        r = client.get(f"/api/forecast/{engine}", params={"product_id": pid, "warehouse_id": wid, "horizon": h})
        assert r.status_code == 200, r.text
        f = r.json()
        assert len(f["points"]) == h and f["horizon"] == h
        p = f["points"][0]
        assert {"date", "predicted_units", "lo80", "hi80", "lo95", "hi95"} <= set(p)
        assert p["lo95"] <= p["predicted_units"] <= p["hi95"]
        m = f["model"]
        assert m["engine"] == engine and m["version"] and m["name"] and m["training_version"] == suite[0]["suite"]
        assert m["data_source"] and h in m["supported_horizons"]
        assert m["history_gap_days"] == 0 and m["history_warning"] is None
        assert [t["days"] for t in f["totals"]] == [w for w in HORIZONS if w <= h]
    via_param = client.get("/api/forecast", params={"model": engine, "horizon": 7}).json()
    assert via_param["model"]["engine"] == engine
    assert client.get(f"/api/forecast/{engine}", params={"horizon": 45}).status_code == 422


def test_production_forecast_and_comparison(client, suite):
    f = client.get("/api/forecast", params={"horizon": 30}).json()
    assert f["engine"] == "production" and len(f["points"]) == 30 and f["model"]["version"]
    c = client.get("/api/forecast/compare", params={"horizon": 14}).json()
    assert set(c["engines"]) == {"seasonal", "trend", "product", "super"} and c["history"]
    assert all(len(c["engines"][e]["points"]) == 14 for e in c["engines"])
    b = client.get("/api/forecast/backtest", params={"role": "test"}).json()
    assert len(b["windows"]) == 2 and set(b["models"]) >= {"seasonal", "trend", "product", "super", "baseline"}
    assert b["pooled"]["super"]["wape"] == pytest.approx(suite[0]["evaluation"]["super"]["test"]["wape"], abs=0.05)


def test_uncovered_product_is_reported_not_guessed(client, suite):
    body = {"name": "Brand new item", "sku": "NEW-ENG-1", "selling_price": 3, "purchase_price": 1}
    pid = client.post("/api/products", json=body).json()["id"]
    r = client.get("/api/forecast/super", params={"product_id": pid})
    assert r.status_code == 404 and "not part of" in r.json()["detail"]


@pytest.mark.parametrize("view", ["seasonal", "trend", "product"])
def test_intelligence_views(client, suite, view):
    r = client.get(f"/api/intelligence/{view}")
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["model"]["engine"] == view and d["products"]
    if view == "seasonal":
        assert len(d["weekday"]) == 7 and len(d["months"]) == 12 and d["outlook"]
    if view == "trend":
        assert sum(d["counts"].values()) == len(d["products"]) and d["weekly"]
        assert {p["trend"] for p in d["products"]} <= {"growing", "stable", "declining"}
    if view == "product":
        assert [p["rank"] for p in d["products"]] == list(range(1, len(d["products"]) + 1))
        assert sum(p["share_pct"] for p in d["products"]) == pytest.approx(100, abs=0.5)
        pid = d["products"][0]["product_id"]
        one = client.get("/api/intelligence/product", params={"product_id": pid, "horizon": 7}).json()
        assert one["locations"] and one["horizon"] == 7


def test_production_engine_drives_replenishment(client, suite, db):
    sup = db.scalars(select(ModelVersion).where(ModelVersion.suite == suite[0]["suite"],
                                                ModelVersion.engine == "super")).one()
    r = client.post(f"/api/models/{sup.id}/activate")
    assert r.status_code == 200, r.text
    d = client.get("/api/models/decisions", params={"limit": 1}).json()["items"][0]
    assert d["trigger"] == "manual" and d["outcome"] == "manual" and d["selected_version"] == sup.version
    assert d["actor"] and "manually" in d["reason"]
    f = client.get("/api/forecast", params={"horizon": 7}).json()
    assert f["model"]["engine"] == "super" and "model" in f["methods"]
    rep = client.get("/api/replenishment", params={"page_size": 500}).json()
    assert rep["forecast_model"]["engine"] == "super" and rep["forecast_model"]["version"] == sup.version
    for row in rep["items"]:
        assert 0 <= row["stockout_risk"] <= 1 and 0 <= row["overstock_risk"] <= 1
        assert row["reorder_point"] >= row["safety_stock"]
        assert row["forecast_method"] in ("model", "recent_average", "none")
    risky = [x for x in rep["items"] if x["inventory_position"] <= 0 and x["demand_lead_time"] > 0]
    assert all(x["stockout_risk"] > 0.5 for x in risky)


def test_backtest_with_zero_demand_reports_undefined_metrics_as_null(client, suite, db):
    # one product at one location with no sales in the test windows: WAPE and bias are undefined, not 500s
    import numpy as np
    path = get_settings().artifacts_dir / suite[0]["suite"] / "stack_holdout.npz"
    original = path.read_bytes()
    with np.load(path) as f:
        z = dict(f)
    items, stores = fc_svc.id_maps(db)             # dataset item -> product id, dataset store -> warehouse id
    pid, wid = items[int(z["item_ids"][0])], stores[int(z["store_ids"][0])]
    sel = (z["item_ids"] == z["item_ids"][0]) & (z["store_ids"] == z["store_ids"][0])
    assert sel.sum() == 1
    try:
        z["truth"][:, sel, :] = 0
        np.savez_compressed(path, **z)
        r = client.get("/api/forecast/backtest", params={"product_id": pid, "warehouse_id": wid, "role": "test"})
        assert r.status_code == 200, r.text
        for w in r.json()["windows"]:
            for m in w["metrics"].values():
                assert m["wape"] is None and m["bias"] is None and m["mae"] >= 0
        # pooled over every series the metrics are still defined
        assert client.get("/api/forecast/backtest", params={"role": "test"}).json()["pooled"]["super"]["wape"] > 0
    finally:
        path.write_bytes(original)


def test_production_forecast_and_replenishment_flag_stale_history(client, suite):
    before = client.get("/api/settings").json()["business_date"]
    try:
        assert client.put("/api/settings", json={"business_date": "2026-12-07"}).status_code == 200
        f = client.get("/api/forecast", params={"horizon": 7}).json()
        assert f["model"]["history_gap_days"] > 3000 and "not meaningful" in f["model"]["history_warning"]
        rep = client.get("/api/replenishment", params={"page_size": 1}).json()["forecast_model"]
        assert rep["history_warning"] == f["model"]["history_warning"]
    finally:
        client.put("/api/settings", json={"business_date": before})
    f = client.get("/api/forecast", params={"horizon": 7}).json()
    assert f["model"]["history_warning"] is None and f["model"]["history_gap_days"] <= 7
    assert client.get("/api/replenishment", params={"page_size": 1}).json()["forecast_model"]["history_warning"] is None


def test_retraining_the_original_model_keeps_a_suite_chosen_engine(client, suite):
    import time
    active = client.get("/api/models/active").json()
    assert active["engine"] == "super"                    # set by the previous test
    r = client.post("/api/models/retrain")
    assert r.status_code == 202, r.text
    new_id, deadline = r.json()["id"], time.time() + 240
    while time.time() < deadline and client.get(f"/api/models/{new_id}").json()["status"] == "training":
        time.sleep(1)
    m = client.get(f"/api/models/{new_id}").json()
    assert m["status"] == "archived", m.get("error")
    assert client.get("/api/models/active").json()["id"] == active["id"]


def test_datasets_generate_describe_and_delete(client):
    lst = client.get("/api/datasets").json()["items"]
    keys = {d["key"] for d in lst}
    assert {"public", "business"} <= keys
    assert all(not d["synthetic"] and d["deployable"] for d in lst if d["key"] in ("public", "business"))
    r = client.post("/api/datasets/generate", json={"kind": "synthetic_urban", "seed": 5, "years": 2,
                                                   "locations": 2, "items": 6})
    assert r.status_code == 201, r.text
    d = r.json()
    assert d["synthetic"] and d["benchmark"] == "synthetic" and not d["deployable"] and d["seed"] == 5
    assert d["provenance"]["label"].startswith("SYNTHETIC") and d["summary"]["stores"] == 2
    assert client.get(f"/api/datasets/{d['key']}").json()["config"]["n_materials"] == 6
    assert client.post("/api/datasets/generate", json={"kind": "synthetic_retail", "years": 9}).status_code == 422
    assert client.post("/api/datasets/generate", json={"kind": "real_sales"}).status_code == 422
    assert client.delete("/api/datasets/public").status_code == 400
    assert client.delete(f"/api/datasets/{d['key']}").status_code == 204
    assert client.get(f"/api/datasets/{d['key']}").status_code == 404


def test_train_endpoint_validates_its_input(client):
    assert client.post("/api/models/train", json={"dataset": "no-such-dataset"}).status_code == 404
    assert client.post("/api/models/train", json={"dataset": "public", "budget": "huge"}).status_code == 422
    assert client.get("/api/models/jobs").json()["training"] is False


def test_synthetic_models_cannot_serve_production(db):
    mv = ModelVersion(version="seasonal-synthetic-x", name="x", status=ModelStatus.archived, trigger="test",
                      engine="seasonal", benchmark="synthetic")
    with pytest.raises(ValueError):
        registry.activate(db, mv)


def test_stale_history_is_flagged():
    import numpy as np
    from app.services.engines import SuiteForecast, history_info
    sf = SuiteForecast("s", pd.Timestamp("2026-12-07"), pd.date_range("2026-12-07", periods=90), np.array([1]),
                       np.array([1]), {}, {}, 0.0, pd.Timestamp("2017-12-31"))
    info = history_info(sf)
    assert info["history_gap_days"] > 3000 and "not meaningful" in info["history_warning"]
    fresh = SuiteForecast("s", pd.Timestamp("2018-01-01"), sf.dates, sf.store_ids, sf.item_ids, {}, {}, 0.0,
                          pd.Timestamp("2017-12-31"))
    assert history_info(fresh)["history_warning"] is None
