"""Request dependencies: DB session, current user, global permission checks and farm-scoped access."""
from dataclasses import dataclass, field
from typing import Annotated

import jwt
from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import Forbidden, NotFound, Unauthorized
from app.core.permissions import ADMIN, CAP_FINANCE, MEMBER_CAPS, MEMBER_MANAGER, ROLE_PERMISSIONS
from app.core.security import decode_access_token, utcnow
from app.db.session import get_db
from app.models import Batch, Farm, FarmMember, Shed, User, UserSession

DB = Annotated[Session, Depends(get_db)]
bearer = HTTPBearer(auto_error=False)


def get_current_user(
    db: DB, creds: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)], request: Request
) -> User:
    if not creds:
        raise Unauthorized("Not signed in")
    try:
        payload = decode_access_token(creds.credentials)
    except jwt.PyJWTError:
        raise Unauthorized("Session expired. Please sign in again.")
    session = db.get(UserSession, payload.get("sid"))
    if not session or session.revoked_at is not None or session.expires_at < utcnow():
        raise Unauthorized("Session ended. Please sign in again.")
    user = db.get(User, int(payload["sub"]))
    if not user or not user.is_active:
        raise Unauthorized("Account inactive")
    request.state.user_id = user.id
    request.state.session_id = session.id
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def user_permissions(user: User) -> set[str]:
    perms: set[str] = set()
    for code in user.role_codes:
        perms.update(ROLE_PERMISSIONS.get(code, []))
    return perms


def is_admin(user: User) -> bool:
    return ADMIN in user.role_codes


def require_permission(*codes: str):
    def dep(user: CurrentUser) -> User:
        perms = user_permissions(user)
        if not any(c in perms for c in codes):
            raise Forbidden("You do not have permission for this action")
        return user

    return dep


def require_admin(user: CurrentUser) -> User:
    if not is_admin(user):
        raise Forbidden("Admin access required")
    return user


AdminUser = Annotated[User, Depends(require_admin)]


@dataclass
class FarmAccess:
    farm: Farm
    user: User
    role: str  # owner | manager | worker | veterinarian | admin
    caps: set[str]
    shed_ids: set[int] | None = field(default=None)  # None = all sheds

    def require(self, cap: str) -> "FarmAccess":
        if cap not in self.caps:
            raise Forbidden(f"Your role on this farm does not allow '{cap}'")
        return self

    def can(self, cap: str) -> bool:
        return cap in self.caps

    def require_not_worker(self) -> "FarmAccess":
        """Analytics and money screens are for owners/managers; farm workers get a clear 403."""
        if self.role == "worker":
            raise Forbidden("Farm workers cannot view farm analytics or finance")
        return self

    def check_shed(self, shed_id: int | None) -> None:
        if shed_id is not None and self.shed_ids is not None and shed_id not in self.shed_ids:
            raise Forbidden("You are not assigned to this shed")


def resolve_farm_access(db: Session, user: User, farm_id: int) -> FarmAccess:
    farm = db.get(Farm, farm_id)
    if not farm:
        raise NotFound("Farm not found")
    if is_admin(user):
        return FarmAccess(farm, user, "admin", set().union(*MEMBER_CAPS.values()))
    member = db.scalar(
        select(FarmMember).where(FarmMember.farm_id == farm_id, FarmMember.user_id == user.id, FarmMember.is_active)
    )
    if not member:
        raise NotFound("Farm not found")  # do not reveal existence
    if member.role == "veterinarian":
        # a vet's access follows the dates of their farm agreement (services/vet.py)
        from app.services.vet import active_link, link_in_force
        if not link_in_force(active_link(db, farm_id, user.id)):
            raise NotFound("Farm not found")
    caps = set(MEMBER_CAPS[member.role])
    if member.role == MEMBER_MANAGER and member.can_view_finance:
        caps.add(CAP_FINANCE)
    shed_ids = {s.shed_id for s in member.shed_access} or None
    return FarmAccess(farm, user, member.role, caps, shed_ids)


def accessible_farm_ids(db: Session, user: User) -> list[int]:
    if is_admin(user):
        return list(db.scalars(select(Farm.id).where(Farm.status == "active")))
    rows = db.execute(
        select(FarmMember.farm_id, FarmMember.role)
        .join(Farm, Farm.id == FarmMember.farm_id)
        .where(FarmMember.user_id == user.id, FarmMember.is_active, Farm.status == "active")
    ).all()
    if not any(role == "veterinarian" for _, role in rows):
        return [fid for fid, _ in rows]
    from app.services.vet import active_link, link_in_force
    return [fid for fid, role in rows if role != "veterinarian" or link_in_force(active_link(db, fid, user.id))]


def get_shed_in_farm(db: Session, access: FarmAccess, shed_id: int) -> Shed:
    shed = db.get(Shed, shed_id)
    if not shed or shed.farm_id != access.farm.id:
        raise NotFound("Shed not found")
    access.check_shed(shed_id)
    return shed


def get_batch_in_farm(db: Session, access: FarmAccess, batch_id: int) -> Batch:
    batch = db.get(Batch, batch_id)
    if not batch or batch.farm_id != access.farm.id:
        raise NotFound("Batch not found")
    access.check_shed(batch.shed_id)
    return batch


def client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


def hide_money(access: FarmAccess, obj, *fields: str):
    """Blank cost/price fields on an output schema for members who may not see finance (workers, vets,
    managers without finance access). Works on Pydantic output objects and plain dicts — never pass ORM rows."""
    from app.core.permissions import CAP_FINANCE
    if access.can(CAP_FINANCE):
        return obj
    for f in fields:
        if isinstance(obj, dict):
            if f in obj:
                obj[f] = None
        else:
            setattr(obj, f, None)
    return obj
