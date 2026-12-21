"""Buyer workspace stage 1: buyer profile extension and business verification, delivery addresses, saved listings,
saved sellers, recently viewed, saved searches/alerts, server-side cart, category tree with category attributes, and
listing subcategory/attributes. Additive only: existing rows are kept as they are.

Revision ID: 0008
Revises: 0007
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

BUYER_TYPES = ("individual", "retailer", "wholesaler", "distributor", "horeca", "supermarket", "processor",
               "institution", "farm_owner", "trader", "household", "business")
BUYER_STATUSES = ("not_submitted", "pending", "needs_info", "verified", "rejected", "suspended")


def _in(col, values):
    return f"{col} IN (" + ", ".join(f"'{v}'" for v in values) + ")"


def _ts():
    return [sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)]


def _fk(col, table, ondelete, src, ref="id"):
    return sa.ForeignKey(f"{table}.{ref}", ondelete=ondelete, name=op.f(f"fk_{src}_{col}_{table}"))


TEXT = "text"
NUM = "number"
SELECT = "select"


def _a(key, label, typ=TEXT, unit=None, options=None):
    d = {"key": key, "label": label, "type": typ}
    if unit:
        d["unit"] = unit
    if options:
        d["options"] = options
    return d


BIRD_ATTRS = [_a("breed", "Breed"), _a("age_days", "Bird age", NUM, "days"),
              _a("avg_weight_kg", "Average weight", NUM, "kg")]
# (code, name, restricted, restriction_note, attributes, [(sub_code, sub_name)])
TAXONOMY = [
    ("live_birds", "Live poultry", False, None, BIRD_ATTRS,
     [("broiler", "Broilers"), ("layer", "Layers"), ("country_chicken", "Country chickens"),
      ("breeder", "Breeder birds"), ("other_poultry", "Other poultry")]),
    ("eggs", "Eggs", False, None,
     [_a("grade", "Grade", SELECT, options=["A", "B", "C"]),
      _a("size", "Size", SELECT, options=["small", "medium", "large", "extra_large"])],
     [("table", "Table eggs"), ("hatching", "Hatching eggs")]),
    ("chicks", "Chicks", False, None, [_a("breed", "Breed"), _a("age_days", "Age", NUM, "days")],
     [("day_old", "Day-old chicks"), ("broiler_chicks", "Broiler chicks"), ("layer_chicks", "Layer chicks"),
      ("pullets", "Pullets"), ("other_hatchery", "Other hatchery products")]),
    ("meat", "Processed poultry products", False, None,
     [_a("storage", "Storage", SELECT, options=["fresh", "chilled", "frozen"])],
     [("fresh", "Fresh products"), ("chilled", "Chilled products"), ("frozen", "Frozen products"),
      ("other_processed", "Other processed products")]),
    ("feed", "Poultry feed", False, None, [_a("brand", "Brand"), _a("bag_kg", "Bag size", NUM, "kg")],
     [("starter", "Starter feed"), ("grower", "Grower feed"), ("finisher", "Finisher feed"),
      ("layer_feed", "Layer feed"), ("ingredients", "Feed ingredients"), ("supplements", "Permitted supplements")]),
    ("medicine", "Animal healthcare products", True,
     "Veterinary medicines are regulated. They can't be bought through Ovelo checkout; contact a licensed "
     "supplier and follow your veterinarian's prescription.", [], []),
    ("equipment", "Farm equipment", False, None,
     [_a("condition", "Condition", SELECT, options=["new", "used"])],
     [("feeders", "Feeders"), ("drinkers", "Drinkers"), ("brooding", "Brooding equipment"),
      ("ventilation", "Ventilation equipment"), ("monitoring", "Environmental monitoring devices"),
      ("machinery", "Farm machinery")]),
    ("other", "Farm supplies", False, None, [],
     [("biosecurity", "Biosecurity supplies"), ("cleaning", "Cleaning supplies"),
      ("protective", "Protective equipment"), ("packaging", "Packaging materials"),
      ("other_supplies", "Other operational supplies")]),
    ("manure", "Manure & farm by-products", False, None, [],
     [("manure", "Farm manure"), ("by_products", "Farm by-products"), ("other_agri", "Other agricultural products")]),
]


def upgrade() -> None:
    # ---- buyer profile extension
    B = "buyer_profiles"
    op.drop_constraint(op.f("ck_buyer_profiles_buyer_type_valid"), B, type_="check")
    op.create_check_constraint(op.f("ck_buyer_profiles_buyer_type_valid"), B, _in("buyer_type", BUYER_TYPES))
    for col in (
        sa.Column("city", sa.String(120)), sa.Column("contact_phone", sa.String(20)),
        sa.Column("billing_address", sa.Text()), sa.Column("business_registration_number", sa.String(60)),
        sa.Column("preferred_categories", postgresql.ARRAY(sa.String(40)), nullable=False, server_default="{}"),
        sa.Column("preferred_locations", postgresql.ARRAY(sa.String(120)), nullable=False, server_default="{}"),
        sa.Column("preferred_language", sa.String(10)), sa.Column("purchase_volume_note", sa.String(300)),
        sa.Column("document_ids", postgresql.ARRAY(sa.Integer()), nullable=False, server_default="{}"),
        sa.Column("verification_status", sa.String(15), nullable=False, server_default="not_submitted"),
        sa.Column("status_note", sa.Text()),
        sa.Column("submitted_at", sa.DateTime(timezone=True)), sa.Column("verified_at", sa.DateTime(timezone=True)),
    ):
        op.add_column(B, col)
    op.create_check_constraint(op.f("ck_buyer_profiles_verification_status_valid"), B,
                               _in("verification_status", BUYER_STATUSES))

    E = "buyer_verification_events"
    op.create_table(
        E,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("buyer_user_id", sa.Integer(), _fk("buyer_user_id", "users", "CASCADE", E), nullable=False),
        sa.Column("from_status", sa.String(15), nullable=False), sa.Column("to_status", sa.String(15), nullable=False),
        sa.Column("actor_id", sa.Integer(), _fk("actor_id", "users", "SET NULL", E)),
        sa.Column("note", sa.Text()), sa.Column("evidence", sa.Text()), sa.Column("snapshot", postgresql.JSONB()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_buyer_events_user", E, ["buyer_user_id", "id"])

    A = "delivery_addresses"
    op.create_table(
        A,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), _fk("user_id", "users", "CASCADE", A), nullable=False),
        sa.Column("label", sa.String(60), nullable=False),
        sa.Column("contact_name", sa.String(120)), sa.Column("contact_phone", sa.String(20)),
        sa.Column("line1", sa.String(250), nullable=False), sa.Column("line2", sa.String(250)),
        sa.Column("city", sa.String(120)), sa.Column("district", sa.String(120)), sa.Column("state", sa.String(120)),
        sa.Column("pincode", sa.String(12)), sa.Column("instructions", sa.String(300)),
        sa.Column("is_default", sa.Boolean(), nullable=False, server_default="false"),
        *_ts(),
    )
    op.create_index("ix_delivery_addresses_user", A, ["user_id"])
    op.create_index("uq_delivery_address_default", A, ["user_id"], unique=True, postgresql_where=sa.text("is_default"))

    S = "saved_listings"
    op.create_table(
        S,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), _fk("user_id", "users", "CASCADE", S), nullable=False),
        sa.Column("listing_id", sa.Integer(), _fk("listing_id", "listings", "CASCADE", S), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("user_id", "listing_id", name="uq_saved_listing"),
    )
    SS = "saved_sellers"
    op.create_table(
        SS,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), _fk("user_id", "users", "CASCADE", SS), nullable=False),
        sa.Column("seller_id", sa.Integer(), _fk("seller_id", "users", "CASCADE", SS), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("user_id", "seller_id", name="uq_saved_seller"),
        sa.CheckConstraint("user_id <> seller_id", name=op.f("ck_saved_sellers_not_self")),
    )
    V = "listing_views"
    op.create_table(
        V,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), _fk("user_id", "users", "CASCADE", V), nullable=False),
        sa.Column("listing_id", sa.Integer(), _fk("listing_id", "listings", "CASCADE", V), nullable=False),
        sa.Column("viewed_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("user_id", "listing_id", name="uq_listing_view"),
    )
    op.create_index("ix_listing_views_user_time", V, ["user_id", "viewed_at"])
    Q = "saved_searches"
    op.create_table(
        Q,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), _fk("user_id", "users", "CASCADE", Q), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("query", postgresql.JSONB(), nullable=False),
        sa.Column("notify", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column("last_notified_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_saved_searches_user_id", Q, ["user_id"])
    op.create_index("ix_saved_searches_notify", Q, ["notify"])
    C = "cart_items"
    op.create_table(
        C,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), _fk("user_id", "users", "CASCADE", C), nullable=False),
        sa.Column("listing_id", sa.Integer(), _fk("listing_id", "listings", "CASCADE", C), nullable=False),
        sa.Column("quantity", sa.Numeric(14, 3), nullable=False),
        sa.Column("saved_for_later", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("price_when_added", sa.Numeric(14, 2), nullable=False),
        *_ts(),
        sa.UniqueConstraint("user_id", "listing_id", name="uq_cart_item"),
        sa.CheckConstraint("quantity > 0", name=op.f("ck_cart_items_qty_positive")),
    )
    op.create_index("ix_cart_items_user_id", C, ["user_id"])

    # ---- category tree
    M = "market_categories"
    op.create_table(
        M,
        sa.Column("code", sa.String(40), primary_key=True),
        sa.Column("parent_code", sa.String(40), _fk("parent_code", "market_categories", "CASCADE", M, ref="code")),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column("restricted", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("restriction_note", sa.Text()),
        sa.Column("attributes", postgresql.JSONB(), nullable=False, server_default="[]"),
        *_ts(),
    )
    op.create_index("ix_market_categories_parent", M, ["parent_code", "sort_order"])
    table = sa.table(M, sa.column("code"), sa.column("parent_code"), sa.column("name"), sa.column("sort_order"),
                     sa.column("restricted"), sa.column("restriction_note"),
                     sa.column("attributes", postgresql.JSONB()))
    rows = []
    for i, (code, name, restricted, note, attrs, subs) in enumerate(TAXONOMY):
        rows.append({"code": code, "parent_code": None, "name": name, "sort_order": i * 10, "restricted": restricted,
                     "restriction_note": note, "attributes": attrs})
        for j, (sub, sub_name) in enumerate(subs):
            rows.append({"code": f"{code}.{sub}", "parent_code": code, "name": sub_name, "sort_order": j * 10,
                         "restricted": False, "restriction_note": None, "attributes": []})
    op.bulk_insert(table, rows)

    # ---- listings: subcategory and category-specific attributes
    op.add_column("listings", sa.Column("subcategory", sa.String(40)))
    op.add_column("listings", sa.Column("attributes", postgresql.JSONB()))
    op.create_index("ix_listings_subcategory", "listings", ["subcategory"])


def downgrade() -> None:
    op.drop_index("ix_listings_subcategory", table_name="listings")
    op.drop_column("listings", "attributes")
    op.drop_column("listings", "subcategory")
    for t in ("market_categories", "cart_items", "saved_searches", "listing_views", "saved_sellers", "saved_listings",
              "delivery_addresses", "buyer_verification_events"):
        op.drop_table(t)
    B = "buyer_profiles"
    op.drop_constraint(op.f("ck_buyer_profiles_verification_status_valid"), B, type_="check")
    for c in ("verified_at", "submitted_at", "status_note", "verification_status", "document_ids",
              "purchase_volume_note", "preferred_language", "preferred_locations", "preferred_categories",
              "business_registration_number", "billing_address", "contact_phone", "city"):
        op.drop_column(B, c)
    op.drop_constraint(op.f("ck_buyer_profiles_buyer_type_valid"), B, type_="check")
    op.execute("UPDATE buyer_profiles SET buyer_type = CASE WHEN buyer_type IN ('individual', 'household') "
               "THEN 'household' ELSE 'business' END")
    op.create_check_constraint(op.f("ck_buyer_profiles_buyer_type_valid"), B, "buyer_type IN ('household', 'business')")


