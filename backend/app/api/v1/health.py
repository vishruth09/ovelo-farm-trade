"""Health observations (farm staff), veterinary records (veterinarians only) and medicine/vaccine records."""
from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.api.deps import DB, FarmAccess, get_batch_in_farm, get_shed_in_farm, hide_money
from app.api.v1.farms import farm_access
from app.core.errors import DomainError, Forbidden, NotFound
from app.core.permissions import CAP_HEALTH, CAP_OPS
from app.models import HealthRecord, MedicineRecord, VeterinaryRecord
from app.schemas.common import ORM, OptDec
from app.services import audit
from app.services.inventory import adjust_stock

router = APIRouter(tags=["health"])


def _check_refs(db, access: FarmAccess, shed_id: int | None, batch_id: int | None):
    if shed_id:
        get_shed_in_farm(db, access, shed_id)
    if batch_id:
        b = get_batch_in_farm(db, access, batch_id)
        if shed_id and b.shed_id != shed_id:
            raise DomainError("Batch is not in this shed")


class HealthIn(BaseModel):
    shed_id: int
    batch_id: int | None = None
    observed_on: date = Field(default_factory=date.today)
    symptoms: str | None = Field(default=None, max_length=2000)
    observations: str = Field(min_length=2, max_length=4000)
    affected_count: int | None = Field(default=None, ge=0)
    severity: Literal["low", "medium", "high", "critical"] = "medium"
    follow_up_date: date | None = None


class HealthOut(ORM):
    id: int
    farm_id: int
    shed_id: int
    batch_id: int | None
    observed_on: date
    symptoms: str | None
    observations: str
    affected_count: int | None
    severity: str
    status: str
    follow_up_date: date | None
    created_by_id: int | None
    created_at: datetime
    record_kind: str = "observation"  # field observation, not a diagnosis


@router.get("/farms/{farm_id}/health", response_model=list[HealthOut])
def list_health(db: DB, access: FarmAccess = Depends(farm_access), batch_id: int | None = None,
                status: str | None = None, limit: int = Query(100, le=500)):
    stmt = select(HealthRecord).where(HealthRecord.farm_id == access.farm.id)
    if batch_id:
        stmt = stmt.where(HealthRecord.batch_id == batch_id)
    if status:
        stmt = stmt.where(HealthRecord.status == status)
    if access.shed_ids is not None:
        stmt = stmt.where(HealthRecord.shed_id.in_(access.shed_ids))
    return db.scalars(stmt.order_by(HealthRecord.observed_on.desc(), HealthRecord.id.desc()).limit(limit)).all()


@router.post("/farms/{farm_id}/health", response_model=HealthOut, status_code=201)
def create_health(body: HealthIn, db: DB, access: FarmAccess = Depends(farm_access)):
    if not (access.can(CAP_OPS) or access.can(CAP_HEALTH)):
        raise Forbidden("Not allowed")
    _check_refs(db, access, body.shed_id, body.batch_id)
    h = HealthRecord(farm_id=access.farm.id, created_by_id=access.user.id, **body.model_dump())
    db.add(h)
    db.flush()
    audit.record(db, user_id=access.user.id, action="health.create", entity_type="health_record", entity_id=h.id,
                 farm_id=access.farm.id)
    db.commit()
    return h


class HealthStatusIn(BaseModel):
    status: Literal["open", "monitoring", "resolved"]


@router.post("/farms/{farm_id}/health/{record_id}/status", response_model=HealthOut)
def health_status(record_id: int, body: HealthStatusIn, db: DB, access: FarmAccess = Depends(farm_access)):
    if not (access.can(CAP_OPS) or access.can(CAP_HEALTH)):
        raise Forbidden("Not allowed")
    h = db.get(HealthRecord, record_id)
    if not h or h.farm_id != access.farm.id:
        raise NotFound("Record not found")
    prev, h.status = h.status, body.status
    audit.record(db, user_id=access.user.id, action="health.status", entity_type="health_record", entity_id=h.id,
                 farm_id=access.farm.id, before={"status": prev}, after={"status": h.status})
    db.commit()
    return h


class VetIn(BaseModel):
    shed_id: int | None = None
    batch_id: int | None = None
    health_record_id: int | None = None
    visit_date: date = Field(default_factory=date.today)
    findings: str = Field(min_length=2, max_length=8000)
    diagnosis: str | None = Field(default=None, max_length=4000)
    recommendations: str | None = Field(default=None, max_length=8000)
    follow_up_date: date | None = None


class VetOut(ORM):
    id: int
    farm_id: int
    shed_id: int | None
    batch_id: int | None
    health_record_id: int | None
    veterinarian_id: int
    visit_date: date
    findings: str
    diagnosis: str | None
    recommendations: str | None
    follow_up_date: date | None
    follow_up_done: bool
    created_at: datetime
    record_kind: str = "professional"


@router.get("/farms/{farm_id}/veterinary", response_model=list[VetOut])
def list_vet(db: DB, access: FarmAccess = Depends(farm_access), batch_id: int | None = None,
             limit: int = Query(100, le=500)):
    stmt = select(VeterinaryRecord).where(VeterinaryRecord.farm_id == access.farm.id)
    if batch_id:
        stmt = stmt.where(VeterinaryRecord.batch_id == batch_id)
    return db.scalars(stmt.order_by(VeterinaryRecord.visit_date.desc()).limit(limit)).all()


@router.post("/farms/{farm_id}/veterinary", response_model=VetOut, status_code=201)
def create_vet(body: VetIn, db: DB, access: FarmAccess = Depends(farm_access)):
    """Only veterinarians (farm member role 'veterinarian' with the platform veterinarian role) may author these."""
    is_vet = access.role == "veterinarian" and "veterinarian" in access.user.role_codes
    if not (is_vet or access.role == "admin"):
        raise Forbidden("Only the farm's veterinarian can create veterinary records")
    _check_refs(db, access, body.shed_id, body.batch_id)
    if body.health_record_id:
        h = db.get(HealthRecord, body.health_record_id)
        if not h or h.farm_id != access.farm.id:
            raise DomainError("Health record not found on this farm")
    v = VeterinaryRecord(farm_id=access.farm.id, veterinarian_id=access.user.id, created_by_id=access.user.id,
                         **body.model_dump())
    db.add(v)
    db.flush()
    audit.record(db, user_id=access.user.id, action="veterinary.create", entity_type="veterinary_record",
                 entity_id=v.id, farm_id=access.farm.id)
    db.commit()
    return v


@router.post("/farms/{farm_id}/veterinary/{record_id}/follow-up-done", response_model=VetOut)
def vet_follow_up_done(record_id: int, db: DB, access: FarmAccess = Depends(farm_access)):
    access.require(CAP_HEALTH)
    v = db.get(VeterinaryRecord, record_id)
    if not v or v.farm_id != access.farm.id:
        raise NotFound("Record not found")
    v.follow_up_done = True
    from app.services.alerts import resolve_alert
    resolve_alert(db, f"vet_followup:{v.id}")
    audit.record(db, user_id=access.user.id, action="veterinary.follow_up_done", entity_type="veterinary_record",
                 entity_id=v.id, farm_id=access.farm.id)
    db.commit()
    return v


class MedicineIn(BaseModel):
    shed_id: int
    batch_id: int | None = None
    veterinary_record_id: int | None = None
    inventory_item_id: int | None = None
    kind: Literal["medicine", "vaccine", "supplement", "disinfectant"] = "medicine"
    name: str = Field(min_length=1, max_length=150)
    dosage: str | None = Field(default=None, max_length=120)
    route: str | None = Field(default=None, max_length=40)
    administered_on: date = Field(default_factory=date.today)
    quantity: Decimal | None = Field(default=None, gt=0)
    unit: str | None = Field(default=None, max_length=20)
    withdrawal_days: int | None = Field(default=None, ge=0, le=365)
    cost: Decimal | None = Field(default=None, ge=0)
    notes: str | None = None


class MedicineOut(ORM):
    id: int
    farm_id: int
    shed_id: int
    batch_id: int | None
    veterinary_record_id: int | None
    kind: str
    name: str
    dosage: str | None
    route: str | None
    administered_on: date
    quantity: OptDec
    unit: str | None
    withdrawal_days: int | None
    cost: OptDec
    notes: str | None
    created_at: datetime


@router.get("/farms/{farm_id}/medicine", response_model=list[MedicineOut])
def list_medicine(db: DB, access: FarmAccess = Depends(farm_access), batch_id: int | None = None,
                  limit: int = Query(100, le=500)):
    stmt = select(MedicineRecord).where(MedicineRecord.farm_id == access.farm.id)
    if batch_id:
        stmt = stmt.where(MedicineRecord.batch_id == batch_id)
    rows = db.scalars(stmt.order_by(MedicineRecord.administered_on.desc()).limit(limit)).all()
    return [hide_money(access, MedicineOut.model_validate(m), "cost") for m in rows]


@router.post("/farms/{farm_id}/medicine", response_model=MedicineOut, status_code=201)
def create_medicine(body: MedicineIn, db: DB, access: FarmAccess = Depends(farm_access)):
    if not (access.can(CAP_OPS) or access.can(CAP_HEALTH)):
        raise Forbidden("Not allowed")
    _check_refs(db, access, body.shed_id, body.batch_id)
    m = MedicineRecord(farm_id=access.farm.id, created_by_id=access.user.id, **body.model_dump())
    db.add(m)
    db.flush()
    if body.inventory_item_id and body.quantity:
        adjust_stock(db, item_id=body.inventory_item_id, farm_id=access.farm.id, delta=-body.quantity,
                     txn_type="consumption", user_id=access.user.id, batch_id=body.batch_id, shed_id=body.shed_id,
                     reference=f"medicine_record:{m.id}")
    audit.record(db, user_id=access.user.id, action="medicine.create", entity_type="medicine_record", entity_id=m.id,
                 farm_id=access.farm.id)
    db.commit()
    return hide_money(access, MedicineOut.model_validate(m), "cost")
