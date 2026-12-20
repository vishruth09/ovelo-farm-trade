"""Google sign-in: users.google_sub (unique when set), password_hash nullable for Google-only accounts.
Also refreshes the admin role's display name after the rename to Ovelo.

Revision ID: 0003
Revises: 0002
"""
import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("google_sub", sa.String(64), nullable=True))
    op.create_index("uq_users_google_sub", "users", ["google_sub"], unique=True,
                    postgresql_where=sa.text("google_sub IS NOT NULL"))
    op.alter_column("users", "password_hash", existing_type=sa.String(255), nullable=True)
    op.execute("UPDATE roles SET name = 'Ovelo Admin' WHERE code = 'admin'")


def downgrade() -> None:
    # Google-only accounts have no password; give them an unusable hash so NOT NULL can be restored.
    op.execute("UPDATE users SET password_hash = '!google-only' WHERE password_hash IS NULL")
    op.alter_column("users", "password_hash", existing_type=sa.String(255), nullable=False)
    op.drop_index("uq_users_google_sub", table_name="users")
    op.drop_column("users", "google_sub")
    op.execute("UPDATE roles SET name = 'Dhaakad Admin' WHERE code = 'admin'")
