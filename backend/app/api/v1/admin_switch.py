"""Admin testing tools: "View as role" (preview) and "Log in as user" (short-lived support session).

View as: the admin's own token plus an X-Ovelo-View-As header (handled in api/deps.py); the endpoints here only
record when a preview starts and ends. Log in as: a separate, short-lived access token that names both the user
and the admin, with no refresh token. Neither is ever available to non-admins, and both can be turned off with
ADMIN_IMPERSONATION_ENABLED.
"""
from datetime import timedelta
from typing import Literal

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.api.deps import DB, AdminUser, CurrentUser, client_ip, switch_of
from app.api.v1.auth import user_out
from app.core.config import settings
from app.core.errors import DomainError, Forbidden, NotFound
from app.core.permissions import ADMIN
from app.core.security import create_impersonation_token, hash_token, new_opaque_token, utcnow
from app.models import AuditLog, Farm, User, UserSession
from app.services import audit

router = APIRouter(prefix="/admin", tags=["admin"])

SWITCH_ACTIONS = ("admin.view_as.start", "admin.view_as.end", "admin.impersonate.start", "admin.impersonate.end")
VIEW_ROLES = ("farm_owner", "farm_manager", "worker", "veterinarian", "buyer", "seller")


def _enabled() -> None:
    if not settings.impersonation_enabled:
        raise Forbidden("Admin testing tools are turned off on this server (ADMIN_IMPERSONATION_ENABLED)")


# ------------------------------------------------------------------ view as role


class PreviewIn(BaseModel):
    role: Literal[VIEW_ROLES]  # type: ignore[valid-type]
    farm_id: int | None = None


@router.post("/view-as", status_code=204)
def start_preview(body: PreviewIn, admin: AdminUser, request: Request, db: DB):
    """Records that the admin started previewing a role. The preview itself is the request header."""
    _enabled()
    if body.farm_id is not None and not db.get(Farm, body.farm_id):
        raise NotFound("Farm not found")
    audit.record(db, user_id=admin.id, action="admin.view_as.start", entity_type="role", entity_id=body.role,
                 farm_id=body.farm_id, after={"role": body.role, "farm_id": body.farm_id}, ip=client_ip(request))
    db.commit()


@router.post("/view-as/end", status_code=204)
def end_preview(admin: AdminUser, request: Request, db: DB, role: str | None = None):
    audit.record(db, user_id=admin.id, action="admin.view_as.end", entity_type="role", entity_id=role,
                 ip=client_ip(request))
    db.commit()


# ------------------------------------------------------------------ log in as user


class ImpersonateIn(BaseModel):
    reason: str | None = Field(default=None, max_length=300)


@router.post("/impersonate/{user_id}")
def start_impersonation(user_id: int, body: ImpersonateIn, admin: AdminUser, request: Request, db: DB):
    _enabled()
    target = db.get(User, user_id)
    if not target:
        raise NotFound("User not found")
    if target.id == admin.id:
        raise DomainError("You are already signed in as yourself")
    if ADMIN in target.role_codes:
        raise Forbidden("Admins can't log in as other admins")
    if not target.is_active:
        raise DomainError("This account is deactivated")
    expires = utcnow() + timedelta(minutes=settings.IMPERSONATION_MINUTES)
    # A session row of its own, so ending it (or the user signing out everywhere) stops the token at once.
    # The refresh token is random and never handed out: the session can't be extended.
    session = UserSession(user_id=target.id, refresh_token_hash=hash_token(new_opaque_token()),
                          device_name=f"Ovelo support: {admin.full_name}"[:120],
                          user_agent=(request.headers.get("user-agent") or "")[:300], ip_address=client_ip(request),
                          expires_at=expires)
    db.add(session)
    db.flush()
    token = create_impersonation_token(target.id, session.id, admin.id, request.state.session_id,
                                       settings.IMPERSONATION_MINUTES)
    audit.record(db, user_id=admin.id, action="admin.impersonate.start", entity_type="user", entity_id=target.id,
                 after={"reason": (body.reason or "").strip() or None, "session_id": session.id,
                        "expires_at": expires.isoformat(), "target_name": target.full_name},
                 ip=client_ip(request))
    db.commit()
    return {"access_token": token, "expires_at": expires.isoformat(), "expires_in": settings.IMPERSONATION_MINUTES * 60,
            "user": user_out(target)}


@router.post("/impersonate-end", status_code=204)
def end_impersonation(user: CurrentUser, request: Request, db: DB):
    """Called with the support-session token. Ends it at once; the admin's own session is untouched."""
    sw = switch_of(user)
    if not sw or sw.mode != "impersonate":
        raise DomainError("No support session to end")
    s = db.get(UserSession, request.state.session_id)
    if s and s.revoked_at is None:
        s.revoked_at = utcnow()
    audit.record(db, user_id=sw.real_admin_id, action="admin.impersonate.end", entity_type="user", entity_id=user.id,
                 after={"session_id": request.state.session_id}, ip=client_ip(request))
    db.commit()


# ------------------------------------------------------------------ history


@router.get("/switch-sessions")
def switch_sessions(admin: AdminUser, db: DB, limit: int = Query(30, le=200)):
    rows = db.scalars(select(AuditLog).where(AuditLog.action.in_(SWITCH_ACTIONS))
                      .order_by(AuditLog.id.desc()).limit(limit)).all()
    names = dict(db.execute(select(User.id, User.full_name).where(User.id.in_(
        {r.user_id for r in rows if r.user_id} | {int(r.entity_id) for r in rows
                                                  if r.entity_type == "user" and (r.entity_id or "").isdigit()}))).all())
    farms = dict(db.execute(select(Farm.id, Farm.name).where(Farm.id.in_({r.farm_id for r in rows if r.farm_id}))).all())
    out = []
    for r in rows:
        after = r.after or {}
        target = None
        if r.entity_type == "user" and (r.entity_id or "").isdigit():
            target = names.get(int(r.entity_id)) or after.get("target_name")
        out.append({"id": r.id, "action": r.action, "admin": names.get(r.user_id), "admin_id": r.user_id,
                    "role": r.entity_id if r.entity_type == "role" else None, "target_user": target,
                    "farm": farms.get(r.farm_id) if r.farm_id else None, "reason": after.get("reason"),
                    "created_at": r.created_at.isoformat()})
    return out


@router.get("/switched-writes")
def switched_writes(admin: AdminUser, db: DB, limit: int = Query(50, le=200)):
    """Every change made while an admin was viewing as a role or logged in as a user."""
    rows = db.scalars(select(AuditLog).where(AuditLog.action == "admin.switched_write")
                      .order_by(AuditLog.id.desc()).limit(limit)).all()
    return [{"id": r.id, "admin_id": r.user_id, **(r.after or {}), "created_at": r.created_at.isoformat()} for r in rows]
