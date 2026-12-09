"""Test setup: an isolated SQLite database and model artifacts in a temp folder.

The test database is seeded with the normal seed routine from a small slice of the
real dataset (2 stores x 3 items), and a model is trained on that slice, so the
tests exercise the real pipeline end to end without touching the dev database.
"""

import os
import shutil
import tempfile
from pathlib import Path

import pandas as pd
import pytest

TMP = Path(tempfile.mkdtemp(prefix="ims-test-"))
REPO = Path(__file__).resolve().parents[2]
SRC = REPO / "data" / "raw" / "train.csv"

os.environ["IMS_DATABASE_URL"] = f"sqlite:///{(TMP / 'test.db').as_posix()}"
os.environ["IMS_ARTIFACTS_DIR"] = str(TMP / "artifacts")
os.environ["IMS_DATASET_PATH"] = str(TMP / "subset.csv")
os.environ["IMS_SYNTHETIC_DIR"] = str(TMP / "synthetic")
os.environ["IMS_RUN_BACKGROUND_JOBS"] = "false"
os.environ["IMS_SECRET_KEY"] = "test-secret-key-that-is-long-enough-for-hs256"
os.environ["IMS_LOG_LEVEL"] = "WARNING"

STORES, ITEMS = (1, 2), (1, 2, 3)


def _make_subset() -> None:
    if not SRC.exists():
        pytest.exit(f"dataset missing at {SRC}; see data/README.md", returncode=2)
    df = pd.read_csv(SRC)
    df[df["store"].isin(STORES) & df["item"].isin(ITEMS)].to_csv(TMP / "subset.csv", index=False)
    (TMP / "artifacts").mkdir(exist_ok=True)


_make_subset()

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402
from app.seed import DEMO_EMAIL, DEMO_PASSWORD, seed  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def seeded():
    seed(reset=True)
    yield
    shutil.rmtree(TMP, ignore_errors=True)


@pytest.fixture(scope="session")
def client(seeded) -> TestClient:
    c = TestClient(app)
    r = c.post("/api/auth/login", json={"email": DEMO_EMAIL, "password": DEMO_PASSWORD})
    assert r.status_code == 200, r.text
    c.headers["Authorization"] = f"Bearer {r.json()['access_token']}"
    return c


@pytest.fixture()
def db():
    from app.db import SessionLocal
    s = SessionLocal()
    yield s
    s.close()


def first_location(client, product_id: int) -> int:
    rows = client.get("/api/inventory", params={"page_size": 500}).json()["items"]
    return next(r["warehouse_id"] for r in rows if r["product_id"] == product_id)
