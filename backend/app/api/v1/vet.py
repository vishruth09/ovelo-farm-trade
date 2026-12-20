"""Veterinarian workspace, stage 1.

Vet:    /vet/profile, /vet/verification/*, /vet/farms/search, /vet/connections/*
Farm:   /vets/search, /vets/{user_id}, /farms/{farm_id}/vets/*            (farm owners; CAP_OWNER)
Admin:  /admin/vets/*                                                       (credential review)

Rules enforced here, not in the UI:
- A vet never sees a farm's private data from search: only name, district, state and poultry type. Data unlocks
  through the FarmMember created when the owner accepts (or the vet accepts the owner's invite).
- Only an admin can mark a vet verified, and only with a written note of what was checked. Uploading a certificate
  never verifies anyone. Clinical writes check verification server-side (services/vet.require_clinical).
- Private credential documents are attached to the vet's own user record, so farm owners cannot open them.
"""
from datetime import date
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError

from app.api.deps import DB, AdminUser, CurrentUser, resolve_farm_access
from app.core.errors import Conflict, DomainError, Forbidden, NotFound
from app.core.permissions import CAP_OWNER
from app.core.security import utcnow
from app.models import Document, Farm, Role, User, UserRole, VetFarmLink, VetProfile, VetVerificationEvent
from app.models.vet import LINK_SCOPES, VET_CONSULT_MODES, VET_SPECIALIZATIONS
from app.services import audit
from app.services import vet as vs
from app.services.notifications import notify

router = APIRouter(tags=["veterinarian"])

Mode = Literal[VET_CONSULT_MODES]  # type: ignore[valid-type]
Spec = Literal[VET_SPECIALIZATIONS]  # type: ignore[valid-type]
Scope = Literal[LINK_SCOPES]  # type: ignore[valid-type]


def _require_vet_role(user: User) -> None:
    if "veterinarian" not in user.role_codes:
        raise Forbidden("This is for veterinarian accounts. Add the Veterinarian role to your profile first.")


def _doc_meta(db, doc_id: int | None) -> dict | None:
    if not doc_id:
        return None
    d = db.get(Document, doc_id)
    if not d:
        return None
    return {"id": d.id, "filename": d.original_filename, "content_type": d.content_type,
            "url": f"/api/v1/documents/{d.id}/content"}


def _profile_out(db, user: User, p: VetProfile | None, private: bool = True) -> dict:
    status = vs.effective_status(p)
    base = {"user_id": user.id, "full_name": user.full_name, "verification_status": status,
            "is_verified": status == "verified"}
    if p is None:
        return {**base, "exists": False, "checklist": vs.checklist(None)}
    out = {
        **base, "exists": True, "legal_name": p.legal_name, "qualification": p.qualification,
        "registration_number": p.registration_number, "registration_council": p.registration_council,
        "registration_valid_until": p.registration_valid_until.isoformat() if p.registration_valid_until else None,
        "specializations": p.specializations, "experience_years": p.experience_years, "clinic_name": p.clinic_name,
        "district": p.district, "state": p.state, "service_areas": p.service_areas, "languages": p.languages,
        "consultation_modes": p.consultation_modes, "availability_note": p.availability_note,
        "fee_online": str(p.fee_online) if p.fee_online is not None else None,
        "fee_visit": str(p.fee_visit) if p.fee_visit is not None else None,
        "bio": p.bio, "accepting_requests": p.accepting_requests,
        "verified_at": p.verified_at.isoformat() if p.verified_at else None,
    }
    if private:
        out.update({
            "clinic_address": p.clinic_address, "status_note": p.status_note,
            "submitted_at": p.submitted_at.isoformat() if p.submitted_at else None,
            "photo": _doc_meta(db, p.photo_document_id), "certificate": _doc_meta(db, p.certificate_document_id),
            "signature": _doc_meta(db, p.signature_document_id),
            "supporting_documents": [m for m in (_doc_meta(db, i) for i in p.supporting_document_ids) if m],
            "checklist": vs.checklist(p), "missing_for_review": vs.missing_for_review(p),
            "email": user.email, "phone": user.phone,
        })
    return out


def _check_own_doc(db, user: User, doc_id: int | None) -> None:
    if doc_id is None:
        return
    d = db.get(Document, doc_id)
    if not d or d.entity_type != "user" or d.entity_id != user.id:
        raise DomainError("Upload the file to your own profile first")


# ------------------------------------------------------------------ vet: profile & verification


class VetProfileIn(BaseModel):
    legal_name: str | None = Field(default=None, max_length=150)
    qualification: str | None = Field(default=None, max_length=150)
    registration_number: str | None = Field(default=None, max_length=60)
    registration_council: str | None = Field(default=None, max_length=150)
    registration_valid_until: date | None = None
    specializations: list[Spec] = Field(default_factory=list, max_length=11)
    experience_years: int | None = Field(default=None, ge=0, le=70)
    clinic_name: str | None = Field(default=None, max_length=150)
    clinic_address: str | None = Field(default=None, max_length=1000)
    district: str | None = Field(default=None, max_length=120)
    state: str | None = Field(default=None, max_length=120)
    service_areas: list[str] = Field(default_factory=list, max_length=30)
    languages: list[str] = Field(default_factory=list, max_length=12)
    consultation_modes: list[Mode] = Field(default_factory=list, max_length=4)
    availability_note: str | None = Field(default=None, max_length=300)
    fee_online: Decimal | None = Field(default=None, ge=0, le=1_000_000)
    fee_visit: Decimal | None = Field(default=None, ge=0, le=1_000_000)
    bio: str | None = Field(default=None, max_length=3000)
    accepting_requests: bool = True
    photo_document_id: int | None = None
    certificate_document_id: int | None = None
    signature_document_id: int | None = None
    supporting_document_ids: list[int] = Field(default_factory=list, max_length=10)

    @field_validator("service_areas", "languages")
    @classmethod
    def _clean(cls, v: list[str]) -> list[str]:
        out = []
        for x in v:
            x = x.strip()[:120]
            if x and x not in out:
                out.append(x)
        return out

    @field_validator("legal_name", "qualification", "registration_number", "registration_council", "clinic_name",
                     "district", "state", "availability_note", "bio", "clinic_address")
    @classmethod
    def _blank_none(cls, v: str | None) -> str | None:
        v = v.strip() if v else v
        return v or None


@router.get("/vet/profile")
def my_vet_profile(user: CurrentUser, db: DB):
    _require_vet_role(user)
    return _profile_out(db, user, vs.get_profile(db, user.id))


@router.put("/vet/profile")
def save_vet_profile(body: VetProfileIn, user: CurrentUser, db: DB):
    _require_vet_role(user)
    for doc_id in [body.photo_document_id, body.certificate_document_id, body.signature_document_id,
                   *body.supporting_document_ids]:
        _check_own_doc(db, user, doc_id)
    p = vs.get_profile(db, user.id)
    if p is None:
        p = VetProfile(user_id=user.id)
        db.add(p)
        db.flush()
    before = vs.snapshot(p)
    for k, v in body.model_dump().items():
        setattr(p, k, v)
    db.flush()
    credentials_changed = vs.snapshot(p) != before
    status = vs.effective_status(p)
    if credentials_changed and status in ("verified", "expired"):
        # The badge must describe what was checked: changed credentials go back to review.
        vs.set_status(db, p, "pending", user.id, "Credentials changed; sent back for review")
    audit.record(db, user_id=user.id, action="vet.profile_save", entity_type="vet_profile", entity_id=p.id,
                 after={"credentials_changed": credentials_changed})
    db.commit()
    return _profile_out(db, user, p)


@router.post("/vet/verification/submit")
def submit_for_review(user: CurrentUser, db: DB):
    _require_vet_role(user)
    p = vs.get_profile(db, user.id)
    if p is None:
        raise DomainError("Save your professional profile first")
    status = vs.effective_status(p)
    if status not in ("not_submitted", "needs_info", "rejected", "expired"):
        raise Conflict(f"Your verification is {status.replace('_', ' ')}")
    missing = vs.missing_for_review(p)
    if missing:
        raise DomainError("Fill these before submitting: " + ", ".join(m.replace("_document_id", "").replace("_", " ")
                                                                      for m in missing))
    vs.set_status(db, p, "pending", user.id, None)
    audit.record(db, user_id=user.id, action="vet.verification_submit", entity_type="vet_profile", entity_id=p.id)
    admin_ids = db.scalars(select(UserRole.user_id).join(Role, Role.id == UserRole.role_id).where(Role.code == "admin"))
    for admin_id in admin_ids:
        notify(db, admin_id, "verification", "Veterinarian credentials to review", user.full_name,
               link="/admin?tab=vets", dedup_key=f"vet-review:{p.id}:{p.submitted_at.isoformat()}")
    db.commit()
    return _profile_out(db, user, p)


@router.get("/vet/verification/history")
def my_verification_history(user: CurrentUser, db: DB):
    _require_vet_role(user)
    p = vs.get_profile(db, user.id)
    if p is None:
        return []
    rows = db.scalars(select(VetVerificationEvent).where(VetVerificationEvent.vet_profile_id == p.id)
                      .order_by(VetVerificationEvent.id.desc()))
    return [{"id": e.id, "from_status": e.from_status, "to_status": e.to_status, "note": e.note,
             "created_at": e.created_at.isoformat()} for e in rows]  # reviewer evidence stays admin-only


# ------------------------------------------------------------------ vet: farm search & connections


def _farm_card(f: Farm) -> dict:
    """The only farm facts a vet sees before the owner says yes."""
    return {"id": f.id, "name": f.name, "district": f.district, "state": f.state, "poultry_type": f.poultry_type}


def _link_out(db, link: VetFarmLink, for_farm: bool) -> dict:
    out = {"id": link.id, "farm_id": link.farm_id, "vet_user_id": link.vet_user_id, "initiated_by": link.initiated_by,
           "status": link.status, "vet_type": link.vet_type, "scopes": link.scopes, "message": link.message,
           "starts_on": link.starts_on.isoformat() if link.starts_on else None,
           "ends_on": link.ends_on.isoformat() if link.ends_on else None,
           "in_force": link.status == "accepted" and vs.link_in_force(link),
           "created_at": link.created_at.isoformat(),
           "decided_at": link.decided_at.isoformat() if link.decided_at else None,
           "closed_at": link.closed_at.isoformat() if link.closed_at else None, "close_reason": link.close_reason}
    if for_farm:
        vet = db.get(User, link.vet_user_id)
        out["vet"] = _profile_out(db, vet, vs.get_profile(db, vet.id), private=False)
        if link.status == "accepted":  # contact details once connected
            out["vet"]["email"], out["vet"]["phone"] = vet.email, vet.phone
    else:
        f = db.get(Farm, link.farm_id)
        out["farm"] = _farm_card(f)
        if link.status == "accepted":
            owner = db.get(User, f.owner_id)
            out["farm"]["owner_name"] = owner.full_name if owner else None
    return out


@router.get("/vet/farms/search")
def search_farms(user: CurrentUser, db: DB, q: str = Query(min_length=2, max_length=80), district: str | None = None):
    _require_vet_role(user)
    like = f"%{q.strip()}%"
    stmt = select(Farm).where(Farm.status == "active", or_(Farm.name.ilike(like), Farm.district.ilike(like),
                                                           Farm.village.ilike(like)))
    if district:
        stmt = stmt.where(Farm.district.ilike(district.strip()))
    farms = db.scalars(stmt.order_by(Farm.name).limit(20)).all()
    open_links = {l.farm_id: l.status for l in db.scalars(select(VetFarmLink).where(
        VetFarmLink.vet_user_id == user.id, VetFarmLink.status.in_(("pending", "accepted"))))}
    return [{**_farm_card(f), "link_status": open_links.get(f.id)} for f in farms]


class ConnectIn(BaseModel):
    farm_id: int
    message: str | None = Field(default=None, max_length=1000)


@router.post("/vet/connections", status_code=201)
def request_connection(body: ConnectIn, user: CurrentUser, db: DB):
    _require_vet_role(user)
    if vs.get_profile(db, user.id) is None:
        raise DomainError("Save your professional profile first, so the farm owner can see who you are")
    farm = db.get(Farm, body.farm_id)
    if not farm or farm.status != "active":
        raise NotFound("Farm not found")
    if farm.owner_id == user.id:
        raise DomainError("This is your own farm")
    link = VetFarmLink(farm_id=farm.id, vet_user_id=user.id, initiated_by="vet", message=body.message,
                       requested_by_id=user.id)
    db.add(link)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise Conflict("You already have a request or connection with this farm")
    audit.record(db, user_id=user.id, action="vet.connection_request", entity_type="vet_farm_link",
                 entity_id=link.id, farm_id=farm.id)
    notify(db, farm.owner_id, "farm", f"Dr. {user.full_name} asked to connect with {farm.name}",
           body.message, link="/workers?tab=vets", dedup_key=f"vet-link:{link.id}")
    db.commit()
    return _link_out(db, link, for_farm=False)


@router.get("/vet/connections")
def my_connections(user: CurrentUser, db: DB):
    _require_vet_role(user)
    rows = db.scalars(select(VetFarmLink).where(VetFarmLink.vet_user_id == user.id).order_by(VetFarmLink.id.desc()))
    return [_link_out(db, l, for_farm=False) for l in rows]


def _vet_link(db, user: User, link_id: int) -> VetFarmLink:
    link = db.scalar(select(VetFarmLink).where(VetFarmLink.id == link_id).with_for_update())
    if not link or link.vet_user_id != user.id:
        raise NotFound("Connection not found")
    return link


@router.post("/vet/connections/{link_id}/{action}")
def vet_link_action(link_id: int, action: Literal["accept", "decline", "cancel", "leave"], user: CurrentUser, db: DB):
    _require_vet_role(user)
    link = _vet_link(db, user, link_id)
    farm = db.get(Farm, link.farm_id)
    now = utcnow()
    if action in ("accept", "decline"):
        if link.status != "pending" or link.initiated_by != "farm":
            raise Conflict("There is no invitation to answer here")
        if action == "accept":
            if vs.get_profile(db, user.id) is None:
                raise DomainError("Save your professional profile first")
            link.status = "accepted"
            _accept(db, link)
        else:
            link.status = "declined"
        link.decided_by_id, link.decided_at = user.id, now
        notify(db, farm.owner_id, "farm", f"Dr. {user.full_name} {link.status} your invitation", farm.name,
               link="/workers?tab=vets")
    elif action == "cancel":
        if link.status != "pending" or link.initiated_by != "vet":
            raise Conflict("Only your own pending request can be cancelled")
        link.status, link.closed_by_id, link.closed_at = "cancelled", user.id, now
    else:  # leave
        if link.status != "accepted":
            raise Conflict("You are not connected to this farm")
        link.status, link.closed_by_id, link.closed_at = "ended", user.id, now
        vs.deactivate_membership(db, link)
        notify(db, farm.owner_id, "farm", f"Dr. {user.full_name} ended the connection with {farm.name}", None,
               link="/workers?tab=vets")
    audit.record(db, user_id=user.id, action=f"vet.connection_{action}", entity_type="vet_farm_link",
                 entity_id=link.id, farm_id=link.farm_id, after={"status": link.status})
    db.commit()
    return _link_out(db, link, for_farm=False)


def _accept(db, link: VetFarmLink) -> None:
    try:
        vs.activate_membership(db, link)
        db.flush()
    except IntegrityError:
        db.rollback()
        raise Conflict("This farm already has a primary veterinarian. Connect as consulting, or change the primary first.")


# ------------------------------------------------------------------ farm owner side


@router.get("/vets/search")
def search_vets(user: CurrentUser, db: DB, q: str | None = Query(default=None, max_length=80),
                district: str | None = Query(default=None, max_length=120)):
    """Verified vets who accept requests. Anyone signed in may search; only public profile facts are returned."""
    stmt = (select(VetProfile, User).join(User, User.id == VetProfile.user_id)
            .where(VetProfile.verification_status == "verified", VetProfile.accepting_requests,
                   or_(VetProfile.registration_valid_until.is_(None),
                       VetProfile.registration_valid_until >= date.today())))
    if q and q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(User.full_name.ilike(like), VetProfile.legal_name.ilike(like),
                              VetProfile.qualification.ilike(like), VetProfile.clinic_name.ilike(like)))
    if district and district.strip():
        d = district.strip()
        stmt = stmt.where(or_(VetProfile.district.ilike(d), VetProfile.service_areas.any(d)))
    rows = db.execute(stmt.order_by(User.full_name).limit(30)).all()
    return [_profile_out(db, u, p, private=False) for p, u in rows]


@router.get("/vets/{vet_user_id}")
def vet_public_profile(vet_user_id: int, user: CurrentUser, db: DB):
    vet = db.get(User, vet_user_id)
    p = vs.get_profile(db, vet_user_id) if vet else None
    if not vet or p is None:
        raise NotFound("Veterinarian not found")
    return _profile_out(db, vet, p, private=False)


@router.get("/farms/{farm_id}/vets")
def farm_vets(farm_id: int, user: CurrentUser, db: DB):
    resolve_farm_access(db, user, farm_id).require(CAP_OWNER)
    rows = db.scalars(select(VetFarmLink).where(VetFarmLink.farm_id == farm_id).order_by(VetFarmLink.id.desc()))
    return [_link_out(db, l, for_farm=True) for l in rows]


class InviteIn(BaseModel):
    vet_user_id: int | None = None
    identifier: str | None = Field(default=None, max_length=255)  # email or phone of a vet account
    vet_type: Literal["primary", "consulting"] = "consulting"
    scopes: list[Scope] = Field(default_factory=lambda: ["flock_data", "clinical_records"])
    starts_on: date | None = None
    ends_on: date | None = None
    message: str | None = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def _check(self):
        if not self.vet_user_id and not (self.identifier and self.identifier.strip()):
            raise ValueError("Choose a veterinarian or enter their email or phone")
        if self.starts_on and self.ends_on and self.ends_on < self.starts_on:
            raise ValueError("End date is before start date")
        if "flock_data" not in self.scopes:
            self.scopes = ["flock_data", *self.scopes]
        return self


@router.post("/farms/{farm_id}/vets/invite", status_code=201)
def invite_vet(farm_id: int, body: InviteIn, user: CurrentUser, db: DB):
    access = resolve_farm_access(db, user, farm_id).require(CAP_OWNER)
    if body.vet_user_id:
        vet = db.get(User, body.vet_user_id)
    else:
        from app.api.v1.auth import find_user_by_identifier
        vet = find_user_by_identifier(db, body.identifier or "")
    if not vet or "veterinarian" not in vet.role_codes:
        raise NotFound("No veterinarian account found. Ask them to create an Ovelo account as a Veterinarian.")
    if vet.id == user.id:
        raise DomainError("You cannot invite yourself")
    link = VetFarmLink(farm_id=farm_id, vet_user_id=vet.id, initiated_by="farm", vet_type=body.vet_type,
                       scopes=list(dict.fromkeys(body.scopes)), starts_on=body.starts_on, ends_on=body.ends_on,
                       message=body.message, requested_by_id=user.id)
    db.add(link)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise Conflict("This veterinarian already has a pending request or connection with the farm")
    audit.record(db, user_id=user.id, action="vet.invite", entity_type="vet_farm_link", entity_id=link.id,
                 farm_id=farm_id, after={"vet_user_id": vet.id, "vet_type": body.vet_type, "scopes": link.scopes})
    notify(db, vet.id, "farm", f"{access.farm.name} invited you as their {body.vet_type} veterinarian", body.message,
           link="/vet/connections", dedup_key=f"vet-link:{link.id}")
    db.commit()
    return _link_out(db, link, for_farm=True)


class FarmLinkActionIn(BaseModel):
    reason: str | None = Field(default=None, max_length=1000)
    vet_type: Literal["primary", "consulting"] | None = None
    scopes: list[Scope] | None = None
    ends_on: date | None = None


@router.post("/farms/{farm_id}/vets/{link_id}/{action}")
def farm_link_action(farm_id: int, link_id: int, action: Literal["accept", "decline", "cancel", "revoke", "update"],
                     body: FarmLinkActionIn, user: CurrentUser, db: DB):
    access = resolve_farm_access(db, user, farm_id).require(CAP_OWNER)
    link = db.scalar(select(VetFarmLink).where(VetFarmLink.id == link_id).with_for_update())
    if not link or link.farm_id != farm_id:
        raise NotFound("Connection not found")
    now = utcnow()
    if action in ("accept", "decline"):
        if link.status != "pending" or link.initiated_by != "vet":
            raise Conflict("There is no request to answer here")
        if body.vet_type:
            link.vet_type = body.vet_type
        if body.scopes is not None:
            link.scopes = list(dict.fromkeys(["flock_data", *body.scopes]))
        link.status = "accepted" if action == "accept" else "declined"
        link.decided_by_id, link.decided_at = user.id, now
        if action == "accept":
            _accept(db, link)
        notify(db, link.vet_user_id, "farm", f"{access.farm.name} {link.status} your request", body.reason,
               link="/vet/connections")
    elif action == "cancel":
        if link.status != "pending" or link.initiated_by != "farm":
            raise Conflict("Only a pending invitation can be cancelled")
        link.status, link.closed_by_id, link.closed_at = "cancelled", user.id, now
    elif action == "revoke":
        if link.status != "accepted":
            raise Conflict("This veterinarian is not connected")
        if not body.reason or len(body.reason.strip()) < 3:
            raise DomainError("Give a short reason for removing access")
        link.status, link.closed_by_id, link.closed_at, link.close_reason = "revoked", user.id, now, body.reason.strip()
        vs.deactivate_membership(db, link)
        notify(db, link.vet_user_id, "farm", f"{access.farm.name} removed your access", body.reason,
               link="/vet/connections")
    else:  # update an accepted connection
        if link.status not in ("accepted", "pending"):
            raise Conflict("This connection is closed")
        if body.vet_type:
            link.vet_type = body.vet_type
        if body.scopes is not None:
            link.scopes = list(dict.fromkeys(["flock_data", *body.scopes]))
        if "ends_on" in body.model_fields_set:
            if body.ends_on and link.starts_on and body.ends_on < link.starts_on:
                raise DomainError("End date is before start date")
            link.ends_on = body.ends_on
        try:
            db.flush()
        except IntegrityError:
            db.rollback()
            raise Conflict("This farm already has a primary veterinarian")
    audit.record(db, user_id=user.id, action=f"vet.farm_{action}", entity_type="vet_farm_link", entity_id=link.id,
                 farm_id=farm_id, after={"status": link.status, "vet_type": link.vet_type, "scopes": link.scopes})
    db.commit()
    return _link_out(db, link, for_farm=True)


# ------------------------------------------------------------------ admin: credential review


@router.get("/admin/vets")
def admin_vets(admin: AdminUser, db: DB, status: str = "pending"):
    stmt = select(VetProfile, User).join(User, User.id == VetProfile.user_id)
    if status != "all":
        stmt = stmt.where(VetProfile.verification_status == status)
    rows = db.execute(stmt.order_by(VetProfile.submitted_at.asc().nulls_last(), VetProfile.id).limit(200)).all()
    return [{"profile_id": p.id, **_profile_out(db, u, p, private=True)} for p, u in rows]


@router.get("/admin/vets/{profile_id}")
def admin_vet_detail(profile_id: int, admin: AdminUser, db: DB):
    p = db.get(VetProfile, profile_id)
    if not p:
        raise NotFound("Profile not found")
    u = db.get(User, p.user_id)
    events = db.scalars(select(VetVerificationEvent).where(VetVerificationEvent.vet_profile_id == p.id)
                        .order_by(VetVerificationEvent.id.desc())).all()
    actors = {i: n for i, n in db.execute(select(User.id, User.full_name).where(
        User.id.in_({e.actor_id for e in events if e.actor_id})))}
    return {"profile_id": p.id, **_profile_out(db, u, p, private=True),
            "history": [{"id": e.id, "from_status": e.from_status, "to_status": e.to_status, "note": e.note,
                         "evidence": e.evidence, "actor": actors.get(e.actor_id), "snapshot": e.snapshot,
                         "created_at": e.created_at.isoformat()} for e in events]}


class VetDecisionIn(BaseModel):
    decision: Literal["verified", "needs_info", "rejected", "suspended"]
    note: str = Field(min_length=3, max_length=1000)  # shown to the vet
    evidence: str | None = Field(default=None, max_length=2000)  # what was checked; admin-only

    @model_validator(mode="after")
    def _evidence(self):
        if self.decision == "verified" and not (self.evidence and len(self.evidence.strip()) >= 10):
            raise ValueError("Write what you checked (for example the council register entry) before verifying")
        return self


ALLOWED = {"pending": {"verified", "needs_info", "rejected"}, "verified": {"suspended"},
           "expired": {"suspended"}, "suspended": {"verified"}}


@router.post("/admin/vets/{profile_id}/decide")
def admin_vet_decide(profile_id: int, body: VetDecisionIn, admin: AdminUser, db: DB):
    p = db.scalar(select(VetProfile).where(VetProfile.id == profile_id).with_for_update())
    if not p:
        raise NotFound("Profile not found")
    current = vs.effective_status(p)
    if body.decision not in ALLOWED.get(current, set()):
        raise Conflict(f"A {current.replace('_', ' ')} profile cannot be changed to {body.decision.replace('_', ' ')}")
    if body.decision == "verified" and vs.missing_for_review(p):
        raise DomainError("The profile is missing required credentials")
    if body.decision == "verified" and p.registration_valid_until and p.registration_valid_until < date.today():
        raise DomainError("The registration validity date has passed")
    vs.set_status(db, p, body.decision, admin.id, body.note, body.evidence)
    audit.record(db, user_id=admin.id, action="admin.vet_verification", entity_type="vet_profile", entity_id=p.id,
                 after={"decision": body.decision})
    label = {"verified": "verified", "needs_info": "needs more information", "rejected": "was not approved",
             "suspended": "is suspended"}[body.decision]
    notify(db, p.user_id, "verification", f"Your veterinarian verification {label}", body.note, link="/vet/profile")
    db.commit()
    return admin_vet_detail(profile_id, admin, db)


@router.get("/admin/vets-summary")
def admin_vets_summary(admin: AdminUser, db: DB):
    rows = db.execute(select(VetProfile.verification_status, func.count()).group_by(VetProfile.verification_status))
    return {s: n for s, n in rows}
