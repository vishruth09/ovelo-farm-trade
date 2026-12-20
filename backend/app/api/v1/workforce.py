"""Workers, tasks (pending → in_progress → completed → verified, recurring), attendance, maintenance."""
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.api.deps import DB, FarmAccess, get_batch_in_farm, get_shed_in_farm, hide_money
from app.api.v1.farms import farm_access
from app.core.errors import Conflict, DomainError, Forbidden, NotFound
from app.core.permissions import CAP_MANAGE, CAP_OPS
from app.core.security import utcnow
from app.models import (
    Attendance, Equipment, MaintenanceHistory, MaintenanceIssue, Task, TaskAssignment, User, Worker, WorkerShed,
)
from app.models.workforce import TASK_CATEGORIES
from app.schemas.common import ORM, OptDec
from app.services import audit
from app.services.notifications import notify

router = APIRouter(tags=["workers"])


# ------------------------------------------------------------------ workers


class WorkerIn(BaseModel):
    full_name: str = Field(min_length=2, max_length=150)
    phone: str | None = Field(default=None, pattern=r"^\+?[0-9]{10,15}$")
    role_title: str | None = Field(default=None, max_length=80)
    joined_on: date | None = None
    user_id: int | None = Field(default=None, description="Link to a farm member's login")
    shed_ids: list[int] = []


class WorkerUpdate(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=150)
    phone: str | None = Field(default=None, pattern=r"^\+?[0-9]{10,15}$")
    role_title: str | None = None
    is_active: bool | None = None
    shed_ids: list[int] | None = None


class WorkerOut(ORM):
    id: int
    farm_id: int
    user_id: int | None
    full_name: str
    phone: str | None
    role_title: str | None
    joined_on: date | None
    is_active: bool
    shed_ids: list[int] = []


def _worker_out(w: Worker) -> WorkerOut:
    o = WorkerOut.model_validate(w)
    o.shed_ids = sorted(s.shed_id for s in w.shed_links)
    return o


@router.get("/farms/{farm_id}/workers", response_model=list[WorkerOut])
def list_workers(db: DB, access: FarmAccess = Depends(farm_access), include_inactive: bool = False):
    stmt = select(Worker).where(Worker.farm_id == access.farm.id)
    if access.role == "worker":  # a worker only sees their own profile
        stmt = stmt.where(Worker.user_id == access.user.id)
    if not include_inactive:
        stmt = stmt.where(Worker.is_active)
    return [_worker_out(w) for w in db.scalars(stmt.order_by(Worker.full_name))]


@router.post("/farms/{farm_id}/workers", response_model=WorkerOut, status_code=201)
def create_worker(body: WorkerIn, db: DB, access: FarmAccess = Depends(farm_access)):
    access.require(CAP_MANAGE)
    for sid in body.shed_ids:
        get_shed_in_farm(db, access, sid)
    if body.user_id:
        from app.models import FarmMember
        if not db.scalar(select(FarmMember.id).where(FarmMember.farm_id == access.farm.id,
                                                     FarmMember.user_id == body.user_id)):
            raise DomainError("Add this person as a farm member before linking their login")
    w = Worker(farm_id=access.farm.id, **body.model_dump(exclude={"shed_ids"}),
               shed_links=[WorkerShed(shed_id=s) for s in body.shed_ids])
    db.add(w)
    db.flush()
    audit.record(db, user_id=access.user.id, action="worker.create", entity_type="worker", entity_id=w.id,
                 farm_id=access.farm.id)
    db.commit()
    return _worker_out(w)


@router.patch("/farms/{farm_id}/workers/{worker_id}", response_model=WorkerOut)
def update_worker(worker_id: int, body: WorkerUpdate, db: DB, access: FarmAccess = Depends(farm_access)):
    access.require(CAP_MANAGE)
    w = db.get(Worker, worker_id)
    if not w or w.farm_id != access.farm.id:
        raise NotFound("Worker not found")
    data = body.model_dump(exclude_unset=True)
    if "shed_ids" in data:
        for sid in data["shed_ids"]:
            get_shed_in_farm(db, access, sid)
        w.shed_links = [WorkerShed(shed_id=s) for s in data.pop("shed_ids")]
    for k, v in data.items():
        setattr(w, k, v)
    audit.record(db, user_id=access.user.id, action="worker.update", entity_type="worker", entity_id=w.id,
                 farm_id=access.farm.id, after={k: v for k, v in data.items()})
    db.commit()
    return _worker_out(w)


# ------------------------------------------------------------------ attendance


class AttendanceIn(BaseModel):
    worker_id: int
    work_date: date = Field(default_factory=date.today)
    status: Literal["present", "absent", "half_day", "leave"]
    note: str | None = Field(default=None, max_length=255)


class AttendanceOut(ORM):
    id: int
    worker_id: int
    work_date: date
    status: str
    note: str | None
    check_in_at: datetime | None = None
    check_out_at: datetime | None = None


@router.get("/farms/{farm_id}/attendance", response_model=list[AttendanceOut])
def list_attendance(db: DB, access: FarmAccess = Depends(farm_access), work_date: date | None = None,
                    worker_id: int | None = None, limit: int = Query(200, le=1000)):
    stmt = select(Attendance).where(Attendance.farm_id == access.farm.id)
    if access.role == "worker":  # only their own attendance
        stmt = stmt.where(Attendance.worker_id.in_(_my_worker_ids(db, access)))
    if work_date:
        stmt = stmt.where(Attendance.work_date == work_date)
    if worker_id:
        stmt = stmt.where(Attendance.worker_id == worker_id)
    return db.scalars(stmt.order_by(Attendance.work_date.desc()).limit(limit)).all()


@router.put("/farms/{farm_id}/attendance", response_model=AttendanceOut)
def mark_attendance(body: AttendanceIn, db: DB, access: FarmAccess = Depends(farm_access)):
    """Idempotent upsert: one record per worker per day."""
    access.require(CAP_MANAGE)
    if body.work_date > date.today():
        raise DomainError("Cannot mark attendance for a future date")
    w = db.get(Worker, body.worker_id)
    if not w or w.farm_id != access.farm.id:
        raise NotFound("Worker not found")
    a = db.scalar(select(Attendance).where(Attendance.worker_id == w.id, Attendance.work_date == body.work_date))
    if a:
        a.status, a.note = body.status, body.note
    else:
        a = Attendance(farm_id=access.farm.id, created_by_id=access.user.id, **body.model_dump())
        db.add(a)
    db.commit()
    return a


# ------------------------------------------------------------------ tasks


class TaskIn(BaseModel):
    title: str = Field(min_length=2, max_length=150)
    description: str | None = None
    category: Literal[TASK_CATEGORIES] = "other"  # type: ignore[valid-type]
    priority: Literal["low", "medium", "high", "critical"] = "medium"
    shed_id: int | None = None
    batch_id: int | None = None
    due_date: date | None = None
    recurrence: Literal["none", "daily", "weekly"] = "none"
    worker_ids: list[int] = []


class TaskOut(ORM):
    id: int
    farm_id: int
    shed_id: int | None
    batch_id: int | None
    title: str
    description: str | None
    category: str
    priority: str
    status: str
    due_date: date | None
    recurrence: str
    recurrence_parent_id: int | None
    started_at: datetime | None
    completed_at: datetime | None
    verified_at: datetime | None
    completion_note: str | None
    worker_ids: list[int] = []


def _task_out(t: Task) -> TaskOut:
    o = TaskOut.model_validate(t)
    o.worker_ids = [a.worker_id for a in t.assignments]
    return o


def _my_worker_ids(db: Session, access: FarmAccess) -> list[int]:
    return list(db.scalars(select(Worker.id).where(Worker.farm_id == access.farm.id,
                                                   Worker.user_id == access.user.id)))


def generate_recurring(db: Session, farm_id: int, today: date) -> int:
    """Create today's instance of each recurring template (idempotent via unique index)."""
    created = 0
    templates = db.scalars(select(Task).where(Task.farm_id == farm_id, Task.recurrence != "none",
                                              Task.recurrence_parent_id.is_(None),
                                              Task.status != "cancelled")).all()
    for t in templates:
        start = t.due_date or t.created_at.date()
        if today < start:
            continue
        if t.recurrence == "weekly" and (today - start).days % 7 != 0:
            continue
        if today == start:
            continue  # the template itself is the first occurrence
        if db.scalar(select(Task.id).where(Task.recurrence_parent_id == t.id, Task.due_date == today)):
            continue
        inst = Task(farm_id=t.farm_id, shed_id=t.shed_id, batch_id=t.batch_id, title=t.title,
                    description=t.description, category=t.category, priority=t.priority, due_date=today,
                    recurrence="none", recurrence_parent_id=t.id, created_by_id=t.created_by_id,
                    assignments=[TaskAssignment(worker_id=a.worker_id) for a in t.assignments])
        db.add(inst)
        created += 1
    db.flush()
    return created


@router.get("/farms/{farm_id}/tasks", response_model=list[TaskOut])
def list_tasks(db: DB, access: FarmAccess = Depends(farm_access), status: str | None = None,
               mine: bool = False, due: Literal["today", "overdue", "upcoming"] | None = None,
               limit: int = Query(200, le=500)):
    today = date.today()
    if generate_recurring(db, access.farm.id, today):
        db.commit()
    stmt = select(Task).where(Task.farm_id == access.farm.id)
    if status:
        stmt = stmt.where(Task.status.in_(status.split(",")))
    if mine or access.role == "worker":
        wids = _my_worker_ids(db, access)
        assigned = select(TaskAssignment.task_id).where(TaskAssignment.worker_id.in_(wids))
        unassigned = ~select(TaskAssignment.id).where(TaskAssignment.task_id == Task.id).exists()
        stmt = stmt.where(or_(Task.id.in_(assigned), unassigned))
    if access.shed_ids is not None:
        stmt = stmt.where(or_(Task.shed_id.is_(None), Task.shed_id.in_(access.shed_ids)))
    if due == "today":
        stmt = stmt.where(or_(Task.due_date == today, Task.due_date.is_(None)))
    elif due == "overdue":
        stmt = stmt.where(Task.due_date < today, Task.status.in_(("pending", "in_progress")))
    elif due == "upcoming":
        stmt = stmt.where(Task.due_date > today)
    stmt = stmt.order_by(Task.due_date.asc().nulls_last(), Task.priority.desc(), Task.id)
    return [_task_out(t) for t in db.scalars(stmt.limit(limit))]


@router.post("/farms/{farm_id}/tasks", response_model=TaskOut, status_code=201)
def create_task(body: TaskIn, db: DB, access: FarmAccess = Depends(farm_access)):
    access.require(CAP_MANAGE)
    if body.shed_id:
        get_shed_in_farm(db, access, body.shed_id)
    if body.batch_id:
        get_batch_in_farm(db, access, body.batch_id)
    workers = db.scalars(select(Worker).where(Worker.id.in_(body.worker_ids))).all() if body.worker_ids else []
    if any(w.farm_id != access.farm.id for w in workers) or len(workers) != len(set(body.worker_ids)):
        raise DomainError("Worker not found on this farm")
    t = Task(farm_id=access.farm.id, created_by_id=access.user.id, **body.model_dump(exclude={"worker_ids"}),
             assignments=[TaskAssignment(worker_id=w.id) for w in workers])
    db.add(t)
    db.flush()
    for w in workers:
        if w.user_id:
            notify(db, w.user_id, "task", f"New task: {t.title}", t.description, link="/today")
    audit.record(db, user_id=access.user.id, action="task.create", entity_type="task", entity_id=t.id,
                 farm_id=access.farm.id)
    db.commit()
    return _task_out(t)


TASK_FLOW = {"pending": {"in_progress", "completed", "cancelled"}, "in_progress": {"completed", "pending", "cancelled"},
             "completed": {"verified", "in_progress"}, "verified": set(), "cancelled": set()}


class TaskStatusIn(BaseModel):
    status: Literal["pending", "in_progress", "completed", "verified", "cancelled"]
    note: str | None = Field(default=None, max_length=2000)


@router.post("/farms/{farm_id}/tasks/{task_id}/status", response_model=TaskOut)
def task_status(task_id: int, body: TaskStatusIn, db: DB, access: FarmAccess = Depends(farm_access)):
    t = db.get(Task, task_id)
    if not t or t.farm_id != access.farm.id:
        raise NotFound("Task not found")
    if body.status not in TASK_FLOW[t.status]:
        raise DomainError(f"Cannot move task from {t.status} to {body.status}")
    if body.status in ("verified", "cancelled"):
        access.require(CAP_MANAGE)  # verification is done by a manager/owner
    else:
        access.require(CAP_OPS)
        if access.role == "worker" and t.assignments:
            if not set(_my_worker_ids(db, access)) & {a.worker_id for a in t.assignments}:
                raise Forbidden("This task is assigned to someone else")
    prev = t.status
    t.status = body.status
    now = utcnow()
    if body.status == "in_progress":
        t.started_at = t.started_at or now
    elif body.status == "completed":
        t.completed_at, t.completed_by_id, t.completion_note = now, access.user.id, body.note
    elif body.status == "verified":
        t.verified_at, t.verified_by_id = now, access.user.id
    audit.record(db, user_id=access.user.id, action="task.status", entity_type="task", entity_id=t.id,
                 farm_id=access.farm.id, before={"status": prev}, after={"status": t.status})
    db.commit()
    return _task_out(t)


# ------------------------------------------------------------------ maintenance


class IssueIn(BaseModel):
    title: str = Field(min_length=2, max_length=150)
    description: str | None = None
    shed_id: int | None = None
    equipment_id: int | None = None
    priority: Literal["low", "medium", "high", "critical"] = "medium"
    source: Literal["manual", "voice", "photo", "one_tap"] = "manual"


class IssueUpdate(BaseModel):
    status: Literal["open", "assigned", "in_progress", "resolved", "closed"] | None = None
    assigned_worker_id: int | None = None
    priority: Literal["low", "medium", "high", "critical"] | None = None
    cost: Decimal | None = Field(default=None, ge=0)
    note: str | None = None
    record_expense: bool = False


class IssueOut(ORM):
    id: int
    farm_id: int
    shed_id: int | None
    equipment_id: int | None
    title: str
    description: str | None
    priority: str
    status: str
    source: str
    assigned_worker_id: int | None
    cost: OptDec
    resolved_at: datetime | None
    resolution_note: str | None
    created_at: datetime
    history: list[dict] = []


ISSUE_FLOW = {"open": {"assigned", "in_progress", "resolved", "closed"}, "assigned": {"in_progress", "open", "resolved"},
              "in_progress": {"resolved", "assigned"}, "resolved": {"closed", "in_progress"}, "closed": set()}


def _issue_out(db: Session, i: MaintenanceIssue, with_history=False, access: FarmAccess | None = None) -> IssueOut:
    o = IssueOut.model_validate(i)
    money = access is None or access.can("finance")
    if not money:
        o.cost = None
    if with_history:
        o.history = [{"from": h.from_status, "to": h.to_status, "note": h.note,
                      "cost": str(h.cost) if h.cost is not None and money else None, "at": h.created_at.isoformat(),
                      "actor_id": h.actor_id}
                     for h in db.scalars(select(MaintenanceHistory).where(MaintenanceHistory.issue_id == i.id)
                                         .order_by(MaintenanceHistory.id))]
    return o


@router.get("/farms/{farm_id}/maintenance", response_model=list[IssueOut])
def list_issues(db: DB, access: FarmAccess = Depends(farm_access), status: str | None = None,
                limit: int = Query(100, le=500)):
    stmt = select(MaintenanceIssue).where(MaintenanceIssue.farm_id == access.farm.id)
    if status:
        stmt = stmt.where(MaintenanceIssue.status.in_(status.split(",")))
    return [_issue_out(db, i, access=access) for i in db.scalars(stmt.order_by(MaintenanceIssue.created_at.desc()).limit(limit))]


@router.get("/farms/{farm_id}/maintenance/{issue_id}", response_model=IssueOut)
def get_issue(issue_id: int, db: DB, access: FarmAccess = Depends(farm_access)):
    i = db.get(MaintenanceIssue, issue_id)
    if not i or i.farm_id != access.farm.id:
        raise NotFound("Issue not found")
    return _issue_out(db, i, True, access)


@router.post("/farms/{farm_id}/maintenance", response_model=IssueOut, status_code=201)
def create_issue(body: IssueIn, db: DB, access: FarmAccess = Depends(farm_access)):
    access.require(CAP_OPS)
    if body.shed_id:
        get_shed_in_farm(db, access, body.shed_id)
    if body.equipment_id:
        e = db.get(Equipment, body.equipment_id)
        if not e or e.farm_id != access.farm.id:
            raise DomainError("Equipment not found on this farm")
    i = MaintenanceIssue(farm_id=access.farm.id, created_by_id=access.user.id, **body.model_dump())
    db.add(i)
    db.flush()
    db.add(MaintenanceHistory(issue_id=i.id, to_status="open", note=body.description, actor_id=access.user.id))
    audit.record(db, user_id=access.user.id, action="maintenance.create", entity_type="maintenance_issue",
                 entity_id=i.id, farm_id=access.farm.id)
    db.commit()
    return _issue_out(db, i, True, access)


@router.patch("/farms/{farm_id}/maintenance/{issue_id}", response_model=IssueOut)
def update_issue(issue_id: int, body: IssueUpdate, db: DB, access: FarmAccess = Depends(farm_access)):
    i = db.get(MaintenanceIssue, issue_id)
    if not i or i.farm_id != access.farm.id:
        raise NotFound("Issue not found")
    if body.assigned_worker_id is not None or body.priority or body.status == "closed" or body.cost is not None:
        access.require(CAP_MANAGE)
    else:
        access.require(CAP_OPS)
    prev = i.status
    if body.assigned_worker_id is not None:
        w = db.get(Worker, body.assigned_worker_id)
        if not w or w.farm_id != access.farm.id:
            raise DomainError("Worker not found on this farm")
        i.assigned_worker_id = w.id
        if i.status == "open" and not body.status:
            body.status = "assigned"
    if body.status and body.status != i.status:
        if body.status not in ISSUE_FLOW[i.status]:
            raise DomainError(f"Cannot move issue from {i.status} to {body.status}")
        i.status = body.status
        if body.status in ("resolved", "closed"):
            i.resolved_at = i.resolved_at or utcnow()
            i.resolution_note = body.note or i.resolution_note
            if i.equipment_id:
                e = db.get(Equipment, i.equipment_id)
                if e and e.status in ("problem", "under_repair"):
                    e.status = "working"
        elif body.status == "in_progress" and i.equipment_id:
            e = db.get(Equipment, i.equipment_id)
            if e:
                e.status = "under_repair"
    if body.priority:
        i.priority = body.priority
    if body.cost is not None:
        i.cost = body.cost
        if body.record_expense and body.cost > 0:
            from app.models import Expense
            db.add(Expense(farm_id=i.farm_id, shed_id=i.shed_id, category="maintenance", amount=body.cost,
                           expense_date=date.today(), description=f"Maintenance: {i.title}",
                           created_by_id=access.user.id))
    db.add(MaintenanceHistory(issue_id=i.id, from_status=prev, to_status=i.status, note=body.note, cost=body.cost,
                              actor_id=access.user.id))
    audit.record(db, user_id=access.user.id, action="maintenance.update", entity_type="maintenance_issue",
                 entity_id=i.id, farm_id=access.farm.id, before={"status": prev}, after={"status": i.status})
    db.commit()
    return _issue_out(db, i, True, access)
