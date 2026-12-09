import logging
import threading
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from .config import get_settings
from .db import SessionLocal, engine
from .routers import (analytics, auth, catalog, dashboard, datasets, engine_forecasts, forecasts, intelligence,
                      inventory, models_registry, products, purchase_orders, replenishment, system)
from .services.inventory import InsufficientStock, InventoryError

settings = get_settings()
logging.basicConfig(level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("ims.api")

def _warm_caches() -> None:
    """Load the sales cube and current forecasts so the first page view is fast."""
    from .services import cube
    from .services import forecasting as fc_svc
    try:
        with SessionLocal() as db:
            t0 = time.perf_counter()
            cube.combined(db)
            fc_svc.current_frame(db)
            log.info("caches warmed in %.1fs", time.perf_counter() - t0)
    except Exception as exc:  # noqa: BLE001 - empty database before seeding is fine
        log.warning("cache warm-up skipped: %s", exc)


@asynccontextmanager
async def lifespan(_: FastAPI):
    if settings.run_background_jobs:
        threading.Thread(target=_warm_caches, daemon=True).start()
    yield


app = FastAPI(
    lifespan=lifespan,
    title="Inventory Intelligence API",
    version="2.0.0",
    description="Inventory management, four-engine demand forecasting and replenishment. "
                "Authenticate with POST /api/auth/login and send the token as a Bearer header.",
)
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_list, allow_credentials=True,
                   allow_methods=["*"], allow_headers=["*"])


@app.middleware("http")
async def access_log(request: Request, call_next):
    t0 = time.perf_counter()
    response = await call_next(request)
    if request.url.path.startswith("/api"):
        log.info("%s %s -> %s (%.0f ms)", request.method, request.url.path, response.status_code,
                 (time.perf_counter() - t0) * 1000)
    return response


@app.exception_handler(InsufficientStock)
async def insufficient_stock(_: Request, exc: InsufficientStock):
    return JSONResponse(status_code=409, content={"detail": str(exc)})


@app.exception_handler(InventoryError)
async def inventory_error(_: Request, exc: InventoryError):
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.exception_handler(IntegrityError)
async def integrity_error(_: Request, exc: IntegrityError):
    log.warning("integrity error: %s", exc.orig)
    return JSONResponse(status_code=409, content={"detail": "This change conflicts with existing data "
                                                            "(duplicate value or record still in use)."})


@app.exception_handler(Exception)
async def unhandled(_: Request, exc: Exception):
    log.exception("unhandled error")
    return JSONResponse(status_code=500, content={"detail": "Internal server error"})


for r in (auth.router, dashboard.router, products.router, catalog.router, inventory.router,
          purchase_orders.router, forecasts.router, replenishment.router, analytics.router,
          models_registry.router, system.router, engine_forecasts.router, datasets.router, intelligence.router):
    app.include_router(r, prefix="/api")


@app.get("/api/health", tags=["system"])
def health():
    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))
    return {"status": "ok"}
