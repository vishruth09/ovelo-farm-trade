"""Veterinarian workspace, stage 1: professional profile, credential verification and farm connections.

- A vet's private documents (registration certificate, signature, photo) are ordinary Documents attached to the
  vet's own user (entity_type "user"), so only the vet and Ovelo admins can open them.
- verification_status changes only through the vet submitting for review or an admin decision; every change is kept in
  vet_verification_events. Uploading a document never verifies anyone.
- A VetFarmLink is the agreement between a farm and a vet. Accepting it creates (or re-activates) the vet's FarmMember,
  which is what actually grants read access to the farm. Revoking or ending it deactivates that membership; the link
  and every clinical record stay for history.
"""
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Boolean, CheckConstraint, Date, DateTime, ForeignKey, Index, Integer, Numeric, String, Text, text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from app.db.base import Base, TimestampMixin
from app.models._common import check_in

VET_STATUSES = ("not_submitted", "pending", "needs_info", "verified", "rejected", "suspended")
# "expired" is not stored: it is derived when the registration validity date has passed (see services/vet.py).
VET_CONSULT_MODES = ("video", "audio", "text", "in_person")
VET_SPECIALIZATIONS = ("broiler", "layer", "breeder", "hatchery", "country_chicken", "pathology", "nutrition",
                       "vaccination", "biosecurity", "epidemiology", "other")
LINK_STATUSES = ("pending", "accepted", "declined", "cancelled", "revoked", "ended")
LINK_INITIATORS = ("farm", "vet")
LINK_VET_TYPES = ("primary", "consulting")
LINK_SCOPES = ("flock_data", "clinical_records")


class VetProfile(TimestampMixin, Base):
    __tablename__ = "vet_profiles"
    __table_args__ = (
        check_in("verification_status", VET_STATUSES),
        CheckConstraint("experience_years IS NULL OR (experience_years >= 0 AND experience_years <= 70)",
                        name="experience_range"),
        CheckConstraint("fee_online IS NULL OR fee_online >= 0", name="fee_online_nonneg"),
        CheckConstraint("fee_visit IS NULL OR fee_visit >= 0", name="fee_visit_nonneg"),
        Index("ix_vet_profiles_status_district", "verification_status", "district"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True)
    legal_name: Mapped[str | None] = mapped_column(String(150))
    qualification: Mapped[str | None] = mapped_column(String(150))  # e.g. B.V.Sc. & A.H., M.V.Sc. (Poultry Science)
    registration_number: Mapped[str | None] = mapped_column(String(60))
    registration_council: Mapped[str | None] = mapped_column(String(150))  # e.g. Telangana State Veterinary Council
    registration_valid_until: Mapped[date | None] = mapped_column(Date)
    specializations: Mapped[list[str]] = mapped_column(ARRAY(String(30)), nullable=False, server_default="{}")
    experience_years: Mapped[int | None] = mapped_column(Integer)
    clinic_name: Mapped[str | None] = mapped_column(String(150))
    clinic_address: Mapped[str | None] = mapped_column(Text)
    district: Mapped[str | None] = mapped_column(String(120))
    state: Mapped[str | None] = mapped_column(String(120))
    service_areas: Mapped[list[str]] = mapped_column(ARRAY(String(120)), nullable=False, server_default="{}")
    languages: Mapped[list[str]] = mapped_column(ARRAY(String(30)), nullable=False, server_default="{}")
    consultation_modes: Mapped[list[str]] = mapped_column(ARRAY(String(12)), nullable=False, server_default="{}")
    availability_note: Mapped[str | None] = mapped_column(String(300))  # free text until scheduling (stage 2)
    fee_online: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    fee_visit: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    bio: Mapped[str | None] = mapped_column(Text)
    accepting_requests: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    photo_document_id: Mapped[int | None] = mapped_column(ForeignKey("documents.id", ondelete="SET NULL"))
    certificate_document_id: Mapped[int | None] = mapped_column(ForeignKey("documents.id", ondelete="SET NULL"))
    signature_document_id: Mapped[int | None] = mapped_column(ForeignKey("documents.id", ondelete="SET NULL"))
    supporting_document_ids: Mapped[list[int]] = mapped_column(ARRAY(Integer), nullable=False, server_default="{}")
    verification_status: Mapped[str] = mapped_column(String(15), nullable=False, default="not_submitted",
                                                     server_default="not_submitted")
    status_note: Mapped[str | None] = mapped_column(Text)  # last reason shown to the vet
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class VetVerificationEvent(Base):
    """Append-only history of a vet's verification status."""

    __tablename__ = "vet_verification_events"
    __table_args__ = (Index("ix_vet_events_profile", "vet_profile_id", "id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    vet_profile_id: Mapped[int] = mapped_column(ForeignKey("vet_profiles.id", ondelete="CASCADE"), nullable=False)
    from_status: Mapped[str] = mapped_column(String(15), nullable=False)
    to_status: Mapped[str] = mapped_column(String(15), nullable=False)
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    note: Mapped[str | None] = mapped_column(Text)
    evidence: Mapped[str | None] = mapped_column(Text)  # what the reviewer checked (admin only)
    snapshot: Mapped[dict | None] = mapped_column(JSONB)  # the credentials as they were at this decision
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class VetFarmLink(TimestampMixin, Base):
    __tablename__ = "vet_farm_links"
    __table_args__ = (
        check_in("status", LINK_STATUSES),
        check_in("initiated_by", LINK_INITIATORS),
        check_in("vet_type", LINK_VET_TYPES),
        CheckConstraint("ends_on IS NULL OR starts_on IS NULL OR ends_on >= starts_on", name="dates_order"),
        # one open (pending or accepted) agreement per farm and vet
        Index("uq_vet_link_open", "farm_id", "vet_user_id", unique=True,
              postgresql_where=text("status IN ('pending', 'accepted')")),
        # at most one primary vet per farm at a time
        Index("uq_vet_link_primary", "farm_id", unique=True,
              postgresql_where=text("status = 'accepted' AND vet_type = 'primary'")),
        Index("ix_vet_links_vet_status", "vet_user_id", "status"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    farm_id: Mapped[int] = mapped_column(ForeignKey("farms.id", ondelete="CASCADE"), nullable=False, index=True)
    vet_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    initiated_by: Mapped[str] = mapped_column(String(5), nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="pending", server_default="pending")
    vet_type: Mapped[str] = mapped_column(String(12), nullable=False, default="consulting", server_default="consulting")
    scopes: Mapped[list[str]] = mapped_column(ARRAY(String(20)), nullable=False,
                                              server_default="{flock_data,clinical_records}")
    message: Mapped[str | None] = mapped_column(Text)
    starts_on: Mapped[date | None] = mapped_column(Date)
    ends_on: Mapped[date | None] = mapped_column(Date)
    requested_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    decided_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    closed_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    close_reason: Mapped[str | None] = mapped_column(Text)
