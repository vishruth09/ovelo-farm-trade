"""Batch contract type (integration / own / leased) with its terms, and preset integrator companies.

Revision ID: 0004
Revises: 0003
"""
import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

PRESET_COMPANIES = (
    "Sneha Farms",
    "Srinivasa Hatcheries",
    "Suguna Poultry",
    "Venky's (Venkateshwara Hatcheries)",
)


def upgrade() -> None:
    # --- batches: contract type + the terms each type needs
    op.add_column("batches", sa.Column("contract_type", sa.String(20), nullable=True))
    op.add_column("batches", sa.Column("growing_charge_per_kg", sa.Numeric(14, 2), nullable=True))
    op.add_column("batches", sa.Column("lease_rent_amount", sa.Numeric(14, 2), nullable=True))
    # Existing batches: company batches were contract farming, the rest were own farming.
    op.execute("UPDATE batches SET contract_type = CASE WHEN batch_type = 'company' THEN 'integration' ELSE 'own' END")
    op.alter_column("batches", "contract_type", nullable=False, server_default="own")
    op.create_check_constraint(op.f("ck_batches_contract_type_allowed"), "batches", "contract_type IN ('integration', 'own', 'leased')")
    op.create_check_constraint(
        op.f("ck_batches_contract_type_matches_batch_type"), "batches",
        "(contract_type = 'integration') = (batch_type = 'company')",
    )
    op.create_check_constraint(op.f("ck_batches_growing_charge_per_kg_nonneg"), "batches", "growing_charge_per_kg IS NULL OR growing_charge_per_kg >= 0")
    op.create_check_constraint(op.f("ck_batches_lease_rent_amount_nonneg"), "batches", "lease_rent_amount IS NULL OR lease_rent_amount >= 0")

    # --- companies: platform-wide presets everyone can pick
    op.add_column("companies", sa.Column("is_preset", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.create_index("uq_companies_preset_name", "companies", [sa.text("lower(name)")], unique=True,
                    postgresql_where=sa.text("is_preset"))
    for name in PRESET_COMPANIES:
        op.execute(
            sa.text(
                "INSERT INTO companies (name, is_preset, created_at, updated_at) "
                "SELECT :n, true, now(), now() "
                "WHERE NOT EXISTS (SELECT 1 FROM companies WHERE is_preset AND lower(name) = lower(:n))"
            ).bindparams(n=name)
        )


def downgrade() -> None:
    op.drop_index("uq_companies_preset_name", table_name="companies")
    # Preset rows are kept (batches may reference them); only the flag column goes.
    op.drop_column("companies", "is_preset")
    for name in ("ck_batches_lease_rent_amount_nonneg", "ck_batches_growing_charge_per_kg_nonneg",
                 "ck_batches_contract_type_matches_batch_type", "ck_batches_contract_type_allowed"):
        op.drop_constraint(op.f(name), "batches", type_="check")
    op.drop_column("batches", "lease_rent_amount")
    op.drop_column("batches", "growing_charge_per_kg")
    op.drop_column("batches", "contract_type")
