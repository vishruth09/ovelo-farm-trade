"""Farm jobs marketplace: worker profiles, job openings, applications and invites.

Finding work is open to every worker account; joining a farm still needs the owner's yes. Accepting an application
or an invite creates the FarmMember (role=worker, sheds from the opening) in the same transaction."""
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean, CheckConstraint, Date, DateTime, ForeignKey, Index, Integer, Numeric, String, Text, UniqueConstraint, text,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin
from app.models._common import check_in

JOB_ROLES = ("worker", "manager", "veterinarian")  # only "worker" is offered today; the rest are kept for later
JOB_FARM_TYPES = ("broiler", "layer", "breeder", "hatchery", "country_chicken", "mixed", "other")
JOB_SKILLS = ("feeding", "watering", "vaccination", "medicine", "cleaning", "egg_collection", "weighing",
              "brooding", "litter_management", "equipment_repair", "driver", "loading", "record_keeping")
PAY_PERIODS = ("day", "week", "month")
OPENING_STATUSES = ("open", "paused", "filled", "closed")
APPLICATION_STATUSES = ("applied", "shortlisted", "accepted", "rejected", "withdrawn")
INVITE_STATUSES = ("sent", "accepted", "declined", "cancelled")


class WorkerProfile(TimestampMixin, Base):
    """What a worker tells farms about themselves. Public to farm owners/managers who are hiring, except the phone
    number, which an owner only sees after shortlisting or accepting the worker."""

    __tablename__ = "worker_profiles"
    __table_args__ = (
        CheckConstraint("experience_years IS NULL OR (experience_years >= 0 AND experience_years <= 60)",
                        name="experience_range"),
        CheckConstraint("expected_pay IS NULL OR expected_pay >= 0", name="expected_pay_nonneg"),
        check_in("expected_pay_period", PAY_PERIODS),
        Index("ix_worker_profiles_available_district", "is_available", "district"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True)
    district: Mapped[str | None] = mapped_column(String(120))
    village: Mapped[str | None] = mapped_column(String(120))  # village or town
    state: Mapped[str | None] = mapped_column(String(120))
    experience_years: Mapped[int | None] = mapped_column(Integer)
    skills: Mapped[list[str]] = mapped_column(ARRAY(String(30)), nullable=False, server_default="{}")
    farm_types: Mapped[list[str]] = mapped_column(ARRAY(String(30)), nullable=False, server_default="{}")
    languages: Mapped[list[str]] = mapped_column(ARRAY(String(30)), nullable=False, server_default="{}")
    expected_pay: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    expected_pay_period: Mapped[str] = mapped_column(String(10), nullable=False, server_default="month")
    available_from: Mapped[date | None] = mapped_column(Date)
    is_available: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    bio: Mapped[str | None] = mapped_column(Text)
    voice_note_url: Mapped[str | None] = mapped_column(String(500))
    # TODO(verification): phone OTP / ID verification badges plug in here (e.g. phone_verified_at, id_verified_at),
    # set only by the verification flow, never by the worker.


class JobOpening(TimestampMixin, Base):
    __tablename__ = "job_openings"
    __table_args__ = (
        check_in("role", JOB_ROLES),
        check_in("farm_type", JOB_FARM_TYPES),
        check_in("pay_period", PAY_PERIODS),
        check_in("status", OPENING_STATUSES),
        CheckConstraint("positions >= 1 AND positions <= 500", name="positions_range"),
        CheckConstraint("positions_open >= 0 AND positions_open <= positions", name="positions_open_range"),
        CheckConstraint("pay_amount IS NULL OR pay_amount >= 0", name="pay_nonneg"),
        Index("ix_job_openings_status_created", "status", "created_at"),
        Index("ix_job_openings_district", "district"),
        Index("ix_job_openings_farm", "farm_id", "status"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    farm_id: Mapped[int] = mapped_column(ForeignKey("farms.id", ondelete="CASCADE"), nullable=False)
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    title: Mapped[str] = mapped_column(String(150), nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False, server_default="worker")
    positions: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    positions_open: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    shed_ids: Mapped[list[int]] = mapped_column(ARRAY(Integer), nullable=False, server_default="{}")  # empty = all
    farm_type: Mapped[str] = mapped_column(String(20), nullable=False)
    pay_amount: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    pay_period: Mapped[str] = mapped_column(String(10), nullable=False, server_default="month")
    housing_provided: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    food_provided: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    start_date: Mapped[date | None] = mapped_column(Date)
    district: Mapped[str | None] = mapped_column(String(120))
    village: Mapped[str | None] = mapped_column(String(120))
    state: Mapped[str | None] = mapped_column(String(120))
    description: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(10), nullable=False, server_default="open")
    # TODO(map-search): latitude/longitude here (copied from the farm) to support distance search later.


class JobApplication(TimestampMixin, Base):
    __tablename__ = "job_applications"
    __table_args__ = (
        UniqueConstraint("opening_id", "worker_user_id", name="uq_job_application_opening_worker"),
        check_in("status", APPLICATION_STATUSES),
        Index("ix_job_applications_worker", "worker_user_id", "created_at"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    opening_id: Mapped[int] = mapped_column(ForeignKey("job_openings.id", ondelete="CASCADE"), nullable=False, index=True)
    worker_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    message: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(12), nullable=False, server_default="applied")
    decided_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    shortlisted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    withdrawn_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # TODO(reviews): once a hired worker leaves the farm, a JobReview (farm ↔ worker, 1-5 stars) can hang off this
    # accepted application, the same way marketplace reviews hang off completed orders.


class JobInvite(TimestampMixin, Base):
    __tablename__ = "job_invites"
    __table_args__ = (
        check_in("status", INVITE_STATUSES),
        Index("ix_job_invites_worker", "worker_user_id", "status"),
        # one live invite per worker per opening
        Index("uq_job_invite_open", "opening_id", "worker_user_id", unique=True,
              postgresql_where=text("status = 'sent'")),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    opening_id: Mapped[int] = mapped_column(ForeignKey("job_openings.id", ondelete="CASCADE"), nullable=False)
    worker_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    invited_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    message: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(10), nullable=False, server_default="sent")
    responded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
