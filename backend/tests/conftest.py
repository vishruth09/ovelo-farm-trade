"""Test setup: runs Alembic migrations against TEST_DATABASE_URL (a real PostgreSQL database) and truncates
business tables between tests. Reference data (roles/permissions) is kept."""
import os
import uuid
from pathlib import Path

import pytest


def _env_file_value(key: str) -> str | None:
    env = Path(__file__).resolve().parents[1] / ".env"
    if env.exists():
        for line in env.read_text().splitlines():
            if line.startswith(f"{key}="):
                return line.split("=", 1)[1].strip()
    return None


TEST_DB = os.environ.get("TEST_DATABASE_URL") or _env_file_value("TEST_DATABASE_URL")
if not TEST_DB:
    raise RuntimeError("Set TEST_DATABASE_URL to a disposable PostgreSQL database")
from app.db.url import is_remote  # noqa: E402

if is_remote(TEST_DB) and os.environ.get("ALLOW_REMOTE_TEST_DB") != "1":
    # The suite empties business tables between tests; never point it at a hosted (possibly production) database.
    raise RuntimeError("TEST_DATABASE_URL points to a remote host. Tests wipe data: use a local database "
                       "(or set ALLOW_REMOTE_TEST_DB=1 for a throwaway remote one).")
os.environ["DATABASE_URL"] = TEST_DB
os.environ["ENVIRONMENT"] = "test"
os.environ["PAYMENT_PROVIDER"] = "manual"
os.environ["PAYMENT_WEBHOOK_SECRET"] = "test-webhook-secret"
os.environ["RATE_LIMIT_AUTH_PER_MINUTE"] = "1000"
os.environ["STORAGE_LOCAL_PATH"] = str(Path(__file__).resolve().parent / ".storage")
os.environ["AI_PROVIDER"] = "none"

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.core.ratelimit import limiter  # noqa: E402
from app.db.session import SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402

KEEP = {"roles", "permissions", "role_permissions", "alembic_version"}


@pytest.fixture(scope="session", autouse=True)
def migrated():
    cfg = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    cfg.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "migrations"))
    cfg.attributes["db_url"] = TEST_DB
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")
    yield cfg


@pytest.fixture(autouse=True)
def clean_db(migrated):
    yield
    limiter.reset()
    with engine.begin() as c:
        tables = [r[0] for r in c.execute(text(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public'")) if r[0] not in KEEP]
        c.execute(text("ALTER TABLE audit_logs DISABLE TRIGGER trg_audit_logs_no_truncate"))
        c.execute(text("ALTER TABLE transactions DISABLE TRIGGER trg_transactions_immutable"))
        c.execute(text(f"TRUNCATE {', '.join(tables)} RESTART IDENTITY CASCADE"))
        c.execute(text("ALTER TABLE audit_logs ENABLE TRIGGER trg_audit_logs_no_truncate"))
        c.execute(text("ALTER TABLE transactions ENABLE TRIGGER trg_transactions_immutable"))


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture
def db():
    with SessionLocal() as s:
        yield s


class Api:
    """Small helper around TestClient for authenticated calls."""

    def __init__(self, client: TestClient):
        self.c = client

    def register(self, roles=("farm_owner",), name="Test User", email=None, phone=None, password="secret123"):
        email = email or f"u{uuid.uuid4().hex[:10]}@example.com"
        r = self.c.post("/api/v1/auth/register", json={"full_name": name, "email": email, "phone": phone,
                                                       "password": password, "roles": list(roles)})
        assert r.status_code == 201, r.text
        data = r.json()
        return {"Authorization": f"Bearer {data['access_token']}"}, data

    def farm(self, h, **kw):
        body = {"name": "Green Acres", "poultry_type": "broiler", "farm_type": "independent", **kw}
        r = self.c.post("/api/v1/farms", json=body, headers=h)
        assert r.status_code == 201, r.text
        return r.json()

    def shed(self, h, farm_id, name="Shed 1", capacity=5000):
        r = self.c.post(f"/api/v1/farms/{farm_id}/sheds", json={"name": name, "capacity_birds": capacity}, headers=h)
        assert r.status_code == 201, r.text
        return r.json()

    def batch(self, h, farm_id, shed_id, **kw):
        from datetime import date, timedelta
        body = {"shed_id": shed_id, "code": kw.pop("code", "B1"), "batch_type": "independent", "chicks_placed": 1000,
                "placement_date": (date.today() - timedelta(days=kw.pop("age", 20))).isoformat(), **kw}
        r = self.c.post(f"/api/v1/farms/{farm_id}/batches", json=body, headers=h)
        assert r.status_code == 201, r.text
        return r.json()

    def setup_farm(self, h=None, **batch_kw):
        if h is None:
            h, _ = self.register()
        f = self.farm(h)
        s = self.shed(h, f["id"])
        b = self.batch(h, f["id"], s["id"], **batch_kw)
        return h, f, s, b


@pytest.fixture
def api(client):
    return Api(client)
