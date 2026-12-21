"""Dashboards and analytics. Every number comes from SQL over recorded data; sections are labelled
actual / estimated / forecast so they are never mixed."""
from datetime import date, timedelta
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import case, func, select

from app.api.deps import DB, CurrentUser, FarmAccess, accessible_farm_ids, resolve_farm_access
from app.api.v1.farms import farm_access
from app.core.errors import DomainError, Forbidden
from app.core.permissions import CAP_FINANCE
from app.models import (
    AIInsight, Alert, Batch, EnvironmentRecord, Expense, Farm, FarmMember, FeedRecord, HealthRecord, MaintenanceIssue,
    MortalityRecord, Revenue, Sensor, Shed, Task, VeterinaryRecord, WaterRecord, WeightRecord,
)
from app.services.metrics import batch_stats, q
from app.services.profit import batch_totals, compute_profit, money
from app.services.projection import batch_outlooks

router = APIRouter(tags=["analytics"])

PRIO_ORDER = case({"critical": 0, "high": 1, "medium": 2, "low": 3, "info": 4}, value=Alert.priority)


def _s(v):
    return None if v is None else str(v)


@router.get("/dashboard")
def dashboard(user: CurrentUser, db: DB, farm_id: int | None = None):
    """'How is my farm doing today?' — aggregated over the farms the user can access (or one farm)."""
    ids = [farm_id] if farm_id else accessible_farm_ids(db, user)
    accesses = {i: resolve_farm_access(db, user, i) for i in ids}
    # Farm workers have their own dashboard (/dashboard/worker); farm-wide totals are not for them.
    if accesses and all(a.role == "worker" for a in accesses.values()):
        raise Forbidden("Farm workers cannot view farm analytics or finance")
    accesses = {i: a for i, a in accesses.items() if a.role != "worker"}
    ids = list(accesses)
    today = date.today()
    if not ids:
        return {"empty": True, "farms": []}
    farms = db.scalars(select(Farm).where(Farm.id.in_(ids)).order_by(Farm.name)).all()
    sheds = db.scalars(select(Shed).where(Shed.farm_id.in_(ids), Shed.status == "active")).all()
    batches = db.scalars(select(Batch).where(Batch.farm_id.in_(ids), Batch.status == "active")).all()
    stats = batch_stats(db, list(batches), today)
    outlooks = batch_outlooks(db, list(batches), today)

    live = sum(s.live_birds for s in stats.values())
    mort_today = sum(s.mortality_today for s in stats.values())
    mort_7d = sum(s.mortality_7d for s in stats.values())
    feed_today = sum((s.feed_consumed_today_kg for s in stats.values()), Decimal(0))
    water_today = db.scalar(select(func.sum(WaterRecord.consumption_litres))
                            .where(WaterRecord.farm_id.in_(ids), WaterRecord.record_date == today))
    water_issues = db.scalar(select(func.count(WaterRecord.id)).where(
        WaterRecord.farm_id.in_(ids), WaterRecord.record_date == today,
        (WaterRecord.availability != "ok") | (WaterRecord.issue != "none"))) or 0

    # latest environment reading per shed today
    env_sub = (select(EnvironmentRecord.shed_id, EnvironmentRecord.temperature_c, EnvironmentRecord.humidity_pct,
                      EnvironmentRecord.measured_at, EnvironmentRecord.source,
                      func.row_number().over(partition_by=EnvironmentRecord.shed_id,
                                             order_by=EnvironmentRecord.measured_at.desc()).label("rn"))
               .where(EnvironmentRecord.farm_id.in_(ids), EnvironmentRecord.record_date == today).subquery())
    env = {r.shed_id: r for r in db.execute(select(env_sub).where(env_sub.c.rn == 1))}

    alerts_by_prio = dict(db.execute(select(Alert.priority, func.count(Alert.id))
                                     .where(Alert.farm_id.in_(ids), Alert.status != "resolved")
                                     .group_by(Alert.priority)).all())
    attention = db.scalars(select(Alert).where(Alert.farm_id.in_(ids), Alert.status != "resolved")
                           .order_by(PRIO_ORDER, Alert.last_seen_at.desc()).limit(10)).all()
    tasks = dict(db.execute(select(Task.status, func.count(Task.id)).where(
        Task.farm_id.in_(ids), (Task.due_date == today) | ((Task.due_date < today) & Task.status.in_(
            ("pending", "in_progress")))).group_by(Task.status)).all())
    open_health = db.scalar(select(func.count(HealthRecord.id)).where(HealthRecord.farm_id.in_(ids),
                                                                      HealthRecord.status != "resolved")) or 0
    vet_followups = db.scalar(select(func.count(VeterinaryRecord.id)).where(
        VeterinaryRecord.farm_id.in_(ids), VeterinaryRecord.follow_up_done.is_(False),
        VeterinaryRecord.follow_up_date <= today + timedelta(days=2))) or 0
    maint_open = db.scalar(select(func.count(MaintenanceIssue.id)).where(
        MaintenanceIssue.farm_id.in_(ids), MaintenanceIssue.status.in_(("open", "assigned", "in_progress")))) or 0
    sensors = db.execute(select(func.count(Sensor.id), func.count(Sensor.last_seen_at))
                         .where(Sensor.farm_id.in_(ids), Sensor.status == "active")).one()

    finance = None
    fin_ids = [i for i, a in accesses.items() if a.can(CAP_FINANCE)]
    if fin_ids:
        month_start = today.replace(day=1)
        rev = db.scalar(select(func.coalesce(func.sum(Revenue.amount), 0)).where(
            Revenue.farm_id.in_(fin_ids), Revenue.revenue_date >= month_start)) or 0
        exp = db.scalar(select(func.coalesce(func.sum(Expense.amount), 0)).where(
            Expense.farm_id.in_(fin_ids), Expense.expense_date >= month_start)) or 0
        finance = {"data_category": "actual", "period": f"{month_start.isoformat()}..{today.isoformat()}",
                   "revenue": str(money(rev)), "expenses": str(money(exp)), "profit": str(money(rev - exp))}

    shed_by_id = {s.id: s for s in sheds}
    batch_by_shed = {b.shed_id: b for b in batches}
    shed_cards = []
    for s in sorted(sheds, key=lambda x: (x.farm_id, x.name)):
        b = batch_by_shed.get(s.id)
        st = stats.get(b.id) if b else None
        e = env.get(s.id)
        shed_cards.append({
            "farm_id": s.farm_id, "shed_id": s.id, "shed_name": s.name, "capacity": s.capacity_birds,
            "batch": None if not b else {
                "id": b.id, "code": b.code, "type": b.batch_type, "age_days": st.age_days, "live_birds": st.live_birds,
                "mortality_today": st.mortality_today, "mortality_pct": _s(st.mortality_pct),
                "feed_today_kg": _s(st.feed_consumed_today_kg), "avg_weight_kg": _s(st.latest_avg_weight_kg),
                "fcr": _s(st.fcr), "fcr_basis": st.fcr_basis, "expected_end_date": _s(b.expected_end_date),
                "chicks_placed": b.chicks_placed, "outlook": outlooks[b.id].as_dict()},
            "environment": None if not e else {"temperature_c": _s(e.temperature_c), "humidity_pct": _s(e.humidity_pct),
                                               "measured_at": e.measured_at.isoformat(), "source": e.source},
        })

    forecasts = db.scalars(select(AIInsight).where(AIInsight.farm_id.in_(ids), AIInsight.status == "active",
                                                   AIInsight.category.in_(("forecast", "estimated")))
                           .order_by(AIInsight.generated_at.desc()).limit(5)).all()
    return {
        "empty": False,
        "date": today.isoformat(),
        "farms": [{"id": f.id, "name": f.name, "role": accesses[f.id].role} for f in farms],
        "actual": {
            "farms": len(farms), "sheds": len(sheds), "active_batches": len(batches), "live_birds": live,
            "mortality_today": mort_today, "mortality_7d": mort_7d, "feed_today_kg": str(q(feed_today)),
            "water_today_litres": _s(q(water_today)) if water_today is not None else None,
            "water_issues_today": water_issues, "open_health_issues": open_health,
            "vet_followups_due": vet_followups, "maintenance_open": maint_open,
            "sensors_active": sensors[0], "sensors_reporting": sensors[1],
            "tasks_today": {k: v for k, v in tasks.items()},
            "alerts_open": {k: v for k, v in alerts_by_prio.items()},
        },
        "finance": finance,
        "attention": [{"id": a.id, "category": a.category, "priority": a.priority, "title": a.title,
                       "message": a.message, "farm_id": a.farm_id, "shed_id": a.shed_id, "batch_id": a.batch_id,
                       "last_seen_at": a.last_seen_at.isoformat(), "occurrences": a.occurrences} for a in attention],
        "sheds": shed_cards,
        "forecast": [{"id": i.id, "title": i.title, "body": i.body, "category": i.category, "batch_id": i.batch_id,
                      "generated_at": i.generated_at.isoformat()} for i in forecasts],
    }


@router.get("/dashboard/veterinarian")
def vet_dashboard(user: CurrentUser, db: DB):
    """Everything here is counted from stored records at request time; "generated_at" says when."""
    from app.core.security import utcnow
    from app.models import Alert, VetFarmLink
    from app.services import vet as vs
    profile = vs.get_profile(db, user.id)
    status = vs.effective_status(profile)
    checklist = vs.checklist(profile)
    invites = db.scalar(select(func.count()).select_from(VetFarmLink).where(
        VetFarmLink.vet_user_id == user.id, VetFarmLink.status == "pending", VetFarmLink.initiated_by == "farm")) or 0
    requests = db.scalar(select(func.count()).select_from(VetFarmLink).where(
        VetFarmLink.vet_user_id == user.id, VetFarmLink.status == "pending", VetFarmLink.initiated_by == "vet")) or 0
    member_farms = set(db.scalars(select(FarmMember.farm_id).where(FarmMember.user_id == user.id, FarmMember.is_active,
                                                                   FarmMember.role == "veterinarian")))
    if user.__dict__.get("_switch") is not None and user.__dict__["_switch"].mode == "view_as":
        member_farms = set(accessible_farm_ids(db, user))  # an admin previewing the vet screen
    farm_ids = [i for i in accessible_farm_ids(db, user) if i in member_farms]
    head = {"generated_at": utcnow().isoformat(), "verification_status": status, "is_verified": status == "verified",
            "status_note": profile.status_note if profile else None, "profile_exists": profile is not None,
            "checklist": checklist, "pending_invites": invites, "pending_requests": requests,
            "accepting_requests": profile.accepting_requests if profile else None,
            "consultation_modes": profile.consultation_modes if profile else []}
    if not farm_ids:
        return {**head, "empty": True, "farms": []}
    today = date.today()
    farms = db.scalars(select(Farm).where(Farm.id.in_(farm_ids)).order_by(Farm.name)).all()
    batches = db.scalars(select(Batch).where(Batch.farm_id.in_(farm_ids), Batch.status == "active")).all()
    stats = batch_stats(db, list(batches))
    shed_rows = db.scalars(select(Shed).where(Shed.farm_id.in_(farm_ids))).all()
    sheds = {s.id: s.name for s in shed_rows}
    open_health = db.scalars(select(HealthRecord).where(HealthRecord.farm_id.in_(farm_ids),
                                                        HealthRecord.status != "resolved")
                             .order_by(HealthRecord.observed_on.desc()).limit(50)).all()
    followups = db.scalars(select(VeterinaryRecord).where(VeterinaryRecord.farm_id.in_(farm_ids),
                                                          VeterinaryRecord.follow_up_done.is_(False),
                                                          VeterinaryRecord.follow_up_date.is_not(None))
                           .order_by(VeterinaryRecord.follow_up_date)).all()
    alerts = db.scalars(select(Alert).where(Alert.farm_id.in_(farm_ids), Alert.status == "open",
                                            Alert.priority.in_(("critical", "high")))
                        .order_by(Alert.priority, Alert.last_seen_at.desc()).limit(20)).all()
    links = {l.farm_id: l for l in db.scalars(select(VetFarmLink).where(VetFarmLink.vet_user_id == user.id,
                                                                        VetFarmLink.status == "accepted"))}
    last_visit = dict(db.execute(select(VeterinaryRecord.farm_id, func.max(VeterinaryRecord.visit_date))
                                 .where(VeterinaryRecord.farm_id.in_(farm_ids), VeterinaryRecord.veterinarian_id == user.id)
                                 .group_by(VeterinaryRecord.farm_id)).all())
    farm_rows = []
    for f in farms:
        fb = [b for b in batches if b.farm_id == f.id]
        farm_rows.append({
            "id": f.id, "name": f.name, "district": f.district, "state": f.state, "poultry_type": f.poultry_type,
            "vet_type": links[f.id].vet_type if f.id in links else None,
            "scopes": links[f.id].scopes if f.id in links else ["flock_data", "clinical_records"],
            "sheds": sum(1 for sh in shed_rows if sh.farm_id == f.id),
            "active_flocks": len(fb), "live_birds": sum(stats[b.id].live_birds for b in fb),
            "open_health": sum(1 for h in open_health if h.farm_id == f.id),
            "alerts": sum(1 for a in alerts if a.farm_id == f.id),
            "last_visit": last_visit[f.id].isoformat() if f.id in last_visit else None,
        })
    sev = {"critical": 0, "high": 0, "medium": 0, "low": 0}
    for h in open_health:
        sev[h.severity] = sev.get(h.severity, 0) + 1
    return {
        **head, "empty": False,
        "totals": {"farms": len(farms), "active_flocks": len(batches),
                   "live_birds": sum(stats[b.id].live_birds for b in batches),
                   "open_health": len(open_health), "open_health_by_severity": sev,
                   "alerts": len(alerts), "followups_due": sum(1 for v in followups if v.follow_up_date <= today),
                   "followups_overdue": sum(1 for v in followups if v.follow_up_date < today)},
        "farms": farm_rows,
        "batches": [{"id": b.id, "farm_id": b.farm_id, "code": b.code, "shed": sheds.get(b.shed_id),
                     "breed": b.breed, "age_days": stats[b.id].age_days, "live_birds": stats[b.id].live_birds,
                     "mortality_today": stats[b.id].mortality_today, "mortality_7d": stats[b.id].mortality_7d,
                     "mortality_pct": _s(stats[b.id].mortality_pct)} for b in batches],
        "open_health": [{"id": h.id, "farm_id": h.farm_id, "shed": sheds.get(h.shed_id), "batch_id": h.batch_id,
                         "observed_on": h.observed_on.isoformat(), "severity": h.severity, "status": h.status,
                         "observations": h.observations, "symptoms": h.symptoms,
                         "affected_count": h.affected_count} for h in open_health],
        "alerts": [{"id": a.id, "farm_id": a.farm_id, "priority": a.priority, "category": a.category,
                    "title": a.title, "message": a.message, "last_seen_at": a.last_seen_at.isoformat()} for a in alerts],
        "followups": [{"id": v.id, "farm_id": v.farm_id, "batch_id": v.batch_id,
                       "follow_up_date": v.follow_up_date.isoformat(), "overdue": v.follow_up_date < today,
                       "findings": v.findings[:200]} for v in followups],
    }


@router.get("/farms/{farm_id}/analytics/performance")
def farm_performance(db: DB, access: FarmAccess = Depends(farm_access)):
    access.require_not_worker()
    batches = db.scalars(select(Batch).where(Batch.farm_id == access.farm.id).order_by(Batch.placement_date.desc())
                         .limit(50)).all()
    stats = batch_stats(db, list(batches))
    fin = batch_totals(db, [b.id for b in batches]) if access.can(CAP_FINANCE) else {}
    sheds = {s.id: s.name for s in db.scalars(select(Shed).where(Shed.farm_id == access.farm.id))}
    rows = []
    for b in batches:
        st = stats[b.id]
        row = {"batch_id": b.id, "code": b.code, "shed": sheds.get(b.shed_id), "status": b.status,
               "batch_type": b.batch_type, "placement_date": b.placement_date.isoformat(), "age_days": st.age_days,
               "chicks_placed": b.chicks_placed, "live_birds": st.live_birds, "mortality_pct": _s(st.mortality_pct),
               "feed_consumed_kg": _s(st.feed_consumed_kg), "avg_weight_kg": _s(st.latest_avg_weight_kg),
               "fcr": _s(st.fcr), "fcr_basis": st.fcr_basis}
        if b.id in fin:
            t = fin[b.id]
            p = compute_profit(t["revenue"], t["costs"], b.chicks_placed, t["birds_sold"], t["kg_sold"])
            row.update({"revenue": str(p.revenue), "costs": str(p.costs), "profit": str(p.profit)})
        rows.append(row)
    # shed-level rollup
    shed_rows = {}
    for r in rows:
        s = shed_rows.setdefault(r["shed"], {"shed": r["shed"], "batches": 0, "chicks_placed": 0, "mortality": 0})
        s["batches"] += 1
        s["chicks_placed"] += r["chicks_placed"]
        s["mortality"] += stats[r["batch_id"]].mortality_total
    for s in shed_rows.values():
        s["mortality_pct"] = _s(q(Decimal(s["mortality"]) * 100 / s["chicks_placed"], "0.01")) if s["chicks_placed"] else None
    return {"data_category": "actual", "batches": rows, "sheds": list(shed_rows.values()),
            "finance_visible": access.can(CAP_FINANCE)}


@router.get("/farms/{farm_id}/analytics/trends")
def farm_trends(db: DB, access: FarmAccess = Depends(farm_access),
                metric: Literal["mortality", "feed", "water", "weight", "costs", "revenue", "maintenance"] = "mortality",
                days: int = Query(30, ge=7, le=365)):
    start = date.today() - timedelta(days=days - 1)
    access.require_not_worker()
    fid = access.farm.id
    if metric in ("costs", "revenue"):
        access.require(CAP_FINANCE)
    queries = {
        "mortality": (MortalityRecord.record_date, func.sum(MortalityRecord.count), MortalityRecord),
        "feed": (FeedRecord.record_date, func.sum(case((FeedRecord.entry_type == "consumed", FeedRecord.quantity_kg),
                                                       else_=0)), FeedRecord),
        "water": (WaterRecord.record_date, func.sum(WaterRecord.consumption_litres), WaterRecord),
        "weight": (WeightRecord.record_date, func.avg(WeightRecord.average_weight_kg), WeightRecord),
        "costs": (Expense.expense_date, func.sum(Expense.amount), Expense),
        "revenue": (Revenue.revenue_date, func.sum(Revenue.amount), Revenue),
        "maintenance": (func.date(MaintenanceIssue.created_at), func.count(MaintenanceIssue.id), MaintenanceIssue),
    }
    dcol, agg, model = queries[metric]
    rows = db.execute(select(dcol.label("d"), agg.label("v")).where(model.farm_id == fid, dcol >= start)
                      .group_by(dcol).order_by(dcol)).all()
    return {"metric": metric, "data_category": "actual",
            "points": [{"date": r.d.isoformat(), "value": _s(q(r.v, "0.001")) if r.v is not None else None}
                       for r in rows]}


@router.get("/farms/{farm_id}/analytics/batch-comparison")
def batch_comparison(db: DB, access: FarmAccess = Depends(farm_access),
                     batch_ids: str = Query(..., description="Comma separated batch ids (2-10)")):
    access.require_not_worker()
    try:
        ids = [int(x) for x in batch_ids.split(",") if x.strip()]
    except ValueError:
        raise DomainError("Invalid batch ids")
    if not 1 <= len(ids) <= 10:
        raise DomainError("Choose between 1 and 10 batches")
    batches = db.scalars(select(Batch).where(Batch.farm_id == access.farm.id, Batch.id.in_(ids))).all()
    if len(batches) != len(set(ids)):
        raise DomainError("One or more batches not found on this farm")
    stats = batch_stats(db, list(batches))
    fin = batch_totals(db, ids) if access.can(CAP_FINANCE) else {}
    env = {r.batch_id: r for r in db.execute(
        select(EnvironmentRecord.batch_id, func.avg(EnvironmentRecord.temperature_c).label("t"),
               func.max(EnvironmentRecord.temperature_c).label("tmax"), func.avg(EnvironmentRecord.humidity_pct).label("h"))
        .where(EnvironmentRecord.batch_id.in_(ids)).group_by(EnvironmentRecord.batch_id))}
    health = dict(db.execute(select(HealthRecord.batch_id, func.count(HealthRecord.id))
                             .where(HealthRecord.batch_id.in_(ids)).group_by(HealthRecord.batch_id)).all())
    out = []
    for b in sorted(batches, key=lambda x: x.placement_date):
        st = stats[b.id]
        end = b.actual_end_date or date.today()
        maint = db.scalar(select(func.count(MaintenanceIssue.id)).where(
            MaintenanceIssue.farm_id == b.farm_id, MaintenanceIssue.shed_id == b.shed_id,
            func.date(MaintenanceIssue.created_at) >= b.placement_date, func.date(MaintenanceIssue.created_at) <= end))
        row = {"batch_id": b.id, "code": b.code, "status": b.status, "duration_days": (end - b.placement_date).days,
               "chicks_placed": b.chicks_placed, "mortality_total": st.mortality_total,
               "mortality_pct": _s(st.mortality_pct), "final_avg_weight_kg": _s(st.latest_avg_weight_kg),
               "feed_consumed_kg": _s(st.feed_consumed_kg), "fcr": _s(st.fcr), "fcr_basis": st.fcr_basis,
               "avg_temperature_c": _s(q(env[b.id].t, "0.1")) if b.id in env and env[b.id].t is not None else None,
               "max_temperature_c": _s(env[b.id].tmax) if b.id in env else None,
               "avg_humidity_pct": _s(q(env[b.id].h, "0.1")) if b.id in env and env[b.id].h is not None else None,
               "health_records": health.get(b.id, 0), "maintenance_issues": maint or 0}
        if b.id in fin:
            t = fin[b.id]
            p = compute_profit(t["revenue"], t["costs"], b.chicks_placed, t["birds_sold"], t["kg_sold"])
            row.update({k: v for k, v in p.as_dict().items() if k in (
                "revenue", "costs", "profit", "cost_per_bird", "cost_per_kg", "profit_per_bird", "profit_per_kg")})
        out.append(row)
    return {"data_category": "actual", "batches": out, "finance_visible": access.can(CAP_FINANCE)}
