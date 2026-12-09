"""Auth, products, catalog and inventory ledger behaviour."""

from sqlalchemy import func, select

from app.models import DailySales, Inventory, MovementType, SalesTransaction, StockMovement


def test_health_and_auth(client):
    from fastapi.testclient import TestClient
    from app.main import app
    anon = TestClient(app)
    assert anon.get("/api/health").json() == {"status": "ok"}
    assert anon.get("/api/products").status_code == 401
    assert anon.post("/api/auth/login", json={"email": "admin@demo.local", "password": "wrong"}).status_code == 401
    assert client.get("/api/auth/me").json()["email"] == "admin@demo.local"


def test_create_product_persists_with_opening_stock(client, db):
    wh = client.get("/api/warehouses").json()[0]["id"]
    cat = client.get("/api/categories").json()[0]["id"]
    sup = client.get("/api/suppliers").json()[0]["id"]
    body = {"name": "Test Widget", "sku": "TST-0001", "category_id": cat, "supplier_id": sup,
            "default_warehouse_id": wh, "selling_price": 9.5, "purchase_price": 5.25, "min_stock": 5,
            "max_stock": 200, "reorder_threshold": 20, "initial_stock": 40}
    r = client.post("/api/products", json=body)
    assert r.status_code == 201, r.text
    pid = r.json()["id"]
    got = client.get(f"/api/products/{pid}").json()
    assert got["sku"] == "TST-0001" and got["on_hand"] == 40 and got["data_origin"] == "user"
    mv = db.scalars(select(StockMovement).where(StockMovement.product_id == pid)).all()
    assert [(m.movement_type, m.quantity, m.balance_after) for m in mv] == [(MovementType.opening_balance, 40, 40)]
    # appears in search
    found = client.get("/api/products", params={"q": "Test Widget"}).json()
    assert found["total"] == 1 and found["items"][0]["id"] == pid


def test_product_validation(client):
    base = {"name": "Bad", "sku": "BAD-1", "selling_price": 1, "purchase_price": 1}
    assert client.post("/api/products", json={**base, "min_stock": 10, "max_stock": 5}).status_code == 422
    assert client.post("/api/products", json={**base, "selling_price": -1}).status_code == 422
    assert client.post("/api/products", json={**base, "sku": "has space"}).status_code == 422
    assert client.post("/api/products", json={**base, "sku": "TST-0001"}).status_code == 409  # duplicate SKU
    assert client.post("/api/products", json={**base, "category_id": 99999}).status_code == 400


def test_update_and_delete_product(client):
    r = client.post("/api/products", json={"name": "Temp", "sku": "TMP-9", "selling_price": 2, "purchase_price": 1})
    pid = r.json()["id"]
    upd = client.put(f"/api/products/{pid}", json={"name": "Temp Renamed", "sku": "TMP-9", "selling_price": 3,
                                                  "purchase_price": 1.5, "is_active": True}).json()
    assert upd["name"] == "Temp Renamed" and upd["selling_price"] == 3
    assert client.delete(f"/api/products/{pid}").json()["deleted"] is True
    assert client.get(f"/api/products/{pid}").status_code == 404
    # a product with sales history is archived, never destroyed
    res = client.delete("/api/products/1").json()
    assert res == {"deleted": False, "archived": True, "message": res["message"]}
    assert client.get("/api/products/1").json()["is_active"] is False
    client.post("/api/products/1/restore")
    assert client.get("/api/products/1").json()["is_active"] is True


def test_stock_adjustments_write_the_ledger(client, db):
    pid = client.get("/api/products", params={"q": "TST-0001"}).json()["items"][0]["id"]
    wh = client.get(f"/api/products/{pid}").json()["default_warehouse_id"]
    r = client.post("/api/inventory/adjust", json={"product_id": pid, "warehouse_id": wh, "kind": "addition",
                                                    "quantity": 10, "reason": "found pallet"})
    assert r.status_code == 201 and r.json()["balance_after"] == 50
    r = client.post("/api/inventory/adjust", json={"product_id": pid, "warehouse_id": wh, "kind": "reduction",
                                                    "quantity": 5, "reason": "damaged"})
    assert r.json()["quantity"] == -5 and r.json()["balance_after"] == 45
    r = client.post("/api/inventory/adjust", json={"product_id": pid, "warehouse_id": wh, "kind": "set",
                                                    "quantity": 42, "reason": "cycle count"})
    assert r.json()["movement_type"] == "adjustment" and r.json()["quantity"] == -3
    # cannot go negative; nothing is written when refused
    before = db.scalar(select(func.count()).select_from(StockMovement))
    r = client.post("/api/inventory/adjust", json={"product_id": pid, "warehouse_id": wh, "kind": "reduction",
                                                    "quantity": 1000})
    assert r.status_code == 409
    db.expire_all()
    assert db.scalar(select(func.count()).select_from(StockMovement)) == before
    assert client.get(f"/api/products/{pid}").json()["on_hand"] == 42
    hist = client.get("/api/stock-movements", params={"product_id": pid}).json()
    assert hist["total"] == 4 and hist["items"][0]["balance_after"] == 42


def test_recording_a_sale(client, db):
    pid = client.get("/api/products", params={"q": "TST-0001"}).json()["items"][0]["id"]
    wh = client.get(f"/api/products/{pid}").json()["default_warehouse_id"]
    overview_before = client.get("/api/analytics/overview", params={"start": "2018-01-01", "end": "2018-01-01"}).json()
    r = client.post("/api/sales", json={"product_id": pid, "warehouse_id": wh, "quantity": 7, "customer_ref": "T-1"})
    assert r.status_code == 201, r.text
    sale = r.json()
    assert sale["on_hand_after"] == 35 and sale["total"] == 7 * 9.5 and sale["sale_date"] == "2018-01-01"
    db.expire_all()
    mv = db.get(StockMovement, db.get(SalesTransaction, sale["id"]).stock_movement_id)
    assert mv.movement_type == MovementType.sale and mv.quantity == -7
    daily = db.scalars(select(DailySales).where(DailySales.product_id == pid)).one()
    assert daily.units == 7
    # analytics see the sale immediately (cache invalidated)
    overview_after = client.get("/api/analytics/overview", params={"start": "2018-01-01", "end": "2018-01-01"}).json()
    assert overview_after["totals"]["units"] == overview_before["totals"]["units"] + 7
    # overselling is refused
    assert client.post("/api/sales", json={"product_id": pid, "warehouse_id": wh, "quantity": 999}).status_code == 409


def test_ledger_matches_balances(db):
    """For every product/location, on_hand equals the sum of its movements."""
    sums = dict(((p, w), s) for p, w, s in db.execute(
        select(StockMovement.product_id, StockMovement.warehouse_id, func.sum(StockMovement.quantity))
        .group_by(StockMovement.product_id, StockMovement.warehouse_id)).all())
    for inv in db.scalars(select(Inventory)).all():
        assert inv.on_hand == sums.get((inv.product_id, inv.warehouse_id), 0), (inv.product_id, inv.warehouse_id)
        assert inv.on_hand >= 0


def test_catalog_crud(client):
    c = client.post("/api/categories", json={"name": "Seasonal"}).json()
    assert client.post("/api/categories", json={"name": "seasonal"}).status_code == 409
    assert client.put(f"/api/categories/{c['id']}", json={"name": "Seasonal Goods"}).json()["name"] == "Seasonal Goods"
    assert client.delete(f"/api/categories/{c['id']}").status_code == 204
    s = client.post("/api/suppliers", json={"name": "Acme Test", "lead_time_days": 9, "email": "a@b.co"}).json()
    assert s["lead_time_days"] == 9
    assert client.post("/api/suppliers", json={"name": "X", "email": "not-an-email"}).status_code == 422
    assert client.delete(f"/api/suppliers/{s['id']}").status_code == 204
    w = client.post("/api/warehouses", json={"code": "t01", "name": "Test DC"}).json()
    assert w["code"] == "T01"
    assert client.delete(f"/api/warehouses/{w['id']}").status_code == 204
    # dataset-linked locations cannot be deleted
    assert client.delete("/api/warehouses/1").status_code == 409


def test_pagination(client):
    r = client.get("/api/products", params={"page": 2, "page_size": 10}).json()
    assert r["page"] == 2 and r["page_size"] == 10 and len(r["items"]) == 10 and r["total"] >= 50
    assert client.get("/api/products", params={"page_size": 10000}).status_code == 422
