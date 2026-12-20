"""Farms, farm settings, members, sheds, equipment and batches."""
from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import (
    DB, CurrentUser, FarmAccess, accessible_farm_ids, client_ip, get_batch_in_farm, get_shed_in_farm, hide_money,
    require_permission, resolve_farm_access,
)
from app.api.v1.auth import find_user_by_identifier, grant_role
from app.core.errors import Conflict, DomainError, NotFound
from app.core.permissions import CAP_MANAGE, CAP_OWNER, CAP_READ, MEMBER_MANAGER, MEMBER_VET, MEMBER_WORKER
from app.models import (
    Batch, Company, CompanyRelationship, Contract, Equipment, Farm, FarmMember, FarmMemberShed, FarmSettings, Shed,
    Supplier, User,
)
from app.models.farm import EQUIPMENT_STATUSES, FARM_TYPES, POULTRY_TYPES
from app.schemas.common import ORM, Dec, OptDec
from app.services import audit
from app.services.batch_setup import (ensure_preset_companies, find_or_create_company, link_company, normalize_breed,
                                      suggest_batch_code)
from app.services.metrics import batch_stats, daily_series
from app.services.profit import batch_profit, batch_projection, batch_totals, scenario

router = APIRouter(tags=["farms"])


def farm_access(farm_id: int, user: CurrentUser, db: DB) -> FarmAccess:
    return resolve_farm_access(db, user, farm_id).require(CAP_READ)


# ------------------------------------------------------------------ farms


class FarmIn(BaseModel):
    name: str = Field(min_length=2, max_length=150)
    poultry_type: Literal[POULTRY_TYPES]  # type: ignore[valid-type]
    farm_type: Literal[FARM_TYPES]  # type: ignore[valid-type]
    address: str | None = None
    village: str | None = Field(default=None, max_length=120)
    district: str | None = Field(default=None, max_length=120)
    state: str | None = Field(default=None, max_length=120)
    pincode: str | None = Field(default=None, pattern=r"^[0-9]{4,10}$")
    latitude: Decimal | None = Field(default=None, ge=-90, le=90)
    longitude: Decimal | None = Field(default=None, ge=-180, le=180)
    contact_name: str | None = Field(default=None, max_length=150)
    contact_phone: str | None = Field(default=None, pattern=r"^\+?[0-9]{10,15}$")
    capacity_birds: int | None = Field(default=None, ge=0)
    area_sq_m: Decimal | None = Field(default=None, ge=0)
    operating_notes: str | None = None


class FarmUpdate(FarmIn):
    name: str | None = Field(default=None, min_length=2, max_length=150)  # type: ignore[assignment]
    poultry_type: Literal[POULTRY_TYPES] | None = None  # type: ignore[valid-type,assignment]
    farm_type: Literal[FARM_TYPES] | None = None  # type: ignore[valid-type,assignment]
    version: int


class FarmOut(ORM):
    id: int
    owner_id: int
    name: str
    poultry_type: str
    farm_type: str
    status: str
    address: str | None
    village: str | None
    district: str | None
    state: str | None
    pincode: str | None
    latitude: OptDec
    longitude: OptDec
    contact_name: str | None
    contact_phone: str | None
    capacity_birds: int | None
    area_sq_m: OptDec
    operating_notes: str | None
    version: int
    created_at: datetime
    my_role: str | None = None
    shed_count: int = 0
    active_batches: int = 0
    can_view_finance: bool = False


def _farm_out(db: Session, farm: Farm, access: FarmAccess | None = None) -> FarmOut:
    o = FarmOut.model_validate(farm)
    o.shed_count = db.scalar(select(func.count(Shed.id)).where(Shed.farm_id == farm.id, Shed.status != "archived")) or 0
    o.active_batches = db.scalar(
        select(func.count(Batch.id)).where(Batch.farm_id == farm.id, Batch.status == "active")) or 0
    if access:
        o.my_role = access.role
        o.can_view_finance = access.can("finance")
    return o


@router.get("/farms", response_model=list[FarmOut])
def list_farms(user: CurrentUser, db: DB, include_archived: bool = False):
    ids = accessible_farm_ids(db, user)
    stmt = select(Farm).where(Farm.id.in_(ids))
    if include_archived:
        member_ids = select(FarmMember.farm_id).where(FarmMember.user_id == user.id)
        stmt = select(Farm).where(Farm.id.in_(member_ids))
    farms = db.scalars(stmt.order_by(Farm.name)).all()
    return [_farm_out(db, f, resolve_farm_access(db, user, f.id)) for f in farms]


@router.post("/farms", response_model=FarmOut, status_code=201)
def create_farm(body: FarmIn, request: Request, db: DB, user: User = Depends(require_permission("farm.create"))):
    farm = Farm(owner_id=user.id, **body.model_dump())
    db.add(farm)
    db.flush()
    db.add(FarmMember(farm_id=farm.id, user_id=user.id, role="owner", can_view_finance=True))
    db.add(FarmSettings(farm_id=farm.id))
    audit.record(db, user_id=user.id, action="farm.create", entity_type="farm", entity_id=farm.id, farm_id=farm.id,
                 after=audit.snapshot(farm), ip=client_ip(request))
    db.commit()
    return _farm_out(db, farm, resolve_farm_access(db, user, farm.id))


@router.get("/farms/{farm_id}", response_model=FarmOut)
def get_farm(db: DB, access: FarmAccess = Depends(farm_access)):
    return _farm_out(db, access.farm, access)


@router.patch("/farms/{farm_id}", response_model=FarmOut)
def update_farm(body: FarmUpdate, db: DB, access: FarmAccess = Depends(farm_access)):
    access.require(CAP_MANAGE)
    farm = access.farm
    if farm.version != body.version:
        raise Conflict("This farm was changed by someone else. Reload and try again.")
    before = audit.snapshot(farm)
    for k, v in body.model_dump(exclude_unset=True, exclude={"version"}).items():
        setattr(farm, k, v)
    db.flush()
    audit.record(db, user_id=access.user.id, action="farm.update", entity_type="farm", entity_id=farm.id,
                 farm_id=farm.id, before=before, after=audit.snapshot(farm))
    db.commit()
    return _farm_out(db, farm, access)


@router.post("/farms/{farm_id}/archive", response_model=FarmOut)
def archive_farm(db: DB, access: FarmAccess = Depends(farm_access)):
    access.require(CAP_OWNER)
    if db.scalar(select(func.count(Batch.id)).where(Batch.farm_id == access.farm.id, Batch.status == "active")):
        raise DomainError("Complete or close active batches before archiving the farm")
    access.farm.status = "archived"
    audit.record(db, user_id=access.user.id, action="farm.archive", entity_type="farm", entity_id=access.farm.id,
                 farm_id=access.farm.id)
    db.commit()
    return _farm_out(db, access.farm, access)


# ------------------------------------------------------------------ settings (alert thresholds)


class FarmSettingsIO(ORM):
    temp_min_c: OptDec = None
    temp_max_c: OptDec = None
    humidity_min_pct: OptDec = Field(default=None, ge=0, le=100)
    humidity_max_pct: OptDec = Field(default=None, ge=0, le=100)
    daily_mortality_pct_threshold: OptDec = Field(default=None, ge=0, le=100)
    feed_deviation_pct_threshold: OptDec = Field(default=None, ge=0, le=1000)
    water_deviation_pct_threshold: OptDec = Field(default=None, ge=0, le=1000)
    missing_record_hour: int = Field(default=18, ge=0, le=23)
    batch_ending_days: int = Field(default=3, ge=0, le=60)

    @model_validator(mode="after")
    def _ranges(self):
        if self.temp_min_c is not None and self.temp_max_c is not None and self.temp_min_c >= self.temp_max_c:
            raise ValueError("Minimum temperature must be below maximum")
        if (self.humidity_min_pct is not None and self.humidity_max_pct is not None
                and self.humidity_min_pct >= self.humidity_max_pct):
            raise ValueError("Minimum humidity must be below maximum")
        return self


def _settings(db: Session, farm_id: int) -> FarmSettings:
    s = db.get(FarmSettings, farm_id)
    if not s:
        s = FarmSettings(farm_id=farm_id)
        db.add(s)
        db.flush()
    return s


@router.get("/farms/{farm_id}/settings", response_model=FarmSettingsIO)
def get_settings(db: DB, access: FarmAccess = Depends(farm_access)):
    return _settings(db, access.farm.id)


@router.put("/farms/{farm_id}/settings", response_model=FarmSettingsIO)
def put_settings(body: FarmSettingsIO, db: DB, access: FarmAccess = Depends(farm_access)):
    access.require(CAP_MANAGE)
    s = _settings(db, access.farm.id)
    before = audit.snapshot(s)
    for k, v in body.model_dump().items():
        setattr(s, k, v)
    db.flush()
    audit.record(db, user_id=access.user.id, action="farm.settings", entity_type="farm_settings",
                 entity_id=access.farm.id, farm_id=access.farm.id, before=before, after=audit.snapshot(s))
    db.commit()
    return s


# ------------------------------------------------------------------ members


class MemberIn(BaseModel):
    identifier: str = Field(description="Email or phone of an existing Ovelo user")
    role: Literal["manager", "worker", "veterinarian"]
    can_view_finance: bool = False
    shed_ids: list[int] = []


class MemberUpdate(BaseModel):
    role: Literal["manager", "worker", "veterinarian"] | None = None
    can_view_finance: bool | None = None
    shed_ids: list[int] | None = None
    is_active: bool | None = None


class MemberOut(BaseModel):
    id: int
    user_id: int
    full_name: str
    email: str | None
    phone: str | None
    role: str
    can_view_finance: bool
    is_active: bool
    shed_ids: list[int]


GLOBAL_ROLE_FOR_MEMBER = {MEMBER_MANAGER: "farm_manager", MEMBER_WORKER: "worker", MEMBER_VET: "veterinarian"}


def _member_out(db: Session, m: FarmMember) -> MemberOut:
    u = db.get(User, m.user_id)
    return MemberOut(id=m.id, user_id=u.id, full_name=u.full_name, email=u.email, phone=u.phone, role=m.role,
                     can_view_finance=m.can_view_finance, is_active=m.is_active,
                     shed_ids=sorted(s.shed_id for s in m.shed_access))


def _validate_sheds(db: Session, farm_id: int, shed_ids: list[int]) -> None:
    if shed_ids:
        found = set(db.scalars(select(Shed.id).where(Shed.farm_id == farm_id, Shed.id.in_(shed_ids))))
        if found != set(shed_ids):
            raise DomainError("One or more sheds do not belong to this farm")


@router.get("/farms/{farm_id}/members", response_model=list[MemberOut])
def list_members(db: DB, access: FarmAccess = Depends(farm_access)):
    stmt = select(FarmMember).where(FarmMember.farm_id == access.farm.id)
    if access.role == "worker":  # workers see the people they report to and themselves, not other workers
        stmt = stmt.where((FarmMember.role.in_(("owner", "manager"))) | (FarmMember.user_id == access.user.id))
    rows = db.scalars(stmt.order_by(FarmMember.id)).all()
    return [_member_out(db, m) for m in rows]


@router.post("/farms/{farm_id}/members", response_model=MemberOut, status_code=201)
def add_member(body: MemberIn, db: DB, access: FarmAccess = Depends(farm_access)):
    access.require(CAP_OWNER if body.role == "manager" else CAP_MANAGE)
    target = find_user_by_identifier(db, body.identifier)
    if not target:
        raise NotFound("No Ovelo account found with that email or phone. Ask them to register first.")
    if db.scalar(select(FarmMember.id).where(FarmMember.farm_id == access.farm.id, FarmMember.user_id == target.id)):
        raise Conflict("This person is already a member of the farm")
    _validate_sheds(db, access.farm.id, body.shed_ids)
    m = FarmMember(farm_id=access.farm.id, user_id=target.id, role=body.role,
                   can_view_finance=body.can_view_finance and body.role == "manager",
                   shed_access=[FarmMemberShed(shed_id=s) for s in body.shed_ids])
    db.add(m)
    grant_role(db, target, GLOBAL_ROLE_FOR_MEMBER[body.role])
    db.flush()
    if body.role == "worker":
        from app.services.worker_profile import ensure_worker_profile
        ensure_worker_profile(db, access.farm.id, target, body.shed_ids)
    audit.record(db, user_id=access.user.id, action="farm.member_add", entity_type="farm_member", entity_id=m.id,
                 farm_id=access.farm.id, after={"user_id": target.id, "role": body.role})
    from app.services.notifications import notify
    notify(db, target.id, "farm", f"You were added to {access.farm.name}", f"Role: {body.role}",
           link=f"/farms/{access.farm.id}")
    db.commit()
    return _member_out(db, m)


@router.patch("/farms/{farm_id}/members/{member_id}", response_model=MemberOut)
def update_member(member_id: int, body: MemberUpdate, db: DB, access: FarmAccess = Depends(farm_access)):
    access.require(CAP_MANAGE)
    m = db.get(FarmMember, member_id)
    if not m or m.farm_id != access.farm.id:
        raise NotFound("Member not found")
    if m.role == "owner":
        raise DomainError("The owner's membership cannot be changed")
    if (body.role == "manager" or m.role == "manager" or body.can_view_finance is not None):
        access.require(CAP_OWNER)
    before = {"role": m.role, "can_view_finance": m.can_view_finance, "is_active": m.is_active}
    if body.role:
        m.role = body.role
        grant_role(db, db.get(User, m.user_id), GLOBAL_ROLE_FOR_MEMBER[body.role])
    if body.can_view_finance is not None:
        m.can_view_finance = body.can_view_finance and m.role == "manager"
    if body.is_active is not None:
        m.is_active = body.is_active
    if body.shed_ids is not None:
        _validate_sheds(db, access.farm.id, body.shed_ids)
        m.shed_access = [FarmMemberShed(shed_id=s) for s in body.shed_ids]
    db.flush()
    if m.role == "worker":
        from app.services.worker_profile import ensure_worker_profile
        ensure_worker_profile(db, access.farm.id, db.get(User, m.user_id),
                              body.shed_ids, active=m.is_active)
    audit.record(db, user_id=access.user.id, action="farm.member_update", entity_type="farm_member", entity_id=m.id,
                 farm_id=access.farm.id, before=before,
                 after={"role": m.role, "can_view_finance": m.can_view_finance, "is_active": m.is_active})
    db.commit()
    return _member_out(db, m)


# ------------------------------------------------------------------ sheds


class ShedIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    capacity_birds: int = Field(ge=0)
    length_m: Decimal | None = Field(default=None, ge=0)
    width_m: Decimal | None = Field(default=None, ge=0)
    housing_type: str | None = Field(default=None, max_length=40)
    notes: str | None = None


class ShedUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    capacity_birds: int | None = Field(default=None, ge=0)
    length_m: Decimal | None = Field(default=None, ge=0)
    width_m: Decimal | None = Field(default=None, ge=0)
    housing_type: str | None = None
    notes: str | None = None
    status: Literal["active", "inactive", "archived"] | None = None
    version: int


class ShedOut(ORM):
    id: int
    farm_id: int
    name: str
    capacity_birds: int
    length_m: OptDec
    width_m: OptDec
    housing_type: str | None
    status: str
    notes: str | None
    version: int
    current_batch: dict | None = None


def _shed_out(db: Session, shed: Shed, stats_by_batch: dict | None = None, active: Batch | None = None) -> ShedOut:
    o = ShedOut.model_validate(shed)
    if active is None:
        active = db.scalar(select(Batch).where(Batch.shed_id == shed.id, Batch.status == "active"))
    if active:
        st = (stats_by_batch or batch_stats(db, [active])).get(active.id)
        o.current_batch = {"id": active.id, "code": active.code, "age_days": st.age_days if st else None,
                           "live_birds": st.live_birds if st else None,
                           "mortality_pct": str(st.mortality_pct) if st and st.mortality_pct is not None else None}
    return o


@router.get("/farms/{farm_id}/sheds", response_model=list[ShedOut])
def list_sheds(db: DB, access: FarmAccess = Depends(farm_access), include_archived: bool = False):
    stmt = select(Shed).where(Shed.farm_id == access.farm.id)
    if not include_archived:
        stmt = stmt.where(Shed.status != "archived")
    if access.shed_ids is not None:
        stmt = stmt.where(Shed.id.in_(access.shed_ids))
    sheds = db.scalars(stmt.order_by(Shed.name)).all()
    actives = {b.shed_id: b for b in db.scalars(select(Batch).where(Batch.shed_id.in_([s.id for s in sheds]),
                                                                    Batch.status == "active"))}
    stats = batch_stats(db, list(actives.values()))
    return [_shed_out(db, s, stats, actives.get(s.id)) for s in sheds]


@router.post("/farms/{farm_id}/sheds", response_model=ShedOut, status_code=201)
def create_shed(body: ShedIn, db: DB, access: FarmAccess = Depends(farm_access)):
    access.require(CAP_MANAGE)
    if db.scalar(select(Shed.id).where(Shed.farm_id == access.farm.id, func.lower(Shed.name) == body.name.lower())):
        raise Conflict("A shed with this name already exists on the farm")
    shed = Shed(farm_id=access.farm.id, **body.model_dump())
    db.add(shed)
    db.flush()
    audit.record(db, user_id=access.user.id, action="shed.create", entity_type="shed", entity_id=shed.id,
                 farm_id=access.farm.id, after=audit.snapshot(shed))
    db.commit()
    return _shed_out(db, shed)


@router.get("/farms/{farm_id}/sheds/{shed_id}", response_model=ShedOut)
def get_shed(shed_id: int, db: DB, access: FarmAccess = Depends(farm_access)):
    return _shed_out(db, get_shed_in_farm(db, access, shed_id))


@router.patch("/farms/{farm_id}/sheds/{shed_id}", response_model=ShedOut)
def update_shed(shed_id: int, body: ShedUpdate, db: DB, access: FarmAccess = Depends(farm_access)):
    access.require(CAP_MANAGE)
    shed = get_shed_in_farm(db, access, shed_id)
    if shed.version != body.version:
        raise Conflict("This shed was changed by someone else. Reload and try again.")
    if body.status in ("archived", "inactive") and db.scalar(
            select(Batch.id).where(Batch.shed_id == shed.id, Batch.status == "active")):
        raise DomainError("This shed has an active batch. Complete it first.")
    before = audit.snapshot(shed)
    for k, v in body.model_dump(exclude_unset=True, exclude={"version"}).items():
        setattr(shed, k, v)
    db.flush()
    audit.record(db, user_id=access.user.id, action="shed.update", entity_type="shed", entity_id=shed.id,
                 farm_id=access.farm.id, before=before, after=audit.snapshot(shed))
    db.commit()
    return _shed_out(db, shed)


# ------------------------------------------------------------------ equipment


class EquipmentIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    category: str = Field(min_length=1, max_length=40)
    shed_id: int | None = None
    status: Literal[EQUIPMENT_STATUSES] = "working"  # type: ignore[valid-type]
    serial_number: str | None = None
    installed_on: date | None = None
    notes: str | None = None


class EquipmentOut(ORM):
    id: int
    farm_id: int
    shed_id: int | None
    name: str
    category: str
    status: str
    serial_number: str | None
    installed_on: date | None
    last_checked_at: datetime | None
    notes: str | None


@router.get("/farms/{farm_id}/equipment", response_model=list[EquipmentOut])
def list_equipment(db: DB, access: FarmAccess = Depends(farm_access), shed_id: int | None = None):
    stmt = select(Equipment).where(Equipment.farm_id == access.farm.id)
    if shed_id:
        stmt = stmt.where(Equipment.shed_id == shed_id)
    return db.scalars(stmt.order_by(Equipment.name)).all()


@router.post("/farms/{farm_id}/equipment", response_model=EquipmentOut, status_code=201)
def create_equipment(body: EquipmentIn, db: DB, access: FarmAccess = Depends(farm_access)):
    access.require(CAP_MANAGE)
    if body.shed_id:
        get_shed_in_farm(db, access, body.shed_id)
    e = Equipment(farm_id=access.farm.id, **body.model_dump())
    db.add(e)
    db.flush()
    audit.record(db, user_id=access.user.id, action="equipment.create", entity_type="equipment", entity_id=e.id,
                 farm_id=access.farm.id)
    db.commit()
    return e


class EquipmentStatusIn(BaseModel):
    status: Literal[EQUIPMENT_STATUSES]  # type: ignore[valid-type]
    note: str | None = None


@router.post("/farms/{farm_id}/equipment/{equipment_id}/status", response_model=EquipmentOut)
def set_equipment_status(equipment_id: int, body: EquipmentStatusIn, db: DB, access: FarmAccess = Depends(farm_access)):
    """One-tap [Working] / [Problem]. A problem automatically opens a maintenance issue."""
    from app.core.permissions import CAP_OPS
    from app.models import MaintenanceHistory, MaintenanceIssue
    from app.core.security import utcnow
    access.require(CAP_OPS)
    e = db.get(Equipment, equipment_id)
    if not e or e.farm_id != access.farm.id:
        raise NotFound("Equipment not found")
    access.check_shed(e.shed_id)
    prev = e.status
    e.status = body.status
    e.last_checked_at = utcnow()
    if body.status == "problem" and prev != "problem":
        issue = MaintenanceIssue(farm_id=e.farm_id, shed_id=e.shed_id, equipment_id=e.id,
                                 title=f"{e.name}: problem reported", description=body.note, priority="high",
                                 source="one_tap", created_by_id=access.user.id)
        db.add(issue)
        db.flush()
        db.add(MaintenanceHistory(issue_id=issue.id, to_status="open", note=body.note, actor_id=access.user.id))
    audit.record(db, user_id=access.user.id, action="equipment.status", entity_type="equipment", entity_id=e.id,
                 farm_id=access.farm.id, before={"status": prev}, after={"status": body.status})
    db.commit()
    return e


# ------------------------------------------------------------------ batches


class BatchIn(BaseModel):
    shed_id: int
    code: str = Field(min_length=1, max_length=40)
    # contract_type is the source of truth; batch_type is derived (integration -> company). Older clients may send
    # only batch_type, which still works.
    contract_type: Literal["integration", "own", "leased"] | None = None
    batch_type: Literal["company", "independent"] | None = None
    breed: str | None = Field(default=None, max_length=80)
    company_name: str | None = Field(default=None, max_length=150)  # "Other" company typed by the user
    growing_charge_per_kg: Decimal | None = Field(default=None, ge=0, le=1000)
    lease_rent_amount: Decimal | None = Field(default=None, ge=0)
    chicks_placed: int = Field(gt=0)
    placement_date: date
    expected_end_date: date | None = None
    status: Literal["planned", "active"] = "active"
    company_id: int | None = None
    contract_id: int | None = None
    company_supplies_chicks: bool = False
    company_supplies_feed: bool = False
    company_supplies_vet: bool = False
    chick_supplier_id: int | None = None
    feed_supplier_id: int | None = None
    chick_cost_per_bird: Decimal | None = Field(default=None, ge=0)
    expected_mortality_pct: Decimal | None = Field(default=None, ge=0, le=100)
    expected_final_weight_kg: Decimal | None = Field(default=None, ge=0, le=50)
    expected_sale_price_per_kg: Decimal | None = Field(default=None, ge=0)
    expected_feed_per_bird_g_day: Decimal | None = Field(default=None, ge=0, le=1000)
    expected_water_per_bird_ml_day: Decimal | None = Field(default=None, ge=0, le=5000)
    scenario_assumptions: dict | None = None
    notes: str | None = None

    @field_validator("code")
    @classmethod
    def _code(cls, v: str) -> str:
        v = " ".join(v.split())
        if not v:
            raise ValueError("Enter a batch code")
        return v

    @field_validator("breed")
    @classmethod
    def _breed(cls, v: str | None) -> str | None:
        return normalize_breed(v)

    @field_validator("company_name")
    @classmethod
    def _company_name(cls, v: str | None) -> str | None:
        v = " ".join(v.split()) if v else None
        if v is not None and len(v) < 2:
            raise ValueError("Company name is too short")
        return v

    @model_validator(mode="after")
    def _check(self):
        if self.contract_type is None and self.batch_type is None:
            raise ValueError("Choose a contract type")
        if self.contract_type is None:
            self.contract_type = "integration" if self.batch_type == "company" else "own"
        derived = "company" if self.contract_type == "integration" else "independent"
        if self.batch_type is not None and self.batch_type != derived:
            raise ValueError("Contract type and batch type do not match")
        self.batch_type = derived
        if self.batch_type == "company" and not (self.company_id or self.company_name):
            raise ValueError("Integration batches need a company")
        if self.batch_type == "independent":
            # Own / leased batches have no integrator terms.
            self.company_id = self.contract_id = self.company_name = self.growing_charge_per_kg = None
            self.company_supplies_chicks = self.company_supplies_feed = self.company_supplies_vet = False
        if self.contract_type != "leased":
            self.lease_rent_amount = None
        if self.expected_end_date and self.expected_end_date < self.placement_date:
            raise ValueError("Expected end date must be after placement")
        if self.placement_date > date.today() and self.status == "active":
            raise ValueError("An active batch cannot be placed in the future; use status 'planned'")
        return self


class BatchUpdate(BaseModel):
    breed: str | None = Field(default=None, max_length=80)
    growing_charge_per_kg: Decimal | None = Field(default=None, ge=0, le=1000)
    lease_rent_amount: Decimal | None = Field(default=None, ge=0)
    expected_end_date: date | None = None
    contract_id: int | None = None
    chick_cost_per_bird: Decimal | None = Field(default=None, ge=0)
    expected_mortality_pct: Decimal | None = Field(default=None, ge=0, le=100)
    expected_final_weight_kg: Decimal | None = Field(default=None, ge=0, le=50)
    expected_sale_price_per_kg: Decimal | None = Field(default=None, ge=0)
    expected_feed_per_bird_g_day: Decimal | None = Field(default=None, ge=0, le=1000)
    expected_water_per_bird_ml_day: Decimal | None = Field(default=None, ge=0, le=5000)
    scenario_assumptions: dict | None = None
    notes: str | None = None
    version: int


class BatchOut(ORM):
    id: int
    farm_id: int
    shed_id: int
    code: str
    batch_type: str
    status: str
    breed: str | None
    chicks_placed: int
    placement_date: date
    expected_end_date: date | None
    actual_end_date: date | None
    contract_type: str
    growing_charge_per_kg: OptDec
    lease_rent_amount: OptDec
    company_id: int | None
    contract_id: int | None
    company_supplies_chicks: bool
    company_supplies_feed: bool
    company_supplies_vet: bool
    chick_supplier_id: int | None
    feed_supplier_id: int | None
    chick_cost_per_bird: OptDec
    expected_mortality_pct: OptDec
    expected_final_weight_kg: OptDec
    expected_sale_price_per_kg: OptDec
    expected_feed_per_bird_g_day: OptDec
    expected_water_per_bird_ml_day: OptDec
    scenario_assumptions: dict | None
    notes: str | None
    version: int
    shed_name: str | None = None
    company_name: str | None = None
    stats: dict | None = None


def _jsonify(d: dict) -> dict:
    return {k: (str(v) if isinstance(v, Decimal) else v.isoformat() if isinstance(v, date) else v) for k, v in d.items()}


BATCH_MONEY_FIELDS = ("growing_charge_per_kg", "lease_rent_amount", "chick_cost_per_bird", "expected_sale_price_per_kg")


def _batch_out(b: Batch, stats=None, access: FarmAccess | None = None) -> BatchOut:
    o = BatchOut.model_validate(b)
    if access is not None:
        hide_money(access, o, *BATCH_MONEY_FIELDS)
    o.shed_name = b.shed.name if b.shed else None
    o.company_name = b.company.name if b.company else None
    if stats:
        o.stats = _jsonify(stats.as_dict())
    return o


class NextCodeOut(BaseModel):
    code: str


@router.get("/farms/{farm_id}/batches/next-code", response_model=NextCodeOut)
def next_batch_code(db: DB, access: FarmAccess = Depends(farm_access), on: date | None = None):
    """Suggested unique code for a new batch, e.g. SPF-2612-01. The user may edit it."""
    access.require(CAP_MANAGE)
    return NextCodeOut(code=suggest_batch_code(db, access.farm.id, access.farm.name, on or date.today()))


class CompanyOption(BaseModel):
    id: int
    name: str
    preset: bool
    linked: bool


@router.get("/farms/{farm_id}/company-options", response_model=list[CompanyOption])
def company_options(db: DB, access: FarmAccess = Depends(farm_access)):
    """Companies a batch can be placed with: the preset integrators plus companies already linked to this farm."""
    ensure_preset_companies(db)
    db.commit()
    linked_ids = set(db.scalars(select(CompanyRelationship.company_id).where(CompanyRelationship.farm_id == access.farm.id)).all())
    rows = db.scalars(select(Company).where((Company.is_preset) | (Company.id.in_(linked_ids or {0})))
                      .order_by(Company.is_preset.desc(), Company.name)).all()
    return [CompanyOption(id=c.id, name=c.name, preset=c.is_preset, linked=c.id in linked_ids) for c in rows]


@router.get("/farms/{farm_id}/batches", response_model=list[BatchOut])
def list_batches(db: DB, access: FarmAccess = Depends(farm_access), status: str | None = None,
                 shed_id: int | None = None, limit: int = Query(100, le=500), offset: int = 0):
    stmt = select(Batch).where(Batch.farm_id == access.farm.id)
    if status:
        stmt = stmt.where(Batch.status.in_(status.split(",")))
    if shed_id:
        stmt = stmt.where(Batch.shed_id == shed_id)
    if access.shed_ids is not None:
        stmt = stmt.where(Batch.shed_id.in_(access.shed_ids))
    batches = db.scalars(stmt.order_by(Batch.placement_date.desc()).limit(limit).offset(offset)).all()
    stats = batch_stats(db, list(batches))
    return [_batch_out(b, stats.get(b.id), access) for b in batches]


def _validate_batch_refs(db: Session, farm_id: int, body) -> None:
    if getattr(body, "company_id", None):
        if not db.get(Company, body.company_id):
            raise DomainError("Company not found")
        if not db.scalar(select(CompanyRelationship.id).where(CompanyRelationship.farm_id == farm_id,
                                                              CompanyRelationship.company_id == body.company_id)):
            raise DomainError("Link this company to the farm before creating a company batch")
    if getattr(body, "contract_id", None):
        c = db.get(Contract, body.contract_id)
        if not c or c.farm_id != farm_id or (getattr(body, "company_id", None) and c.company_id != body.company_id):
            raise DomainError("Contract does not belong to this farm/company")
    for attr in ("chick_supplier_id", "feed_supplier_id"):
        sid = getattr(body, attr, None)
        if sid:
            s = db.get(Supplier, sid)
            if not s or s.farm_id != farm_id:
                raise DomainError("Supplier not found on this farm")


@router.post("/farms/{farm_id}/batches", response_model=BatchOut, status_code=201)
def create_batch(body: BatchIn, db: DB, access: FarmAccess = Depends(farm_access)):
    access.require(CAP_MANAGE)
    shed = get_shed_in_farm(db, access, body.shed_id)
    if shed.status != "active":
        raise DomainError("Shed is not active")
    if body.chicks_placed > shed.capacity_birds > 0:
        raise DomainError(f"Chicks placed exceed shed capacity ({shed.capacity_birds})")
    if body.status == "active" and db.scalar(select(Batch.id).where(Batch.shed_id == shed.id, Batch.status == "active")):
        raise Conflict("This shed already has an active batch")
    if db.scalar(select(Batch.id).where(Batch.farm_id == access.farm.id, func.lower(Batch.code) == body.code.lower())):
        raise Conflict(f"Batch code {body.code} is already used on this farm", code="batch_code_taken")
    if body.batch_type == "company":
        ensure_preset_companies(db)
        if body.company_id is None and body.company_name:
            body.company_id = find_or_create_company(db, access.farm.id, body.company_name, access.user.id).id
        else:
            c = db.get(Company, body.company_id)
            if c is not None and c.is_preset:
                link_company(db, access.farm.id, c.id)  # picking a preset integrator links it to the farm
    _validate_batch_refs(db, access.farm.id, body)
    b = Batch(farm_id=access.farm.id, created_by_id=access.user.id, **body.model_dump(exclude={"company_name"}))
    db.add(b)
    db.flush()
    audit.record(db, user_id=access.user.id, action="batch.create", entity_type="batch", entity_id=b.id,
                 farm_id=access.farm.id, after=audit.snapshot(b))
    db.commit()
    db.refresh(b)
    return _batch_out(b, batch_stats(db, [b]).get(b.id), access)


@router.get("/farms/{farm_id}/batches/{batch_id}", response_model=BatchOut)
def get_batch(batch_id: int, db: DB, access: FarmAccess = Depends(farm_access)):
    b = get_batch_in_farm(db, access, batch_id)
    return _batch_out(b, batch_stats(db, [b]).get(b.id), access)


@router.patch("/farms/{farm_id}/batches/{batch_id}", response_model=BatchOut)
def update_batch(batch_id: int, body: BatchUpdate, db: DB, access: FarmAccess = Depends(farm_access)):
    access.require(CAP_MANAGE)
    b = get_batch_in_farm(db, access, batch_id)
    if b.version != body.version:
        raise Conflict("This batch was changed by someone else. Reload and try again.")
    if body.contract_id:
        class _R:  # reuse validation
            company_id = b.company_id
            contract_id = body.contract_id
        _validate_batch_refs(db, access.farm.id, _R)
    before = audit.snapshot(b)
    for k, v in body.model_dump(exclude_unset=True, exclude={"version"}).items():
        setattr(b, k, v)
    db.flush()
    audit.record(db, user_id=access.user.id, action="batch.update", entity_type="batch", entity_id=b.id,
                 farm_id=access.farm.id, before=before, after=audit.snapshot(b))
    db.commit()
    return _batch_out(b, batch_stats(db, [b]).get(b.id), access)


BATCH_TRANSITIONS = {"planned": {"active", "cancelled"}, "active": {"completed", "cancelled"},
                     "completed": {"closed"}, "closed": set(), "cancelled": set()}


class BatchStatusIn(BaseModel):
    status: Literal["active", "completed", "closed", "cancelled"]
    actual_end_date: date | None = None


@router.post("/farms/{farm_id}/batches/{batch_id}/status", response_model=BatchOut)
def change_batch_status(batch_id: int, body: BatchStatusIn, db: DB, access: FarmAccess = Depends(farm_access)):
    access.require(CAP_MANAGE)
    b = get_batch_in_farm(db, access, batch_id)
    if body.status not in BATCH_TRANSITIONS[b.status]:
        raise DomainError(f"Cannot change batch from {b.status} to {body.status}")
    if body.status == "active" and db.scalar(
            select(Batch.id).where(Batch.shed_id == b.shed_id, Batch.status == "active", Batch.id != b.id)):
        raise Conflict("This shed already has an active batch")
    prev = b.status
    b.status = body.status
    if body.status in ("completed", "cancelled"):
        end = body.actual_end_date or date.today()
        if end < b.placement_date:
            raise DomainError("End date cannot be before placement")
        b.actual_end_date = end
    audit.record(db, user_id=access.user.id, action="batch.status", entity_type="batch", entity_id=b.id,
                 farm_id=access.farm.id, before={"status": prev}, after={"status": b.status})
    db.commit()
    return _batch_out(b, batch_stats(db, [b]).get(b.id), access)


@router.get("/farms/{farm_id}/batches/{batch_id}/series")
def batch_series(batch_id: int, db: DB, access: FarmAccess = Depends(farm_access), days: int = Query(30, ge=1, le=120)):
    b = get_batch_in_farm(db, access, batch_id)
    end = b.actual_end_date or date.today()
    return {"batch_id": b.id, "data_category": "actual", **daily_series(db, b.id, days, end)}


@router.get("/farms/{farm_id}/batches/{batch_id}/financials")
def batch_financials(batch_id: int, db: DB, access: FarmAccess = Depends(farm_access)):
    access.require("finance")
    b = get_batch_in_farm(db, access, batch_id)
    actual = batch_profit(db, b)
    st = batch_stats(db, [b])[b.id]
    projection = batch_projection(b, st.live_birds, Decimal(actual["costs"])) if b.status == "active" else None
    return {"actual": actual, "estimated": projection}


class ScenarioIn(BaseModel):
    final_weight_kg: Decimal = Field(gt=0, le=50)
    sale_price_per_kg: Decimal = Field(gt=0)
    additional_mortality_pct: Decimal = Field(default=Decimal("0"), ge=0, le=100)
    remaining_costs: Decimal = Field(default=Decimal("0"), ge=0)


@router.post("/farms/{farm_id}/batches/{batch_id}/scenario")
def batch_scenario(batch_id: int, body: ScenarioIn, db: DB, access: FarmAccess = Depends(farm_access)):
    access.require("finance")
    b = get_batch_in_farm(db, access, batch_id)
    st = batch_stats(db, [b])[b.id]
    costs = batch_totals(db, [b.id])[b.id]["costs"]
    return scenario(b, st.live_birds, costs, **body.model_dump())
