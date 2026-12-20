"""Workers, tasks, attendance and maintenance."""
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean, CheckConstraint, Date, DateTime, ForeignKey, Index, Integer, Numeric, String, Text, UniqueConstraint, func,
)
from sqlalchemy import text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, CreatedByMixin, Money, TimestampMixin
from app.models._common import check_in, check_nonneg_nullable

TASK_CATEGORIES = ("feeding", "water", "cleaning", "health", "maintenance", "weighing", "inspection", "other")
TASK_STATUSES = ("pending", "in_progress", "completed", "verified", "cancelled")
PRIORITIES = ("low", "medium", "high", "critical")
RECURRENCES = ("none", "daily", "weekly")
ATTENDANCE_STATUSES = ("present", "absent", "half_day", "leave")
ISSUE_STATUSES = ("open", "assigned", "in_progress", "resolved", "closed")
HEALTH_CHECKS = ("ok", "sick", "needs_vet")


class Worker(TimestampMixin, Base):
    """A farm worker profile. May or may not have an app login (user_id)."""

    __tablename__ = "workers"
    __table_args__ = (UniqueConstraint("farm_id", "user_id", name="uq_worker_farm_user"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    farm_id: Mapped[int] = mapped_column(ForeignKey("farms.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    full_name: Mapped[str] = mapped_column(String(150), nullable=False)
    phone: Mapped[str | None] = mapped_column(String(20))
    role_title: Mapped[str | None] = mapped_column(String(80))
    joined_on: Mapped[date | None] = mapped_column(Date)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")

    shed_links: Mapped[list["WorkerShed"]] = relationship(cascade="all, delete-orphan", lazy="selectin")


class WorkerShed(Base):
    __tablename__ = "worker_sheds"
    worker_id: Mapped[int] = mapped_column(ForeignKey("workers.id", ondelete="CASCADE"), primary_key=True)
    shed_id: Mapped[int] = mapped_column(ForeignKey("sheds.id", ondelete="CASCADE"), primary_key=True)


class Task(CreatedByMixin, TimestampMixin, Base):
    __tablename__ = "tasks"
    __table_args__ = (
        check_in("category", TASK_CATEGORIES),
        check_in("status", TASK_STATUSES),
        check_in("priority", PRIORITIES),
        check_in("recurrence", RECURRENCES),
        Index("ix_tasks_farm_status_due", "farm_id", "status", "due_date"),
        # A recurring template generates at most one instance per due date
        Index("uq_task_recurrence_instance", "recurrence_parent_id", "due_date", unique=True,
              postgresql_where=text("recurrence_parent_id IS NOT NULL")),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    farm_id: Mapped[int] = mapped_column(ForeignKey("farms.id", ondelete="CASCADE"), nullable=False)
    shed_id: Mapped[int | None] = mapped_column(ForeignKey("sheds.id", ondelete="CASCADE"))
    batch_id: Mapped[int | None] = mapped_column(ForeignKey("batches.id", ondelete="CASCADE"))
    title: Mapped[str] = mapped_column(String(150), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    category: Mapped[str] = mapped_column(String(20), nullable=False, default="other", server_default="other")
    priority: Mapped[str] = mapped_column(String(10), nullable=False, default="medium", server_default="medium")
    status: Mapped[str] = mapped_column(String(15), nullable=False, default="pending", server_default="pending")
    due_date: Mapped[date | None] = mapped_column(Date)
    recurrence: Mapped[str] = mapped_column(String(10), nullable=False, default="none", server_default="none")
    recurrence_parent_id: Mapped[int | None] = mapped_column(ForeignKey("tasks.id", ondelete="SET NULL"))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    verified_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    completion_note: Mapped[str | None] = mapped_column(Text)

    assignments: Mapped[list["TaskAssignment"]] = relationship(cascade="all, delete-orphan", lazy="selectin")


class TaskAssignment(Base):
    __tablename__ = "task_assignments"
    __table_args__ = (UniqueConstraint("task_id", "worker_id", name="uq_task_worker"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    task_id: Mapped[int] = mapped_column(ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False)
    worker_id: Mapped[int] = mapped_column(ForeignKey("workers.id", ondelete="CASCADE"), nullable=False, index=True)
    assigned_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class Attendance(CreatedByMixin, Base):
    __tablename__ = "attendance"
    __table_args__ = (
        UniqueConstraint("worker_id", "work_date", name="uq_attendance_worker_date"),
        check_in("status", ATTENDANCE_STATUSES),
        CheckConstraint("check_out_at IS NULL OR (check_in_at IS NOT NULL AND check_out_at >= check_in_at)",
                        name="check_out_after_in"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    farm_id: Mapped[int] = mapped_column(ForeignKey("farms.id", ondelete="CASCADE"), nullable=False, index=True)
    worker_id: Mapped[int] = mapped_column(ForeignKey("workers.id", ondelete="CASCADE"), nullable=False)
    work_date: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False)
    note: Mapped[str | None] = mapped_column(String(255))
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    check_in_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # worker self check-in
    check_out_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class DailyShedEntry(CreatedByMixin, Base):
    """A worker's end-of-day summary for one shed. One per shed per day; the mortality/feed/water numbers are also
    written as normal operation records so every dashboard and alert sees them."""

    __tablename__ = "daily_shed_entries"
    __table_args__ = (
        UniqueConstraint("shed_id", "entry_date", name="uq_daily_entry_shed_date"),
        check_in("health_status", HEALTH_CHECKS),
        CheckConstraint("mortality_count >= 0", name="mortality_nonneg"),
        check_nonneg_nullable("feed_kg"),
        check_nonneg_nullable("water_litres"),
        check_nonneg_nullable("eggs_collected"),
        Index("ix_daily_entries_farm_date", "farm_id", "entry_date"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    farm_id: Mapped[int] = mapped_column(ForeignKey("farms.id", ondelete="CASCADE"), nullable=False)
    shed_id: Mapped[int] = mapped_column(ForeignKey("sheds.id", ondelete="CASCADE"), nullable=False)
    batch_id: Mapped[int | None] = mapped_column(ForeignKey("batches.id", ondelete="CASCADE"))
    entry_date: Mapped[date] = mapped_column(Date, nullable=False)
    mortality_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    feed_kg: Mapped[Decimal | None] = mapped_column(Numeric(14, 3))
    water_litres: Mapped[Decimal | None] = mapped_column(Numeric(14, 3))
    eggs_collected: Mapped[int | None] = mapped_column(Integer)
    health_status: Mapped[str] = mapped_column(String(10), nullable=False, default="ok", server_default="ok")
    note: Mapped[str | None] = mapped_column(Text)
    client_ref: Mapped[str | None] = mapped_column(String(64), unique=True)  # offline-sync idempotency
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class MaintenanceIssue(CreatedByMixin, TimestampMixin, Base):
    __tablename__ = "maintenance_issues"
    __table_args__ = (
        check_in("status", ISSUE_STATUSES),
        check_in("priority", PRIORITIES),
        check_nonneg_nullable("cost"),
        CheckConstraint("status NOT IN ('resolved','closed') OR resolved_at IS NOT NULL", name="resolved_has_time"),
        Index("ix_maint_farm_status", "farm_id", "status"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    farm_id: Mapped[int] = mapped_column(ForeignKey("farms.id", ondelete="CASCADE"), nullable=False)
    shed_id: Mapped[int | None] = mapped_column(ForeignKey("sheds.id", ondelete="SET NULL"))
    equipment_id: Mapped[int | None] = mapped_column(ForeignKey("equipment.id", ondelete="SET NULL"))
    title: Mapped[str] = mapped_column(String(150), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    priority: Mapped[str] = mapped_column(String(10), nullable=False, default="medium", server_default="medium")
    status: Mapped[str] = mapped_column(String(15), nullable=False, default="open", server_default="open")
    source: Mapped[str] = mapped_column(String(20), nullable=False, default="manual", server_default="manual")
    assigned_worker_id: Mapped[int | None] = mapped_column(ForeignKey("workers.id", ondelete="SET NULL"))
    cost: Mapped[Decimal | None] = mapped_column(Money)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolution_note: Mapped[str | None] = mapped_column(Text)


class MaintenanceHistory(Base):
    __tablename__ = "maintenance_history"
    id: Mapped[int] = mapped_column(primary_key=True)
    issue_id: Mapped[int] = mapped_column(ForeignKey("maintenance_issues.id", ondelete="CASCADE"), nullable=False, index=True)
    from_status: Mapped[str | None] = mapped_column(String(15))
    to_status: Mapped[str] = mapped_column(String(15), nullable=False)
    note: Mapped[str | None] = mapped_column(Text)
    cost: Mapped[Decimal | None] = mapped_column(Money)
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
