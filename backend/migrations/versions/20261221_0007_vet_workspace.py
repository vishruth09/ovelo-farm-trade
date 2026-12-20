"""Veterinarian workspace stage 1: vet profiles, verification history, farm connections.

Revision ID: 0007
Revises: 0006
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

VET_STATUSES = ("not_submitted", "pending", "needs_info", "verified", "rejected", "suspended")
LINK_STATUSES = ("pending", "accepted", "declined", "cancelled", "revoked", "ended")


def _in(col, values):
    return f"{col} IN (" + ", ".join(f"'{v}'" for v in values) + ")"


def _ts():
    return [sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)]


def _fk(col, table, ondelete, src):
    return sa.ForeignKey(f"{table}.id", ondelete=ondelete, name=op.f(f"fk_{src}_{col}_{table}"))


def upgrade() -> None:
    T = "vet_profiles"
    op.create_table(
        T,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), _fk("user_id", "users", "CASCADE", T), nullable=False),
        sa.Column("legal_name", sa.String(150)), sa.Column("qualification", sa.String(150)),
        sa.Column("registration_number", sa.String(60)), sa.Column("registration_council", sa.String(150)),
        sa.Column("registration_valid_until", sa.Date()),
        sa.Column("specializations", postgresql.ARRAY(sa.String(30)), nullable=False, server_default="{}"),
        sa.Column("experience_years", sa.Integer()),
        sa.Column("clinic_name", sa.String(150)), sa.Column("clinic_address", sa.Text()),
        sa.Column("district", sa.String(120)), sa.Column("state", sa.String(120)),
        sa.Column("service_areas", postgresql.ARRAY(sa.String(120)), nullable=False, server_default="{}"),
        sa.Column("languages", postgresql.ARRAY(sa.String(30)), nullable=False, server_default="{}"),
        sa.Column("consultation_modes", postgresql.ARRAY(sa.String(12)), nullable=False, server_default="{}"),
        sa.Column("availability_note", sa.String(300)),
        sa.Column("fee_online", sa.Numeric(10, 2)), sa.Column("fee_visit", sa.Numeric(10, 2)),
        sa.Column("bio", sa.Text()),
        sa.Column("accepting_requests", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column("photo_document_id", sa.Integer(), _fk("photo_document_id", "documents", "SET NULL", T)),
        sa.Column("certificate_document_id", sa.Integer(), _fk("certificate_document_id", "documents", "SET NULL", T)),
        sa.Column("signature_document_id", sa.Integer(), _fk("signature_document_id", "documents", "SET NULL", T)),
        sa.Column("supporting_document_ids", postgresql.ARRAY(sa.Integer()), nullable=False, server_default="{}"),
        sa.Column("verification_status", sa.String(15), nullable=False, server_default="not_submitted"),
        sa.Column("status_note", sa.Text()),
        sa.Column("submitted_at", sa.DateTime(timezone=True)), sa.Column("verified_at", sa.DateTime(timezone=True)),
        *_ts(),
        sa.UniqueConstraint("user_id", name=op.f("uq_vet_profiles_user_id")),
        sa.CheckConstraint(_in("verification_status", VET_STATUSES), name=op.f("ck_vet_profiles_verification_status_valid")),
        sa.CheckConstraint("experience_years IS NULL OR (experience_years >= 0 AND experience_years <= 70)", name=op.f("ck_vet_profiles_experience_range")),
        sa.CheckConstraint("fee_online IS NULL OR fee_online >= 0", name=op.f("ck_vet_profiles_fee_online_nonneg")),
        sa.CheckConstraint("fee_visit IS NULL OR fee_visit >= 0", name=op.f("ck_vet_profiles_fee_visit_nonneg")),
    )
    op.create_index("ix_vet_profiles_status_district", T, ["verification_status", "district"])

    E = "vet_verification_events"
    op.create_table(
        E,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("vet_profile_id", sa.Integer(), _fk("vet_profile_id", "vet_profiles", "CASCADE", E), nullable=False),
        sa.Column("from_status", sa.String(15), nullable=False), sa.Column("to_status", sa.String(15), nullable=False),
        sa.Column("actor_id", sa.Integer(), _fk("actor_id", "users", "SET NULL", E)),
        sa.Column("note", sa.Text()), sa.Column("evidence", sa.Text()), sa.Column("snapshot", postgresql.JSONB()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_vet_events_profile", E, ["vet_profile_id", "id"])

    L = "vet_farm_links"
    op.create_table(
        L,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("farm_id", sa.Integer(), _fk("farm_id", "farms", "CASCADE", L), nullable=False),
        sa.Column("vet_user_id", sa.Integer(), _fk("vet_user_id", "users", "CASCADE", L), nullable=False),
        sa.Column("initiated_by", sa.String(5), nullable=False),
        sa.Column("status", sa.String(10), nullable=False, server_default="pending"),
        sa.Column("vet_type", sa.String(12), nullable=False, server_default="consulting"),
        sa.Column("scopes", postgresql.ARRAY(sa.String(20)), nullable=False, server_default="{flock_data,clinical_records}"),
        sa.Column("message", sa.Text()), sa.Column("starts_on", sa.Date()), sa.Column("ends_on", sa.Date()),
        sa.Column("requested_by_id", sa.Integer(), _fk("requested_by_id", "users", "SET NULL", L)),
        sa.Column("decided_by_id", sa.Integer(), _fk("decided_by_id", "users", "SET NULL", L)),
        sa.Column("decided_at", sa.DateTime(timezone=True)),
        sa.Column("closed_by_id", sa.Integer(), _fk("closed_by_id", "users", "SET NULL", L)),
        sa.Column("closed_at", sa.DateTime(timezone=True)), sa.Column("close_reason", sa.Text()),
        *_ts(),
        sa.CheckConstraint(_in("status", LINK_STATUSES), name=op.f("ck_vet_farm_links_status_valid")),
        sa.CheckConstraint(_in("initiated_by", ("farm", "vet")), name=op.f("ck_vet_farm_links_initiated_by_valid")),
        sa.CheckConstraint(_in("vet_type", ("primary", "consulting")), name=op.f("ck_vet_farm_links_vet_type_valid")),
        sa.CheckConstraint("ends_on IS NULL OR starts_on IS NULL OR ends_on >= starts_on", name=op.f("ck_vet_farm_links_dates_order")),
    )
    op.create_index("ix_vet_farm_links_farm_id", L, ["farm_id"])
    op.create_index("ix_vet_links_vet_status", L, ["vet_user_id", "status"])
    op.create_index("uq_vet_link_open", L, ["farm_id", "vet_user_id"], unique=True,
                    postgresql_where=sa.text("status IN ('pending', 'accepted')"))
    op.create_index("uq_vet_link_primary", L, ["farm_id"], unique=True,
                    postgresql_where=sa.text("status = 'accepted' AND vet_type = 'primary'"))


def downgrade() -> None:
    op.drop_table("vet_farm_links")
    op.drop_table("vet_verification_events")
    op.drop_table("vet_profiles")
