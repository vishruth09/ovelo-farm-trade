"""IoT: sensor registration (device key shown once), authenticated device ingestion, readings, health.

Flow: Sensor → Gateway/Device → POST /iot/ingest (X-Device-Key) → PostgreSQL → environment records / alerts."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, Header, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert

from app.api.deps import DB, FarmAccess, get_shed_in_farm
from app.api.v1.farms import farm_access
from app.core.config import settings
from app.core.errors import DomainError, NotFound, Unauthorized
from app.core.permissions import CAP_MANAGE
from app.core.ratelimit import limiter
from app.core.security import hash_token, new_opaque_token, utcnow
from app.models import Batch, DeviceStatusEvent, EnvironmentRecord, Sensor, SensorReading, WaterRecord
from app.models.platform import SENSOR_METRICS, SENSOR_TYPES
from app.services import audit

router = APIRouter(tags=["iot"])


class SensorIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    sensor_type: Literal[SENSOR_TYPES]  # type: ignore[valid-type]
    shed_id: int | None = None
    hardware_id: str | None = Field(default=None, max_length=120)
    reporting_interval_seconds: int | None = Field(default=None, gt=0, le=86400)


class SensorOut(BaseModel):
    id: int
    farm_id: int
    shed_id: int | None
    name: str
    sensor_type: str
    hardware_id: str | None
    status: str
    reporting_interval_seconds: int | None
    last_seen_at: datetime | None
    last_reading: dict | None
    battery_pct: str | None
    firmware_version: str | None
    connectivity: str  # online | offline | never_connected | disabled


def connectivity(s: Sensor, now: datetime | None = None) -> str:
    now = now or utcnow()
    if s.status == "disabled":
        return "disabled"
    if s.last_seen_at is None:
        return "never_connected"
    window = timedelta(seconds=3 * s.reporting_interval_seconds) if s.reporting_interval_seconds else timedelta(
        minutes=settings.SENSOR_OFFLINE_MINUTES)
    return "online" if now - s.last_seen_at <= window else "offline"


def _out(s: Sensor) -> SensorOut:
    return SensorOut(id=s.id, farm_id=s.farm_id, shed_id=s.shed_id, name=s.name, sensor_type=s.sensor_type,
                     hardware_id=s.hardware_id, status=s.status, reporting_interval_seconds=s.reporting_interval_seconds,
                     last_seen_at=s.last_seen_at, last_reading=s.last_reading,
                     battery_pct=str(s.battery_pct) if s.battery_pct is not None else None,
                     firmware_version=s.firmware_version, connectivity=connectivity(s))


@router.get("/farms/{farm_id}/sensors", response_model=list[SensorOut])
def list_sensors(db: DB, access: FarmAccess = Depends(farm_access)):
    return [_out(s) for s in db.scalars(select(Sensor).where(Sensor.farm_id == access.farm.id).order_by(Sensor.name))]


class SensorCreated(SensorOut):
    device_key: str  # returned once; store it on the device


@router.post("/farms/{farm_id}/sensors", response_model=SensorCreated, status_code=201)
def register_sensor(body: SensorIn, db: DB, access: FarmAccess = Depends(farm_access)):
    access.require(CAP_MANAGE)
    if body.shed_id:
        get_shed_in_farm(db, access, body.shed_id)
    key = "dk_" + new_opaque_token()
    s = Sensor(farm_id=access.farm.id, device_key_hash=hash_token(key), created_by_id=access.user.id,
               **body.model_dump())
    db.add(s)
    db.flush()
    db.add(DeviceStatusEvent(sensor_id=s.id, status="registered"))
    audit.record(db, user_id=access.user.id, action="sensor.register", entity_type="sensor", entity_id=s.id,
                 farm_id=access.farm.id)
    db.commit()
    return SensorCreated(**_out(s).model_dump(), device_key=key)


@router.post("/farms/{farm_id}/sensors/{sensor_id}/rotate-key", response_model=SensorCreated)
def rotate_key(sensor_id: int, db: DB, access: FarmAccess = Depends(farm_access)):
    access.require(CAP_MANAGE)
    s = db.get(Sensor, sensor_id)
    if not s or s.farm_id != access.farm.id:
        raise NotFound("Sensor not found")
    key = "dk_" + new_opaque_token()
    s.device_key_hash = hash_token(key)
    audit.record(db, user_id=access.user.id, action="sensor.rotate_key", entity_type="sensor", entity_id=s.id,
                 farm_id=access.farm.id)
    db.commit()
    return SensorCreated(**_out(s).model_dump(), device_key=key)


class SensorStatusIn(BaseModel):
    status: Literal["active", "disabled"]


@router.post("/farms/{farm_id}/sensors/{sensor_id}/status", response_model=SensorOut)
def sensor_status(sensor_id: int, body: SensorStatusIn, db: DB, access: FarmAccess = Depends(farm_access)):
    access.require(CAP_MANAGE)
    s = db.get(Sensor, sensor_id)
    if not s or s.farm_id != access.farm.id:
        raise NotFound("Sensor not found")
    s.status = body.status
    db.add(DeviceStatusEvent(sensor_id=s.id, status="disabled" if body.status == "disabled" else "registered"))
    db.commit()
    return _out(s)


@router.get("/farms/{farm_id}/sensors/{sensor_id}/readings")
def readings(sensor_id: int, db: DB, access: FarmAccess = Depends(farm_access), hours: int = Query(24, ge=1, le=720),
             metric: str | None = None, limit: int = Query(1000, le=5000)):
    s = db.get(Sensor, sensor_id)
    if not s or s.farm_id != access.farm.id:
        raise NotFound("Sensor not found")
    since = utcnow() - timedelta(hours=hours)
    stmt = select(SensorReading).where(SensorReading.sensor_id == s.id, SensorReading.measured_at >= since)
    if metric:
        stmt = stmt.where(SensorReading.metric == metric)
    rows = db.scalars(stmt.order_by(SensorReading.measured_at).limit(limit)).all()
    # Missing-data detection: gaps larger than 3x the reporting interval
    gaps = []
    if s.reporting_interval_seconds and rows:
        limit_gap = timedelta(seconds=3 * s.reporting_interval_seconds)
        for prev, cur in zip(rows, rows[1:]):
            if cur.measured_at - prev.measured_at > limit_gap:
                gaps.append({"from": prev.measured_at.isoformat(), "to": cur.measured_at.isoformat()})
    events = db.scalars(select(DeviceStatusEvent).where(DeviceStatusEvent.sensor_id == s.id)
                        .order_by(DeviceStatusEvent.id.desc()).limit(20)).all()
    return {"sensor": _out(s).model_dump(mode="json"), "data_category": "observed",
            "readings": [{"metric": r.metric, "value": str(r.value), "measured_at": r.measured_at.isoformat()}
                         for r in rows],
            "gaps": gaps, "status_history": [{"status": e.status, "detail": e.detail, "at": e.created_at.isoformat()}
                                             for e in events]}


# ------------------------------------------------------------------ device ingestion


class ReadingIn(BaseModel):
    metric: Literal[SENSOR_METRICS]  # type: ignore[valid-type]
    value: Decimal
    measured_at: datetime


class IngestIn(BaseModel):
    readings: list[ReadingIn] = Field(min_length=1, max_length=500)
    battery_pct: Decimal | None = Field(default=None, ge=0, le=100)
    firmware_version: str | None = Field(default=None, max_length=40)
    status: Literal["ok", "error"] = "ok"
    error_detail: str | None = Field(default=None, max_length=500)


PLAUSIBLE = {"temperature_c": (-30, 70), "humidity_pct": (0, 100), "water_level_pct": (0, 100),
             "feed_level_pct": (0, 100), "ammonia_ppm": (0, 1000), "co2_ppm": (0, 50000), "water_litres": (0, 10**7),
             "power_on": (0, 1), "equipment_on": (0, 1)}


@router.post("/iot/ingest")
def ingest(body: IngestIn, db: DB, x_device_key: str = Header(..., alias="X-Device-Key")):
    """Device-authenticated ingestion. Duplicate readings (same sensor/metric/timestamp) are ignored."""
    s = db.scalar(select(Sensor).where(Sensor.device_key_hash == hash_token(x_device_key)))
    if not s or s.status != "active":
        raise Unauthorized("Unknown or disabled device")
    if not limiter.hit(f"ingest:{s.id}", 120):
        raise DomainError("Device is sending too fast", "rate_limited", 429)
    now = utcnow()
    accepted, rejected = 0, []
    rows = []
    for r in body.readings:
        ts = r.measured_at if r.measured_at.tzinfo else r.measured_at.replace(tzinfo=timezone.utc)
        lo, hi = PLAUSIBLE[r.metric]
        if not lo <= r.value <= hi:
            rejected.append({"metric": r.metric, "reason": "implausible value"})
            continue
        if ts > now + timedelta(minutes=5):
            rejected.append({"metric": r.metric, "reason": "timestamp in the future"})
            continue
        rows.append({"sensor_id": s.id, "metric": r.metric, "value": r.value, "measured_at": ts})
    if rows:
        res = db.execute(insert(SensorReading).values(rows).on_conflict_do_nothing(
            constraint="uq_reading_dedup").returning(SensorReading.id))
        accepted = len(res.all())
    was_offline = s.last_seen_at is None or (now - s.last_seen_at) > timedelta(minutes=settings.SENSOR_OFFLINE_MINUTES)
    s.last_seen_at = now
    if body.battery_pct is not None:
        s.battery_pct = body.battery_pct
        if body.battery_pct < 15:
            db.add(DeviceStatusEvent(sensor_id=s.id, status="battery_low", detail=f"{body.battery_pct}%"))
    if body.firmware_version:
        s.firmware_version = body.firmware_version
    if body.status == "error":
        db.add(DeviceStatusEvent(sensor_id=s.id, status="error", detail=body.error_detail))
    elif was_offline:
        db.add(DeviceStatusEvent(sensor_id=s.id, status="online"))
    if rows:
        latest = max(rows, key=lambda r: r["measured_at"])
        s.last_reading = {r["metric"]: str(r["value"]) for r in rows if r["measured_at"] == latest["measured_at"]}
        s.last_reading["measured_at"] = latest["measured_at"].isoformat()
        _project_to_records(db, s, rows)
    from app.services.alerts import resolve_alert
    resolve_alert(db, f"sensor_offline:{s.id}")
    db.commit()
    return {"accepted": accepted, "duplicates": len(rows) - accepted, "rejected": rejected}


def _project_to_records(db, s: Sensor, rows: list[dict]) -> None:
    """Latest environment reading becomes an EnvironmentRecord (source=sensor) so dashboards/alerts use it."""
    if not s.shed_id:
        return
    env = [r for r in rows if r["metric"] in ("temperature_c", "humidity_pct", "ammonia_ppm", "co2_ppm")]
    if env:
        ts = max(r["measured_at"] for r in env)
        vals = {r["metric"]: r["value"] for r in env if r["measured_at"] == ts}
        batch = db.scalar(select(Batch).where(Batch.shed_id == s.shed_id, Batch.status == "active"))
        ref = f"sensor:{s.id}:{int(ts.timestamp())}"
        if not db.scalar(select(EnvironmentRecord.id).where(EnvironmentRecord.client_ref == ref)):
            db.add(EnvironmentRecord(farm_id=s.farm_id, shed_id=s.shed_id, batch_id=batch.id if batch else None,
                                     record_date=ts.astimezone().date(), measured_at=ts, source="sensor",
                                     sensor_id=s.id, client_ref=ref, **vals))
            db.flush()
            if batch:
                from app.services.alerts import evaluate_batch
                evaluate_batch(db, batch)


@router.get("/farms/{farm_id}/iot/health")
def iot_health(db: DB, access: FarmAccess = Depends(farm_access)):
    sensors = db.scalars(select(Sensor).where(Sensor.farm_id == access.farm.id)).all()
    counts: dict[str, int] = {}
    for s in sensors:
        c = connectivity(s)
        counts[c] = counts.get(c, 0) + 1
    last_day = db.scalar(select(func.count(SensorReading.id)).join(Sensor).where(
        Sensor.farm_id == access.farm.id, SensorReading.measured_at >= utcnow() - timedelta(days=1))) or 0
    return {"total": len(sensors), "by_connectivity": counts, "readings_24h": last_day}
