"""Seed RBAC reference data (roles, permissions) and make audit_logs append-only.

Roles/permissions are system reference data, not business data.

Revision ID: 0002
Revises: 0001
"""
import sqlalchemy as sa
from alembic import op

from app.core.permissions import PERMISSIONS, ROLE_NAMES, ROLE_PERMISSIONS

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    conn = op.get_bind()
    for code, name in ROLE_NAMES.items():
        conn.execute(
            sa.text("INSERT INTO roles (code, name) VALUES (:c, :n) ON CONFLICT (code) DO UPDATE SET name = :n"),
            {"c": code, "n": name},
        )
    for code, desc in PERMISSIONS.items():
        conn.execute(
            sa.text(
                "INSERT INTO permissions (code, description) VALUES (:c, :d) "
                "ON CONFLICT (code) DO UPDATE SET description = :d"
            ),
            {"c": code, "d": desc},
        )
    for role, perms in ROLE_PERMISSIONS.items():
        for perm in perms:
            conn.execute(
                sa.text(
                    "INSERT INTO role_permissions (role_id, permission_id) "
                    "SELECT r.id, p.id FROM roles r, permissions p WHERE r.code = :r AND p.code = :p "
                    "ON CONFLICT DO NOTHING"
                ),
                {"r": role, "p": perm},
            )

    op.execute(
        """
        CREATE OR REPLACE FUNCTION audit_logs_immutable() RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'audit_logs is append-only (% not allowed)', TG_OP;
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute(
        "CREATE TRIGGER trg_audit_logs_immutable BEFORE UPDATE OR DELETE ON audit_logs "
        "FOR EACH ROW EXECUTE FUNCTION audit_logs_immutable();"
    )
    op.execute(
        "CREATE TRIGGER trg_audit_logs_no_truncate BEFORE TRUNCATE ON audit_logs "
        "FOR EACH STATEMENT EXECUTE FUNCTION audit_logs_immutable();"
    )
    # Ledger rows are durable too
    op.execute(
        "CREATE TRIGGER trg_transactions_immutable BEFORE UPDATE OR DELETE ON transactions "
        "FOR EACH ROW EXECUTE FUNCTION audit_logs_immutable();"
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_transactions_immutable ON transactions")
    op.execute("DROP TRIGGER IF EXISTS trg_audit_logs_no_truncate ON audit_logs")
    op.execute("DROP TRIGGER IF EXISTS trg_audit_logs_immutable ON audit_logs")
    op.execute("DROP FUNCTION IF EXISTS audit_logs_immutable()")
    op.execute("DELETE FROM role_permissions")
    op.execute("DELETE FROM permissions")
    op.execute("DELETE FROM roles WHERE id NOT IN (SELECT role_id FROM user_roles)")
