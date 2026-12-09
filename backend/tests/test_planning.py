"""Purchase orders, forecasting, replenishment, dashboard and the model registry."""

import copy
import json
import math
import time

import pandas as pd
import pytest
from sqlalchemy import func, select

from app.models import (Forecast, Inventory, ModelMetric, ModelVersion, MovementType, Product, StockMovement,
                        Warehouse)
from app.services import forecasting as fc_svc
from app.services import replenishment
from tests.conftest import STORES, ITEMS


def _linked(db):
    """A dataset-linked (product, warehouse) pair the model was trained on."""
    p = db.scalars(select(Product).where(Product.dataset_item_id == ITEMS[0])).one()
    w = db.scalars(select(Warehouse).where(Warehouse.dataset_store_id == STORES[0])).one()
    return p, w


# ---------------- purchase orders ----------------
def test_purchase_order_lifecycle_and_receiving(client, db):
    p, w = _linked(db)
    on_hand = db.scalars(select(Inventory).where(Inventory.product_id == p.id, Inventory.warehouse_id == w.id)).one().on_hand
    r = client.post("/api/purchase-orders", json={"supplier_id": p.supplier_id, "warehouse_id": w.id,
                                                   "items": [{"product_id": p.id, "quantity_ordered": 30}]})
    assert r.status_code == 201, r.text
    po = r.json()
    assert po["status"] == "draft" and po["po_number"].startswith("PO-2018-") and po["total_units"] == 30
    assert po["items"][0]["unit_cost"] == float(p.purchase_price)
    # edit while draft
    po = client.put(f"/api/purchase-orders/{po['id']}", json={"items": [{"product_id": p.id, "quantity_ordered": 40}]}).json()
    assert po["total_units"] == 40
    # invalid jump
    assert client.post(f"/api/purchase-orders/{po['id']}/status", json={"status": "ordered"}).status_code == 400
    assert client.post(f"/api/purchase-orders/{po['id']}/receive", json={}).status_code == 400
    for s in ("pending", "approved", "ordered"):
        po = client.post(f"/api/purchase-orders/{po['id']}/status", json={"status": s}).json()
        assert po["status"] == s
    assert client.put(f"/api/purchase-orders/{po['id']}", json={"notes": "late edit"}).status_code == 400
    item_id = po["items"][0]["id"]
    # partial receipt keeps the order open
    po = client.post(f"/api/purchase-orders/{po['id']}/receive", json={"quantities": {str(item_id): 15}}).json()
    assert po["status"] == "ordered" and po["items"][0]["quantity_received"] == 15
    assert client.post(f"/api/purchase-orders/{po['id']}/receive",
                       json={"quantities": {str(item_id): 99}}).status_code == 400  # more than outstanding
    po = client.post(f"/api/purchase-orders/{po['id']}/receive", json={}).json()
    assert po["status"] == "received" and po["received_date"] == "2018-01-01"
    db.expire_all()
    inv = db.scalars(select(Inventory).where(Inventory.product_id == p.id, Inventory.warehouse_id == w.id)).one()
    assert inv.on_hand == on_hand + 40
    receipts = db.scalars(select(StockMovement).where(StockMovement.reference_type == "purchase_order",
                                                      StockMovement.reference_id == po["id"])).all()
    assert [m.quantity for m in receipts] == [15, 25]
    assert all(m.movement_type == MovementType.purchase_receipt for m in receipts)
    # finished orders are frozen
    assert client.post(f"/api/purchase-orders/{po['id']}/status", json={"status": "cancelled"}).status_code == 400
    assert client.delete(f"/api/purchase-orders/{po['id']}").status_code == 409


def test_cancel_and_delete_draft(client, db):
    p, w = _linked(db)
    po = client.post("/api/purchase-orders", json={"supplier_id": p.supplier_id, "warehouse_id": w.id,
                                                    "items": [{"product_id": p.id, "quantity_ordered": 5}]}).json()
    assert client.delete(f"/api/purchase-orders/{po['id']}").status_code == 204
    po = client.post("/api/purchase-orders", json={"supplier_id": p.supplier_id, "warehouse_id": w.id, "status": "pending",
                                                    "items": [{"product_id": p.id, "quantity_ordered": 5}]}).json()
    assert client.post(f"/api/purchase-orders/{po['id']}/status", json={"status": "cancelled"}).json()["status"] == "cancelled"
    assert client.post("/api/purchase-orders", json={"supplier_id": p.supplier_id, "warehouse_id": w.id,
                                                      "items": []}).status_code == 422


# ---------------- forecasting ----------------
def test_forecasts_come_from_the_trained_model(client, db):
    mv = fc_svc.active_model(db)
    assert mv is not None and mv.status.value == "active"
    run = fc_svc.latest_run(db)
    assert run.model_version_id == mv.id and run.origin_date.isoformat() == "2018-01-01"
    frame = fc_svc.run_frame(db, run)
    p, w = _linked(db)
    mine = frame[(frame["product_id"] == p.id) & (frame["warehouse_id"] == w.id)].sort_values("step")
    assert len(mine) == 90 and (mine["method"] == "model").all()
    # recompute directly with the stored artifact: identical numbers
    fc = fc_svc.get_forecaster(mv)
    direct = fc.forecast(fc_svc.model_history(db), 90, origin=pd.Timestamp("2018-01-01"))
    d = direct[(direct["store"] == STORES[0]) & (direct["item"] == ITEMS[0])].sort_values("step")
    assert mine["yhat"].round(3).tolist() == d["yhat"].round(3).tolist()
    # unlinked products fall back to a recent-average method, clearly labelled
    assert set(frame["method"]) <= {"model", "recent_average"}


def test_forecast_series_endpoint(client, db):
    p, w = _linked(db)
    r = client.get("/api/forecasts/series", params={"product_id": p.id, "warehouse_id": w.id, "horizon": 14,
                                                    "history_days": 30}).json()
    actual = [x for x in r["points"] if "actual" in x]
    fut = [x for x in r["points"] if "forecast" in x]
    assert len(actual) == 30 and len(fut) == 14
    assert actual[-1]["date"] == "2017-12-31" and fut[0]["date"] == "2018-01-01"
    assert all(x["lo95"] <= x["lo80"] <= x["forecast"] <= x["hi80"] <= x["hi95"] for x in fut)
    assert [t["days"] for t in r["totals"]] == [7, 14, 30, 60, 90]
    assert r["totals"][0]["lo80"] <= r["totals"][0]["units"] <= r["totals"][0]["hi80"]
    bt = client.get("/api/forecasts/backtest", params={"product_id": p.id, "warehouse_id": w.id}).json()
    assert len(bt["folds"]) == 2 and bt["series"] == 1
    assert bt["folds"][-1]["metrics"]["wape"] > 0


def test_regenerate_forecasts_picks_up_new_sales(client, db):
    runs_before = len(client.get("/api/forecasts/runs").json())
    r = client.post("/api/forecasts/generate")
    assert r.status_code == 201 and r.json()["series_count"] > 0
    assert len(client.get("/api/forecasts/runs").json()) == runs_before + 1


# ---------------- replenishment ----------------
def test_replenishment_formulas(client, db):
    recs = replenishment.compute(db)
    cfg = client.get("/api/settings").json()
    from statistics import NormalDist
    z = NormalDist().inv_cdf(cfg["service_level"])
    run, frame = fc_svc.current_frame(db)
    checked = 0
    for r in recs:
        if r.forecast_method != "model":
            continue
        f = frame[(frame["product_id"] == r.product_id) & (frame["warehouse_id"] == r.warehouse_id)].sort_values("step")
        y = f["yhat"].to_numpy()
        assert r.demand_lead_time == pytest.approx(y[:r.lead_time_days].sum(), abs=0.1)
        p = db.get(Product, r.product_id)
        assert r.safety_stock >= p.min_stock
        assert r.reorder_point == pytest.approx(max(r.demand_lead_time + r.safety_stock, p.reorder_threshold), abs=0.15)
        assert r.inventory_position == r.on_hand + r.incoming
        if r.inventory_position <= r.reorder_point:
            mult = p.order_multiple
            assert r.recommended_qty == math.ceil((r.order_up_to - r.inventory_position) / mult) * mult
            assert r.recommended_qty % mult == 0
        else:
            assert r.recommended_qty == 0
        if r.days_to_stockout is not None and r.on_hand > 0:
            assert y[:r.days_to_stockout].sum() < r.on_hand <= y[:r.days_to_stockout + 1].sum() + 1e-6
        checked += 1
    assert checked >= 6
    assert {r.status for r in recs} <= set(replenishment.STATUSES)


def test_open_orders_suppress_duplicate_recommendations(client, db):
    # make a linked item clearly need ordering: no open orders, almost no stock
    cand = next(r for r in replenishment.compute(db) if r.forecast_method == "model" and r.incoming == 0)
    if cand.on_hand != 1:
        client.post("/api/inventory/adjust", json={"product_id": cand.product_id, "warehouse_id": cand.warehouse_id,
                                                    "kind": "set", "quantity": 1, "reason": "test"})
    r = replenishment.compute(db, product_id=cand.product_id, warehouse_id=cand.warehouse_id)[0]
    assert r.recommended_qty > 0 and r.status == "critical"
    created = client.post("/api/purchase-orders/from-recommendations",
                          json={"lines": [{"product_id": r.product_id, "warehouse_id": r.warehouse_id,
                                           "quantity": r.recommended_qty}]})
    assert created.status_code == 201, created.text
    po = created.json()[0]
    assert po["source"] == "recommendation" and po["supplier_id"] == r.supplier_id
    after = next(x for x in replenishment.compute(db, product_id=r.product_id, warehouse_id=r.warehouse_id))
    assert after.incoming == r.incoming + r.recommended_qty
    assert after.recommended_qty == 0
    # with drafts excluded from 'incoming', the recommendation comes back
    client.put("/api/settings", json={"include_draft_po_as_incoming": False})
    again = replenishment.compute(db, product_id=r.product_id, warehouse_id=r.warehouse_id)[0]
    assert again.recommended_qty == r.recommended_qty
    client.put("/api/settings", json={"include_draft_po_as_incoming": True})


def test_safety_stock_method_is_configurable(client, db):
    p, w = _linked(db)
    base = replenishment.compute(db, product_id=p.id, warehouse_id=w.id)[0]
    client.put("/api/settings", json={"safety_stock_method": "days_of_cover", "safety_stock_days": 10})
    doc = replenishment.compute(db, product_id=p.id, warehouse_id=w.id)[0]
    assert doc.safety_stock == pytest.approx(max(10 * doc.avg_daily_demand, p.min_stock), abs=0.15)
    client.put("/api/settings", json={"safety_stock_method": "service_level", "service_level": 0.99})
    hi = replenishment.compute(db, product_id=p.id, warehouse_id=w.id)[0]
    assert hi.safety_stock >= base.safety_stock
    client.put("/api/settings", json={"service_level": 0.95})
    assert client.put("/api/settings", json={"service_level": 2}).status_code == 422


# ---------------- dashboard & analytics ----------------
def test_dashboard_reflects_database(client, db):
    d = client.get("/api/dashboard").json()
    k = d["kpis"]
    db.expire_all()
    units = db.scalar(select(func.sum(Inventory.on_hand)).join(Product).where(Product.is_active.is_(True)))
    value = sum(i.on_hand * float(i.product.purchase_price) for i in db.scalars(select(Inventory)).all()
                if i.product.is_active)
    assert k["stock_units"] == units
    assert k["inventory_value"] == pytest.approx(value, abs=0.05)
    assert k["total_products"] == db.scalar(select(func.count()).select_from(Product).where(Product.is_active.is_(True)))
    counts = {h["status"]: h["count"] for h in d["health"]}
    assert sum(counts.values()) == db.scalar(select(func.count()).select_from(Inventory).join(Product)
                                             .where(Product.is_active.is_(True)))
    # date filter
    narrow = client.get("/api/dashboard", params={"start": "2017-12-01", "end": "2017-12-31"}).json()
    assert narrow["kpis"]["sales_units"] < k["sales_units"]
    assert client.get("/api/dashboard", params={"start": "2017-12-31", "end": "2017-01-01"}).status_code == 422


def test_analytics_and_insights(client):
    ov = client.get("/api/analytics/overview").json()
    assert ov["totals"]["units"] > 0 and len(ov["monthly"]) == 12 and len(ov["weekday"]) == 7
    table = client.get("/api/analytics/products").json()["items"]
    assert {"abc", "velocity", "growth_30", "seasonal_amplitude"} <= set(table[0])
    # years are reported with their coverage so a partial year is never read as a collapse
    years = {y["year"]: y for y in ov["yearly"]}
    assert years[2016]["days"] == 366 and not years[2016]["partial"]
    assert all(y["avg_daily"] == pytest.approx(y["units"] / y["days"], abs=0.1) for y in ov["yearly"])
    # comparison buckets lie wholly inside the requested range
    cmp = client.get("/api/analytics/compare", params={"product_ids": "1,2", "start": "2017-01-01",
                                                       "end": "2017-12-31", "freq": "W"}).json()
    assert cmp["points"][0]["date"] >= "2017-01-01" and cmp["dropped_partial_buckets"] >= 1
    assert cmp["points"][-1]["date"] <= "2017-12-25"
    ins = client.get("/api/analytics/insights").json()
    for i in ins:
        assert i["facts"] and i["message"]   # every insight is backed by computed facts


# ---------------- model registry ----------------
def test_registry_metrics_match_artifact(client, db):
    m = client.get("/api/models/active").json()
    mv = db.get(ModelVersion, m["id"])
    meta = json.loads((fc_svc.resolve_artifact(mv.artifact_path) / "metadata.json").read_text())
    assert m["metrics"] == pytest.approx(meta["metrics"])
    assert m["training_records"] == meta["training"]["records"] == len(STORES) * len(ITEMS) * 1826
    n = db.scalar(select(func.count()).select_from(ModelMetric).where(ModelMetric.model_version_id == mv.id))
    assert n > 0


def test_retrain_promotes_only_a_clear_like_for_like_validation_improvement(client, db):
    from app.models import PromotionDecision
    before = client.get("/api/models/active").json()
    inc = db.get(ModelVersion, before["id"])
    saved = copy.deepcopy(inc.details)
    # make the incumbent 5 points worse on its validation windows, which the new version shares
    worse = copy.deepcopy(saved)
    c = worse["comparison"][inc.candidate]
    c["overall"]["wape"] += 5
    for f in c["folds"]:
        f["wape"] += 5
    inc.details = worse
    db.commit()
    try:
        r = client.post("/api/models/retrain")
        assert r.status_code == 202 and r.json()["status"] == "training"
        assert client.post("/api/models/retrain").status_code == 409     # one job at a time
        new_id = r.json()["id"]
        m = _wait_for(client, new_id)
        assert m["validation_start"] == before["validation_start"], "retrain used different validation windows"
        assert m["status"] == "active", m.get("error")
        assert m["metrics"]["wape"] > 0
        assert client.get(f"/api/models/{before['id']}").json()["status"] == "archived"
        db.expire_all()
        assert fc_svc.latest_run(db).model_version_id == new_id      # forecasts regenerated with the new model
        d = db.scalars(select(PromotionDecision).order_by(PromotionDecision.id.desc())).first()
        assert d.trigger == "retrain" and d.outcome == "promote" and d.selected_version == m["version"]
        assert d.improvement_wape == pytest.approx(5, abs=1e-6) and d.validation["challenger"]["wape"] > 0
    finally:
        inc = db.get(ModelVersion, before["id"])
        inc.details = saved
        db.commit()
    # reactivate the previous version
    assert client.post(f"/api/models/{before['id']}/activate").json()["status"] == "active"


def _wait_for(client, model_id: int) -> dict:
    deadline = time.time() + 240
    while time.time() < deadline:
        m = client.get(f"/api/models/{model_id}").json()
        if m["status"] != "training":
            return m
        time.sleep(1)
    raise AssertionError("training did not finish")


def test_retrained_model_without_a_clear_improvement_is_not_promoted(client, db, monkeypatch):
    from app.config import get_settings
    before = client.get("/api/models/active").json()
    run_before = fc_svc.latest_run(db).id
    # demand an impossible improvement so the policy must keep the incumbent
    monkeypatch.setattr(get_settings(), "promotion_margin_wape", 1000.0)
    m = _wait_for(client, client.post("/api/models/retrain").json()["id"])
    assert m["status"] == "archived" and m["metrics"]["wape"] > 0
    assert client.get("/api/models/active").json()["id"] == before["id"]
    db.expire_all()
    assert fc_svc.latest_run(db).id == run_before                # forecasts untouched
    notes = client.get("/api/notifications").json()["items"]
    assert any(n["severity"] == "warning" and m["version"] in n["title"] for n in notes)
