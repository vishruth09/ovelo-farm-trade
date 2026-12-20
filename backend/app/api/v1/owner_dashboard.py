"""Extra Farm Owner dashboard cards: setup checklist, profit per batch + monthly trend, stock days left,
attendance today and 30-day batch trends.

Every value comes from SQL over recorded data. Derived values (days left, projections) are labelled "estimated".
Permissions follow the farm role: finance needs CAP_FINANCE (owners, or managers with can_view_finance);
attendance needs CAP_MANAGE; shed-restricted members only see their sheds' batches."""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import case, func, select

from app.api.deps import DB, CurrentUser, FarmAccess, accessible_farm_ids, resolve_farm_access
from app.api.v1.farms import farm_access
from app.core.permissions import CAP_FINANCE, CAP_MANAGE, MEMBER_OWNER
from app.models import (
    Attendance, Batch, EnvironmentRecord, Expense, Farm, FeedRecord, InventoryItem, InventoryTransaction,
    MortalityRecord, Revenue, Shed, Task, TaskAssignment, WaterRecord, WeightRecord, Worker,
)
from app.services.metrics import q
from app.services.profit import batch_totals, money

router = APIRouter(tags=["dashboard"])

STOCK_CATEGORIES = ("feed", "medicine")
LOW_STOCK_DAYS = 5
USAGE_WINDOW_DAYS = 7
DONE = ("completed", "verified")
OPEN = ("pending", "in_progress")


def _s(v):
    return None if v is None else str(v)


def _batches_query(access: FarmAccess):
    stmt = select(Batch).where(Batch.farm_id == access.farm.id)
    if access.shed_ids is not None:
        stmt = stmt.where(Batch.shed_id.in_(access.shed_ids))
    return stmt


# ------------------------------------------------------------------ 1. setup checklist


@router.get("/dashboard/setup")
def setup_checklist(user: CurrentUser, db: DB, farm_id: int | None = None):
    """Five onboarding steps, each ticked from real records of one farm (the chosen one, else the first)."""
    ids = accessible_farm_ids(db, user)
    farm = None
    if farm_id is not None:
        farm = resolve_farm_access(db, user, farm_id).farm
    elif ids:
        farm = db.scalar(select(Farm).where(Farm.id.in_(ids)).order_by(Farm.created_at, Farm.id).limit(1))
    can_manage = is_owner = False
    counts = {"sheds": 0, "batches": 0, "workers": 0, "daily_entries": 0}
    if farm:
        access = resolve_farm_access(db, user, farm.id)
        can_manage = access.can(CAP_MANAGE)
        is_owner = access.role in (MEMBER_OWNER, "admin")
        fid = farm.id
        counts["sheds"] = db.scalar(select(func.count(Shed.id)).where(Shed.farm_id == fid)) or 0
        counts["batches"] = db.scalar(select(func.count(Batch.id)).where(Batch.farm_id == fid)) or 0
        counts["workers"] = db.scalar(select(func.count(Worker.id)).where(Worker.farm_id == fid,
                                                                           Worker.is_active)) or 0
        # any daily record counts as "first daily entry"; EXISTS keeps this cheap on big tables
        for model in (MortalityRecord, FeedRecord, WaterRecord, WeightRecord, EnvironmentRecord):
            if db.scalar(select(select(model.id).where(model.farm_id == fid).exists())):
                counts["daily_entries"] = 1
                break
    steps = [
        {"key": "farm", "done": farm is not None, "link": "/farms/new"},
        {"key": "sheds", "done": counts["sheds"] > 0, "link": "/farm"},
        {"key": "batch", "done": counts["batches"] > 0, "link": "/farm"},
        {"key": "workers", "done": counts["workers"] > 0, "link": "/workers"},
        {"key": "daily_entry", "done": counts["daily_entries"] > 0, "link": "/record"},
    ]
    return {
        "farm_id": farm.id if farm else None,
        "farm_name": farm.name if farm else None,
        "is_owner": is_owner,
        "can_manage": can_manage,
        "steps": steps,
        "done": sum(1 for s in steps if s["done"]),
        "total": len(steps),
        "complete": all(s["done"] for s in steps),
    }


# ------------------------------------------------------------------ 3. profit per batch + 6-month trend


@router.get("/farms/{farm_id}/dashboard/profit")
def profit_overview(db: DB, access: FarmAccess = Depends(farm_access), months: int = Query(6, ge=3, le=24)):
    access.require(CAP_FINANCE)
    fid = access.farm.id
    batches = db.scalars(_batches_query(access).order_by(Batch.placement_date.desc(), Batch.id.desc())
                         .limit(20)).all()
    totals = batch_totals(db, [b.id for b in batches])
    sheds = dict(db.execute(select(Shed.id, Shed.name).where(Shed.farm_id == fid)).all())
    batch_rows = []
    for b in batches:
        t = totals[b.id]
        rev, cost = money(t["revenue"]), money(t["costs"])
        batch_rows.append({
            "batch_id": b.id, "code": b.code, "shed": sheds.get(b.shed_id), "status": b.status,
            "placement_date": b.placement_date.isoformat(),
            "end_date": _s(b.actual_end_date),
            "revenue": str(rev), "expenses": str(cost), "profit": str(money(rev - cost)),
            "has_records": bool(t["revenue"] or t["costs"]),
        })

    today = date.today()
    first = today.replace(day=1)
    for _ in range(months - 1):
        first = (first - timedelta(days=1)).replace(day=1)
    rev_m = dict(db.execute(select(func.date_trunc("month", Revenue.revenue_date).label("m"), func.sum(Revenue.amount))
                            .where(Revenue.farm_id == fid, Revenue.revenue_date >= first).group_by("m")).all())
    exp_m = dict(db.execute(select(func.date_trunc("month", Expense.expense_date).label("m"), func.sum(Expense.amount))
                            .where(Expense.farm_id == fid, Expense.expense_date >= first).group_by("m")).all())
    rev_m = {k.date() if isinstance(k, datetime) else k: v for k, v in rev_m.items()}
    exp_m = {k.date() if isinstance(k, datetime) else k: v for k, v in exp_m.items()}
    trend, m = [], first
    while m <= today:
        rev, exp = rev_m.get(m), exp_m.get(m)
        has = rev is not None or exp is not None
        r, e = money(rev or 0), money(exp or 0)
        trend.append({"month": m.isoformat()[:7], "revenue": str(r), "expenses": str(e),
                      "profit": str(money(r - e)) if has else None})  # None = nothing recorded, not zero
        m = (m + timedelta(days=32)).replace(day=1)
    return {"data_category": "actual", "batches": batch_rows, "monthly": trend,
            "any_records": any(r["has_records"] for r in batch_rows) or any(x["profit"] is not None for x in trend)}


# ------------------------------------------------------------------ 4. stock days left


@router.get("/farms/{farm_id}/dashboard/stock")
def stock_outlook(db: DB, access: FarmAccess = Depends(farm_access)):
    access.require_not_worker()
    fid = access.farm.id
    items = db.scalars(select(InventoryItem).where(InventoryItem.farm_id == fid,
                                                   InventoryItem.category.in_(STOCK_CATEGORIES))
                       .order_by(InventoryItem.category, InventoryItem.name)).all()
    since = datetime.now(timezone.utc) - timedelta(days=USAGE_WINDOW_DAYS)
    used = dict(db.execute(
        select(InventoryTransaction.item_id, func.sum(-InventoryTransaction.quantity_delta))
        .where(InventoryTransaction.farm_id == fid, InventoryTransaction.txn_type == "consumption",
               InventoryTransaction.created_at >= since,
               InventoryTransaction.item_id.in_([i.id for i in items] or [0]))
        .group_by(InventoryTransaction.item_id)).all())
    rows = []
    for i in items:
        used_7d = Decimal(used.get(i.id) or 0)
        avg = used_7d / USAGE_WINDOW_DAYS
        days_left = (Decimal(i.quantity_on_hand) / avg) if avg > 0 else None
        rows.append({
            "item_id": i.id, "name": i.name, "category": i.category, "unit": i.unit,
            "on_hand": str(q(i.quantity_on_hand)), "used_7d": str(q(used_7d)),
            "avg_daily_use": str(q(avg)) if avg > 0 else None,
            "days_left": str(q(days_left, "0.1")) if days_left is not None else None,
            "low": days_left is not None and days_left < LOW_STOCK_DAYS,
            "out_of_stock": Decimal(i.quantity_on_hand) <= 0,
        })
    rows.sort(key=lambda r: (not (r["low"] or r["out_of_stock"]),
                             Decimal(r["days_left"]) if r["days_left"] else Decimal("1e9"), r["name"]))
    return {"data_category": "estimated", "window_days": USAGE_WINDOW_DAYS, "low_days": LOW_STOCK_DAYS, "items": rows}


# ------------------------------------------------------------------ 5. attendance today


@router.get("/farms/{farm_id}/dashboard/attendance")
def attendance_today(db: DB, access: FarmAccess = Depends(farm_access)):
    access.require(CAP_MANAGE)
    fid, today = access.farm.id, date.today()
    workers = db.scalars(select(Worker).where(Worker.farm_id == fid, Worker.is_active)
                         .order_by(Worker.full_name)).all()
    att = {a.worker_id: a for a in db.scalars(select(Attendance).where(Attendance.farm_id == fid,
                                                                        Attendance.work_date == today))}
    # today's tasks (plus overdue open ones) per assigned worker, in one grouped query
    task_rows = db.execute(
        select(TaskAssignment.worker_id,
               func.sum(case((Task.status.in_(DONE), 1), else_=0)),
               func.sum(case((Task.status.in_(OPEN), 1), else_=0)))
        .join(Task, Task.id == TaskAssignment.task_id)
        .where(Task.farm_id == fid, Task.status != "cancelled",
               (Task.due_date == today) | ((Task.due_date < today) & Task.status.in_(OPEN)))
        .group_by(TaskAssignment.worker_id)).all()
    tasks = {w: (int(d or 0), int(p or 0)) for w, d, p in task_rows}
    rows, summary = [], {"present": 0, "absent": 0, "half_day": 0, "leave": 0, "not_marked": 0}
    for w in workers:
        a = att.get(w.id)
        status = a.status if a else "not_marked"
        summary[status] = summary.get(status, 0) + 1
        done, pending = tasks.get(w.id, (0, 0))
        rows.append({"worker_id": w.id, "name": w.full_name, "role_title": w.role_title, "status": status,
                     "note": a.note if a else None, "tasks_done": done, "tasks_pending": pending,
                     "check_in_at": a.check_in_at.isoformat() if a and a.check_in_at else None,
                     "check_out_at": a.check_out_at.isoformat() if a and a.check_out_at else None})
    return {"data_category": "actual", "date": today.isoformat(), "summary": summary, "workers": rows}


# ------------------------------------------------------------------ 6. 30-day trends per batch


@router.get("/farms/{farm_id}/dashboard/trends")
def batch_trends(db: DB, access: FarmAccess = Depends(farm_access), days: int = Query(30, ge=7, le=90)):
    access.require_not_worker()
    today = date.today()
    start = today - timedelta(days=days - 1)
    batches = db.scalars(_batches_query(access).where(Batch.status == "active")
                         .order_by(Batch.placement_date, Batch.id)).all()
    ids = [b.id for b in batches]
    dates = [start + timedelta(days=i) for i in range(days)]
    if not ids:
        return {"data_category": "actual", "dates": [d.isoformat() for d in dates], "batches": []}
    sheds = dict(db.execute(select(Shed.id, Shed.name).where(Shed.farm_id == access.farm.id)).all())

    def grouped(dcol, agg, model, *extra):
        res: dict[int, dict[date, Decimal]] = {}
        for bid, d, v in db.execute(select(model.batch_id, dcol, agg)
                                    .where(model.batch_id.in_(ids), dcol >= start, *extra)
                                    .group_by(model.batch_id, dcol)):
            if v is not None:
                res.setdefault(bid, {})[d] = v
        return res

    mort = grouped(MortalityRecord.record_date, func.sum(MortalityRecord.count), MortalityRecord)
    feed = grouped(FeedRecord.record_date, func.sum(FeedRecord.quantity_kg), FeedRecord,
                   FeedRecord.entry_type == "consumed")
    weight = grouped(WeightRecord.record_date, func.avg(WeightRecord.average_weight_kg), WeightRecord)
    out = []
    for b in batches:
        m, f, w = mort.get(b.id, {}), feed.get(b.id, {}), weight.get(b.id, {})
        out.append({
            "batch_id": b.id, "code": b.code, "shed": sheds.get(b.shed_id),
            # None = nothing recorded that day (a gap), never shown as zero
            "mortality": [int(m[d]) if d in m else None for d in dates],
            "feed_kg": [str(q(f[d])) if d in f else None for d in dates],
            "avg_weight_kg": [str(q(w[d], "0.001")) if d in w else None for d in dates],
            "has_data": bool(m or f or w),
        })
    return {"data_category": "actual", "dates": [d.isoformat() for d in dates], "batches": out}
