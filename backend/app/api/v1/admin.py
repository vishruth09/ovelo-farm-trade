"""Ovelo admin: users, farms, moderation, verification, disputes, payments, ledger, anomalies, audit, settings."""
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select

from app.api.deps import DB, AdminUser
from app.api.v1.auth import grant_role, user_out
from app.core.errors import DomainError, NotFound
from app.core.permissions import ROLE_CODES
from app.core.security import utcnow
from app.models import (
    Alert, AuditLog, Batch, Dispute, Farm, Listing, Order, PaymentReference, PlatformSetting, Review, Role, Transaction,
    User, UserRole, UserSession, Verification,
)
from app.services import audit
from app.services.notifications import notify
from app.services.orders import transition

router = APIRouter(prefix="/admin", tags=["admin"])


@router.get("/overview")
def overview(admin: AdminUser, db: DB):
    def count(model, *where):
        return db.scalar(select(func.count()).select_from(model).where(*where)) or 0
    return {
        "users": count(User), "active_users": count(User, User.is_active),
        "farms": count(Farm, Farm.status == "active"), "active_batches": count(Batch, Batch.status == "active"),
        "active_listings": count(Listing, Listing.status == "active"),
        "orders_open": count(Order, Order.status.not_in(("COMPLETED", "REJECTED", "CANCELLED", "REFUNDED"))),
        "orders_completed": count(Order, Order.status == "COMPLETED"),
        "pending_verifications": count(Verification, Verification.status == "pending"),
        "open_disputes": count(Dispute, Dispute.status.in_(("open", "under_review"))),
        "flagged_reviews": count(Review, Review.status == "flagged"),
        "anomaly_signals": count(Alert, Alert.category == "transaction_anomaly", Alert.status != "resolved"),
        "ledger_value": str(db.scalar(select(func.coalesce(func.sum(Transaction.line_total), 0)))),
    }


@router.get("/users")
def users(admin: AdminUser, db: DB, q: str | None = None, role: str | None = None, limit: int = Query(50, le=200),
          offset: int = 0):
    stmt = select(User)
    if q:
        like = f"%{q}%"
        stmt = stmt.where(or_(User.full_name.ilike(like), User.email.ilike(like), User.phone.ilike(like)))
    if role:
        stmt = stmt.where(User.id.in_(select(UserRole.user_id).join(Role).where(Role.code == role)))
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = db.scalars(stmt.order_by(User.id.desc()).limit(limit).offset(offset)).all()
    return {"total": total, "items": [{**user_out(u).model_dump(mode="json"), "is_active": u.is_active,
                                       "last_login_at": u.last_login_at} for u in rows]}


class RoleChange(BaseModel):
    role: Literal[ROLE_CODES]  # type: ignore[valid-type]
    action: Literal["grant", "revoke"]


@router.post("/users/{user_id}/roles")
def change_role(user_id: int, body: RoleChange, admin: AdminUser, db: DB):
    u = db.get(User, user_id)
    if not u:
        raise NotFound("User not found")
    if body.action == "grant":
        grant_role(db, u, body.role)
    else:
        if u.id == admin.id and body.role == "admin":
            raise DomainError("You cannot remove your own admin role")
        u.roles = [ur for ur in u.roles if ur.role.code != body.role]
    audit.record(db, user_id=admin.id, action=f"admin.role_{body.action}", entity_type="user", entity_id=u.id,
                 after={"role": body.role})
    db.commit()
    db.refresh(u)
    return user_out(u)


class ActiveIn(BaseModel):
    is_active: bool
    reason: str = Field(min_length=3, max_length=500)


@router.post("/users/{user_id}/active")
def set_active(user_id: int, body: ActiveIn, admin: AdminUser, db: DB):
    u = db.get(User, user_id)
    if not u or u.id == admin.id:
        raise DomainError("Invalid user")
    u.is_active = body.is_active
    if not body.is_active:
        for s in db.scalars(select(UserSession).where(UserSession.user_id == u.id, UserSession.revoked_at.is_(None))):
            s.revoked_at = utcnow()
    audit.record(db, user_id=admin.id, action="admin.user_active", entity_type="user", entity_id=u.id,
                 after={"is_active": body.is_active, "reason": body.reason})
    db.commit()
    return {"id": u.id, "is_active": u.is_active}


@router.get("/farms")
def farms(admin: AdminUser, db: DB, q: str | None = None, limit: int = Query(50, le=200), offset: int = 0):
    stmt = select(Farm, User.full_name).join(User, User.id == Farm.owner_id)
    if q:
        stmt = stmt.where(or_(Farm.name.ilike(f"%{q}%"), Farm.district.ilike(f"%{q}%")))
    rows = db.execute(stmt.order_by(Farm.id.desc()).limit(limit).offset(offset)).all()
    active = dict(db.execute(select(Batch.farm_id, func.count(Batch.id)).where(Batch.status == "active")
                             .group_by(Batch.farm_id)).all())
    return [{"id": f.id, "name": f.name, "owner": owner, "district": f.district, "state": f.state,
             "poultry_type": f.poultry_type, "farm_type": f.farm_type, "status": f.status,
             "active_batches": active.get(f.id, 0), "created_at": f.created_at.isoformat()} for f, owner in rows]


# ------------------------------------------------------------------ moderation


@router.get("/listings")
def listings(admin: AdminUser, db: DB, status: str | None = None, limit: int = Query(100, le=500)):
    stmt = select(Listing, User.full_name).join(User, User.id == Listing.seller_id)
    if status:
        stmt = stmt.where(Listing.status == status)
    return [{"id": l.id, "title": l.title, "seller_id": l.seller_id, "seller_name": name, "category": l.category,
             "price_per_unit": str(l.price_per_unit), "unit": l.unit, "status": l.status,
             "moderation_note": l.moderation_note, "created_at": l.created_at.isoformat()}
            for l, name in db.execute(stmt.order_by(Listing.id.desc()).limit(limit)).all()]


class ModerateIn(BaseModel):
    action: Literal["remove", "restore"]
    note: str = Field(min_length=3, max_length=1000)


@router.post("/listings/{listing_id}/moderate")
def moderate_listing(listing_id: int, body: ModerateIn, admin: AdminUser, db: DB):
    l = db.get(Listing, listing_id)
    if not l:
        raise NotFound("Listing not found")
    prev = l.status
    l.status = "removed" if body.action == "remove" else "paused"
    l.moderation_note = body.note
    audit.record(db, user_id=admin.id, action=f"admin.listing_{body.action}", entity_type="listing", entity_id=l.id,
                 before={"status": prev}, after={"status": l.status, "note": body.note})
    notify(db, l.seller_id, "moderation", f"Listing '{l.title}' was {body.action}d", body.note)
    db.commit()
    return {"id": l.id, "status": l.status}


@router.get("/reviews")
def reviews(admin: AdminUser, db: DB, status: str | None = None):
    stmt = select(Review)
    if status:
        stmt = stmt.where(Review.status == status)
    return [{"id": r.id, "order_id": r.order_id, "seller_id": r.seller_id, "reviewer_id": r.reviewer_id,
             "overall": r.overall, "comment": r.comment, "status": r.status, "moderation_note": r.moderation_note}
            for r in db.scalars(stmt.order_by(Review.id.desc()).limit(200))]


class ReviewModIn(BaseModel):
    status: Literal["visible", "hidden", "flagged"]
    note: str | None = None


@router.post("/reviews/{review_id}/moderate")
def moderate_review(review_id: int, body: ReviewModIn, admin: AdminUser, db: DB):
    r = db.get(Review, review_id)
    if not r:
        raise NotFound("Review not found")
    r.status, r.moderation_note = body.status, body.note
    audit.record(db, user_id=admin.id, action="admin.review_moderate", entity_type="review", entity_id=r.id,
                 after={"status": body.status})
    db.commit()
    return {"id": r.id, "status": r.status}


# ------------------------------------------------------------------ verification


@router.get("/verifications")
def verifications(admin: AdminUser, db: DB, status: str = "pending"):
    rows = db.execute(select(Verification, User.full_name).join(User, User.id == Verification.user_id)
                      .where(Verification.status == status).order_by(Verification.id)).all()
    return [{"id": v.id, "user_id": v.user_id, "user_name": name, "verification_type": v.verification_type,
             "farm_id": v.farm_id, "status": v.status, "method": v.method, "submitted_note": v.submitted_note,
             "document_ids": v.document_ids, "created_at": v.created_at.isoformat()} for v, name in rows]


class VerifyDecision(BaseModel):
    decision: Literal["approved", "rejected", "revoked"]
    note: str = Field(min_length=3, max_length=1000)
    expires_at: datetime | None = None


@router.post("/verifications/{verification_id}/decide")
def decide(verification_id: int, body: VerifyDecision, admin: AdminUser, db: DB):
    v = db.get(Verification, verification_id)
    if not v:
        raise NotFound("Verification not found")
    allowed = {"pending": {"approved", "rejected"}, "approved": {"revoked"}}
    if body.decision not in allowed.get(v.status, set()):
        raise DomainError(f"Cannot change a {v.status} verification to {body.decision}")
    v.status, v.reviewed_by_id, v.reviewed_at, v.review_note = body.decision, admin.id, utcnow(), body.note
    v.expires_at = body.expires_at
    audit.record(db, user_id=admin.id, action="admin.verification", entity_type="verification", entity_id=v.id,
                 after={"decision": body.decision, "type": v.verification_type})
    notify(db, v.user_id, "verification", f"{v.verification_type.title()} verification {body.decision}", body.note)
    db.commit()
    return {"id": v.id, "status": v.status}


# ------------------------------------------------------------------ disputes, payments, ledger


@router.get("/disputes")
def disputes(admin: AdminUser, db: DB, status: str | None = "open,under_review"):
    stmt = select(Dispute, Order.order_number).join(Order, Order.id == Dispute.order_id)
    if status:
        stmt = stmt.where(Dispute.status.in_(status.split(",")))
    return [{"id": d.id, "order_id": d.order_id, "order_number": num, "reason": d.reason,
             "description": d.description, "status": d.status, "resolution": d.resolution,
             "created_at": d.created_at.isoformat()} for d, num in db.execute(stmt.order_by(Dispute.id))]


class DisputeDecision(BaseModel):
    outcome: Literal["complete_order", "refund", "reject_dispute"]
    resolution: str = Field(min_length=5, max_length=4000)


@router.post("/disputes/{dispute_id}/resolve")
def resolve_dispute(dispute_id: int, body: DisputeDecision, admin: AdminUser, db: DB):
    d = db.get(Dispute, dispute_id)
    if not d or d.status not in ("open", "under_review"):
        raise DomainError("Dispute is not open")
    o = db.scalar(select(Order).where(Order.id == d.order_id).with_for_update())
    if body.outcome == "refund":
        from app.api.v1.marketplace import _refund
        transition(db, o, admin, "REFUNDED", body.resolution)
        _refund(db, o)
    elif o.status == "DISPUTED" and o.payment_status == "paid":
        transition(db, o, admin, "COMPLETED", body.resolution)
    d.status = "rejected" if body.outcome == "reject_dispute" else "resolved"
    d.resolution, d.resolved_by_id, d.resolved_at = body.resolution, admin.id, utcnow()
    audit.record(db, user_id=admin.id, action="admin.dispute_resolve", entity_type="dispute", entity_id=d.id,
                 after={"outcome": body.outcome})
    for uid in (o.buyer_id, o.seller_id):
        notify(db, uid, "dispute", f"Dispute on {o.order_number} {d.status}", body.resolution)
    db.commit()
    return {"id": d.id, "status": d.status, "order_status": o.status}


@router.get("/payments")
def payments(admin: AdminUser, db: DB, status: str | None = None, limit: int = Query(100, le=500)):
    stmt = select(PaymentReference)
    if status:
        stmt = stmt.where(PaymentReference.status == status)
    return [{"id": p.id, "order_id": p.order_id, "provider": p.provider, "provider_reference": p.provider_reference,
             "amount": str(p.amount), "status": p.status, "method": p.method,
             "created_at": p.created_at.isoformat()} for p in db.scalars(stmt.order_by(PaymentReference.id.desc())
                                                                          .limit(limit))]


@router.get("/transactions")
def transactions(admin: AdminUser, db: DB, limit: int = Query(100, le=500), offset: int = 0):
    rows = db.scalars(select(Transaction).order_by(Transaction.id.desc()).limit(limit).offset(offset)).all()
    return [{"transaction_ref": t.transaction_ref, "order_id": t.order_id, "buyer_id": t.buyer_id,
             "seller_id": t.seller_id, "product_name": t.product_name, "quantity": str(t.quantity),
             "line_total": str(t.line_total), "payment_status": t.payment_status,
             "completed_at": t.completed_at.isoformat()} for t in rows]


@router.get("/anomalies")
def anomalies(admin: AdminUser, db: DB):
    rows = db.scalars(select(Alert).where(Alert.category.in_(("transaction_anomaly", "payment")),
                                          Alert.status != "resolved").order_by(Alert.id.desc()).limit(200))
    return [{"id": a.id, "category": a.category, "priority": a.priority, "title": a.title, "message": a.message,
             "data": a.data, "last_seen_at": a.last_seen_at.isoformat(), "status": a.status} for a in rows]


@router.get("/audit-logs")
def audit_logs(admin: AdminUser, db: DB, entity_type: str | None = None, user_id: int | None = None,
               action: str | None = None, limit: int = Query(100, le=500), offset: int = 0):
    """Read-only. Audit rows cannot be modified or deleted (database trigger)."""
    stmt = select(AuditLog)
    if entity_type:
        stmt = stmt.where(AuditLog.entity_type == entity_type)
    if user_id:
        stmt = stmt.where(AuditLog.user_id == user_id)
    if action:
        stmt = stmt.where(AuditLog.action.ilike(f"{action}%"))
    return [{"id": a.id, "user_id": a.user_id, "farm_id": a.farm_id, "action": a.action, "entity_type": a.entity_type,
             "entity_id": a.entity_id, "before": a.before, "after": a.after, "ip_address": a.ip_address,
             "created_at": a.created_at.isoformat()}
            for a in db.scalars(stmt.order_by(AuditLog.id.desc()).limit(limit).offset(offset))]


# ------------------------------------------------------------------ platform settings


class SettingIn(BaseModel):
    value: dict
    description: str | None = None
    is_public: bool = False


@router.get("/settings")
def get_settings(admin: AdminUser, db: DB):
    return [{"key": s.key, "value": s.value, "description": s.description, "is_public": s.is_public,
             "updated_at": s.updated_at.isoformat()} for s in db.scalars(select(PlatformSetting)
                                                                         .order_by(PlatformSetting.key))]


@router.put("/settings/{key}")
def put_setting(key: str, body: SettingIn, admin: AdminUser, db: DB):
    if not key.replace("_", "").replace(".", "").isalnum() or len(key) > 80:
        raise DomainError("Invalid key")
    s = db.get(PlatformSetting, key)
    before = s.value if s else None
    if not s:
        s = PlatformSetting(key=key, value=body.value)
        db.add(s)
    s.value, s.description, s.is_public, s.updated_by_id, s.updated_at = (body.value, body.description, body.is_public,
                                                                         admin.id, utcnow())
    audit.record(db, user_id=admin.id, action="admin.setting", entity_type="platform_setting", entity_id=key,
                 before={"value": before}, after={"value": body.value})
    db.commit()
    return {"key": key, "value": s.value}
