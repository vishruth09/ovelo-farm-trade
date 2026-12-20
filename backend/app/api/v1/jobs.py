"""Farm jobs marketplace.

Workers: profile, browse openings, apply, withdraw, answer invites.
Owners/managers (CAP_MANAGE on the farm): openings, applicants, shortlist / accept / reject, worker search, invites.

Rules enforced here, not in the UI:
- A worker only ever sees an opening's public card (farm name, place, pay, housing/food, owner's name) — never the
  farm's sheds, batches, money or alerts. Those unlock through FarmMember after the owner says yes.
- Accepting (an application or an invite) creates the worker FarmMember with the opening's sheds, the Worker profile
  and lowers positions_open — all in one transaction, with the opening row locked.
- One active worker membership per person unless settings.JOB_ALLOW_MULTIPLE_FARMS.
- A worker's phone/email reach the owner only after the owner shortlists or accepts them.
"""
from datetime import date, timedelta
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Query, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import DB, CurrentUser, FarmAccess, resolve_farm_access
from app.core.config import settings
from app.core.errors import Conflict, DomainError, Forbidden, NotFound
from app.core.permissions import CAP_MANAGE
from app.core.security import utcnow
from app.models import Farm, FarmMember, FarmMemberShed, JobApplication, JobInvite, JobOpening, Shed, User, WorkerProfile
from app.models.jobs import JOB_FARM_TYPES, JOB_SKILLS
from app.services import audit
from app.services.notifications import notify

router = APIRouter(tags=["jobs"])

PayPeriod = Literal["day", "week", "month"]
FarmType = Literal[JOB_FARM_TYPES]  # type: ignore[valid-type]
Skill = Literal[JOB_SKILLS]  # type: ignore[valid-type]
POULTRY_TO_JOB_TYPE = {"broiler": "broiler", "layer": "layer", "breeder": "breeder", "country_chicken": "country_chicken",
                       "mixed": "mixed"}
CONTACT_VISIBLE = ("shortlisted", "accepted")


# ------------------------------------------------------------------ shared helpers


def _is_worker_account(user: User) -> bool:
    return "worker" in user.role_codes


def _require_worker_account(user: User) -> None:
    if not _is_worker_account(user):
        raise Forbidden("Only farm worker accounts can apply for farm jobs")


def _hiring_access(db: Session, user: User, farm_id: int) -> FarmAccess:
    """Owners, and managers (who manage the farm), hire for their own farm only."""
    access = resolve_farm_access(db, user, farm_id)
    if access.role not in ("owner", "manager", "admin"):
        raise Forbidden("Only the farm owner or a manager can hire for this farm")
    return access.require(CAP_MANAGE)


def _notify(db: Session, user_ids, title: str, body: str | None, link: str, dedup_key: str | None = None) -> None:
    """In-app always; extra channels (SMS/WhatsApp) when settings.JOB_NOTIFY_CHANNELS names configured providers.
    TODO(sms-whatsapp): set JOB_NOTIFY_CHANNELS="sms,whatsapp" once a provider is configured in
    app/services/notifications.py — nothing here changes."""
    channels = tuple(c.strip() for c in settings.JOB_NOTIFY_CHANNELS.split(",") if c.strip())
    for uid in {u for u in user_ids if u}:
        notify(db, uid, "jobs", title, body, link=link, channels=channels,
               dedup_key=f"{dedup_key}:{uid}" if dedup_key else None)


def _farm_managers(db: Session, farm: Farm) -> list[int]:
    ids = set(db.scalars(select(FarmMember.user_id).where(FarmMember.farm_id == farm.id, FarmMember.is_active,
                                                          FarmMember.role.in_(("owner", "manager")))))
    ids.add(farm.owner_id)
    return list(ids)


def check_worker_farm_limit(db: Session, user_id: int, farm_id: int) -> None:
    """One active worker membership per person unless part-time is switched on."""
    if settings.JOB_ALLOW_MULTIPLE_FARMS:
        return
    other = db.scalar(select(Farm.name).join(FarmMember, FarmMember.farm_id == Farm.id)
                      .where(FarmMember.user_id == user_id, FarmMember.is_active, FarmMember.role == "worker",
                             FarmMember.farm_id != farm_id).limit(1))
    if other:
        raise Conflict("This worker already works on another farm")


def _is_member(db: Session, user_id: int, farm_id: int) -> bool:
    return bool(db.scalar(select(FarmMember.id).where(FarmMember.farm_id == farm_id, FarmMember.user_id == user_id,
                                                      FarmMember.is_active)))


def hire(db: Session, opening_id: int, worker: User, actor_id: int) -> FarmMember:
    """Join the worker to the opening's farm. Caller commits. Locks the opening so two acceptances can't both take
    the last position."""
    from app.api.v1.auth import grant_role
    from app.services.worker_profile import ensure_worker_profile

    opening = db.scalar(select(JobOpening).where(JobOpening.id == opening_id).with_for_update())
    if opening is None:
        raise NotFound("Job not found")
    if opening.status not in ("open", "paused") or opening.positions_open < 1:
        raise Conflict("This job has no open positions left")
    farm = db.get(Farm, opening.farm_id)
    member = db.scalar(select(FarmMember).where(FarmMember.farm_id == farm.id, FarmMember.user_id == worker.id))
    if member and member.is_active:
        raise Conflict("This person is already a member of the farm")
    check_worker_farm_limit(db, worker.id, farm.id)
    sheds = list(opening.shed_ids or [])
    if member:  # a former member coming back
        member.role, member.is_active, member.can_view_finance = "worker", True, False
        member.shed_access = [FarmMemberShed(shed_id=s) for s in sheds]
    else:
        member = FarmMember(farm_id=farm.id, user_id=worker.id, role="worker",
                            shed_access=[FarmMemberShed(shed_id=s) for s in sheds])
        db.add(member)
    grant_role(db, worker, "worker")
    db.flush()
    ensure_worker_profile(db, farm.id, worker, sheds)
    opening.positions_open -= 1
    if opening.positions_open == 0:
        opening.status = "filled"
    audit.record(db, user_id=actor_id, action="jobs.hire", entity_type="farm_member", entity_id=member.id,
                 farm_id=farm.id, after={"user_id": worker.id, "opening_id": opening.id, "shed_ids": sheds})
    _notify(db, [worker.id], f"You joined {farm.name}", f"Job: {opening.title}. Your tasks are now on your Today screen.",
            link="/", dedup_key=f"job-hired:{opening.id}")
    return member


# ------------------------------------------------------------------ public opening card (what workers see)


class JobCard(BaseModel):
    id: int
    title: str
    role: str
    farm_name: str
    owner_name: str | None
    district: str | None
    village: str | None
    state: str | None
    farm_type: str
    pay_amount: str | None
    pay_period: str
    housing_provided: bool
    food_provided: bool
    start_date: date | None
    positions_open: int
    status: str
    description: str | None = None
    created_at: str
    my_application: dict | None = None
    my_invite: dict | None = None
    already_member: bool = False


def _cards(db: Session, user: User, openings: list[JobOpening], full: bool = False) -> list[JobCard]:
    farm_ids = {o.farm_id for o in openings}
    farms = {f.id: f for f in db.scalars(select(Farm).where(Farm.id.in_(farm_ids or {-1})))}
    owners = dict(db.execute(select(User.id, User.full_name).where(User.id.in_({f.owner_id for f in farms.values()} or {-1}))).all())
    ids = [o.id for o in openings] or [-1]
    apps = {a.opening_id: a for a in db.scalars(select(JobApplication).where(JobApplication.opening_id.in_(ids),
                                                                             JobApplication.worker_user_id == user.id))}
    invites = {i.opening_id: i for i in db.scalars(select(JobInvite).where(JobInvite.opening_id.in_(ids),
                                                                           JobInvite.worker_user_id == user.id)
                                                   .order_by(JobInvite.id))}
    mine = set(db.scalars(select(FarmMember.farm_id).where(FarmMember.user_id == user.id, FarmMember.is_active)))
    out = []
    for o in openings:
        f = farms[o.farm_id]
        a, i = apps.get(o.id), invites.get(o.id)
        out.append(JobCard(
            id=o.id, title=o.title, role=o.role, farm_name=f.name, owner_name=owners.get(f.owner_id),
            district=o.district, village=o.village, state=o.state, farm_type=o.farm_type,
            pay_amount=str(o.pay_amount) if o.pay_amount is not None else None, pay_period=o.pay_period,
            housing_provided=o.housing_provided, food_provided=o.food_provided, start_date=o.start_date,
            positions_open=o.positions_open, status=o.status, description=o.description if full else None,
            created_at=o.created_at.isoformat(),
            my_application={"id": a.id, "status": a.status} if a else None,
            my_invite={"id": i.id, "status": i.status} if i else None,
            already_member=o.farm_id in mine))
    return out


# ------------------------------------------------------------------ worker: profile


class ProfileIn(BaseModel):
    district: str | None = Field(default=None, max_length=120)
    village: str | None = Field(default=None, max_length=120)
    state: str | None = Field(default=None, max_length=120)
    experience_years: int | None = Field(default=None, ge=0, le=60)
    skills: list[Skill] = Field(default_factory=list, max_length=len(JOB_SKILLS))
    farm_types: list[FarmType] = Field(default_factory=list, max_length=len(JOB_FARM_TYPES))
    languages: list[str] = Field(default_factory=list, max_length=10)
    expected_pay: Decimal | None = Field(default=None, ge=0, le=10_000_000)
    expected_pay_period: PayPeriod = "month"
    available_from: date | None = None
    is_available: bool = True
    bio: str | None = Field(default=None, max_length=1000)
    voice_note_url: str | None = Field(default=None, max_length=500, pattern=r"^(/api/v1/documents/\d+/content|https://\S+)$")

    @field_validator("languages")
    @classmethod
    def _langs(cls, v: list[str]) -> list[str]:
        out = []
        for x in v:
            x = x.strip()
            if not x or len(x) > 30:
                raise ValueError("Each language must be 1-30 characters")
            if x.lower() not in (y.lower() for y in out):
                out.append(x)
        return out


def _profile_out(p: WorkerProfile | None, user: User, contact: bool) -> dict:
    base = {"user_id": user.id, "full_name": user.full_name, "exists": p is not None,
            "phone": user.phone if contact else None, "email": user.email if contact else None,
            "contact_visible": contact}
    if p is None:
        return {**base, "district": None, "village": None, "state": None, "experience_years": None, "skills": [],
                "farm_types": [], "languages": [], "expected_pay": None, "expected_pay_period": "month",
                "available_from": None, "is_available": True, "bio": None, "voice_note_url": None}
    return {**base, "district": p.district, "village": p.village, "state": p.state,
            "experience_years": p.experience_years, "skills": list(p.skills or []), "farm_types": list(p.farm_types or []),
            "languages": list(p.languages or []), "expected_pay": str(p.expected_pay) if p.expected_pay is not None else None,
            "expected_pay_period": p.expected_pay_period,
            "available_from": p.available_from.isoformat() if p.available_from else None,
            "is_available": p.is_available, "bio": p.bio, "voice_note_url": p.voice_note_url}


@router.get("/workers/me/profile")
def my_profile(user: CurrentUser, db: DB):
    p = db.scalar(select(WorkerProfile).where(WorkerProfile.user_id == user.id))
    return _profile_out(p, user, contact=True)


@router.put("/workers/me/profile")
def save_profile(body: ProfileIn, user: CurrentUser, db: DB):
    _require_worker_account(user)
    p = db.scalar(select(WorkerProfile).where(WorkerProfile.user_id == user.id))
    if p is None:
        p = WorkerProfile(user_id=user.id)
        db.add(p)
    for k, v in body.model_dump().items():
        setattr(p, k, v.strip() if isinstance(v, str) else v)
    db.flush()
    audit.record(db, user_id=user.id, action="worker_profile.save", entity_type="worker_profile", entity_id=p.id)
    db.commit()
    return _profile_out(p, user, contact=True)


# ------------------------------------------------------------------ worker: browse and apply


@router.get("/jobs")
def list_jobs(user: CurrentUser, db: DB, district: str | None = None, state: str | None = None,
              farm_type: FarmType | None = None, min_pay: Decimal | None = Query(default=None, ge=0),
              pay_period: PayPeriod | None = None, housing: bool | None = None, food: bool | None = None,
              q: str | None = Query(default=None, max_length=80), page: int = Query(1, ge=1),
              limit: int = Query(20, ge=1, le=50)):
    """Open jobs, newest first. Public card fields only."""
    stmt = select(JobOpening).join(Farm, Farm.id == JobOpening.farm_id).where(
        JobOpening.status == "open", JobOpening.positions_open > 0, Farm.status == "active")
    if district:
        stmt = stmt.where(JobOpening.district.ilike(f"%{district.strip()}%"))
    if state:
        stmt = stmt.where(JobOpening.state.ilike(f"%{state.strip()}%"))
    if farm_type:
        stmt = stmt.where(JobOpening.farm_type == farm_type)
    if min_pay is not None:
        stmt = stmt.where(JobOpening.pay_amount >= min_pay)
    if pay_period:
        stmt = stmt.where(JobOpening.pay_period == pay_period)
    if housing is not None:
        stmt = stmt.where(JobOpening.housing_provided.is_(housing))
    if food is not None:
        stmt = stmt.where(JobOpening.food_provided.is_(food))
    if q and q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(JobOpening.title.ilike(like), JobOpening.description.ilike(like),
                              JobOpening.village.ilike(like), JobOpening.district.ilike(like), Farm.name.ilike(like)))
    # TODO(block-report): exclude openings from farms the worker has blocked / that were reported and hidden.
    # TODO(map-search): order by distance from the worker when coordinates exist.
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(stmt.order_by(JobOpening.created_at.desc(), JobOpening.id.desc())
                      .offset((page - 1) * limit).limit(limit)).all()
    return {"items": _cards(db, user, list(rows)), "total": total, "page": page, "limit": limit}


@router.get("/jobs/{opening_id}", response_model=JobCard)
def get_job(opening_id: int, user: CurrentUser, db: DB):
    o = db.get(JobOpening, opening_id)
    if o is None:
        raise NotFound("Job not found")
    if o.status != "open":
        # closed/paused/filled jobs stay visible only to people who applied or were invited
        involved = db.scalar(select(JobApplication.id).where(JobApplication.opening_id == o.id,
                                                             JobApplication.worker_user_id == user.id)) or \
            db.scalar(select(JobInvite.id).where(JobInvite.opening_id == o.id, JobInvite.worker_user_id == user.id))
        if not involved:
            raise NotFound("This job is no longer open")
    return _cards(db, user, [o], full=True)[0]


class ApplyIn(BaseModel):
    message: str | None = Field(default=None, max_length=1000)


@router.post("/jobs/{opening_id}/apply", status_code=201)
def apply(opening_id: int, user: CurrentUser, db: DB, body: ApplyIn | None = None):
    _require_worker_account(user)
    o = db.get(JobOpening, opening_id)
    if o is None or o.status != "open" or o.positions_open < 1:
        raise NotFound("This job is no longer open")
    if _is_member(db, user.id, o.farm_id):
        raise Conflict("You are already a member of this farm")
    if db.scalar(select(JobApplication.id).where(JobApplication.opening_id == o.id,
                                                 JobApplication.worker_user_id == user.id)):
        raise Conflict("You have already applied for this job")
    since = utcnow() - timedelta(days=1)
    today_count = db.scalar(select(func.count(JobApplication.id)).where(
        JobApplication.worker_user_id == user.id, JobApplication.created_at >= since)) or 0
    if today_count >= settings.JOB_MAX_APPLICATIONS_PER_DAY:
        raise DomainError(f"You can apply to {settings.JOB_MAX_APPLICATIONS_PER_DAY} jobs a day. Try again tomorrow.",
                          "rate_limited", 429)
    message = ((body.message or "").strip() or None) if body else None
    a = JobApplication(opening_id=o.id, worker_user_id=user.id, message=message)
    db.add(a)
    try:
        db.flush()
    except IntegrityError:  # double tap from two devices
        db.rollback()
        raise Conflict("You have already applied for this job")
    farm = db.get(Farm, o.farm_id)
    audit.record(db, user_id=user.id, action="jobs.apply", entity_type="job_application", entity_id=a.id,
                 farm_id=farm.id)
    _notify(db, _farm_managers(db, farm), f"New applicant for {o.title}", f"{user.full_name} applied.",
            link=f"/hiring?opening={o.id}", dedup_key=f"job-apply:{a.id}")
    db.commit()
    return {"id": a.id, "status": a.status, "opening_id": o.id}


def _my_app_rows(db: Session, user: User, stmt) -> list[dict]:
    rows = db.scalars(stmt).all()
    openings = {o.id: o for o in db.scalars(select(JobOpening).where(JobOpening.id.in_({r.opening_id for r in rows} or {-1})))}
    cards = {c.id: c for c in _cards(db, user, list(openings.values()))}
    return [{"id": r.id, "status": r.status, "message": getattr(r, "message", None),
             "created_at": r.created_at.isoformat(), "updated_at": r.updated_at.isoformat(),
             "job": cards[r.opening_id].model_dump(mode="json")} for r in rows]


@router.get("/workers/me/applications")
def my_applications(user: CurrentUser, db: DB):
    return _my_app_rows(db, user, select(JobApplication).where(JobApplication.worker_user_id == user.id)
                        .order_by(JobApplication.created_at.desc()).limit(200))


@router.post("/applications/{application_id}/withdraw")
def withdraw(application_id: int, user: CurrentUser, db: DB):
    a = db.get(JobApplication, application_id)
    if a is None or a.worker_user_id != user.id:
        raise NotFound("Application not found")
    if a.status not in ("applied", "shortlisted"):
        raise DomainError(f"An application that is {a.status} cannot be withdrawn")
    a.status, a.withdrawn_at = "withdrawn", utcnow()
    audit.record(db, user_id=user.id, action="jobs.withdraw", entity_type="job_application", entity_id=a.id)
    db.commit()
    return {"id": a.id, "status": a.status}


@router.get("/workers/me/invites")
def my_invites(user: CurrentUser, db: DB):
    rows = _my_app_rows(db, user, select(JobInvite).where(JobInvite.worker_user_id == user.id, JobInvite.status != "cancelled")
                        .order_by((JobInvite.status == "sent").desc(), JobInvite.created_at.desc()).limit(200))
    return rows


@router.post("/invites/{invite_id}/{decision}")
def answer_invite(invite_id: int, decision: Literal["accept", "decline"], user: CurrentUser, db: DB):
    i = db.get(JobInvite, invite_id)
    if i is None or i.worker_user_id != user.id:
        raise NotFound("Invite not found")
    if i.status != "sent":
        raise DomainError(f"This invite was already {i.status}")
    o = db.get(JobOpening, i.opening_id)
    farm = db.get(Farm, o.farm_id)
    if decision == "accept":
        _require_worker_account(user)
        hire(db, o.id, user, actor_id=user.id)
        app = db.scalar(select(JobApplication).where(JobApplication.opening_id == o.id,
                                                     JobApplication.worker_user_id == user.id))
        if app and app.status in ("applied", "shortlisted"):
            app.status, app.decided_at = "accepted", utcnow()
    i.status, i.responded_at = ("accepted" if decision == "accept" else "declined"), utcnow()
    audit.record(db, user_id=user.id, action=f"jobs.invite_{decision}", entity_type="job_invite", entity_id=i.id,
                 farm_id=farm.id)
    _notify(db, _farm_managers(db, farm), f"{user.full_name} {i.status} your invite", f"Job: {o.title}",
            link=f"/hiring?opening={o.id}", dedup_key=f"job-invite-{i.status}:{i.id}")
    db.commit()
    return {"id": i.id, "status": i.status, "farm_id": farm.id if decision == "accept" else None}


# ------------------------------------------------------------------ owner: openings


class OpeningIn(BaseModel):
    title: str = Field(min_length=3, max_length=150)
    role: Literal["worker"] = "worker"  # TODO(roles): open "manager" / "veterinarian" openings here later
    positions: int = Field(default=1, ge=1, le=500)
    shed_ids: list[int] = Field(default_factory=list, max_length=200)
    farm_type: FarmType | None = None
    pay_amount: Decimal | None = Field(default=None, ge=0, le=10_000_000)
    pay_period: PayPeriod = "month"
    housing_provided: bool = False
    food_provided: bool = False
    start_date: date | None = None
    district: str | None = Field(default=None, max_length=120)
    village: str | None = Field(default=None, max_length=120)
    state: str | None = Field(default=None, max_length=120)
    description: str | None = Field(default=None, max_length=3000)


class OpeningUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=3, max_length=150)
    positions: int | None = Field(default=None, ge=1, le=500)
    shed_ids: list[int] | None = Field(default=None, max_length=200)
    farm_type: FarmType | None = None
    pay_amount: Decimal | None = Field(default=None, ge=0, le=10_000_000)
    pay_period: PayPeriod | None = None
    housing_provided: bool | None = None
    food_provided: bool | None = None
    start_date: date | None = None
    district: str | None = Field(default=None, max_length=120)
    village: str | None = Field(default=None, max_length=120)
    state: str | None = Field(default=None, max_length=120)
    description: str | None = Field(default=None, max_length=3000)
    status: Literal["open", "paused", "closed"] | None = None


def _validate_sheds(db: Session, farm_id: int, shed_ids: list[int]) -> list[int]:
    ids = sorted(set(shed_ids))
    if ids:
        found = set(db.scalars(select(Shed.id).where(Shed.farm_id == farm_id, Shed.id.in_(ids))))
        if found != set(ids):
            raise DomainError("One or more sheds do not belong to this farm")
    return ids


def _hired_count(o: JobOpening) -> int:
    """positions_open only ever drops by one per hire, so the difference is the number hired."""
    return o.positions - o.positions_open


def _opening_out(db: Session, o: JobOpening, counts: dict | None = None) -> dict:
    counts = counts if counts is not None else _app_counts(db, [o.id]).get(o.id, {})
    return {"id": o.id, "farm_id": o.farm_id, "title": o.title, "role": o.role, "positions": o.positions,
            "positions_open": o.positions_open, "shed_ids": list(o.shed_ids or []), "farm_type": o.farm_type,
            "pay_amount": str(o.pay_amount) if o.pay_amount is not None else None, "pay_period": o.pay_period,
            "housing_provided": o.housing_provided, "food_provided": o.food_provided,
            "start_date": o.start_date.isoformat() if o.start_date else None, "district": o.district,
            "village": o.village, "state": o.state, "description": o.description, "status": o.status,
            "created_at": o.created_at.isoformat(), "applicants": counts}


def _app_counts(db: Session, ids: list[int]) -> dict[int, dict]:
    out: dict[int, dict] = {}
    for oid, status, n in db.execute(select(JobApplication.opening_id, JobApplication.status, func.count())
                                     .where(JobApplication.opening_id.in_(ids or [-1]))
                                     .group_by(JobApplication.opening_id, JobApplication.status)):
        out.setdefault(oid, {})[status] = n
    return out


def _opening_in_farm(db: Session, farm_id: int, opening_id: int) -> JobOpening:
    o = db.get(JobOpening, opening_id)
    if o is None or o.farm_id != farm_id:
        raise NotFound("Opening not found")
    return o


@router.get("/farms/{farm_id}/openings")
def list_openings(farm_id: int, user: CurrentUser, db: DB):
    access = _hiring_access(db, user, farm_id)
    rows = db.scalars(select(JobOpening).where(JobOpening.farm_id == access.farm.id)
                      .order_by((JobOpening.status == "open").desc(), JobOpening.created_at.desc())).all()
    counts = _app_counts(db, [o.id for o in rows])
    return [_opening_out(db, o, counts.get(o.id, {})) for o in rows]


@router.post("/farms/{farm_id}/openings", status_code=201)
def create_opening(farm_id: int, body: OpeningIn, user: CurrentUser, db: DB):
    access = _hiring_access(db, user, farm_id)
    farm = access.farm
    data = body.model_dump()
    data["shed_ids"] = _validate_sheds(db, farm.id, body.shed_ids)
    data["farm_type"] = body.farm_type or POULTRY_TO_JOB_TYPE.get(farm.poultry_type, "other")
    for k in ("district", "village", "state"):  # default the public place to the farm's
        data[k] = (data[k] or "").strip() or getattr(farm, k)
    o = JobOpening(farm_id=farm.id, created_by_id=user.id, positions_open=body.positions, status="open", **data)
    db.add(o)
    db.flush()
    audit.record(db, user_id=user.id, action="jobs.opening_create", entity_type="job_opening", entity_id=o.id,
                 farm_id=farm.id)
    db.commit()
    return _opening_out(db, o, {})


@router.get("/farms/{farm_id}/openings/{opening_id}")
def get_opening(farm_id: int, opening_id: int, user: CurrentUser, db: DB):
    access = _hiring_access(db, user, farm_id)
    return _opening_out(db, _opening_in_farm(db, access.farm.id, opening_id))


@router.patch("/farms/{farm_id}/openings/{opening_id}")
def update_opening(farm_id: int, opening_id: int, body: OpeningUpdate, user: CurrentUser, db: DB):
    access = _hiring_access(db, user, farm_id)
    o = _opening_in_farm(db, access.farm.id, opening_id)
    before = {"status": o.status, "positions": o.positions}
    data = body.model_dump(exclude_unset=True)
    status = data.pop("status", None)
    if "shed_ids" in data:
        data["shed_ids"] = _validate_sheds(db, o.farm_id, data["shed_ids"] or [])
    positions = data.pop("positions", None)
    for k, v in data.items():
        setattr(o, k, v.strip() if isinstance(v, str) else v)
    if positions is not None:
        hired = _hired_count(o)
        if positions < hired:
            raise DomainError(f"{hired} people are already hired for this job")
        o.positions, o.positions_open = positions, positions - hired
        if o.status == "filled" and o.positions_open > 0:
            o.status = "open"
        elif o.status == "open" and o.positions_open == 0:
            o.status = "filled"
    if status:
        if o.status == "closed" and status != "closed":
            raise DomainError("A closed job cannot be reopened. Post a new one.")
        if status in ("open", "paused") and o.positions_open == 0:
            raise DomainError("All positions are filled. Add positions first.")
        o.status = status
    audit.record(db, user_id=user.id, action="jobs.opening_update", entity_type="job_opening", entity_id=o.id,
                 farm_id=o.farm_id, before=before, after={"status": o.status, "positions": o.positions})
    db.commit()
    return _opening_out(db, o)


@router.delete("/farms/{farm_id}/openings/{opening_id}", status_code=204)
def close_opening(farm_id: int, opening_id: int, user: CurrentUser, db: DB):
    """Closing keeps the record (applications point at it); it disappears from the job list."""
    access = _hiring_access(db, user, farm_id)
    o = _opening_in_farm(db, access.farm.id, opening_id)
    o.status = "closed"
    for i in db.scalars(select(JobInvite).where(JobInvite.opening_id == o.id, JobInvite.status == "sent")):
        i.status = "cancelled"
    audit.record(db, user_id=user.id, action="jobs.opening_close", entity_type="job_opening", entity_id=o.id,
                 farm_id=o.farm_id)
    db.commit()
    return Response(status_code=204)


# ------------------------------------------------------------------ owner: applicants


@router.get("/farms/{farm_id}/openings/{opening_id}/applications")
def list_applications(farm_id: int, opening_id: int, user: CurrentUser, db: DB):
    access = _hiring_access(db, user, farm_id)
    o = _opening_in_farm(db, access.farm.id, opening_id)
    rows = db.scalars(select(JobApplication).where(JobApplication.opening_id == o.id)
                      .order_by((JobApplication.status == "applied").desc(), JobApplication.created_at.desc())).all()
    users = {u.id: u for u in db.scalars(select(User).where(User.id.in_({r.worker_user_id for r in rows} or {-1})))}
    profiles = {p.user_id: p for p in db.scalars(select(WorkerProfile).where(WorkerProfile.user_id.in_(set(users) or {-1})))}
    return [{"id": r.id, "status": r.status, "message": r.message, "created_at": r.created_at.isoformat(),
             "worker": _profile_out(profiles.get(r.worker_user_id), users[r.worker_user_id],
                                    contact=r.status in CONTACT_VISIBLE)} for r in rows]


def _application_for_manager(db: Session, user: User, application_id: int) -> tuple[JobApplication, JobOpening, FarmAccess]:
    a = db.get(JobApplication, application_id)
    if a is None:
        raise NotFound("Application not found")
    o = db.get(JobOpening, a.opening_id)
    try:
        access = _hiring_access(db, user, o.farm_id)
    except NotFound:
        raise NotFound("Application not found")
    return a, o, access


@router.post("/applications/{application_id}/{decision}")
def decide(application_id: int, decision: Literal["shortlist", "accept", "reject"], user: CurrentUser, db: DB):
    a, o, access = _application_for_manager(db, user, application_id)
    allowed = {"shortlist": ("applied",), "accept": ("applied", "shortlisted"), "reject": ("applied", "shortlisted")}
    if a.status not in allowed[decision]:
        raise DomainError(f"An application that is {a.status} cannot be moved to {decision}")
    now = utcnow()
    worker = db.get(User, a.worker_user_id)
    if decision == "accept":
        hire(db, o.id, worker, actor_id=user.id)
        a.status, a.decided_at = "accepted", now
        for i in db.scalars(select(JobInvite).where(JobInvite.opening_id == o.id, JobInvite.worker_user_id == worker.id,
                                                    JobInvite.status == "sent")):
            i.status, i.responded_at = "accepted", now
    elif decision == "shortlist":
        a.status, a.shortlisted_at = "shortlisted", now
        _notify(db, [worker.id], f"You are shortlisted for {o.title}", f"{access.farm.name} may call you soon.",
                link="/jobs/applications", dedup_key=f"job-shortlist:{a.id}")
    else:
        a.status, a.decided_at = "rejected", now
        _notify(db, [worker.id], f"Update on {o.title}", f"{access.farm.name} chose other applicants this time.",
                link="/jobs/applications", dedup_key=f"job-reject:{a.id}")
    a.decided_by_id = user.id
    audit.record(db, user_id=user.id, action=f"jobs.{decision}", entity_type="job_application", entity_id=a.id,
                 farm_id=o.farm_id, after={"status": a.status})
    db.commit()
    return {"id": a.id, "status": a.status, "opening": _opening_out(db, o)}


# ------------------------------------------------------------------ owner: find workers and invite


@router.get("/workers/search")
def search_workers(user: CurrentUser, db: DB, district: str | None = None, skill: list[Skill] = Query(default=[]),
                   farm_type: FarmType | None = None, q: str | None = Query(default=None, max_length=80),
                   page: int = Query(1, ge=1), limit: int = Query(20, ge=1, le=50)):
    """Available workers for hiring. Only owners/managers of an active farm may search. Never returns contacts."""
    hiring = db.scalar(select(FarmMember.id).where(FarmMember.user_id == user.id, FarmMember.is_active,
                                                   FarmMember.role.in_(("owner", "manager"))).limit(1))
    if not hiring and "admin" not in user.role_codes:
        raise Forbidden("Only farm owners and managers can search for workers")
    stmt = select(WorkerProfile, User).join(User, User.id == WorkerProfile.user_id).where(
        WorkerProfile.is_available.is_(True), User.is_active.is_(True), User.id != user.id)
    if district:
        stmt = stmt.where(WorkerProfile.district.ilike(f"%{district.strip()}%"))
    for s in skill:
        stmt = stmt.where(WorkerProfile.skills.contains([s]))
    if farm_type:
        stmt = stmt.where(WorkerProfile.farm_types.contains([farm_type]))
    if q and q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(User.full_name.ilike(like), WorkerProfile.village.ilike(like), WorkerProfile.bio.ilike(like)))
    # TODO(block-report): leave out workers who blocked this farm or were hidden after a report.
    # TODO(verification): sort verified workers first once verification badges exist.
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.execute(stmt.order_by(WorkerProfile.updated_at.desc()).offset((page - 1) * limit).limit(limit)).all()
    return {"items": [_profile_out(p, u, contact=False) for p, u in rows], "total": total, "page": page, "limit": limit}


class InviteIn(BaseModel):
    worker_user_id: int
    message: str | None = Field(default=None, max_length=1000)


@router.post("/farms/{farm_id}/openings/{opening_id}/invite", status_code=201)
def invite(farm_id: int, opening_id: int, body: InviteIn, user: CurrentUser, db: DB):
    access = _hiring_access(db, user, farm_id)
    o = _opening_in_farm(db, access.farm.id, opening_id)
    if o.status != "open" or o.positions_open < 1:
        raise DomainError("Only open jobs with positions left can send invites")
    worker = db.get(User, body.worker_user_id)
    if worker is None or not worker.is_active or not _is_worker_account(worker):
        raise NotFound("Worker not found")
    if _is_member(db, worker.id, o.farm_id):
        raise Conflict("This person is already a member of the farm")
    if db.scalar(select(JobInvite.id).where(JobInvite.opening_id == o.id, JobInvite.worker_user_id == worker.id,
                                            JobInvite.status == "sent")):
        raise Conflict("You already invited this worker to this job")
    i = JobInvite(opening_id=o.id, worker_user_id=worker.id, invited_by_id=user.id,
                  message=(body.message or "").strip() or None)
    db.add(i)
    db.flush()
    audit.record(db, user_id=user.id, action="jobs.invite", entity_type="job_invite", entity_id=i.id, farm_id=o.farm_id)
    _notify(db, [worker.id], f"{access.farm.name} invited you", f"Job: {o.title}", link="/jobs/invites",
            dedup_key=f"job-invite:{i.id}")
    db.commit()
    return {"id": i.id, "status": i.status}


@router.get("/farms/{farm_id}/hiring/summary")
def hiring_summary(farm_id: int, user: CurrentUser, db: DB):
    """Small owner-dashboard card: open openings and new (not yet reviewed) applicants."""
    access = _hiring_access(db, user, farm_id)
    openings = db.scalars(select(JobOpening).where(JobOpening.farm_id == access.farm.id,
                                                   JobOpening.status.in_(("open", "paused")))
                          .order_by(JobOpening.created_at.desc())).all()
    counts = _app_counts(db, [o.id for o in openings])
    return {"open": sum(1 for o in openings if o.status == "open"),
            "new_applicants": sum(c.get("applied", 0) for c in counts.values()),
            "openings": [{"id": o.id, "title": o.title, "status": o.status, "positions_open": o.positions_open,
                          "new_applicants": counts.get(o.id, {}).get("applied", 0)} for o in openings[:5]]}
