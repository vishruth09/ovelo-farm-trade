"""Veterinarian rules shared by the vet API, farm access checks and clinical endpoints."""
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import Forbidden
from app.core.security import utcnow
from app.models import FarmMember, User, VetFarmLink, VetProfile, VetVerificationEvent

# Fields that must be filled before a vet can ask Ovelo to review their credentials.
REQUIRED_FOR_REVIEW = ("legal_name", "qualification", "registration_number", "registration_council",
                       "certificate_document_id")
# Changing any of these on a verified profile sends it back for review: the badge must match what was checked.
CREDENTIAL_FIELDS = ("legal_name", "qualification", "registration_number", "registration_council",
                     "registration_valid_until", "certificate_document_id")
# What the profile checklist counts (shown to the vet as "x of y done").
CHECKLIST = (
    ("identity", ("legal_name",)),
    ("qualification", ("qualification",)),
    ("registration", ("registration_number", "registration_council")),
    ("certificate", ("certificate_document_id",)),
    ("practice", ("district", "state")),
    ("services", ("consultation_modes",)),
    ("photo", ("photo_document_id",)),
    ("signature", ("signature_document_id",)),
)


def effective_status(p: VetProfile | None, today: date | None = None) -> str:
    """Stored status, except a verified profile whose registration validity date has passed reads as 'expired'."""
    if p is None:
        return "not_submitted"
    today = today or date.today()
    if p.verification_status == "verified" and p.registration_valid_until and p.registration_valid_until < today:
        return "expired"
    return p.verification_status


def is_verified(p: VetProfile | None) -> bool:
    return effective_status(p) == "verified"


def checklist(p: VetProfile | None) -> list[dict]:
    out = []
    for key, fields in CHECKLIST:
        done = p is not None and all(bool(getattr(p, f)) for f in fields)
        out.append({"key": key, "done": done})
    return out


def missing_for_review(p: VetProfile) -> list[str]:
    return [f for f in REQUIRED_FOR_REVIEW if not getattr(p, f)]


def snapshot(p: VetProfile) -> dict:
    return {f: (getattr(p, f).isoformat() if isinstance(getattr(p, f), date) else getattr(p, f))
            for f in CREDENTIAL_FIELDS}


def set_status(db: Session, p: VetProfile, to: str, actor_id: int | None, note: str | None = None,
               evidence: str | None = None) -> VetVerificationEvent:
    ev = VetVerificationEvent(vet_profile_id=p.id, from_status=effective_status(p), to_status=to, actor_id=actor_id,
                              note=note, evidence=evidence, snapshot=snapshot(p))
    db.add(ev)
    p.verification_status = to
    p.status_note = note
    if to == "pending":
        p.submitted_at = utcnow()
    if to == "verified":
        p.verified_at = utcnow()
    return ev


def get_profile(db: Session, user_id: int) -> VetProfile | None:
    return db.scalar(select(VetProfile).where(VetProfile.user_id == user_id))


def active_link(db: Session, farm_id: int, vet_user_id: int) -> VetFarmLink | None:
    return db.scalar(select(VetFarmLink).where(VetFarmLink.farm_id == farm_id, VetFarmLink.vet_user_id == vet_user_id,
                                               VetFarmLink.status == "accepted"))


def link_in_force(link: VetFarmLink | None, today: date | None = None) -> bool:
    """An accepted link grants access only between its start and end dates (both optional)."""
    if link is None:
        return True  # vets added directly as members before connections existed keep their access
    today = today or date.today()
    if link.starts_on and today < link.starts_on:
        return False
    if link.ends_on and today > link.ends_on:
        return False
    return True


def require_clinical(db: Session, user: User, farm_id: int) -> None:
    """Clinical (professional) writes need a verified vet whose farm agreement includes clinical records."""
    if not is_verified(get_profile(db, user.id)):
        raise Forbidden("Only veterinarians whose credentials Ovelo has verified can create clinical records")
    link = active_link(db, farm_id, user.id)
    if link is not None and "clinical_records" not in (link.scopes or []):
        raise Forbidden("This farm has not allowed you to add clinical records")


def activate_membership(db: Session, link: VetFarmLink) -> FarmMember:
    """Give the vet read + health access to the farm (re-using a former membership row if there is one)."""
    from app.api.v1.auth import grant_role
    member = db.scalar(select(FarmMember).where(FarmMember.farm_id == link.farm_id,
                                                FarmMember.user_id == link.vet_user_id))
    if member and member.is_active and member.role != "veterinarian":
        from app.core.errors import Conflict
        raise Conflict("This person already has another role on the farm")
    if member:
        member.role, member.is_active, member.can_view_finance = "veterinarian", True, False
        member.shed_access = []
    else:
        member = FarmMember(farm_id=link.farm_id, user_id=link.vet_user_id, role="veterinarian")
        db.add(member)
    grant_role(db, db.get(User, link.vet_user_id), "veterinarian")
    db.flush()
    return member


def deactivate_membership(db: Session, link: VetFarmLink) -> None:
    member = db.scalar(select(FarmMember).where(FarmMember.farm_id == link.farm_id,
                                                FarmMember.user_id == link.vet_user_id,
                                                FarmMember.role == "veterinarian"))
    if member:
        member.is_active = False
