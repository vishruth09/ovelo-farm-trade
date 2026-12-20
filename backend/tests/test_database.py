"""Database-level guarantees: constraints, triggers and migrations (independent of the API layer)."""
import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.db.session import engine


def _exec(sql, **params):
    with engine.begin() as c:
        return c.execute(text(sql), params)


def _user(email="db@example.com"):
    return _exec("INSERT INTO users (full_name, email, password_hash) VALUES ('DB', :e, 'x') RETURNING id",
                 e=email).scalar()


def test_migrations_are_at_head(migrated):
    from alembic.script import ScriptDirectory
    head = ScriptDirectory.from_config(migrated).get_current_head()
    assert _exec("SELECT version_num FROM alembic_version").scalar() == head


def test_core_tables_exist():
    names = {r[0] for r in _exec("SELECT tablename FROM pg_tables WHERE schemaname='public'")}
    for t in ("users", "farms", "sheds", "batches", "mortality_records", "feed_records", "expenses", "revenues",
              "settlements", "orders", "payment_references", "transactions", "reviews", "sensors",
              "sensor_readings", "alerts", "audit_logs", "ai_insights"):
        assert t in names, t


def test_email_unique_case_insensitive():
    _user("Same@Example.com")
    with pytest.raises(IntegrityError):
        _user("same@example.com")


def test_check_constraints_reject_bad_values():
    uid = _user()
    fid = _exec("INSERT INTO farms (name, owner_id, poultry_type, farm_type) VALUES ('F', :u, 'broiler', "
                "'independent') RETURNING id", u=uid).scalar()
    with pytest.raises(IntegrityError):
        _exec("INSERT INTO farms (name, owner_id, poultry_type, farm_type) VALUES ('F2', :u, 'dragon', 'independent')",
              u=uid)
    with pytest.raises(IntegrityError):
        _exec("INSERT INTO sheds (farm_id, name, capacity_birds) VALUES (:f, 'S', -5)", f=fid)
    with pytest.raises(IntegrityError):
        _exec("INSERT INTO expenses (farm_id, category, amount, expense_date) VALUES (:f, 'feed', -1, CURRENT_DATE)",
              f=fid)


def test_one_active_batch_per_shed():
    uid = _user()
    fid = _exec("INSERT INTO farms (name, owner_id, poultry_type, farm_type) VALUES ('F', :u, 'broiler', "
                "'independent') RETURNING id", u=uid).scalar()
    sid = _exec("INSERT INTO sheds (farm_id, name, capacity_birds) VALUES (:f, 'S', 100) RETURNING id", f=fid).scalar()
    ins = ("INSERT INTO batches (farm_id, shed_id, code, batch_type, chicks_placed, placement_date, status) "
           "VALUES (:f, :s, :c, 'independent', 10, CURRENT_DATE, 'active')")
    _exec(ins, f=fid, s=sid, c="A")
    with pytest.raises(IntegrityError):
        _exec(ins, f=fid, s=sid, c="B")


def test_audit_log_is_append_only():
    aid = _exec("INSERT INTO audit_logs (action, entity_type) VALUES ('test', 'x') RETURNING id").scalar()
    with pytest.raises(DBAPIError):
        _exec("UPDATE audit_logs SET action='tampered' WHERE id=:i", i=aid)
    with pytest.raises(DBAPIError):
        _exec("DELETE FROM audit_logs WHERE id=:i", i=aid)
    assert _exec("SELECT action FROM audit_logs WHERE id=:i", i=aid).scalar() == "test"


def test_inventory_cannot_go_negative():
    uid = _user()
    fid = _exec("INSERT INTO farms (name, owner_id, poultry_type, farm_type) VALUES ('F', :u, 'broiler', "
                "'independent') RETURNING id", u=uid).scalar()
    with pytest.raises(IntegrityError):
        _exec("INSERT INTO inventory_items (farm_id, name, category, unit, quantity_on_hand) "
              "VALUES (:f, 'Feed', 'feed', 'kg', -1)", f=fid)
