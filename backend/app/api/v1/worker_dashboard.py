"""Farm worker dashboard: one call for the 'Today' screen, plus self check-in/out, the daily shed entry and quick
issue reports.

Everything is scoped to the worker's farm membership and shed restriction. Nothing here returns money, other
workers' records or farm-wide totals; those stay behind CAP_FINANCE / the owner and manager screens."""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import DB, CurrentUser, FarmAccess, get_shed_in_farm, resolve_farm_access
from app.api.v1.farms import farm_access
from app.core.errors import Conflict, DomainError, Forbidden
from app.core.permissions import CAP_OPS
from app.core.security import utcnow
from app.models import (
    Alert, Attendance, Batch, DailyShedEntry, Document, Farm, FarmMember, HealthRecord, InventoryItem,
    MaintenanceHistory, MaintenanceIssue, Shed, Task, TaskAssignment,
)
from app.services import audit
from app.services.metrics import batch_stats
from app.services.notifications import notify
from app.services.worker_profile import worker_for_member

router = APIRouter(tags=["worker"])

LAYER_TYPES = ("layer", "breeder")
OPEN = ("pending", "in_progress")
DONE = ("completed", "verified")
PRIORITY_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3}
# Alert categories a worker acts on. Payments, orders, transaction anomalies and farm-wide task summaries
# (which name other people's tasks) are left out.
WORKER_ALERT_CATEGORIES = ("environment", "sensor", "water", "feed", "mortality", "missing_record", "maintenance",
                           "veterinary", "inventory")
WORKER_STOCK_CATEGORIES = ("feed", "medicine", "vaccine")


def _require_worker(access: FarmAccess) -> FarmAccess:
    if access.role != "worker":
        raise Forbidden("This screen is for farm workers")
    access.require(CAP_OPS)
    return access


def _my_sheds(db: Session, access: FarmAccess) -> list[Shed]:
    stmt = select(Shed).where(Shed.farm_id == access.farm.id, Shed.status == "active")
    if access.shed_ids is not None:
        stmt = stmt.where(Shed.id.in_(access.shed_ids))
    return list(db.scalars(stmt.order_by(Shed.name)))


def _iso(dt: datetime | None) -> str | None:
    return dt.astimezone(timezone.utc).isoformat() if dt else None


def _local_date(dt: datetime) -> date:
    return dt.astimezone().date()


def _notify_managers(db: Session, farm: Farm, title: str, body: str | None, link: str, dedup_key: str | None = None):
    recipients = set(db.scalars(select(FarmMember.user_id).where(
        FarmMember.farm_id == farm.id, FarmMember.is_active, FarmMember.role.in_(("owner", "manager")))))
    recipients.add(farm.owner_id)
    for uid in recipients:
        notify(db, uid, "farm", title, body, link=link,
               dedup_key=f"{dedup_key}:{uid}" if dedup_key else None)


# ------------------------------------------------------------------ attendance


def _attendance_out(a: Attendance | None, now: datetime) -> dict:
    if a is None:
        return {"status": "not_marked", "check_in_at": None, "check_out_at": None, "worked_minutes": 0}
    worked = 0
    if a.check_in_at:
        worked = int(((a.check_out_at or now) - a.check_in_at).total_seconds() // 60)
    return {"status": a.status, "check_in_at": _iso(a.check_in_at), "check_out_at": _iso(a.check_out_at),
            "worked_minutes": max(worked, 0)}


def _clamp_time(at: datetime | None) -> datetime:
    """Offline taps carry the device time. Accept it only if it is today and not in the future."""
    now = utcnow()
    if at is None or at.tzinfo is None or at > now or _local_date(at) != _local_date(now):
        return now
    return at


def check_in(db: Session, access: FarmAccess, at: datetime | None = None) -> Attendance:
    _require_worker(access)
    w = worker_for_member(db, access.farm.id, access.user)
    at = _clamp_time(at)
    day = _local_date(at)
    a = db.scalar(select(Attendance).where(Attendance.worker_id == w.id, Attendance.work_date == day))
    if a and a.check_in_at:
        return a  # already checked in: repeat taps are harmless
    if a:
        a.check_in_at, a.status = at, "present"
    else:
        a = Attendance(farm_id=access.farm.id, worker_id=w.id, work_date=day, status="present", check_in_at=at,
                       created_by_id=access.user.id)
        db.add(a)
    db.flush()
    audit.record(db, user_id=access.user.id, action="attendance.check_in", entity_type="attendance", entity_id=a.id,
                 farm_id=access.farm.id, after={"at": at.isoformat()})
    return a


def check_out(db: Session, access: FarmAccess, at: datetime | None = None) -> Attendance:
    _require_worker(access)
    w = worker_for_member(db, access.farm.id, access.user)
    at = _clamp_time(at)
    a = db.scalar(select(Attendance).where(Attendance.worker_id == w.id, Attendance.work_date == _local_date(at)))
    if not a or not a.check_in_at:
        raise DomainError("Check in first")
    if a.check_out_at:
        return a
    a.check_out_at = max(at, a.check_in_at)
    db.flush()
    audit.record(db, user_id=access.user.id, action="attendance.check_out", entity_type="attendance",
                 entity_id=a.id, farm_id=access.farm.id, after={"at": a.check_out_at.isoformat()})
    return a


class TapIn(BaseModel):
    at: datetime | None = None


@router.post("/farms/{farm_id}/attendance/me/check-in")
def check_in_endpoint(db: DB, access: FarmAccess = Depends(farm_access), body: TapIn | None = None):
    a = check_in(db, access, body.at if body else None)
    db.commit()
    return _attendance_out(a, utcnow())


@router.post("/farms/{farm_id}/attendance/me/check-out")
def check_out_endpoint(db: DB, access: FarmAccess = Depends(farm_access), body: TapIn | None = None):
    a = check_out(db, access, body.at if body else None)
    db.commit()
    return _attendance_out(a, utcnow())


# ------------------------------------------------------------------ daily shed entry


class DailyEntryIn(BaseModel):
    shed_id: int
    entry_date: date = Field(default_factory=date.today)
    mortality_count: int = Field(default=0, ge=0, le=1_000_000)
    feed_kg: Decimal | None = Field(default=None, ge=0, le=10_000_000)
    water_litres: Decimal | None = Field(default=None, ge=0, le=10_000_000)
    eggs_collected: int | None = Field(default=None, ge=0, le=10_000_000)
    health_status: Literal["ok", "sick", "needs_vet"] = "ok"
    note: str | None = Field(default=None, max_length=2000)
    client_ref: str | None = Field(default=None, max_length=50, pattern=r"^[A-Za-z0-9_\-:.]+$")

    @model_validator(mode="after")
    def _dates(self):
        today = date.today()
        if self.entry_date > today:
            raise ValueError("Entries cannot be dated in the future")
        if self.entry_date < today - timedelta(days=7):
            raise ValueError("Entries older than 7 days must be entered by a manager")
        return self


def _entry_out(e: DailyShedEntry, shed_name: str | None = None) -> dict:
    return {"id": e.id, "shed_id": e.shed_id, "shed_name": shed_name, "batch_id": e.batch_id,
            "entry_date": e.entry_date.isoformat(), "mortality_count": e.mortality_count,
            "feed_kg": str(e.feed_kg) if e.feed_kg is not None else None,
            "water_litres": str(e.water_litres) if e.water_litres is not None else None,
            "eggs_collected": e.eggs_collected, "health_status": e.health_status, "note": e.note,
            "created_at": e.created_at.isoformat() if e.created_at else None, "data_category": "observed"}


def save_daily_entry(db: Session, access: FarmAccess, body: DailyEntryIn) -> tuple[DailyShedEntry, bool]:
    """One entry per shed per day. The numbers are also written as normal mortality / feed / water records (so the
    owner dashboard, analytics and alerts see them) inside the same transaction. Returns (entry, created)."""
    from app.services.operations import FeedIn, MortalityIn, WaterIn, create_operation

    access.require(CAP_OPS)
    if body.client_ref:
        existing = db.scalar(select(DailyShedEntry).where(DailyShedEntry.client_ref == body.client_ref))
        if existing:
            if existing.farm_id != access.farm.id:
                raise DomainError("client_ref already used")
            return existing, False
    shed = get_shed_in_farm(db, access, body.shed_id)
    if db.scalar(select(DailyShedEntry.id).where(DailyShedEntry.shed_id == shed.id,
                                                 DailyShedEntry.entry_date == body.entry_date)):
        raise Conflict(f"The daily entry for {shed.name} on {body.entry_date.isoformat()} is already saved")
    batch = db.scalar(select(Batch).where(Batch.shed_id == shed.id, Batch.status == "active"))
    if body.eggs_collected and access.farm.poultry_type not in LAYER_TYPES:
        raise DomainError("Egg collection is only recorded on layer farms")
    entry = DailyShedEntry(farm_id=access.farm.id, shed_id=shed.id, batch_id=batch.id if batch else None,
                           entry_date=body.entry_date, mortality_count=body.mortality_count, feed_kg=body.feed_kg,
                           water_litres=body.water_litres, eggs_collected=body.eggs_collected,
                           health_status=body.health_status, note=body.note, client_ref=body.client_ref,
                           created_by_id=access.user.id)
    db.add(entry)
    try:
        db.flush()
    except IntegrityError:  # another device saved the same shed/day a moment ago
        db.rollback()
        raise Conflict(f"The daily entry for {shed.name} on {body.entry_date.isoformat()} is already saved")
    ref = body.client_ref or f"dse{entry.id}"
    common = {"shed_id": shed.id, "batch_id": batch.id if batch else None, "record_date": body.entry_date,
              "source": "one_tap", "notes": body.note}
    if body.mortality_count:
        create_operation(db, access, "mortality",
                         MortalityIn(**common, count=body.mortality_count, client_ref=f"{ref}:mortality"))
    if body.feed_kg:
        create_operation(db, access, "feed",
                         FeedIn(**common, entry_type="consumed", quantity_kg=body.feed_kg, client_ref=f"{ref}:feed"))
    if body.water_litres is not None:
        create_operation(db, access, "water",
                         WaterIn(**common, consumption_litres=body.water_litres, client_ref=f"{ref}:water"))
    if body.health_status != "ok":
        needs_vet = body.health_status == "needs_vet"
        h = HealthRecord(farm_id=access.farm.id, shed_id=shed.id, batch_id=entry.batch_id,
                         observed_on=body.entry_date, severity="high" if needs_vet else "medium", status="open",
                         observations=(body.note or "").strip() or ("Vet needed" if needs_vet else "Sick birds seen"),
                         created_by_id=access.user.id)
        db.add(h)
        db.flush()
        _notify_managers(db, access.farm, f"{'Vet needed' if needs_vet else 'Sick birds'} in {shed.name}",
                         f"Reported by {access.user.full_name} in the daily entry.", link="/health",
                         dedup_key=f"dse-health:{entry.id}")
    audit.record(db, user_id=access.user.id, action="daily_entry.create", entity_type="daily_shed_entry",
                 entity_id=entry.id, farm_id=access.farm.id, after=audit.snapshot(entry))
    return entry, True


@router.post("/farms/{farm_id}/daily-entries", status_code=201)
def create_daily_entry(body: DailyEntryIn, response: Response, db: DB, access: FarmAccess = Depends(farm_access)):
    entry, created = save_daily_entry(db, access, body)
    db.commit()
    response.status_code = 201 if created else 200
    return _entry_out(entry, db.get(Shed, entry.shed_id).name)


@router.get("/farms/{farm_id}/daily-entries")
def list_daily_entries(db: DB, access: FarmAccess = Depends(farm_access), entry_date: date | None = None,
                       shed_id: int | None = None, limit: int = 100):
    stmt = select(DailyShedEntry, Shed.name).join(Shed, Shed.id == DailyShedEntry.shed_id) \
        .where(DailyShedEntry.farm_id == access.farm.id)
    if access.shed_ids is not None:
        stmt = stmt.where(DailyShedEntry.shed_id.in_(access.shed_ids))
    if shed_id:
        access.check_shed(shed_id)
        stmt = stmt.where(DailyShedEntry.shed_id == shed_id)
    if entry_date:
        stmt = stmt.where(DailyShedEntry.entry_date == entry_date)
    rows = db.execute(stmt.order_by(DailyShedEntry.entry_date.desc(), DailyShedEntry.id.desc())
                      .limit(min(limit, 500))).all()
    return [_entry_out(e, name) for e, name in rows]


# ------------------------------------------------------------------ report issue


class IssueReportIn(BaseModel):
    kind: Literal["equipment", "disease", "feed_shortage", "other"]
    shed_id: int | None = None
    note: str | None = Field(default=None, max_length=2000)


ISSUE_TITLES = {"equipment": "Equipment broken", "disease": "Disease suspected", "feed_shortage": "Feed shortage",
                "other": "Problem reported"}


def report_issue(db: Session, access: FarmAccess, body: IssueReportIn) -> dict:
    """Quick report from the shed. Equipment/other → maintenance issue, disease → open health record (severity
    high, not a diagnosis), feed shortage → high-priority feed alert. The owner and managers are notified."""
    from app.services.alerts import raise_alert

    access.require(CAP_OPS)
    shed = get_shed_in_farm(db, access, body.shed_id) if body.shed_id else None
    if shed is None and access.shed_ids is not None and len(access.shed_ids) == 1:
        shed = get_shed_in_farm(db, access, next(iter(access.shed_ids)))
    where = f" in {shed.name}" if shed else ""
    title = ISSUE_TITLES[body.kind] + where
    note = (body.note or "").strip() or None
    batch = db.scalar(select(Batch).where(Batch.shed_id == shed.id, Batch.status == "active")) if shed else None
    if body.kind in ("equipment", "other"):
        i = MaintenanceIssue(farm_id=access.farm.id, shed_id=shed.id if shed else None, title=title, description=note,
                             priority="high" if body.kind == "equipment" else "medium", source="one_tap",
                             created_by_id=access.user.id)
        db.add(i)
        db.flush()
        db.add(MaintenanceHistory(issue_id=i.id, to_status="open", note=note, actor_id=access.user.id))
        rtype, rid, link = "maintenance_issue", i.id, f"/maintenance/{i.id}"
    elif body.kind == "disease":
        if shed is None:
            raise DomainError("Choose the shed where you saw sick birds")
        h = HealthRecord(farm_id=access.farm.id, shed_id=shed.id, batch_id=batch.id if batch else None,
                         observed_on=date.today(), observations=note or "Disease suspected by farm worker",
                         severity="high", status="open", created_by_id=access.user.id)
        db.add(h)
        db.flush()
        rtype, rid, link = "health_record", h.id, "/health"
    else:
        a = raise_alert(db, dedup_key=f"feed_shortage:{access.farm.id}:{shed.id if shed else 0}:{date.today()}",
                        category="feed", priority="high", title=title,
                        message=note or f"Reported by {access.user.full_name}.", farm_id=access.farm.id,
                        shed_id=shed.id if shed else None, batch_id=batch.id if batch else None, notify_users=False)
        rtype, rid, link = "alert", a.id, "/alerts"
    _notify_managers(db, access.farm, title, f"{note or ''}\nReported by {access.user.full_name}.".strip(), link,
                     dedup_key=f"report:{rtype}:{rid}")
    audit.record(db, user_id=access.user.id, action=f"worker.report_{body.kind}", entity_type=rtype, entity_id=rid,
                 farm_id=access.farm.id)
    return {"kind": body.kind, "record_type": rtype, "record_id": rid, "title": title}


@router.post("/farms/{farm_id}/issues/report", status_code=201)
def report_issue_endpoint(body: IssueReportIn, db: DB, access: FarmAccess = Depends(farm_access)):
    out = report_issue(db, access, body)
    db.commit()
    return out


# ------------------------------------------------------------------ the dashboard


def _task_rows(db: Session, access: FarmAccess, worker_ids: list[int], shed_names: dict[int, str], today: date):
    from app.api.v1.workforce import generate_recurring
    if generate_recurring(db, access.farm.id, today):
        db.commit()
    assigned = select(TaskAssignment.task_id).where(TaskAssignment.worker_id.in_(worker_ids or [-1]))
    unassigned = ~select(TaskAssignment.id).where(TaskAssignment.task_id == Task.id).exists()
    stmt = select(Task).where(Task.farm_id == access.farm.id, Task.status != "cancelled",
                              or_(Task.id.in_(assigned), unassigned))
    if access.shed_ids is not None:
        stmt = stmt.where(or_(Task.shed_id.is_(None), Task.shed_id.in_(access.shed_ids)))
    stmt = stmt.where(or_(Task.due_date == today,
                          (Task.due_date < today) & Task.status.in_(OPEN),
                          Task.due_date.is_(None) & (Task.status.in_(OPEN) | (Task.completed_at >= utcnow()
                                                                               - timedelta(hours=24)))))
    tasks = db.scalars(stmt).all()
    photos = dict(db.execute(select(Document.entity_id, func.count(Document.id))
                             .where(Document.entity_type == "task", Document.entity_id.in_([t.id for t in tasks] or [-1]))
                             .group_by(Document.entity_id)).all())
    groups: dict[int | None, list[dict]] = {}
    for t in tasks:
        overdue = t.due_date is not None and t.due_date < today and t.status in OPEN
        groups.setdefault(t.shed_id, []).append({
            "id": t.id, "title": t.title, "description": t.description, "category": t.category,
            "priority": t.priority, "status": t.status, "due_date": t.due_date.isoformat() if t.due_date else None,
            "shed_id": t.shed_id, "overdue": overdue, "completion_note": t.completion_note,
            "photo_count": photos.get(t.id, 0)})
    out = []
    for sid in sorted(groups, key=lambda s: (s is None, shed_names.get(s, ""))):
        rows = sorted(groups[sid], key=lambda r: (not r["overdue"], r["status"] in DONE,
                                                  PRIORITY_ORDER.get(r["priority"], 9), r["id"]))
        out.append({"shed_id": sid, "shed_name": shed_names.get(sid) if sid else None, "tasks": rows})
    done = sum(1 for t in tasks if t.status in DONE)
    return {"done": done, "total": len(tasks), "overdue": sum(1 for g in out for r in g["tasks"] if r["overdue"]),
            "groups": out}


TODO_BY_CATEGORY = {"environment": "environment", "sensor": "sensor", "water": "water", "feed": "feed",
                    "mortality": "mortality", "missing_record": "missing_record", "maintenance": "maintenance",
                    "veterinary": "veterinary", "inventory": "inventory"}


def _alert_rows(db: Session, access: FarmAccess, shed_ids: set[int], today: date, tasks: dict) -> list[dict]:
    stmt = select(Alert).where(Alert.farm_id == access.farm.id, Alert.status != "resolved",
                               Alert.category.in_(WORKER_ALERT_CATEGORIES))
    if access.shed_ids is not None:
        stmt = stmt.where(or_(Alert.shed_id.in_(shed_ids or {-1}),
                              Alert.shed_id.is_(None) & Alert.category.in_(("inventory", "sensor"))))
    alerts = db.scalars(stmt.order_by(Alert.last_seen_at.desc()).limit(50)).all()
    # Low-stock alerts: only feed / medicine / vaccine items concern the shed worker.
    stock_ids = {int(a.dedup_key.split(":")[1]) for a in alerts
                 if a.category == "inventory" and a.dedup_key.startswith("low_stock:")}
    stock_cat = dict(db.execute(select(InventoryItem.id, InventoryItem.category)
                                .where(InventoryItem.id.in_(stock_ids or {-1}))).all())
    out = []
    for a in alerts:
        if a.category == "inventory":
            if not a.dedup_key.startswith("low_stock:"):
                continue
            if stock_cat.get(int(a.dedup_key.split(":")[1])) not in WORKER_STOCK_CATEGORIES:
                continue
        out.append({"id": a.id, "category": a.category, "priority": a.priority, "title": a.title,
                    "message": a.message, "shed_id": a.shed_id, "todo": TODO_BY_CATEGORY.get(a.category, "general"),
                    "last_seen_at": a.last_seen_at.isoformat()})
    # Health / vaccination tasks due today show up here too, so they are not missed.
    for g in tasks["groups"]:
        for t in g["tasks"]:
            if t["category"] == "health" and t["status"] in OPEN and t["due_date"] == today.isoformat():
                out.append({"id": f"task-{t['id']}", "category": "veterinary", "priority": "high",
                            "title": t["title"], "message": t["description"] or "", "shed_id": t["shed_id"],
                            "todo": "health_task", "last_seen_at": None})
    rank = {"critical": 0, "high": 1, "medium": 2, "low": 3, "info": 4}
    return sorted(out, key=lambda r: rank.get(r["priority"], 9))


@router.get("/dashboard/worker")
def worker_dashboard(user: CurrentUser, db: DB, farm_id: int | None = None):
    """Everything the worker 'Today' screen needs, in one call, limited to the worker's own sheds and records."""
    memberships = db.execute(
        select(Farm.id, Farm.name).join(FarmMember, FarmMember.farm_id == Farm.id)
        .where(FarmMember.user_id == user.id, FarmMember.is_active, FarmMember.role == "worker",
               Farm.status == "active").order_by(Farm.name)).all()
    farms = [{"id": i, "name": n} for i, n in memberships]
    first_name = (user.full_name or "").split(" ")[0]
    if farm_id is None:
        if not farms:
            return {"farm": None, "farms": [], "first_name": first_name, "date": date.today().isoformat()}
        farm_id = farms[0]["id"]
    access = _require_worker(resolve_farm_access(db, user, farm_id))
    farm, today, now = access.farm, date.today(), utcnow()
    worker = worker_for_member(db, farm.id, user)
    db.commit()  # the profile may have just been created

    sheds = _my_sheds(db, access)
    shed_ids = {s.id for s in sheds}
    names = {s.id: s.name for s in sheds}
    batches = {b.shed_id: b for b in db.scalars(select(Batch).where(Batch.farm_id == farm.id,
                                                                     Batch.status == "active",
                                                                     Batch.shed_id.in_(shed_ids or {-1})))}
    stats = batch_stats(db, list(batches.values()), today)
    entries = {e.shed_id: e for e in db.scalars(select(DailyShedEntry).where(DailyShedEntry.farm_id == farm.id,
                                                                             DailyShedEntry.entry_date == today,
                                                                             DailyShedEntry.shed_id.in_(shed_ids or {-1})))}
    shed_cards = []
    for s in sheds:
        b = batches.get(s.id)
        st = stats.get(b.id) if b else None
        e = entries.get(s.id)
        shed_cards.append({
            "shed_id": s.id, "shed_name": s.name,
            "batch": {"id": b.id, "code": b.code, "age_days": (today - b.placement_date).days,
                      "live_birds": st.live_birds if st else None, "breed": b.breed} if b else None,
            "entry_today": _entry_out(e, s.name) if e else None,
        })

    att = db.scalar(select(Attendance).where(Attendance.worker_id == worker.id, Attendance.work_date == today))
    tasks = _task_rows(db, access, [worker.id], names, today)
    alerts = _alert_rows(db, access, shed_ids, today, tasks)

    # My week: personal numbers only.
    start = today - timedelta(days=6)
    week_att = {a.work_date: a.status for a in db.scalars(select(Attendance).where(
        Attendance.worker_id == worker.id, Attendance.work_date >= start))}
    done_at = db.scalars(select(Task.completed_at).where(Task.farm_id == farm.id, Task.completed_by_id == user.id,
                                                         Task.completed_at >= now - timedelta(days=8))).all()
    done_by_day: dict[date, int] = {}
    for d in done_at:
        done_by_day[_local_date(d)] = done_by_day.get(_local_date(d), 0) + 1
    entries_week = db.scalar(select(func.count(DailyShedEntry.id)).where(
        DailyShedEntry.farm_id == farm.id, DailyShedEntry.created_by_id == user.id,
        DailyShedEntry.entry_date >= start)) or 0
    days = [{"date": (start + timedelta(days=i)).isoformat(),
             "attendance": week_att.get(start + timedelta(days=i)),
             "tasks_done": done_by_day.get(start + timedelta(days=i), 0)} for i in range(7)]
    week = {"days_present": sum(1 for v in week_att.values() if v in ("present", "half_day")),
            "tasks_done": sum(d["tasks_done"] for d in days), "entries": entries_week, "days": days}

    return {
        "farm": {"id": farm.id, "name": farm.name, "district": farm.district, "village": farm.village,
                 "is_layer": farm.poultry_type in LAYER_TYPES},
        "farms": farms,
        "first_name": first_name,
        "date": today.isoformat(),
        "server_time": now.isoformat(),
        "sheds": [{"id": s.id, "name": s.name} for s in sheds],
        "all_sheds": access.shed_ids is None,
        "attendance": _attendance_out(att, now),
        "tasks": tasks,
        "shed_cards": shed_cards,
        "alerts": alerts,
        "week": week,
    }
