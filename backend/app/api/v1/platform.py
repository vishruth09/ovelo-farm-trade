"""Alerts, notifications, documents/photos and offline synchronisation."""
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select, update

from app.api.deps import DB, CurrentUser, accessible_farm_ids, is_admin, resolve_farm_access
from app.core.config import settings
from app.core.errors import DomainError, Forbidden, NotFound
from app.core.permissions import CAP_MANAGE, CAP_OPS, CAP_READ
from app.core.security import utcnow
from app.models import Alert, Document, Notification, Order, SyncOperation, User
from app.models.platform import DOCUMENT_ENTITIES
from app.services import audit
from app.services.alerts import evaluate_farm
from app.services.storage import get_storage

router = APIRouter(tags=["platform"])

# ------------------------------------------------------------------ alerts


class AlertOut(BaseModel):
    id: int
    farm_id: int | None
    shed_id: int | None
    batch_id: int | None
    category: str
    priority: str
    title: str
    message: str
    status: str
    occurrences: int
    data: dict | None
    first_seen_at: datetime
    last_seen_at: datetime
    acknowledged_at: datetime | None
    resolved_at: datetime | None

    model_config = {"from_attributes": True}


@router.get("/alerts", response_model=list[AlertOut])
def list_alerts(user: CurrentUser, db: DB, farm_id: int | None = None,
                status: Literal["open", "active", "resolved", "all"] = "active",
                priority: str | None = None, limit: int = Query(100, le=500)):
    farm_ids = [farm_id] if farm_id else accessible_farm_ids(db, user)
    for f in farm_ids[:1] if farm_id else []:
        resolve_farm_access(db, user, f)
    stmt = select(Alert).where(or_(Alert.farm_id.in_(farm_ids), Alert.user_id == user.id))
    if status == "active":
        stmt = stmt.where(Alert.status != "resolved")
    elif status != "all":
        stmt = stmt.where(Alert.status == status)
    if priority:
        stmt = stmt.where(Alert.priority.in_(priority.split(",")))
    from app.api.v1.analytics import PRIO_ORDER
    return db.scalars(stmt.order_by(PRIO_ORDER, Alert.last_seen_at.desc()).limit(limit)).all()


def _alert_for_user(db, user: User, alert_id: int) -> Alert:
    a = db.get(Alert, alert_id)
    if not a:
        raise NotFound("Alert not found")
    if a.farm_id:
        resolve_farm_access(db, user, a.farm_id).require(CAP_READ)
    elif a.user_id != user.id and not is_admin(user):
        raise NotFound("Alert not found")
    return a


@router.post("/alerts/{alert_id}/acknowledge", response_model=AlertOut)
def ack(alert_id: int, user: CurrentUser, db: DB):
    a = _alert_for_user(db, user, alert_id)
    if a.status == "open":
        a.status, a.acknowledged_at, a.acknowledged_by_id = "acknowledged", utcnow(), user.id
    db.commit()
    return a


@router.post("/alerts/{alert_id}/resolve", response_model=AlertOut)
def resolve(alert_id: int, user: CurrentUser, db: DB):
    a = _alert_for_user(db, user, alert_id)
    if a.farm_id:
        resolve_farm_access(db, user, a.farm_id).require(CAP_OPS)
    a.status, a.resolved_at = "resolved", utcnow()
    audit.record(db, user_id=user.id, action="alert.resolve", entity_type="alert", entity_id=a.id, farm_id=a.farm_id)
    db.commit()
    return a


@router.post("/farms/{farm_id}/alerts/evaluate")
def run_rules(farm_id: int, user: CurrentUser, db: DB):
    resolve_farm_access(db, user, farm_id).require(CAP_READ)
    created = evaluate_farm(db, farm_id)
    db.commit()
    open_count = db.scalar(select(func.count(Alert.id)).where(Alert.farm_id == farm_id, Alert.status != "resolved"))
    return {"new_alerts": created, "open_alerts": open_count}


# ------------------------------------------------------------------ notifications


class NotificationOut(BaseModel):
    id: int
    category: str
    title: str
    body: str | None
    link: str | None
    read_at: datetime | None
    created_at: datetime

    model_config = {"from_attributes": True}


@router.get("/notifications", response_model=list[NotificationOut])
def notifications(user: CurrentUser, db: DB, unread_only: bool = False, limit: int = Query(50, le=200)):
    stmt = select(Notification).where(Notification.user_id == user.id)
    if unread_only:
        stmt = stmt.where(Notification.read_at.is_(None))
    return db.scalars(stmt.order_by(Notification.id.desc()).limit(limit)).all()


@router.get("/notifications/unread-count")
def unread_count(user: CurrentUser, db: DB):
    return {"count": db.scalar(select(func.count(Notification.id)).where(Notification.user_id == user.id,
                                                                         Notification.read_at.is_(None))) or 0}


@router.post("/notifications/read", status_code=204)
def mark_read(user: CurrentUser, db: DB, ids: list[int] | None = None):
    stmt = update(Notification).where(Notification.user_id == user.id, Notification.read_at.is_(None))
    if ids:
        stmt = stmt.where(Notification.id.in_(ids))
    db.execute(stmt.values(read_at=utcnow()))
    db.commit()


# ------------------------------------------------------------------ documents & photos

ALLOWED_TYPES = {"image/jpeg", "image/png", "image/webp", "image/heic", "application/pdf", "text/csv",
                 "audio/webm", "audio/mpeg", "audio/wav", "audio/ogg",
                 "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                 "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}
FARM_ENTITIES = {"farm": None, "shed": "sheds", "batch": "batches", "contract": "contracts",
                 "settlement": "settlements", "expense": "expenses", "revenue": "revenues",
                 "maintenance_issue": "maintenance_issues", "health_record": "health_records",
                 "veterinary_record": "veterinary_records", "task": "tasks"}
FINANCE_DOC_ENTITIES = {"contract", "settlement", "expense", "revenue"}


def _resolve_doc_owner(db, user: User, entity_type: str, entity_id: int, write: bool) -> int | None:
    """Returns farm_id for farm-scoped entities after checking access; None for user/order-scoped."""
    from sqlalchemy import text
    if entity_type in FARM_ENTITIES:
        if entity_type == "farm":
            farm_id = entity_id
        else:
            farm_id = db.scalar(text(f"SELECT farm_id FROM {FARM_ENTITIES[entity_type]} WHERE id = :i"),
                                {"i": entity_id})
            if farm_id is None:
                raise NotFound("Record not found")
        acc = resolve_farm_access(db, user, farm_id)
        if entity_type in FINANCE_DOC_ENTITIES and not acc.can("finance"):
            raise Forbidden("You do not have permission to view this farm's finance documents")
        if write and not (acc.can(CAP_OPS) or acc.can("health")):
            raise Forbidden("Your role cannot upload files to this farm")
        return farm_id
    if entity_type == "order":
        o = db.get(Order, entity_id)
        if not o or user.id not in (o.buyer_id, o.seller_id) and not is_admin(user):
            raise NotFound("Order not found")
        return None
    if entity_type in ("user", "verification"):
        if entity_type == "user" and entity_id != user.id and not is_admin(user):
            raise Forbidden("Not allowed")
        if entity_type == "verification":
            from app.models import Verification
            v = db.get(Verification, entity_id)
            if not v or (v.user_id != user.id and not is_admin(user)):
                raise NotFound("Verification not found")
        return None
    if entity_type == "company":
        if write and not is_admin(user):
            raise Forbidden("Attach company documents to a contract instead")
        return None
    raise DomainError("Unsupported entity")


class DocumentOut(BaseModel):
    id: int
    farm_id: int | None
    entity_type: str
    entity_id: int
    kind: str
    original_filename: str
    content_type: str
    size_bytes: int
    sha256: str
    description: str | None
    uploaded_by_id: int | None
    created_at: datetime
    url: str = ""

    model_config = {"from_attributes": True}


def _doc_out(d: Document) -> DocumentOut:
    o = DocumentOut.model_validate(d)
    o.url = f"{settings.API_PREFIX}/documents/{d.id}/content"
    return o


@router.post("/documents", response_model=DocumentOut, status_code=201)
async def upload(user: CurrentUser, db: DB, file: Annotated[UploadFile, File()],
                 entity_type: Annotated[str, Form()], entity_id: Annotated[int, Form()],
                 kind: Annotated[Literal["photo", "document", "receipt", "invoice", "contract", "report",
                                         "certificate", "audio"], Form()] = "document",
                 description: Annotated[str | None, Form()] = None):
    if entity_type not in DOCUMENT_ENTITIES:
        raise DomainError("Unsupported entity type")
    content_type = (file.content_type or "").split(";")[0]
    if content_type not in ALLOWED_TYPES:
        raise DomainError(f"File type {content_type or 'unknown'} is not allowed")
    data = await file.read(settings.MAX_UPLOAD_MB * 1024 * 1024 + 1)
    if len(data) > settings.MAX_UPLOAD_MB * 1024 * 1024:
        raise DomainError(f"File is larger than {settings.MAX_UPLOAD_MB} MB")
    if not data:
        raise DomainError("Empty file")
    farm_id = _resolve_doc_owner(db, user, entity_type, entity_id, write=True)
    stored = get_storage().save(data, content_type)
    d = Document(farm_id=farm_id, entity_type=entity_type, entity_id=entity_id, kind=kind,
                 original_filename=(file.filename or "upload")[:255], content_type=content_type,
                 size_bytes=len(data), sha256=stored.sha256, storage_key=stored.key, description=description,
                 uploaded_by_id=user.id)
    db.add(d)
    db.flush()
    audit.record(db, user_id=user.id, action="document.upload", entity_type="document", entity_id=d.id,
                 farm_id=farm_id, after={"entity": f"{entity_type}:{entity_id}", "sha256": stored.sha256})
    db.commit()
    return _doc_out(d)


@router.get("/documents", response_model=list[DocumentOut])
def list_documents(user: CurrentUser, db: DB, entity_type: str, entity_id: int):
    _resolve_doc_owner(db, user, entity_type, entity_id, write=False)
    return [_doc_out(d) for d in db.scalars(select(Document).where(Document.entity_type == entity_type,
                                                                   Document.entity_id == entity_id)
                                            .order_by(Document.id.desc()))]


@router.get("/documents/{doc_id}/content")
def document_content(doc_id: int, user: CurrentUser, db: DB):
    d = db.get(Document, doc_id)
    if not d:
        raise NotFound("Document not found")
    _resolve_doc_owner(db, user, d.entity_type, d.entity_id, write=False)
    path = get_storage().path(d.storage_key)
    return FileResponse(path, media_type=d.content_type, filename=d.original_filename,
                        headers={"Cache-Control": "private, max-age=3600", "X-Content-Type-Options": "nosniff"})


# ------------------------------------------------------------------ offline sync


class SyncOp(BaseModel):
    client_ref: str = Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_\-:.]+$")
    op_type: Literal["mortality", "birds", "feed", "water", "environment", "weight", "cleaning", "task_status",
                     "maintenance", "daily_entry", "issue_report", "check_in", "check_out"]
    farm_id: int
    payload: dict
    client_created_at: datetime | None = None


class SyncIn(BaseModel):
    operations: list[SyncOp] = Field(min_length=1, max_length=200)


@router.post("/sync")
def sync(body: SyncIn, user: CurrentUser, db: DB):
    """Apply queued offline operations. Each op is applied in its own transaction; replays return the original
    outcome (no duplicates)."""
    from app.services.operations import OP_TYPES, create_operation
    results = []
    for op in body.operations:
        prev = db.scalar(select(SyncOperation).where(SyncOperation.user_id == user.id,
                                                     SyncOperation.client_ref == op.client_ref))
        if prev and prev.status == "applied":
            results.append({"client_ref": op.client_ref, "status": "synced", "duplicate": True,
                            "resource_type": prev.resource_type, "resource_id": prev.resource_id})
            continue
        try:
            access = resolve_farm_access(db, user, op.farm_id)
            if op.op_type in OP_TYPES:
                data = OP_TYPES[op.op_type][0].model_validate(
                    {**op.payload, "client_ref": op.client_ref, "source": op.payload.get("source", "sync")})
                rec, _ = create_operation(db, access, op.op_type, data)
                rtype, rid = rec.__tablename__, rec.id
            elif op.op_type == "task_status":
                from app.api.v1.workforce import TaskStatusIn, task_status
                db.commit()
                t = task_status(int(op.payload["task_id"]), TaskStatusIn.model_validate(op.payload), db, access)
                rtype, rid = "task", t.id
            elif op.op_type == "maintenance":
                from app.api.v1.workforce import IssueIn, create_issue
                db.commit()
                i = create_issue(IssueIn.model_validate(op.payload), db, access)
                rtype, rid = "maintenance_issue", i.id
            elif op.op_type == "daily_entry":
                from app.api.v1.worker_dashboard import DailyEntryIn, save_daily_entry
                e, _ = save_daily_entry(db, access, DailyEntryIn.model_validate(
                    {**op.payload, "client_ref": op.client_ref}))
                rtype, rid = "daily_shed_entry", e.id
            elif op.op_type == "issue_report":
                from app.api.v1.worker_dashboard import IssueReportIn, report_issue
                r = report_issue(db, access, IssueReportIn.model_validate(op.payload))
                rtype, rid = r["record_type"], r["record_id"]
            else:  # check_in / check_out, stamped with the device time when it is today
                from app.api.v1.worker_dashboard import check_in, check_out
                a = (check_in if op.op_type == "check_in" else check_out)(db, access, op.client_created_at)
                rtype, rid = "attendance", a.id
            if prev:
                prev.status, prev.resource_type, prev.resource_id, prev.error = "applied", rtype, rid, None
            else:
                db.add(SyncOperation(user_id=user.id, client_ref=op.client_ref, op_type=op.op_type, status="applied",
                                     resource_type=rtype, resource_id=rid, client_created_at=op.client_created_at))
            db.commit()
            results.append({"client_ref": op.client_ref, "status": "synced", "duplicate": False,
                            "resource_type": rtype, "resource_id": rid})
        except Exception as e:  # report per-op failure; keep processing the rest
            db.rollback()
            msg = getattr(e, "message", None) or (e.errors()[0]["msg"] if hasattr(e, "errors") else str(e))
            existing = db.scalar(select(SyncOperation).where(SyncOperation.user_id == user.id,
                                                             SyncOperation.client_ref == op.client_ref))
            if existing:
                existing.error = str(msg)[:1000]
            else:
                db.add(SyncOperation(user_id=user.id, client_ref=op.client_ref, op_type=op.op_type, status="failed",
                                     error=str(msg)[:1000], client_created_at=op.client_created_at))
            db.commit()
            results.append({"client_ref": op.client_ref, "status": "failed", "error": str(msg)})
    return {"results": results}

