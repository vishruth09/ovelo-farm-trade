"""Derived insights (anomalies, forecasts, estimates). Stored separately from source records in ai_insights with an
explicit data category; originals are never modified."""
import statistics
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.models import AIInsight, Batch, MortalityRecord, WeightRecord
from app.services.alerts import mortality_anomaly
from app.services.metrics import batch_stats


def linear_fit(xs: list[float], ys: list[float]) -> tuple[float, float, float] | None:
    """Least squares y = a + b x. Returns (a, b, r2) or None if not computable."""
    if len(xs) < 3 or len(set(xs)) < 2:
        return None
    b, a = statistics.linear_regression(xs, ys)
    mean_y = statistics.fmean(ys)
    ss_tot = sum((y - mean_y) ** 2 for y in ys)
    ss_res = sum((y - (a + b * x)) ** 2 for x, y in zip(xs, ys))
    r2 = 1 - ss_res / ss_tot if ss_tot else 1.0
    return a, b, r2


def _store(db: Session, **kw) -> AIInsight:
    fp = kw["fingerprint"]
    existing = db.scalar(select(AIInsight).where(AIInsight.fingerprint == fp, AIInsight.status == "active"))
    if existing:
        for k, v in kw.items():
            setattr(existing, k, v)
        return existing
    i = AIInsight(**kw)
    db.add(i)
    db.flush()
    return i


def generate_for_farm(db: Session, farm_id: int, today: date | None = None) -> list[AIInsight]:
    today = today or date.today()
    out: list[AIInsight] = []
    batches = db.scalars(select(Batch).where(Batch.farm_id == farm_id, Batch.status == "active")).all()
    stats = batch_stats(db, list(batches), today)
    for b in batches:
        st = stats[b.id]
        # 1) Growth forecast from the batch's own weight samples (linear trend). Category: forecast.
        pts = db.execute(select(WeightRecord.age_days, func.avg(WeightRecord.average_weight_kg))
                         .where(WeightRecord.batch_id == b.id, WeightRecord.age_days.is_not(None))
                         .group_by(WeightRecord.age_days).order_by(WeightRecord.age_days)).all()
        fit = linear_fit([float(p[0]) for p in pts], [float(p[1]) for p in pts]) if len(pts) >= 3 else None
        if fit and b.expected_end_date:
            a, slope, r2 = fit
            end_age = (b.expected_end_date - b.placement_date).days
            if slope > 0 and end_age > pts[-1][0]:
                proj = round(a + slope * end_age, 3)
                out.append(_store(
                    db, farm_id=farm_id, shed_id=b.shed_id, batch_id=b.id, insight_type="forecast",
                    category="forecast", method="regression",
                    title=f"Batch {b.code}: projected average weight {proj} kg at day {end_age}",
                    body=(f"Linear trend from {len(pts)} weight samples (gain ≈ {slope * 1000:.0f} g/day, "
                          f"fit R² {r2:.2f}). Forecast only — real growth is usually not linear; keep weighing."),
                    data={"projected_weight_kg": proj, "at_age_days": end_age, "slope_kg_per_day": round(slope, 4),
                          "r2": round(r2, 3), "samples": len(pts)},
                    confidence=Decimal(str(round(max(0.0, min(1.0, r2)) * 0.8, 3))),
                    fingerprint=f"growth_forecast:{b.id}"))
        # 2) FCR estimate (explicitly estimated)
        if st.fcr is not None and st.fcr_basis == "estimated":
            out.append(_store(
                db, farm_id=farm_id, shed_id=b.shed_id, batch_id=b.id, insight_type="summary", category="estimated",
                method="rule", title=f"Batch {b.code}: estimated FCR {st.fcr}",
                body=(f"Feed consumed {st.feed_consumed_kg} kg ÷ estimated biomass (latest sampled average "
                      f"{st.latest_avg_weight_kg} kg × {st.live_birds} live birds). Estimate, not a final FCR."),
                data={"fcr": str(st.fcr), "feed_kg": str(st.feed_consumed_kg)}, confidence=Decimal("0.6"),
                fingerprint=f"fcr_estimate:{b.id}"))
        # 3) Mortality trend anomaly over the last 3 days vs prior history (decision support, not a diagnosis)
        start = today - timedelta(days=14)
        rows = dict(db.execute(select(MortalityRecord.record_date, func.sum(MortalityRecord.count))
                               .where(MortalityRecord.batch_id == b.id, MortalityRecord.record_date >= start)
                               .group_by(MortalityRecord.record_date)).all())
        days = [int(rows.get(today - timedelta(days=i), 0)) for i in range(14, -1, -1)
                if today - timedelta(days=i) >= b.placement_date]
        if len(days) >= 6:
            recent, history = sum(days[-3:]), days[:-3]
            anomaly = mortality_anomaly([sum(history[i:i + 3]) for i in range(0, max(1, len(history) - 2))], recent)
            if anomaly:
                out.append(_store(
                    db, farm_id=farm_id, shed_id=b.shed_id, batch_id=b.id, insight_type="anomaly",
                    category="ai_interpretation", method="statistical",
                    title=f"Batch {b.code}: mortality rising over the last 3 days",
                    body=(f"{recent} deaths in 3 days vs a typical {anomaly['mean']} per 3 days earlier. This is a "
                          "statistical signal, not a diagnosis. Please ask your veterinarian to examine the flock."),
                    data=anomaly, confidence=Decimal("0.7"), fingerprint=f"mortality_trend:{b.id}:{today.isoformat()}"))
    # retire insights for batches no longer active
    db.execute(update(AIInsight).where(AIInsight.farm_id == farm_id, AIInsight.status == "active",
                                       AIInsight.batch_id.is_not(None),
                                       AIInsight.batch_id.not_in([b.id for b in batches] or [-1]))
               .values(status="superseded"))
    db.flush()
    return out
