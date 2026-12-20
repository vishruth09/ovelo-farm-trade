"""Batch outlook: days left to the planned sale date and a projected final weight.

The projection is a straight-line growth trend (least squares) over the recent weight samples, extended to the
planned sale date. It is always labelled "estimated" and is never stored over the recorded weights."""
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Batch, WeightRecord

TREND_WINDOW_DAYS = 21  # samples older than this (before the latest one) don't describe current growth
MIN_SPAN_DAYS = 2


@dataclass
class Outlook:
    days_to_sale: int | None
    growth_kg_per_day: Decimal | None
    projected_final_weight_kg: Decimal | None
    reason: str | None  # why there is no projection, in plain words

    def as_dict(self) -> dict:
        return {
            "data_category": "estimated",
            "planned_sale_date_set": self.days_to_sale is not None,
            "days_to_sale": self.days_to_sale,
            "growth_kg_per_day": None if self.growth_kg_per_day is None else str(self.growth_kg_per_day),
            "projected_final_weight_kg": None if self.projected_final_weight_kg is None
            else str(self.projected_final_weight_kg),
            "reason": self.reason,
        }


def growth_slope(points: list[tuple[int, Decimal]]) -> Decimal | None:
    """Least-squares slope (kg/day) for (day_number, avg_weight) points. None if the data cannot support a trend."""
    if len(points) < 2:
        return None
    xs = [Decimal(x) for x, _ in points]
    ys = [Decimal(y) for _, y in points]
    if max(xs) - min(xs) < MIN_SPAN_DAYS:
        return None
    n = Decimal(len(points))
    mx, my = sum(xs) / n, sum(ys) / n
    den = sum((x - mx) ** 2 for x in xs)
    if den == 0:
        return None
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / den


def batch_outlooks(db: Session, batches: list[Batch], today: date | None = None) -> dict[int, Outlook]:
    today = today or date.today()
    if not batches:
        return {}
    ids = [b.id for b in batches]
    # one grouped query: average sampled weight per batch per day
    rows = db.execute(
        select(WeightRecord.batch_id, WeightRecord.record_date, func.avg(WeightRecord.average_weight_kg))
        .where(WeightRecord.batch_id.in_(ids), WeightRecord.record_date >= today - timedelta(days=120))
        .group_by(WeightRecord.batch_id, WeightRecord.record_date)
    ).all()
    samples: dict[int, list[tuple[date, Decimal]]] = {}
    for bid, d, avg in rows:
        samples.setdefault(bid, []).append((d, Decimal(avg)))

    out: dict[int, Outlook] = {}
    for b in batches:
        sale = b.expected_end_date
        days_to_sale = (sale - today).days if sale else None
        pts = sorted(samples.get(b.id, []))
        if not sale:
            out[b.id] = Outlook(None, None, None, "no_sale_date")
            continue
        if not pts:
            out[b.id] = Outlook(days_to_sale, None, None, "no_weights")
            continue
        last_date, last_w = pts[-1]
        recent = [(d, w) for d, w in pts if d >= last_date - timedelta(days=TREND_WINDOW_DAYS)]
        slope = growth_slope([((d - b.placement_date).days, w) for d, w in recent])
        if slope is None:
            out[b.id] = Outlook(days_to_sale, None, None, "need_more_weights")
            continue
        if slope <= 0:
            out[b.id] = Outlook(days_to_sale, slope.quantize(Decimal("0.0001")), None, "no_growth")
            continue
        days_ahead = max(0, (sale - last_date).days)
        projected = (last_w + slope * days_ahead).quantize(Decimal("0.001"))
        out[b.id] = Outlook(days_to_sale, slope.quantize(Decimal("0.0001")), projected, None)
    return out
