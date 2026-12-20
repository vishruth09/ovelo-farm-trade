"""Farm jobs marketplace: worker profiles, job openings, applications, invites.

Revision ID: 0006
Revises: 0005
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def _in(col, values):
    return f"{col} IN (" + ", ".join(f"'{v}'" for v in values) + ")"


PAY = ("day", "week", "month")


def _ts():
    return [sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)]


def upgrade() -> None:
    op.create_table(
        "worker_profiles",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE", name=op.f("fk_worker_profiles_user_id_users")), nullable=False),
        sa.Column("district", sa.String(120)), sa.Column("village", sa.String(120)), sa.Column("state", sa.String(120)),
        sa.Column("experience_years", sa.Integer()),
        sa.Column("skills", postgresql.ARRAY(sa.String(30)), nullable=False, server_default="{}"),
        sa.Column("farm_types", postgresql.ARRAY(sa.String(30)), nullable=False, server_default="{}"),
        sa.Column("languages", postgresql.ARRAY(sa.String(30)), nullable=False, server_default="{}"),
        sa.Column("expected_pay", sa.Numeric(12, 2)),
        sa.Column("expected_pay_period", sa.String(10), nullable=False, server_default="month"),
        sa.Column("available_from", sa.Date()),
        sa.Column("is_available", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column("bio", sa.Text()), sa.Column("voice_note_url", sa.String(500)),
        *_ts(),
        sa.UniqueConstraint("user_id", name=op.f("uq_worker_profiles_user_id")),
        sa.CheckConstraint("experience_years IS NULL OR (experience_years >= 0 AND experience_years <= 60)", name=op.f("ck_worker_profiles_experience_range")),
        sa.CheckConstraint("expected_pay IS NULL OR expected_pay >= 0", name=op.f("ck_worker_profiles_expected_pay_nonneg")),
        sa.CheckConstraint(_in("expected_pay_period", PAY), name=op.f("ck_worker_profiles_expected_pay_period_valid")),
    )
    op.create_index("ix_worker_profiles_available_district", "worker_profiles", ["is_available", "district"])

    op.create_table(
        "job_openings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("farm_id", sa.Integer(), sa.ForeignKey("farms.id", ondelete="CASCADE", name=op.f("fk_job_openings_farm_id_farms")), nullable=False),
        sa.Column("created_by_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL", name=op.f("fk_job_openings_created_by_id_users"))),
        sa.Column("title", sa.String(150), nullable=False),
        sa.Column("role", sa.String(20), nullable=False, server_default="worker"),
        sa.Column("positions", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("positions_open", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("shed_ids", postgresql.ARRAY(sa.Integer()), nullable=False, server_default="{}"),
        sa.Column("farm_type", sa.String(20), nullable=False),
        sa.Column("pay_amount", sa.Numeric(12, 2)),
        sa.Column("pay_period", sa.String(10), nullable=False, server_default="month"),
        sa.Column("housing_provided", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("food_provided", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("start_date", sa.Date()),
        sa.Column("district", sa.String(120)), sa.Column("village", sa.String(120)), sa.Column("state", sa.String(120)),
        sa.Column("description", sa.Text()),
        sa.Column("status", sa.String(10), nullable=False, server_default="open"),
        *_ts(),
        sa.CheckConstraint(_in("role", ("worker", "manager", "veterinarian")), name=op.f("ck_job_openings_role_valid")),
        sa.CheckConstraint(_in("farm_type", ("broiler", "layer", "breeder", "hatchery", "country_chicken", "mixed", "other")), name=op.f("ck_job_openings_farm_type_valid")),
        sa.CheckConstraint(_in("pay_period", PAY), name=op.f("ck_job_openings_pay_period_valid")),
        sa.CheckConstraint(_in("status", ("open", "paused", "filled", "closed")), name=op.f("ck_job_openings_status_valid")),
        sa.CheckConstraint("positions >= 1 AND positions <= 500", name=op.f("ck_job_openings_positions_range")),
        sa.CheckConstraint("positions_open >= 0 AND positions_open <= positions", name=op.f("ck_job_openings_positions_open_range")),
        sa.CheckConstraint("pay_amount IS NULL OR pay_amount >= 0", name=op.f("ck_job_openings_pay_nonneg")),
    )
    op.create_index("ix_job_openings_status_created", "job_openings", ["status", "created_at"])
    op.create_index("ix_job_openings_district", "job_openings", ["district"])
    op.create_index("ix_job_openings_farm", "job_openings", ["farm_id", "status"])

    op.create_table(
        "job_applications",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("opening_id", sa.Integer(), sa.ForeignKey("job_openings.id", ondelete="CASCADE", name=op.f("fk_job_applications_opening_id_job_openings")), nullable=False),
        sa.Column("worker_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE", name=op.f("fk_job_applications_worker_user_id_users")), nullable=False),
        sa.Column("message", sa.Text()),
        sa.Column("status", sa.String(12), nullable=False, server_default="applied"),
        sa.Column("decided_by_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL", name=op.f("fk_job_applications_decided_by_id_users"))),
        sa.Column("shortlisted_at", sa.DateTime(timezone=True)),
        sa.Column("decided_at", sa.DateTime(timezone=True)),
        sa.Column("withdrawn_at", sa.DateTime(timezone=True)),
        *_ts(),
        sa.UniqueConstraint("opening_id", "worker_user_id", name="uq_job_application_opening_worker"),
        sa.CheckConstraint(_in("status", ("applied", "shortlisted", "accepted", "rejected", "withdrawn")), name=op.f("ck_job_applications_status_valid")),
    )
    op.create_index("ix_job_applications_opening_id", "job_applications", ["opening_id"])
    op.create_index("ix_job_applications_worker", "job_applications", ["worker_user_id", "created_at"])

    op.create_table(
        "job_invites",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("opening_id", sa.Integer(), sa.ForeignKey("job_openings.id", ondelete="CASCADE", name=op.f("fk_job_invites_opening_id_job_openings")), nullable=False),
        sa.Column("worker_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE", name=op.f("fk_job_invites_worker_user_id_users")), nullable=False),
        sa.Column("invited_by_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL", name=op.f("fk_job_invites_invited_by_id_users"))),
        sa.Column("message", sa.Text()),
        sa.Column("status", sa.String(10), nullable=False, server_default="sent"),
        sa.Column("responded_at", sa.DateTime(timezone=True)),
        *_ts(),
        sa.CheckConstraint(_in("status", ("sent", "accepted", "declined", "cancelled")), name=op.f("ck_job_invites_status_valid")),
    )
    op.create_index("ix_job_invites_worker", "job_invites", ["worker_user_id", "status"])
    op.create_index("uq_job_invite_open", "job_invites", ["opening_id", "worker_user_id"], unique=True,
                    postgresql_where=sa.text("status = 'sent'"))


def downgrade() -> None:
    op.drop_table("job_invites")
    op.drop_table("job_applications")
    op.drop_table("job_openings")
    op.drop_table("worker_profiles")
