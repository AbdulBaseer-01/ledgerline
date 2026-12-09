"""Initial setup: schema, demo operational data, real sales history, model registration, forecasts.

    python -m app.seed            # first-time setup (refuses to run on a non-empty database)
    python -m app.seed --reset    # drop everything and rebuild

Data provenance
---------------
* REAL:   daily_sales rows with source='dataset' are the observations from the Kaggle
          Store Item Demand Forecasting dataset (store 1-10 -> locations, item 1-50 -> products).
* DEMO:   product names, categories, prices, suppliers, location names, opening stock levels,
          purchase orders and a few sales on the business date are simulated, deterministic
          (fixed random seed) and tagged data_origin='demo' in the database.
"""

from __future__ import annotations

import argparse
import logging
import time
from datetime import timedelta
from pathlib import Path

import numpy as np
import pandas as pd
from alembic import command
from alembic.config import Config
from sqlalchemy import func, insert, select, update

from .config import BACKEND_DIR, get_settings
from .db import SessionLocal, engine
from .models import (StockMovement, Category, DailySales, DataOrigin, MovementType, POStatus, Product, Supplier, User,
                     Warehouse)
from .security import hash_password
from .services import cube, purchasing, registry, replenishment
from .services import forecasting as fc_svc
from .services import settings as settings_svc
from .services.inventory import apply_movement, record_sale

log = logging.getLogger("ims.seed")
DEMO_EMAIL = "admin@demo.local"
DEMO_PASSWORD = "demo1234"

CATEGORIES = {
    "Pantry Staples": "Shelf-stable grains, oils, sauces and canned goods",
    "Coffee & Tea": "Whole bean coffee, ground coffee and loose-leaf tea",
    "Snacks": "Crisps, nuts, bars and crackers",
    "Beverages": "Juices, sparkling water and soft drinks",
    "Baking": "Flour, sugar, baking mixes and supplies",
    "Household": "Cleaning products and paper goods",
    "Personal Care": "Soap, oral care and toiletries",
    "Breakfast": "Cereal, oats, spreads and syrups",
}
# (name, category, selling price) for dataset items 1..50
PRODUCTS = [
    ("Arborio Rice 1kg", "Pantry Staples", 4.49), ("Extra Virgin Olive Oil 750ml", "Pantry Staples", 11.99),
    ("Crushed Tomatoes 800g", "Pantry Staples", 2.29), ("Chickpeas 400g", "Pantry Staples", 1.39),
    ("Penne Rigate 500g", "Pantry Staples", 1.89), ("Basmati Rice 2kg", "Pantry Staples", 7.49),
    ("Coconut Milk 400ml", "Pantry Staples", 2.19), ("Colombian Whole Bean 1kg", "Coffee & Tea", 18.99),
    ("Espresso Ground 250g", "Coffee & Tea", 7.99), ("English Breakfast Tea 80ct", "Coffee & Tea", 5.49),
    ("Green Tea Sencha 50ct", "Coffee & Tea", 4.99), ("Decaf Ground 250g", "Coffee & Tea", 8.49),
    ("Chai Concentrate 1L", "Coffee & Tea", 6.29), ("Sea Salt Kettle Chips 150g", "Snacks", 3.29),
    ("Roasted Almonds 300g", "Snacks", 6.99), ("Oat Granola Bars 6pk", "Snacks", 4.49),
    ("Rosemary Crackers 200g", "Snacks", 3.79), ("Dark Chocolate 85% 100g", "Snacks", 3.49),
    ("Trail Mix 400g", "Snacks", 5.99), ("Sparkling Water Lime 12pk", "Beverages", 6.49),
    ("Orange Juice 1.5L", "Beverages", 4.29), ("Cold Brew Coffee 1L", "Beverages", 5.99),
    ("Ginger Ale 6pk", "Beverages", 4.99), ("Coconut Water 1L", "Beverages", 3.99),
    ("Kombucha Original 500ml", "Beverages", 3.49), ("All-Purpose Flour 2kg", "Baking", 3.29),
    ("Cane Sugar 1kg", "Baking", 2.49), ("Baking Soda 500g", "Baking", 1.99),
    ("Vanilla Extract 100ml", "Baking", 9.99), ("Cocoa Powder 250g", "Baking", 5.49),
    ("Active Dry Yeast 3pk", "Baking", 2.29), ("Dish Soap Lemon 750ml", "Household", 3.49),
    ("Laundry Liquid 2L", "Household", 12.99), ("Paper Towels 6 Roll", "Household", 8.99),
    ("Multi-Surface Spray 500ml", "Household", 4.29), ("Compostable Trash Bags 30ct", "Household", 7.49),
    ("Sponges 6pk", "Household", 3.99), ("Bar Soap Oatmeal 4pk", "Personal Care", 5.99),
    ("Toothpaste Mint 100ml", "Personal Care", 3.79), ("Shampoo Argan 400ml", "Personal Care", 8.49),
    ("Hand Wash Refill 1L", "Personal Care", 6.99), ("Cotton Swabs 300ct", "Personal Care", 2.99),
    ("Rolled Oats 1kg", "Breakfast", 3.49), ("Maple Syrup 375ml", "Breakfast", 10.99),
    ("Peanut Butter Crunchy 500g", "Breakfast", 4.79), ("Strawberry Jam 340g", "Breakfast", 3.99),
    ("Corn Flakes 500g", "Breakfast", 3.29), ("Muesli Fruit & Nut 750g", "Breakfast", 5.79),
    ("Honey Wildflower 500g", "Breakfast", 8.99), ("Almond Butter 340g", "Breakfast", 9.49),
]
SUPPLIERS = [
    # name, contact, lead time (days), categories supplied
    ("Coastal Dry Goods Ltd", "Maria Okafor", 7, ["Pantry Staples", "Baking"]),
    ("Highland Roasters", "Tom Becker", 5, ["Coffee & Tea"]),
    ("Crunch & Co Distribution", "Aisha Rahman", 10, ["Snacks"]),
    ("Brightwater Beverages", "Liam Novak", 4, ["Beverages"]),
    ("CleanHome Wholesale", "Priya Shah", 14, ["Household", "Personal Care"]),
    ("Morning Table Foods", "Diego Alvarez", 21, ["Breakfast"]),
]
LOCATIONS = [  # dataset store number -> code, name, city
    (1, "S01", "Downtown Market", "Portland"), (2, "S02", "Riverside", "Portland"),
    (3, "S03", "Harbor Point", "Seattle"), (4, "S04", "Eastgate", "Seattle"),
    (5, "S05", "Hillcrest", "Tacoma"), (6, "S06", "Union Square", "Spokane"),
    (7, "S07", "Lakeview", "Boise"), (8, "S08", "Northside", "Eugene"),
    (9, "S09", "Old Town", "Salem"), (10, "S10", "Westfield", "Bend"),
]


def alembic_cfg() -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", get_settings().database_url)
    return cfg


def migrate(reset: bool) -> None:
    cfg = alembic_cfg()
    if reset:
        command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")


def load_history(db, csv_path: Path, items: dict[int, int], stores: dict[int, int]) -> int:
    df = pd.read_csv(csv_path)
    df = df.dropna()
    rows = pd.DataFrame({
        "sale_date": pd.to_datetime(df["date"]).dt.date, "product_id": df["item"].map(items),
        "warehouse_id": df["store"].map(stores), "units": df["sales"].astype(int).clip(lower=0),
        "source": DataOrigin.dataset.value,
    }).dropna()
    rows = rows.groupby(["sale_date", "product_id", "warehouse_id", "source"], as_index=False)["units"].sum()
    records = rows.astype({"product_id": int, "warehouse_id": int}).to_dict("records")
    chunk = 50_000
    for i in range(0, len(records), chunk):
        db.execute(insert(DailySales), records[i:i + chunk])
    return len(records)


def seed(reset: bool = False, csv_path: Path | None = None, train_if_missing: bool = True) -> None:
    t0 = time.time()
    s = get_settings()
    migrate(reset)
    logging.getLogger().setLevel(logging.INFO)  # alembic's fileConfig lowers verbosity
    log.setLevel(logging.INFO)
    cube.invalidate()
    db = SessionLocal()
    try:
        if db.scalar(select(func.count()).select_from(User)):
            raise SystemExit("database already has data; run with --reset to rebuild it")
        rng = np.random.default_rng(7)
        db.add(User(email=DEMO_EMAIL, full_name="Demo Administrator", hashed_password=hash_password(DEMO_PASSWORD),
                    role="admin"))
        cats = {n: Category(name=n, description=d) for n, d in CATEGORIES.items()}
        db.add_all(cats.values())
        sups, sup_by_cat = [], {}
        for name, contact, lead, catlist in SUPPLIERS:
            sp = Supplier(name=name, contact_name=contact, lead_time_days=lead, data_origin=DataOrigin.demo,
                          email=f"orders@{name.split()[0].lower()}.example", phone=f"+1 503 555 0{100 + len(sups)}",
                          address=f"{120 + 15 * len(sups)} Commerce Way, Portland, OR")
            sups.append(sp)
            for c in catlist:
                sup_by_cat[c] = sp
        db.add_all(sups)
        whs = {}
        for store, code, name, city in LOCATIONS:
            whs[store] = Warehouse(code=code, name=name, city=city, dataset_store_id=store, data_origin=DataOrigin.demo)
        db.add_all(whs.values())
        db.flush()

        # per-item average daily sales per store, used only to size demo stock parameters
        csv_path = csv_path or s.dataset_path
        if not csv_path.exists():
            raise SystemExit(f"dataset not found at {csv_path}; see data/README.md")
        raw = pd.read_csv(csv_path, usecols=["date", "item", "sales"])
        recent = raw[pd.to_datetime(raw["date"]) >= "2017-10-01"]
        item_rate = recent.groupby("item")["sales"].mean()

        prods = {}
        for item, (name, cat, price) in enumerate(PRODUCTS, start=1):
            rate = float(item_rate.get(item, 20))
            margin = float(rng.uniform(0.55, 0.7))
            multiple = int(rng.choice([6, 12, 12, 24]))
            sku = f"{cat[:3].upper()}-{1000 + item}"
            p = Product(sku=sku, name=name, category_id=cats[cat].id, supplier_id=sup_by_cat[cat].id,
                        default_warehouse_id=whs[1].id, selling_price=price, purchase_price=round(price * margin, 2),
                        description=f"{name}. Demo catalogue entry mapped to dataset item {item}.",
                        min_stock=int(round(rate * 0.25)), reorder_threshold=int(round(rate * 4)),
                        max_stock=int(round(rate * 120)) if item % 5 == 0 else None,
                        order_multiple=multiple, dataset_item_id=item, data_origin=DataOrigin.demo)
            prods[item] = p
        db.add_all(prods.values())
        db.flush()

        n = load_history(db, csv_path, {i: p.id for i, p in prods.items()}, {k: w.id for k, w in whs.items()})
        log.info("loaded %s daily sales rows from %s", f"{n:,}", csv_path.name)
        settings_svc.update(db, {"business_name": "Meridian Provisions Co.", "business_date": "2018-01-01"})
        db.commit()

        art = registry.latest_artifact_dir()
        if art is None and train_if_missing:
            from forecasting.panel import load_csv
            from forecasting.train import run_training
            log.info("no trained model found, training one now")
            run_training(load_csv(csv_path), s.artifacts_dir, {"file": str(csv_path)})
            art = registry.latest_artifact_dir()
        if art is not None:
            registry.register_artifact(db, art, trigger="cli")
            db.commit()
            run = fc_svc.generate_run(db)
            db.commit()
            log.info("forecast run %s created", run.id)

        # ---- four-engine architecture: datasets and trained suites found on disk ----
        from .services import datasets as ds_svc
        ds_svc.ensure_builtin(db)
        if s.synthetic_dir.exists():
            for f in sorted(s.synthetic_dir.glob("*/dataset.json")):
                ds_svc.register_folder(db, f.parent)
        for sd in registry.suite_dirs():
            res = registry.register_suite(db, sd, trigger="cli", apply_production=True)
            log.info("registered %s: %s", sd.name, res["message"])
        db.commit()

        # ---- demo opening stock: varied coverage so every status is represented ----
        bdate = settings_svc.business_date(db)
        _, frame = fc_svc.current_frame(db)
        rate30 = frame[frame["step"] <= 30].groupby(["product_id", "warehouse_id"])["yhat"].mean() if len(frame) \
            else pd.Series(dtype=float)
        for item, p in prods.items():
            lead = sup_by_cat[PRODUCTS[item - 1][1]].lead_time_days
            for store, w in whs.items():
                r = float(rate30.get((p.id, w.id), item_rate.get(item, 20)))
                u = rng.random()
                if u < 0.07:
                    days = rng.uniform(0.2, 0.6) * lead          # critical
                elif u < 0.2:
                    days = lead + rng.uniform(0.5, 4.0)          # around the reorder point
                elif u < 0.82:
                    days = rng.uniform(lead + 10, 75)            # healthy
                else:
                    days = rng.uniform(110, 190)                 # overstocked
                qty = int(round(r * days))
                if qty > 0:
                    apply_movement(db, product_id=p.id, warehouse_id=w.id, quantity=qty,
                                   movement_type=MovementType.opening_balance, business_date=bdate,
                                   reason="Opening balance (simulated demo stock)", unit_cost=float(p.purchase_price),
                                   origin=DataOrigin.demo)
                else:
                    from .services.inventory import get_or_create_inventory
                    get_or_create_inventory(db, p.id, w.id)
        db.commit()

        # ---- demo purchase orders across every status ----
        recs = sorted(replenishment.compute(db), key=lambda r: r.days_to_stockout if r.days_to_stockout is not None else 999)
        low = [r for r in recs if r.status in ("low", "critical")]
        plan = [(POStatus.ordered, 3), (POStatus.approved, 2), (POStatus.pending, 2), (POStatus.draft, 1)]
        used = set()
        k = 0
        for status, count in plan:
            for _ in range(count):
                while k < len(low) and (low[k].product_id, low[k].warehouse_id) in used:
                    k += 1
                if k >= len(low):
                    break
                r = low[k]
                used.add((r.product_id, r.warehouse_id))
                qty = max(r.recommended_qty, 24)
                po = purchasing.create_order(db, supplier_id=r.supplier_id, warehouse_id=r.warehouse_id,
                                             items=[{"product_id": r.product_id, "quantity_ordered": qty}],
                                             notes="Simulated demo order", status=POStatus.draft)
                po.data_origin = DataOrigin.demo
                po.order_date = bdate - timedelta(days=int(rng.integers(1, 6)))
                for target in {POStatus.ordered: [POStatus.pending, POStatus.approved, POStatus.ordered],
                               POStatus.approved: [POStatus.pending, POStatus.approved],
                               POStatus.pending: [POStatus.pending], POStatus.draft: []}[status]:
                    purchasing.change_status(db, po, target)
        # received and cancelled history
        healthy = [r for r in recs if r.status == "healthy"][:4]
        for i, r in enumerate(healthy):
            po = purchasing.create_order(db, supplier_id=r.supplier_id, warehouse_id=r.warehouse_id,
                                         items=[{"product_id": r.product_id, "quantity_ordered": 48}],
                                         notes="Simulated demo order", status=POStatus.pending)
            po.data_origin = DataOrigin.demo
            po.order_date = bdate - timedelta(days=20 + 3 * i)
            po.expected_date = po.order_date + timedelta(days=r.lead_time_days)
            if i < 3:
                purchasing.change_status(db, po, POStatus.approved)
                purchasing.change_status(db, po, POStatus.ordered)
                purchasing.receive(db, po, None, None)
                # historical receipt: two on time, one late, so supplier reliability has real history
                po.received_date = po.expected_date + timedelta(days=(-1, 0, 3)[i])
                db.execute(update(StockMovement).where(StockMovement.reference_type == "purchase_order",
                                                       StockMovement.reference_id == po.id)
                           .values(business_date=po.received_date))
            else:
                purchasing.change_status(db, po, POStatus.cancelled)
        db.commit()

        # ---- a few simulated sales on the business date ----
        for item in (1, 8, 15, 22, 33, 44):
            p = prods[item]
            for store in (1, 3):
                inv_qty = int(rng.integers(1, 6))
                try:
                    record_sale(db, product_id=p.id, warehouse_id=whs[store].id, quantity=inv_qty, unit_price=None,
                                sale_date=bdate, customer_ref="Walk-in (demo)", user_id=None, origin=DataOrigin.demo)
                except ValueError:
                    pass
        db.commit()
        replenishment.sync_notifications(db, replenishment.compute(db))
        db.commit()
        log.info("seed complete in %.0fs. Sign in with %s / %s", time.time() - t0, DEMO_EMAIL, DEMO_PASSWORD)
    finally:
        db.close()


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    ap = argparse.ArgumentParser(description="Create the schema and load demo + dataset data")
    ap.add_argument("--reset", action="store_true", help="drop all tables first")
    ap.add_argument("--data", type=Path, help="path to the dataset train.csv")
    ap.add_argument("--no-train", action="store_true", help="do not train a model if none exists")
    a = ap.parse_args()
    seed(reset=a.reset, csv_path=a.data, train_if_missing=not a.no_train)


if __name__ == "__main__":
    main()
