"""Ovelo – Farm & Trade: FastAPI application."""
import logging
import threading
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from sqlalchemy import text

from app.api.v1 import admin, ai, analytics, auth, farms, finance, health, inventory, iot, marketplace, operations
from app.api.v1 import admin_switch, buyer, jobs, owner_dashboard, platform, vet, worker_dashboard, workforce
from app.core.config import settings
from app.core.errors import register_error_handlers
from app.db.session import SessionLocal, engine

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("ovelo")


def _alert_loop(stop: threading.Event, interval_s: int) -> None:
    """Lightweight in-process scheduler for alert rules. In production run `python -m app.workers` instead."""
    from app.services.alerts import evaluate_all
    while not stop.wait(interval_s):
        try:
            with SessionLocal() as db:
                evaluate_all(db)
        except Exception:
            log.exception("alert evaluation failed")


@asynccontextmanager
async def lifespan(app: FastAPI):
    stop = threading.Event()
    interval = int(__import__("os").environ.get("ALERT_INTERVAL_SECONDS", "900"))
    t = None
    if settings.ENVIRONMENT != "test" and interval > 0:
        t = threading.Thread(target=_alert_loop, args=(stop, interval), daemon=True, name="alert-loop")
        t.start()
    yield
    stop.set()


app = FastAPI(title=settings.APP_NAME, version="1.0.0", lifespan=lifespan,
              description="Ovelo – Farm & Trade API: poultry farm management and agricultural trade.",
              docs_url="/api/docs", openapi_url="/api/openapi.json", redoc_url=None)
register_error_handlers(app)
app.add_middleware(GZipMiddleware, minimum_size=1024)
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_credentials=True,
                   allow_methods=["*"], allow_headers=["*"])


WRITE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


def _record_switched_write(sw, request: Request, status: int) -> None:
    from app.models import AuditLog
    with SessionLocal() as db:
        db.add(AuditLog(user_id=sw.real_admin_id, farm_id=sw.farm_id, action="admin.switched_write",
                        entity_type="request", entity_id=request.method,
                        after={"mode": sw.mode, "real_admin_id": sw.real_admin_id,
                               "effective_user_id": getattr(request.state, "user_id", None),
                               "effective_role": sw.role, "method": request.method, "path": request.url.path,
                               "status": status},
                        ip_address=request.client.host if request.client else None))
        db.commit()


@app.middleware("http")
async def audit_switched_writes(request: Request, call_next):
    """Every change made while an admin views as a role or is logged in as a user is written to the audit log
    with the real admin, the effective user/role, the endpoint and the result."""
    response = await call_next(request)
    sw = getattr(request.state, "switch", None)
    if sw is not None and request.method in WRITE_METHODS:
        from starlette.concurrency import run_in_threadpool
        try:
            await run_in_threadpool(_record_switched_write, sw, request, response.status_code)
        except Exception:
            log.exception("could not audit a switched write")
    return response


@app.middleware("http")
async def security_headers(request: Request, call_next):
    rid = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:16]
    started = time.monotonic()
    response = await call_next(request)
    response.headers["X-Request-ID"] = rid
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Server-Timing"] = f"app;dur={(time.monotonic() - started) * 1000:.1f}"
    if settings.is_production:
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return response


api = APIRouter(prefix=settings.API_PREFIX)
for module in (auth, farms, operations, health, workforce, inventory, finance, analytics, owner_dashboard,
               worker_dashboard, jobs, vet, buyer, ai, iot, marketplace, platform, admin, admin_switch):
    api.include_router(module.router)


@api.get("/health", tags=["system"])
def healthcheck():
    with engine.connect() as c:
        c.execute(text("SELECT 1"))
        rev = c.execute(text("SELECT version_num FROM alembic_version")).scalar()
    return {"status": "ok", "database": "ok", "migration": rev, "environment": settings.ENVIRONMENT}


@api.get("/meta", tags=["system"])
def meta():
    """Enumerations for building forms (no business data)."""
    from app.models.farm import FARM_TYPES, POULTRY_TYPES
    from app.models.inventory_finance import EXPENSE_CATEGORIES, INVENTORY_CATEGORIES, REVENUE_CATEGORIES
    from app.models.marketplace import PRODUCT_CATEGORIES, UNITS
    from app.models.operations import CLEANING_AREAS, WATER_ISSUES
    from app.models.platform import SENSOR_TYPES
    from app.models.workforce import TASK_CATEGORIES
    return {"poultry_types": POULTRY_TYPES, "farm_types": FARM_TYPES, "expense_categories": EXPENSE_CATEGORIES,
            "revenue_categories": REVENUE_CATEGORIES, "inventory_categories": INVENTORY_CATEGORIES,
            "product_categories": PRODUCT_CATEGORIES, "units": UNITS, "cleaning_areas": CLEANING_AREAS,
            "water_issues": WATER_ISSUES, "sensor_types": SENSOR_TYPES, "task_categories": TASK_CATEGORIES,
            "ai_provider": settings.AI_PROVIDER, "payment_provider": settings.PAYMENT_PROVIDER}


app.include_router(api)
