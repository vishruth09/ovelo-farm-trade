"""Alert engine.

Rules are deterministic. Statistical rules (e.g. mortality anomaly) use the batch's own recent history, so no
external "standard" numbers are invented. Threshold rules fire only when the farm has configured the threshold.
Alerts are deduplicated by `dedup_key` (one unresolved alert per key, enforced by a partial unique index).
Condition-based alerts auto-resolve when the condition clears."""
import statistics
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import utcnow
from app.models import (
    Alert, Batch, CleaningRecord, EnvironmentRecord, FarmMember, FarmSettings, FeedRecord, HealthRecord,
    InventoryItem, MaintenanceIssue, MortalityRecord, Sensor, Shed, Task, VeterinaryRecord, WaterRecord,
)
from app.services.notifications import notify

PRIORITY_RANK = {"info": 0, "low": 1, "medium": 2, "high": 3, "critical": 4}


def raise_alert(db: Session, *, dedup_key: str, category: str, priority: str, title: str, message: str,
                farm_id: int | None = None, shed_id: int | None = None, batch_id: int | None = None,
                user_id: int | None = None, data: dict | None = None, notify_users: bool = True) -> Alert:
    existing = db.scalar(select(Alert).where(Alert.dedup_key == dedup_key, Alert.status != "resolved")
                         .with_for_update())
    if existing:
        existing.last_seen_at = utcnow()
        existing.occurrences += 1
        existing.message = message
        existing.data = data
        if PRIORITY_RANK[priority] > PRIORITY_RANK[existing.priority]:
            existing.priority = priority  # escalate, never silently downgrade
            existing.title = title
        return existing
    alert = Alert(dedup_key=dedup_key, category=category, priority=priority, title=title, message=message,
                  farm_id=farm_id, shed_id=shed_id, batch_id=batch_id, user_id=user_id, data=data)
    db.add(alert)
    db.flush()
    if notify_users and PRIORITY_RANK[priority] >= PRIORITY_RANK["high"]:
        recipients = [user_id] if user_id else []
        if farm_id:
            recipients += list(db.scalars(select(FarmMember.user_id).where(
                FarmMember.farm_id == farm_id, FarmMember.is_active, FarmMember.role.in_(("owner", "manager")))))
        for uid in set(recipients):
            notify(db, uid, "alert", title, message, link="/alerts", dedup_key=f"alert:{alert.id}")
    return alert


def resolve_alert(db: Session, dedup_key: str) -> None:
    a = db.scalar(select(Alert).where(Alert.dedup_key == dedup_key, Alert.status != "resolved"))
    if a:
        a.status = "resolved"
        a.resolved_at = utcnow()


def _settings(db: Session, farm_id: int) -> FarmSettings:
    return db.get(FarmSettings, farm_id) or FarmSettings(farm_id=farm_id, missing_record_hour=18, batch_ending_days=3)


def mortality_anomaly(history: list[int], today_count: int) -> dict | None:
    """Flag today's mortality if it is far above the batch's own recent pattern.

    history: daily counts for the previous days (0 for days without records). Needs >= 3 days."""
    if len(history) < 3 or today_count < 3:
        return None
    mean = statistics.fmean(history)
    stdev = statistics.pstdev(history)
    threshold = mean + 3 * max(stdev, 1.0)
    if today_count > threshold and today_count >= 2 * max(mean, 1.0):
        return {"mean": round(mean, 2), "stdev": round(stdev, 2), "threshold": round(threshold, 2),
                "today": today_count}
    return None


def evaluate_batch(db: Session, batch: Batch, today: date | None = None) -> None:
    from app.services.metrics import batch_stats

    if batch.status != "active":
        return
    today = today or date.today()
    fs = _settings(db, batch.farm_id)
    st = batch_stats(db, [batch], today)[batch.id]
    shed = db.get(Shed, batch.shed_id)
    where = f"{shed.name} · batch {batch.code}"
    base = dict(farm_id=batch.farm_id, shed_id=batch.shed_id, batch_id=batch.id)

    # --- Mortality: statistical anomaly vs own 7-day history
    start = today - timedelta(days=7)
    daily = dict(db.execute(select(MortalityRecord.record_date, func.sum(MortalityRecord.count))
                            .where(MortalityRecord.batch_id == batch.id, MortalityRecord.record_date >= start,
                                   MortalityRecord.record_date < today)
                            .group_by(MortalityRecord.record_date)).all())
    days_available = max(0, min(7, (today - batch.placement_date).days))
    history = [int(daily.get(today - timedelta(days=i), 0)) for i in range(1, days_available + 1)]
    key = f"mortality_anomaly:{batch.id}:{today.isoformat()}"
    anomaly = mortality_anomaly(history, st.mortality_today)
    if anomaly:
        raise_alert(db, dedup_key=key, category="mortality", priority="high",
                    title=f"Unusual mortality in {where}",
                    message=f"{st.mortality_today} birds today vs ~{anomaly['mean']} per day over the previous "
                            f"{len(history)} days. Inspect the shed and consult your veterinarian.",
                    data={**anomaly, "data_category": "observed"}, **base)
    # --- Mortality: configured % threshold
    if fs.daily_mortality_pct_threshold is not None and st.mortality_today:
        live_start = st.live_birds + st.mortality_today
        pct = Decimal(st.mortality_today) * 100 / live_start if live_start else Decimal(0)
        k = f"mortality_threshold:{batch.id}:{today.isoformat()}"
        if pct > fs.daily_mortality_pct_threshold:
            raise_alert(db, dedup_key=k, category="mortality",
                        priority="critical" if pct > 2 * fs.daily_mortality_pct_threshold else "high",
                        title=f"Mortality above your threshold in {where}",
                        message=f"{pct:.2f}% today (threshold {fs.daily_mortality_pct_threshold}%).",
                        data={"pct": str(round(pct, 3))}, **base)

    # --- Feed deviation from the batch plan (only if plan + threshold configured)
    k = f"feed_deviation:{batch.id}:{today.isoformat()}"
    if st.expected_feed_today_kg and st.feed_consumed_today_kg and fs.feed_deviation_pct_threshold is not None:
        dev = (st.feed_consumed_today_kg - st.expected_feed_today_kg) * 100 / st.expected_feed_today_kg
        if abs(dev) > fs.feed_deviation_pct_threshold:
            raise_alert(db, dedup_key=k, category="feed", priority="medium",
                        title=f"Feed consumption {'above' if dev > 0 else 'below'} plan in {where}",
                        message=f"Consumed {st.feed_consumed_today_kg} kg vs planned {st.expected_feed_today_kg} kg "
                                f"({dev:+.1f}%). Planned value is an estimate from your batch settings.",
                        data={"deviation_pct": str(round(dev, 2))}, **base)
    if st.feed_stock_kg < 0:
        raise_alert(db, dedup_key=f"feed_stock_negative:{batch.id}", category="feed", priority="medium",
                    title=f"Feed records inconsistent in {where}",
                    message="Recorded consumption exceeds feed received. Check feed entries.", **base)

    # --- Water: latest record today
    w = db.scalar(select(WaterRecord).where(WaterRecord.shed_id == batch.shed_id, WaterRecord.record_date == today)
                  .order_by(WaterRecord.recorded_at.desc()).limit(1))
    wk = f"water:{batch.shed_id}:{today.isoformat()}"
    if w and (w.availability != "ok" or w.issue != "none"):
        pr = "critical" if w.availability == "none" else "high" if w.availability == "low" else "medium"
        raise_alert(db, dedup_key=wk, category="water", priority=pr, title=f"Water problem in {shed.name}",
                    message=f"Availability: {w.availability}; issue: {w.issue.replace('_', ' ')}.", **base)
    elif w:
        resolve_alert(db, wk)
    if w and w.consumption_litres and batch.expected_water_per_bird_ml_day and fs.water_deviation_pct_threshold:
        expected = Decimal(batch.expected_water_per_bird_ml_day) * st.live_birds / 1000
        if expected > 0:
            dev = (Decimal(w.consumption_litres) - expected) * 100 / expected
            if abs(dev) > fs.water_deviation_pct_threshold:
                raise_alert(db, dedup_key=f"water_dev:{batch.id}:{today.isoformat()}", category="water",
                            priority="medium", title=f"Water use {'above' if dev > 0 else 'below'} plan in {where}",
                            message=f"{w.consumption_litres} L vs planned {expected:.1f} L ({dev:+.1f}%).", **base)

    # --- Environment: latest reading today vs configured thresholds
    env = db.scalar(select(EnvironmentRecord).where(EnvironmentRecord.shed_id == batch.shed_id,
                                                    EnvironmentRecord.record_date == today)
                    .order_by(EnvironmentRecord.measured_at.desc()).limit(1))
    ek = f"environment:{batch.shed_id}"
    if env:
        problems = []
        if env.temperature_c is not None:
            if fs.temp_max_c is not None and env.temperature_c > fs.temp_max_c:
                problems.append(f"temperature {env.temperature_c}°C above {fs.temp_max_c}°C")
            if fs.temp_min_c is not None and env.temperature_c < fs.temp_min_c:
                problems.append(f"temperature {env.temperature_c}°C below {fs.temp_min_c}°C")
        if env.humidity_pct is not None:
            if fs.humidity_max_pct is not None and env.humidity_pct > fs.humidity_max_pct:
                problems.append(f"humidity {env.humidity_pct}% above {fs.humidity_max_pct}%")
            if fs.humidity_min_pct is not None and env.humidity_pct < fs.humidity_min_pct:
                problems.append(f"humidity {env.humidity_pct}% below {fs.humidity_min_pct}%")
        if problems:
            raise_alert(db, dedup_key=ek, category="environment",
                        priority="high" if any("temperature" in p for p in problems) else "medium",
                        title=f"Environment out of range in {shed.name}", message="; ".join(problems).capitalize()
                        + f" (source: {env.source}).", **base)
        else:
            resolve_alert(db, ek)

    # --- Batch nearing completion
    if batch.expected_end_date and 0 <= (batch.expected_end_date - today).days <= fs.batch_ending_days:
        raise_alert(db, dedup_key=f"batch_ending:{batch.id}", category="batch", priority="info",
                    title=f"Batch {batch.code} ends soon",
                    message=f"Expected end date {batch.expected_end_date.isoformat()}. Plan sale/catching.", **base)


def evaluate_farm(db: Session, farm_id: int, now: datetime | None = None) -> int:
    now = now or utcnow()
    today = now.astimezone().date()
    fs = _settings(db, farm_id)
    before = db.scalar(select(func.count(Alert.id)).where(Alert.farm_id == farm_id)) or 0
    batches = db.scalars(select(Batch).where(Batch.farm_id == farm_id, Batch.status == "active")).all()
    for b in batches:
        evaluate_batch(db, b, today)
        # Missing daily record after the configured hour
        if now.astimezone().hour >= fs.missing_record_hour and b.placement_date < today:
            any_record = False
            for model in (MortalityRecord, FeedRecord, WaterRecord, CleaningRecord, EnvironmentRecord):
                if db.scalar(select(model.id).where(model.batch_id == b.id, model.record_date == today).limit(1)):
                    any_record = True
                    break
            k = f"missing_record:{b.id}:{today.isoformat()}"
            if not any_record:
                shed = db.get(Shed, b.shed_id)
                raise_alert(db, dedup_key=k, category="missing_record", priority="medium",
                            title=f"No records today for {shed.name}",
                            message=f"No mortality, feed, water or cleaning entry for batch {b.code} today.",
                            farm_id=farm_id, shed_id=b.shed_id, batch_id=b.id)
            else:
                resolve_alert(db, k)

    # Sensors offline / never reported
    cutoff = now - timedelta(minutes=settings.SENSOR_OFFLINE_MINUTES)
    for s in db.scalars(select(Sensor).where(Sensor.farm_id == farm_id, Sensor.status == "active")):
        k = f"sensor_offline:{s.id}"
        interval_cutoff = (now - timedelta(seconds=3 * s.reporting_interval_seconds)
                           if s.reporting_interval_seconds else cutoff)
        if s.last_seen_at is not None and s.last_seen_at < min(cutoff, interval_cutoff):
            raise_alert(db, dedup_key=k, category="sensor", priority="high", title=f"Sensor offline: {s.name}",
                        message=f"Last data received {s.last_seen_at.isoformat(timespec='minutes')}.",
                        farm_id=farm_id, shed_id=s.shed_id)
        elif s.last_seen_at is not None:
            resolve_alert(db, k)

    # Low stock
    for item in db.scalars(select(InventoryItem).where(InventoryItem.farm_id == farm_id,
                                                       InventoryItem.reorder_level.is_not(None))):
        k = f"low_stock:{item.id}"
        if item.quantity_on_hand <= item.reorder_level:
            raise_alert(db, dedup_key=k, category="inventory",
                        priority="high" if item.quantity_on_hand == 0 else "medium",
                        title=f"Low stock: {item.name}",
                        message=f"{item.quantity_on_hand} {item.unit} left (reorder level {item.reorder_level}).",
                        farm_id=farm_id)
        else:
            resolve_alert(db, k)

    # Overdue tasks
    overdue = db.scalars(select(Task).where(Task.farm_id == farm_id, Task.status.in_(("pending", "in_progress")),
                                            Task.due_date < today)).all()
    k = f"tasks_overdue:{farm_id}:{today.isoformat()}"
    if overdue:
        raise_alert(db, dedup_key=k, category="task", priority="medium", title=f"{len(overdue)} overdue task(s)",
                    message=", ".join(t.title for t in overdue[:5]), farm_id=farm_id,
                    data={"task_ids": [t.id for t in overdue]})

    # Veterinary / health follow-ups due
    for v in db.scalars(select(VeterinaryRecord).where(VeterinaryRecord.farm_id == farm_id,
                                                       VeterinaryRecord.follow_up_done.is_(False),
                                                       VeterinaryRecord.follow_up_date <= today)):
        raise_alert(db, dedup_key=f"vet_followup:{v.id}", category="veterinary", priority="high",
                    title="Veterinary follow-up due", message=f"Follow-up scheduled {v.follow_up_date.isoformat()}.",
                    farm_id=farm_id, shed_id=v.shed_id, batch_id=v.batch_id)
    for h in db.scalars(select(HealthRecord).where(HealthRecord.farm_id == farm_id, HealthRecord.status != "resolved",
                                                   HealthRecord.follow_up_date <= today)):
        raise_alert(db, dedup_key=f"health_followup:{h.id}", category="veterinary", priority="medium",
                    title="Health follow-up due", message=h.observations[:200], farm_id=farm_id, shed_id=h.shed_id,
                    batch_id=h.batch_id)

    # Maintenance: open high/critical issues
    for m in db.scalars(select(MaintenanceIssue).where(MaintenanceIssue.farm_id == farm_id,
                                                       MaintenanceIssue.status.in_(("open", "assigned", "in_progress")),
                                                       MaintenanceIssue.priority.in_(("high", "critical")))):
        raise_alert(db, dedup_key=f"maintenance:{m.id}", category="maintenance", priority=m.priority,
                    title=f"Maintenance: {m.title}", message=m.description or "Open maintenance issue",
                    farm_id=farm_id, shed_id=m.shed_id)
    for m in db.scalars(select(MaintenanceIssue).where(MaintenanceIssue.farm_id == farm_id,
                                                       MaintenanceIssue.status.in_(("resolved", "closed")))):
        resolve_alert(db, f"maintenance:{m.id}")

    db.flush()
    after = db.scalar(select(func.count(Alert.id)).where(Alert.farm_id == farm_id)) or 0
    return after - before


def evaluate_all(db: Session) -> None:
    from app.models import Farm
    for fid in db.scalars(select(Farm.id).where(Farm.status == "active")).all():
        evaluate_farm(db, fid)
        db.commit()


def now_utc() -> datetime:
    return datetime.now(timezone.utc)
