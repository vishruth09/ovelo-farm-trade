"""Authentication: registration, login, token refresh, logout, sessions, password reset, email/phone verification,
profile management."""
from datetime import datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.api.deps import DB, CurrentUser, client_ip, forbid_while_switched, switch_of, user_permissions
from app.core.config import settings
from app.core.errors import Conflict, DomainError, NotFound, Unauthorized
from app.core.google import verify_google_credential
from app.core.permissions import SELF_SERVICE_ROLES
from app.core.ratelimit import rate_limit
from app.core.security import (
    create_access_token, hash_password, hash_token, new_numeric_code, new_opaque_token, utcnow, verify_password,
)
from app.models import Role, User, UserRole, UserSession, VerificationToken, Verification
from app.schemas.common import ORM
from app.services import audit
from app.services.notifications import send_code

router = APIRouter(prefix="/auth", tags=["auth"])

PHONE_PATTERN = r"^\+?[0-9]{10,15}$"


class RegisterIn(BaseModel):
    full_name: str = Field(min_length=2, max_length=150)
    email: EmailStr | None = None
    phone: str | None = Field(default=None, pattern=PHONE_PATTERN)
    password: str = Field(min_length=8, max_length=128)
    roles: list[Literal["farm_owner", "buyer", "seller", "veterinarian", "worker"]] = Field(min_length=1)
    preferred_language: str = "en"
    device_name: str | None = Field(default=None, max_length=120)

    @model_validator(mode="after")
    def _contact(self):
        if not self.email and not self.phone:
            raise ValueError("Provide an email or phone number")
        return self

    @field_validator("password")
    @classmethod
    def _strength(cls, v: str) -> str:
        if v.isdigit() or v.isalpha():
            raise ValueError("Password must contain letters and numbers")
        return v


class LoginIn(BaseModel):
    identifier: str = Field(min_length=3, max_length=255, description="Email or phone")
    password: str = Field(min_length=1, max_length=128)
    device_name: str | None = Field(default=None, max_length=120)


class RefreshIn(BaseModel):
    refresh_token: str


class UserOut(ORM):
    id: int
    full_name: str
    email: str | None
    phone: str | None
    email_verified_at: datetime | None
    phone_verified_at: datetime | None
    preferred_language: str
    has_password: bool = True
    google_linked: bool = False
    roles: list[str] = []
    permissions: list[str] = []
    created_at: datetime
    # Set only while an admin is viewing as a role or logged in as this user.
    switch: dict | None = None
    can_switch: bool = False  # admin, and the feature is enabled


class TokenOut(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserOut


def user_out(user: User) -> UserOut:
    return UserOut(id=user.id, full_name=user.full_name, email=user.email, phone=user.phone,
                   email_verified_at=user.email_verified_at, phone_verified_at=user.phone_verified_at,
                   preferred_language=user.preferred_language, created_at=user.created_at,
                   has_password=bool(user.password_hash), google_linked=bool(user.google_sub),
                   roles=user.role_codes, permissions=sorted(user_permissions(user)),
                   switch=_switch_out(user), can_switch=_can_switch(user))


def _can_switch(user: User) -> bool:
    sw = switch_of(user)
    return settings.impersonation_enabled and (
        (sw is not None and sw.mode == "view_as") or (sw is None and "admin" in user.role_codes))


def _switch_out(user: User) -> dict | None:
    sw = switch_of(user)
    if sw is None:
        return None
    return {"mode": sw.mode, "role": sw.role, "farm_id": sw.farm_id, "real_admin_id": sw.real_admin_id,
            "real_admin_name": sw.real_admin_name,
            "expires_at": sw.expires_at.isoformat() if sw.expires_at else None}


def _issue_tokens(db: Session, user: User, request: Request, device_name: str | None) -> TokenOut:
    refresh = new_opaque_token()
    session = UserSession(
        user_id=user.id,
        refresh_token_hash=hash_token(refresh),
        device_name=device_name,
        user_agent=(request.headers.get("user-agent") or "")[:300],
        ip_address=client_ip(request),
        expires_at=utcnow() + timedelta(days=settings.REFRESH_TOKEN_DAYS),
    )
    db.add(session)
    db.flush()
    access = create_access_token(user.id, session.id, user.role_codes)
    return TokenOut(
        access_token=access, refresh_token=refresh, expires_in=settings.ACCESS_TOKEN_MINUTES * 60, user=user_out(user)
    )


def grant_role(db: Session, user: User, code: str) -> None:
    role = db.scalar(select(Role).where(Role.code == code))
    if role is None:
        raise DomainError(f"Unknown role {code}")
    if code not in user.role_codes:
        user.roles.append(UserRole(role=role))


def find_user_by_identifier(db: Session, identifier: str) -> User | None:
    ident = identifier.strip()
    if "@" in ident:
        return db.scalar(select(User).where(func.lower(User.email) == ident.lower()))
    return db.scalar(select(User).where(User.phone == ident))


@router.post("/register", response_model=TokenOut, status_code=201, dependencies=[Depends(rate_limit("register"))])
def register(body: RegisterIn, request: Request, db: DB):
    if body.email and db.scalar(select(User.id).where(func.lower(User.email) == body.email.lower())):
        raise Conflict("An account with this email already exists")
    if body.phone and db.scalar(select(User.id).where(User.phone == body.phone)):
        raise Conflict("An account with this phone number already exists")
    user = User(
        full_name=body.full_name.strip(),
        email=body.email.lower() if body.email else None,
        phone=body.phone,
        password_hash=hash_password(body.password),
        preferred_language=body.preferred_language,
    )
    db.add(user)
    db.flush()
    for code in set(body.roles):
        grant_role(db, user, code)
    db.flush()
    db.refresh(user)
    audit.record(db, user_id=user.id, action="user.register", entity_type="user", entity_id=user.id,
                 after={"roles": user.role_codes}, ip=client_ip(request))
    tokens = _issue_tokens(db, user, request, body.device_name)
    db.commit()
    return tokens


@router.post("/login", response_model=TokenOut, dependencies=[Depends(rate_limit("login"))])
def login(body: LoginIn, request: Request, db: DB):
    user = find_user_by_identifier(db, body.identifier)
    if not user or not verify_password(body.password, user.password_hash):
        raise Unauthorized("Incorrect email/phone or password")
    if not user.is_active:
        raise Unauthorized("This account has been deactivated")
    user.last_login_at = utcnow()
    audit.record(db, user_id=user.id, action="user.login", entity_type="user", entity_id=user.id, ip=client_ip(request))
    tokens = _issue_tokens(db, user, request, body.device_name)
    db.commit()
    return tokens


class ProvidersOut(BaseModel):
    google_client_id: str | None


@router.get("/providers", response_model=ProvidersOut)
def providers():
    """Public sign-in configuration for the login page (the Google client ID is a public value)."""
    return ProvidersOut(google_client_id=settings.GOOGLE_CLIENT_ID or None)


class GoogleIn(BaseModel):
    credential: str = Field(min_length=20, max_length=4096, description="Google ID token from Google Identity Services")
    # Only needed when this Google account has no Ovelo account yet (sign-up).
    roles: list[Literal["farm_owner", "buyer", "seller", "veterinarian", "worker"]] | None = None
    device_name: str | None = Field(default=None, max_length=120)


@router.post("/google", response_model=TokenOut, dependencies=[Depends(rate_limit("login"))])
def google_sign_in(body: GoogleIn, request: Request, db: DB):
    """Sign in or sign up with a verified Google account.

    Existing account with the same Google id → sign in. Existing account with the same (Google-verified) email →
    link Google to it and sign in. Otherwise a new account is created, which requires roles; without roles the
    API answers 409 `registration_required` so the client can ask the user what they are.
    """
    claims = verify_google_credential(body.credential)
    sub, email = claims["sub"], claims["email"].lower()
    user = db.scalar(select(User).where(User.google_sub == sub))
    action = "user.login_google"
    if user is None:
        user = db.scalar(select(User).where(func.lower(User.email) == email))
        if user is not None:
            if user.google_sub and user.google_sub != sub:
                raise Conflict("This email is already linked to a different Google account.")
            user.google_sub = sub
            user.email_verified_at = user.email_verified_at or utcnow()
            action = "user.link_google"
    if user is None:
        if not body.roles:
            raise DomainError("No Ovelo account exists for this Google account yet. Choose what you are to create one.",
                              code="registration_required", status_code=409)
        name = (claims.get("name") or email.split("@")[0]).strip()[:150]
        user = User(full_name=name if len(name) >= 2 else email, email=email, password_hash=None,
                    google_sub=sub, email_verified_at=utcnow())
        db.add(user)
        db.flush()
        for code in set(body.roles):
            grant_role(db, user, code)
        db.flush()
        db.refresh(user)
        action = "user.register_google"
    if not user.is_active:
        raise Unauthorized("This account has been deactivated")
    user.last_login_at = utcnow()
    audit.record(db, user_id=user.id, action=action, entity_type="user", entity_id=user.id,
                 after={"roles": user.role_codes} if action == "user.register_google" else None, ip=client_ip(request))
    tokens = _issue_tokens(db, user, request, body.device_name)
    db.commit()
    return tokens


@router.post("/refresh", response_model=TokenOut, dependencies=[Depends(rate_limit("refresh", 60))])
def refresh(body: RefreshIn, db: DB):
    session = db.scalar(
        select(UserSession).where(UserSession.refresh_token_hash == hash_token(body.refresh_token)).with_for_update()
    )
    if not session or session.revoked_at or session.expires_at < utcnow():
        raise Unauthorized("Session expired. Please sign in again.")
    user = db.get(User, session.user_id)
    if not user or not user.is_active:
        raise Unauthorized("Account inactive")
    new_refresh = new_opaque_token()  # rotate refresh token on every use
    session.refresh_token_hash = hash_token(new_refresh)
    session.last_used_at = utcnow()
    access = create_access_token(user.id, session.id, user.role_codes)
    db.commit()
    return TokenOut(access_token=access, refresh_token=new_refresh, expires_in=settings.ACCESS_TOKEN_MINUTES * 60,
                    user=user_out(user))


@router.post("/logout", status_code=204)
def logout(user: CurrentUser, request: Request, db: DB):
    s = db.get(UserSession, request.state.session_id)
    if s and s.revoked_at is None:
        s.revoked_at = utcnow()
    audit.record(db, user_id=user.id, action="user.logout", entity_type="user", entity_id=user.id)
    db.commit()


@router.get("/me", response_model=UserOut)
def me(user: CurrentUser):
    return user_out(user)


class ProfileUpdate(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=150)
    preferred_language: str | None = None
    email: EmailStr | None = None
    phone: str | None = Field(default=None, pattern=PHONE_PATTERN)


@router.patch("/me", response_model=UserOut)
def update_me(body: ProfileUpdate, user: CurrentUser, db: DB):
    before = audit.snapshot(user)
    data = body.model_dump(exclude_unset=True)
    if data.get("email") is not None or data.get("phone") is not None:
        forbid_while_switched(user, "Changing email or phone")
    if "email" in data and data["email"] and data["email"].lower() != (user.email or ""):
        if db.scalar(select(User.id).where(func.lower(User.email) == data["email"].lower(), User.id != user.id)):
            raise Conflict("Email already in use")
        user.email = data["email"].lower()
        user.email_verified_at = None  # changing email requires re-verification
    if "phone" in data and data["phone"] and data["phone"] != user.phone:
        if db.scalar(select(User.id).where(User.phone == data["phone"], User.id != user.id)):
            raise Conflict("Phone already in use")
        user.phone = data["phone"]
        user.phone_verified_at = None
    if data.get("full_name"):
        user.full_name = data["full_name"].strip()
    if data.get("preferred_language"):
        user.preferred_language = data["preferred_language"]
    db.flush()
    audit.record(db, user_id=user.id, action="user.update_profile", entity_type="user", entity_id=user.id,
                 before=before, after=audit.snapshot(user))
    db.commit()
    return user_out(user)


class RoleAddIn(BaseModel):
    role: Literal["farm_owner", "buyer", "seller", "veterinarian", "worker"]


@router.post("/me/roles", response_model=UserOut)
def add_my_role(body: RoleAddIn, user: CurrentUser, db: DB):
    forbid_while_switched(user, "Changing account roles")
    if body.role not in SELF_SERVICE_ROLES:
        raise DomainError("This role cannot be self-assigned")
    grant_role(db, user, body.role)
    audit.record(db, user_id=user.id, action="user.add_role", entity_type="user", entity_id=user.id,
                 after={"role": body.role})
    db.commit()
    db.refresh(user)
    return user_out(user)


class PasswordChangeIn(BaseModel):
    current_password: str | None = None  # not needed when the account has no password yet (Google sign-up)
    new_password: str = Field(min_length=8, max_length=128)

    @field_validator("new_password")
    @classmethod
    def _strength(cls, v: str) -> str:
        if v.isdigit() or v.isalpha():
            raise ValueError("Password must contain letters and numbers")
        return v


@router.post("/change-password", status_code=204)
def change_password(body: PasswordChangeIn, user: CurrentUser, request: Request, db: DB):
    forbid_while_switched(user, "Changing the password")
    if user.password_hash and not verify_password(body.current_password or "", user.password_hash):
        raise DomainError("Current password is incorrect")
    user.password_hash = hash_password(body.new_password)
    # Revoke every other session
    db.execute(
        update(UserSession)
        .where(UserSession.user_id == user.id, UserSession.id != request.state.session_id,
               UserSession.revoked_at.is_(None))
        .values(revoked_at=utcnow())
    )
    audit.record(db, user_id=user.id, action="user.change_password", entity_type="user", entity_id=user.id)
    db.commit()


class SessionOut(ORM):
    id: int
    device_name: str | None
    user_agent: str | None
    ip_address: str | None
    created_at: datetime
    last_used_at: datetime
    expires_at: datetime
    current: bool = False


@router.get("/sessions", response_model=list[SessionOut])
def list_sessions(user: CurrentUser, request: Request, db: DB):
    rows = db.scalars(
        select(UserSession)
        .where(UserSession.user_id == user.id, UserSession.revoked_at.is_(None), UserSession.expires_at > utcnow())
        .order_by(UserSession.last_used_at.desc())
    ).all()
    out = []
    for r in rows:
        o = SessionOut.model_validate(r)
        o.current = r.id == request.state.session_id
        out.append(o)
    return out


@router.delete("/sessions/{session_id}", status_code=204)
def revoke_session(session_id: int, user: CurrentUser, db: DB):
    forbid_while_switched(user, "Signing out devices")
    s = db.get(UserSession, session_id)
    if not s or s.user_id != user.id:
        raise NotFound("Session not found")
    s.revoked_at = s.revoked_at or utcnow()
    audit.record(db, user_id=user.id, action="user.revoke_session", entity_type="user_session", entity_id=s.id)
    db.commit()


# ---------- One-time tokens: password reset, email & phone verification ----------

class DevCodeOut(BaseModel):
    detail: str
    dev_code: str | None = None  # only returned outside production, for local testing


def _create_token(db: Session, user: User, purpose: str, target: str | None, minutes: int, numeric: bool) -> str:
    # Invalidate earlier unused tokens for the same purpose
    db.execute(
        update(VerificationToken)
        .where(VerificationToken.user_id == user.id, VerificationToken.purpose == purpose,
               VerificationToken.used_at.is_(None))
        .values(used_at=utcnow())
    )
    raw = new_numeric_code() if numeric else new_opaque_token()
    db.add(VerificationToken(user_id=user.id, purpose=purpose, target=target, token_hash=hash_token(f"{user.id}:{raw}"),
                             expires_at=utcnow() + timedelta(minutes=minutes)))
    return raw


def _consume_token(db: Session, user: User, purpose: str, raw: str) -> VerificationToken:
    tok = db.scalar(
        select(VerificationToken).where(
            VerificationToken.user_id == user.id, VerificationToken.purpose == purpose,
            VerificationToken.used_at.is_(None),
        ).order_by(VerificationToken.id.desc()).with_for_update()
    )
    if not tok or tok.expires_at < utcnow():
        raise DomainError("Code expired or invalid. Request a new one.")
    if tok.attempts >= 5:
        tok.used_at = utcnow()
        db.commit()
        raise DomainError("Too many attempts. Request a new code.")
    if tok.token_hash != hash_token(f"{user.id}:{raw.strip()}"):
        tok.attempts += 1
        db.commit()
        raise DomainError("Incorrect code")
    tok.used_at = utcnow()
    return tok


def _dev(code: str) -> str | None:
    return None if settings.is_production else code


class ResetRequestIn(BaseModel):
    identifier: str


class ResetConfirmIn(BaseModel):
    identifier: str
    code: str
    new_password: str = Field(min_length=8, max_length=128)


@router.post("/password-reset/request", response_model=DevCodeOut, dependencies=[Depends(rate_limit("reset", 5))])
def password_reset_request(body: ResetRequestIn, db: DB):
    user = find_user_by_identifier(db, body.identifier)
    generic = "If an account exists, a reset code has been sent."
    if not user:
        return DevCodeOut(detail=generic)
    code = _create_token(db, user, "password_reset", body.identifier, settings.PASSWORD_RESET_MINUTES, numeric=True)
    db.commit()
    send_code(user, "email" if "@" in body.identifier else "sms", "password reset", code)
    return DevCodeOut(detail=generic, dev_code=_dev(code))


@router.post("/password-reset/confirm", status_code=204, dependencies=[Depends(rate_limit("reset-confirm", 10))])
def password_reset_confirm(body: ResetConfirmIn, db: DB):
    user = find_user_by_identifier(db, body.identifier)
    if not user:
        raise DomainError("Code expired or invalid. Request a new one.")
    _consume_token(db, user, "password_reset", body.code)
    user.password_hash = hash_password(body.new_password)
    db.execute(update(UserSession).where(UserSession.user_id == user.id, UserSession.revoked_at.is_(None))
               .values(revoked_at=utcnow()))
    audit.record(db, user_id=user.id, action="user.password_reset", entity_type="user", entity_id=user.id)
    db.commit()


class CodeIn(BaseModel):
    code: str = Field(min_length=4, max_length=100)


@router.post("/verify/{channel}/request", response_model=DevCodeOut, dependencies=[Depends(rate_limit("verify", 5))])
def verification_request(channel: Literal["email", "phone"], user: CurrentUser, db: DB):
    forbid_while_switched(user, "Verifying email or phone")
    target = user.email if channel == "email" else user.phone
    if not target:
        raise DomainError(f"Add a {channel} to your profile first")
    code = _create_token(db, user, f"{channel}_verify", target, settings.VERIFICATION_CODE_MINUTES, numeric=True)
    db.commit()
    send_code(user, "email" if channel == "email" else "sms", f"{channel} verification", code)
    return DevCodeOut(detail=f"Verification code sent to your {channel}", dev_code=_dev(code))


@router.post("/verify/{channel}/confirm", response_model=UserOut)
def verification_confirm(channel: Literal["email", "phone"], body: CodeIn, user: CurrentUser, db: DB):
    forbid_while_switched(user, "Verifying email or phone")
    tok = _consume_token(db, user, f"{channel}_verify", body.code)
    target = user.email if channel == "email" else user.phone
    if tok.target != target:
        raise DomainError("Your contact details changed. Request a new code.")
    now = utcnow()
    if channel == "email":
        user.email_verified_at = now
    else:
        user.phone_verified_at = now
    db.add(Verification(user_id=user.id, verification_type=channel, status="approved", method="otp",
                        reviewed_at=now))
    audit.record(db, user_id=user.id, action=f"user.verify_{channel}", entity_type="user", entity_id=user.id)
    db.commit()
    return user_out(user)
