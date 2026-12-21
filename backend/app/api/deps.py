"""Request dependencies: DB session, current user, global permission checks and farm-scoped access."""
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Annotated

import jwt
from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import Forbidden, NotFound, Unauthorized
from app.core.config import settings
from app.core.permissions import ADMIN, CAP_FINANCE, MEMBER_CAPS, MEMBER_MANAGER, ROLE_CODES, ROLE_PERMISSIONS
from app.core.security import decode_access_token, utcnow
from app.db.session import get_db
from app.models import Batch, Farm, FarmMember, Shed, User, UserSession

DB = Annotated[Session, Depends(get_db)]
bearer = HTTPBearer(auto_error=False)


VIEW_AS_HEADER = "X-Ovelo-View-As"
VIEW_FARM_HEADER = "X-Ovelo-View-Farm"
# Farm-level role a previewing admin gets on the farm they picked.
VIEW_AS_MEMBER_ROLE = {"farm_owner": "owner", "farm_manager": "manager", "worker": "worker",
                       "veterinarian": "veterinarian"}


@dataclass
class Switch:
    """An admin acting as someone else for this request: previewing a role, or logged in as a user."""
    mode: str  # "view_as" | "impersonate"
    real_admin_id: int
    real_admin_name: str
    role: str | None = None  # view_as: the previewed role
    farm_id: int | None = None  # view_as: the farm picked for farm roles (None = no farm)
    expires_at: datetime | None = None  # impersonate: when the token stops working


def switch_of(user_or_request) -> Switch | None:
    if isinstance(user_or_request, Request):
        return getattr(user_or_request.state, "switch", None)
    return user_or_request.__dict__.get("_switch")


def _session_ok(s: UserSession | None) -> bool:
    return bool(s and s.revoked_at is None and s.expires_at >= utcnow())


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
    if not _session_ok(session):
        raise Unauthorized("Session ended. Please sign in again.")
    user = db.get(User, int(payload["sub"]))
    if not user or not user.is_active:
        raise Unauthorized("Account inactive")
    request.state.user_id = user.id
    request.state.session_id = session.id
    switch = None
    if payload.get("imp"):
        # "Log in as": valid only while the feature is on and the admin who started it is still an admin
        # with a live session of their own.
        admin = db.get(User, int(payload["imp"]))
        if (not settings.impersonation_enabled or not admin or not admin.is_active or ADMIN not in admin.role_codes
                or not _session_ok(db.get(UserSession, payload.get("imp_sid"))) or ADMIN in user.role_codes):
            raise Unauthorized("This support session has ended")
        switch = Switch("impersonate", admin.id, admin.full_name,
                        expires_at=datetime.fromtimestamp(payload["exp"], tz=timezone.utc))
    else:
        role = (request.headers.get(VIEW_AS_HEADER) or "").strip()
        # Ignored for everyone except admins: the header can only ever narrow what an admin sees.
        if role and settings.impersonation_enabled and ADMIN in user.role_codes and role in ROLE_CODES and role != ADMIN:
            farm_id = None
            raw = (request.headers.get(VIEW_FARM_HEADER) or "").strip()
            if role in VIEW_AS_MEMBER_ROLE and raw.isdigit():
                farm = db.get(Farm, int(raw))
                farm_id = farm.id if farm and farm.status == "active" else None
            switch = Switch("view_as", user.id, user.full_name, role=role, farm_id=farm_id)
            user.__dict__["_role_override"] = [role]
    if switch:
        user.__dict__["_switch"] = switch
        request.state.switch = switch
        request.state.effective_role = switch.role
    return user


def forbid_while_switched(user: User, what: str) -> None:
    """Sensitive account and money actions are never done on someone else's behalf."""
    if switch_of(user):
        raise Forbidden(f"{what} is blocked while you are viewing as another role or logged in as another user")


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
    sw = switch_of(user)
    if sw and sw.mode == "view_as":
        # Previewing a farm role: exactly that role's caps, and only on the farm the admin picked.
        member_role = VIEW_AS_MEMBER_ROLE.get(sw.role or "")
        if not member_role or sw.farm_id != farm_id:
            raise NotFound("Farm not found")
        return FarmAccess(farm, user, member_role, set(MEMBER_CAPS[member_role]))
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
    sw = switch_of(user)
    if sw and sw.mode == "view_as":
        return [sw.farm_id] if sw.farm_id and sw.role in VIEW_AS_MEMBER_ROLE else []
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
