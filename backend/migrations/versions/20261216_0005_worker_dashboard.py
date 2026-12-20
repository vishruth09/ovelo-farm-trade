"""Worker dashboard: attendance check-in/out times, daily shed entries, task photos, worker profiles for members.

Revision ID: 0005
Revises: 0004
"""
import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

DOC_ENTITIES_OLD = ("farm", "shed", "batch", "company", "contract", "settlement", "expense", "revenue",
                    "maintenance_issue", "health_record", "veterinary_record", "order", "verification", "user")


def _in(values):
    return ", ".join(f"'{v}'" for v in values)


def upgrade() -> None:
    op.add_column("attendance", sa.Column("check_in_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("attendance", sa.Column("check_out_at", sa.DateTime(timezone=True), nullable=True))
    op.create_check_constraint(op.f("ck_attendance_check_out_after_in"), "attendance",
                               "check_out_at IS NULL OR (check_in_at IS NOT NULL AND check_out_at >= check_in_at)")

    op.create_table(
        "daily_shed_entries",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("farm_id", sa.Integer(), sa.ForeignKey("farms.id", ondelete="CASCADE", name=op.f("fk_daily_shed_entries_farm_id_farms")), nullable=False),
        sa.Column("shed_id", sa.Integer(), sa.ForeignKey("sheds.id", ondelete="CASCADE", name=op.f("fk_daily_shed_entries_shed_id_sheds")), nullable=False),
        sa.Column("batch_id", sa.Integer(), sa.ForeignKey("batches.id", ondelete="CASCADE", name=op.f("fk_daily_shed_entries_batch_id_batches")), nullable=True),
        sa.Column("entry_date", sa.Date(), nullable=False),
        sa.Column("mortality_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("feed_kg", sa.Numeric(14, 3), nullable=True),
        sa.Column("water_litres", sa.Numeric(14, 3), nullable=True),
        sa.Column("eggs_collected", sa.Integer(), nullable=True),
        sa.Column("health_status", sa.String(10), nullable=False, server_default="ok"),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("client_ref", sa.String(64), nullable=True),
        sa.Column("created_by_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL", name=op.f("fk_daily_shed_entries_created_by_id_users")), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("shed_id", "entry_date", name="uq_daily_entry_shed_date"),
        sa.UniqueConstraint("client_ref", name=op.f("uq_daily_shed_entries_client_ref")),
        sa.CheckConstraint("health_status IN ('ok', 'sick', 'needs_vet')", name=op.f("ck_daily_shed_entries_health_status_valid")),
        sa.CheckConstraint("mortality_count >= 0", name=op.f("ck_daily_shed_entries_mortality_nonneg")),
        sa.CheckConstraint("feed_kg IS NULL OR feed_kg >= 0", name=op.f("ck_daily_shed_entries_feed_kg_nonneg")),
        sa.CheckConstraint("water_litres IS NULL OR water_litres >= 0", name=op.f("ck_daily_shed_entries_water_litres_nonneg")),
        sa.CheckConstraint("eggs_collected IS NULL OR eggs_collected >= 0", name=op.f("ck_daily_shed_entries_eggs_collected_nonneg")),
    )
    op.create_index("ix_daily_entries_farm_date", "daily_shed_entries", ["farm_id", "entry_date"])

    op.drop_constraint(op.f("ck_documents_entity_type_valid"), "documents", type_="check")
    op.create_check_constraint(op.f("ck_documents_entity_type_valid"), "documents",
                               f"entity_type IN ({_in(DOC_ENTITIES_OLD + ('task',))})")

    # Every worker member gets a worker profile (tasks and attendance hang off it), with their shed access copied.
    op.execute("""
        INSERT INTO workers (farm_id, user_id, full_name, phone, is_active, created_at, updated_at)
        SELECT m.farm_id, m.user_id, u.full_name, u.phone, m.is_active, now(), now()
        FROM farm_members m JOIN users u ON u.id = m.user_id
        WHERE m.role = 'worker'
          AND NOT EXISTS (SELECT 1 FROM workers w WHERE w.farm_id = m.farm_id AND w.user_id = m.user_id)
    """)
    op.execute("""
        INSERT INTO worker_sheds (worker_id, shed_id)
        SELECT w.id, s.shed_id FROM workers w
        JOIN farm_members m ON m.farm_id = w.farm_id AND m.user_id = w.user_id AND m.role = 'worker'
        JOIN farm_member_sheds s ON s.member_id = m.id
        ON CONFLICT DO NOTHING
    """)


def downgrade() -> None:
    op.execute("DELETE FROM documents WHERE entity_type = 'task'")
    op.drop_constraint(op.f("ck_documents_entity_type_valid"), "documents", type_="check")
    op.create_check_constraint(op.f("ck_documents_entity_type_valid"), "documents",
                               f"entity_type IN ({_in(DOC_ENTITIES_OLD)})")
    op.drop_index("ix_daily_entries_farm_date", table_name="daily_shed_entries")
    op.drop_table("daily_shed_entries")
    op.drop_constraint(op.f("ck_attendance_check_out_after_in"), "attendance", type_="check")
    op.drop_column("attendance", "check_out_at")
    op.drop_column("attendance", "check_in_at")
