"""IoT, documents, notifications, alerts, audit, AI metadata, offline sync and platform settings."""
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger, Boolean, CheckConstraint, DateTime, ForeignKey, Index, Integer, Numeric, String, Text,
    UniqueConstraint, func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy import text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin
from app.models._common import check_in

SENSOR_TYPES = ("temperature", "humidity", "temp_humidity", "water_flow", "water_level", "feed_level", "ammonia",
                "co2", "power", "equipment")
SENSOR_METRICS = ("temperature_c", "humidity_pct", "water_litres", "water_level_pct", "feed_level_pct",
                  "ammonia_ppm", "co2_ppm", "power_on", "equipment_on")
ALERT_CATEGORIES = ("mortality", "feed", "water", "environment", "sensor", "missing_record", "maintenance", "task",
                    "veterinary", "inventory", "batch", "payment", "order", "transaction_anomaly")
ALERT_PRIORITIES = ("critical", "high", "medium", "low", "info")
DATA_CATEGORIES = ("observed", "estimated", "forecast", "scenario", "ai_interpretation")


class Sensor(TimestampMixin, Base):
    __tablename__ = "sensors"
    __table_args__ = (
        check_in("sensor_type", SENSOR_TYPES),
        check_in("status", ("active", "disabled")),
        CheckConstraint("reporting_interval_seconds IS NULL OR reporting_interval_seconds > 0", name="interval_pos"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    farm_id: Mapped[int] = mapped_column(ForeignKey("farms.id", ondelete="CASCADE"), nullable=False, index=True)
    shed_id: Mapped[int | None] = mapped_column(ForeignKey("sheds.id", ondelete="SET NULL"), index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    sensor_type: Mapped[str] = mapped_column(String(20), nullable=False)
    hardware_id: Mapped[str | None] = mapped_column(String(120), unique=True)
    device_key_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="active", server_default="active")
    reporting_interval_seconds: Mapped[int | None] = mapped_column(Integer)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_reading: Mapped[dict | None] = mapped_column(JSONB)
    battery_pct: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    firmware_version: Mapped[str | None] = mapped_column(String(40))
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class SensorReading(Base):
    __tablename__ = "sensor_readings"
    __table_args__ = (
        UniqueConstraint("sensor_id", "metric", "measured_at", name="uq_reading_dedup"),
        check_in("metric", SENSOR_METRICS),
        Index("ix_readings_sensor_time", "sensor_id", "measured_at"),
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    sensor_id: Mapped[int] = mapped_column(ForeignKey("sensors.id", ondelete="CASCADE"), nullable=False)
    metric: Mapped[str] = mapped_column(String(20), nullable=False)
    value: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    measured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class DeviceStatusEvent(Base):
    __tablename__ = "device_status_events"
    __table_args__ = (check_in("status", ("online", "offline", "error", "battery_low", "registered", "disabled")),)
    id: Mapped[int] = mapped_column(primary_key=True)
    sensor_id: Mapped[int] = mapped_column(ForeignKey("sensors.id", ondelete="CASCADE"), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(15), nullable=False)
    detail: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


DOCUMENT_ENTITIES = ("farm", "shed", "batch", "company", "contract", "settlement", "expense", "revenue",
                     "maintenance_issue", "health_record", "veterinary_record", "order", "verification", "user", "task")


class Document(Base):
    """Metadata for an immutable stored file. The file bytes are never altered after upload."""

    __tablename__ = "documents"
    __table_args__ = (
        check_in("entity_type", DOCUMENT_ENTITIES),
        check_in("kind", ("photo", "document", "receipt", "invoice", "contract", "report", "certificate", "audio")),
        CheckConstraint("size_bytes > 0", name="size_positive"),
        Index("ix_documents_entity", "entity_type", "entity_id"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    farm_id: Mapped[int | None] = mapped_column(ForeignKey("farms.id", ondelete="CASCADE"), index=True)
    entity_type: Mapped[str] = mapped_column(String(25), nullable=False)
    entity_id: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(15), nullable=False)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(String(100), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    storage_key: Mapped[str] = mapped_column(String(300), unique=True, nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    uploaded_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class Notification(Base):
    __tablename__ = "notifications"
    __table_args__ = (Index("ix_notifications_user_unread", "user_id", "read_at"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    category: Mapped[str] = mapped_column(String(30), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    body: Mapped[str | None] = mapped_column(Text)
    link: Mapped[str | None] = mapped_column(String(300))
    dedup_key: Mapped[str | None] = mapped_column(String(200))
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class NotificationDelivery(Base):
    __tablename__ = "notification_deliveries"
    __table_args__ = (
        check_in("channel", ("in_app", "email", "sms", "whatsapp", "push")),
        check_in("status", ("queued", "sent", "failed", "skipped")),
        UniqueConstraint("notification_id", "channel", name="uq_delivery_channel"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    notification_id: Mapped[int] = mapped_column(ForeignKey("notifications.id", ondelete="CASCADE"), nullable=False)
    channel: Mapped[str] = mapped_column(String(10), nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False)
    provider_reference: Mapped[str | None] = mapped_column(String(120))
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class Alert(Base):
    __tablename__ = "alerts"
    __table_args__ = (
        check_in("category", ALERT_CATEGORIES),
        check_in("priority", ALERT_PRIORITIES),
        check_in("status", ("open", "acknowledged", "resolved")),
        # Deduplication: at most one unresolved alert per key
        Index("uq_alert_open_dedup", "dedup_key", unique=True, postgresql_where=text("status <> 'resolved'")),
        Index("ix_alerts_farm_status", "farm_id", "status", "priority"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    farm_id: Mapped[int | None] = mapped_column(ForeignKey("farms.id", ondelete="CASCADE"))
    shed_id: Mapped[int | None] = mapped_column(ForeignKey("sheds.id", ondelete="CASCADE"))
    batch_id: Mapped[int | None] = mapped_column(ForeignKey("batches.id", ondelete="CASCADE"))
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))  # user-scoped alerts
    category: Mapped[str] = mapped_column(String(25), nullable=False)
    priority: Mapped[str] = mapped_column(String(10), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    dedup_key: Mapped[str] = mapped_column(String(200), nullable=False)
    data: Mapped[dict | None] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(String(15), nullable=False, default="open", server_default="open")
    occurrences: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    acknowledged_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AuditLog(Base):
    """Append-only. A database trigger rejects UPDATE and DELETE (see migration)."""

    __tablename__ = "audit_logs"
    __table_args__ = (
        Index("ix_audit_entity", "entity_type", "entity_id"),
        Index("ix_audit_user_time", "user_id", "created_at"),
        Index("ix_audit_farm_time", "farm_id", "created_at"),
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    farm_id: Mapped[int | None] = mapped_column(Integer)  # no FK: audit must survive farm deletion
    action: Mapped[str] = mapped_column(String(60), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(40), nullable=False)
    entity_id: Mapped[str | None] = mapped_column(String(40))
    before: Mapped[dict | None] = mapped_column(JSONB)
    after: Mapped[dict | None] = mapped_column(JSONB)
    ip_address: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class AIInsight(Base):
    """Derived output. Never overwrites source records; category labels it as estimated/forecast/etc."""

    __tablename__ = "ai_insights"
    __table_args__ = (
        check_in("category", DATA_CATEGORIES),
        check_in("insight_type", ("anomaly", "forecast", "summary", "scenario", "recommendation", "comparison")),
        check_in("status", ("active", "dismissed", "superseded")),
        check_in("method", ("statistical", "rule", "llm", "regression")),
        CheckConstraint("confidence IS NULL OR confidence BETWEEN 0 AND 1", name="confidence_range"),
        Index("ix_insights_farm_status", "farm_id", "status", "generated_at"),
        Index("uq_insight_fingerprint", "fingerprint", unique=True, postgresql_where=text("status = 'active'")),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    farm_id: Mapped[int] = mapped_column(ForeignKey("farms.id", ondelete="CASCADE"), nullable=False)
    shed_id: Mapped[int | None] = mapped_column(ForeignKey("sheds.id", ondelete="CASCADE"))
    batch_id: Mapped[int | None] = mapped_column(ForeignKey("batches.id", ondelete="CASCADE"))
    insight_type: Mapped[str] = mapped_column(String(20), nullable=False)
    category: Mapped[str] = mapped_column(String(20), nullable=False)
    method: Mapped[str] = mapped_column(String(15), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    data: Mapped[dict | None] = mapped_column(JSONB)
    confidence: Mapped[Decimal | None] = mapped_column(Numeric(4, 3))
    provider: Mapped[str] = mapped_column(String(30), nullable=False, default="internal", server_default="internal")
    model: Mapped[str | None] = mapped_column(String(60))
    fingerprint: Mapped[str] = mapped_column(String(120), nullable=False)
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="active", server_default="active")
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class AIEvent(Base):
    """Processing metadata for each AI interaction (voice parse, assistant query, extraction...)."""

    __tablename__ = "ai_events"
    __table_args__ = (
        check_in("event_type", ("voice_parse", "assistant_query", "document_extract", "image_analysis",
                                "insight_generation")),
        check_in("status", ("ok", "needs_confirmation", "confirmed", "rejected", "error", "unavailable")),
        Index("ix_ai_events_user_time", "user_id", "created_at"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    farm_id: Mapped[int | None] = mapped_column(ForeignKey("farms.id", ondelete="CASCADE"))
    event_type: Mapped[str] = mapped_column(String(25), nullable=False)
    provider: Mapped[str] = mapped_column(String(30), nullable=False)
    model: Mapped[str | None] = mapped_column(String(60))
    input_text: Mapped[str | None] = mapped_column(Text)
    output: Mapped[dict | None] = mapped_column(JSONB)
    confidence: Mapped[Decimal | None] = mapped_column(Numeric(4, 3))
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    resulting_entity_type: Mapped[str | None] = mapped_column(String(40))
    resulting_entity_id: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class SyncOperation(Base):
    """Offline queue submissions; client_ref makes replays idempotent."""

    __tablename__ = "sync_operations"
    __table_args__ = (
        UniqueConstraint("user_id", "client_ref", name="uq_sync_user_ref"),
        check_in("status", ("applied", "failed")),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    client_ref: Mapped[str] = mapped_column(String(64), nullable=False)
    op_type: Mapped[str] = mapped_column(String(40), nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False)
    resource_type: Mapped[str | None] = mapped_column(String(40))
    resource_id: Mapped[int | None] = mapped_column(Integer)
    error: Mapped[str | None] = mapped_column(Text)
    client_created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class PlatformSetting(Base):
    __tablename__ = "platform_settings"
    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    value: Mapped[dict] = mapped_column(JSONB, nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    is_public: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    updated_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
