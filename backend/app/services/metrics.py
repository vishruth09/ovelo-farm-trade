"""Batch-level operational metrics computed with grouped SQL queries (no N+1).

Every derived value is labelled: `actual` values come directly from records; `estimated` values combine records
with sampling (e.g. biomass from average weight). Values that cannot be computed are None ("Data unavailable")."""
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.models import Batch, BirdRecord, FeedRecord, MortalityRecord, WaterRecord, WeightRecord

ZERO = Decimal("0")
OUT_EVENTS = ("sale", "cull", "transfer_out", "adjustment_out")
IN_EVENTS = ("transfer_in", "adjustment_in")


def q(v, places: str = "0.001") -> Decimal | None:
    return None if v is None else Decimal(v).quantize(Decimal(places))


@dataclass
class BatchStats:
    batch_id: int
    chicks_placed: int
    age_days: int
    mortality_total: int = 0
    mortality_today: int = 0
    mortality_7d: int = 0
    birds_sold: int = 0
    birds_culled: int = 0
    birds_in: int = 0
    birds_out: int = 0
    live_birds: int = 0
    mortality_pct: Decimal | None = None
    feed_received_kg: Decimal = ZERO
    feed_consumed_kg: Decimal = ZERO
    feed_stock_kg: Decimal = ZERO
    feed_consumed_today_kg: Decimal = ZERO
    sold_weight_kg: Decimal = ZERO
    water_today_litres: Decimal | None = None
    latest_avg_weight_kg: Decimal | None = None
    latest_weight_date: date | None = None
    fcr: Decimal | None = None
    fcr_basis: str | None = None  # "actual" (sold weight) | "estimated" (sampled biomass)
    expected_feed_today_kg: Decimal | None = None  # estimated from user-entered plan
    extras: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return asdict(self)


def batch_stats(db: Session, batches: list[Batch], today: date | None = None) -> dict[int, BatchStats]:
    today = today or date.today()
    if not batches:
        return {}
    ids = [b.id for b in batches]
    out = {
        b.id: BatchStats(batch_id=b.id, chicks_placed=b.chicks_placed,
                         age_days=max(0, ((b.actual_end_date or today) - b.placement_date).days))
        for b in batches
    }
    week_ago = today - timedelta(days=6)

    for bid, total, today_c, wk in db.execute(
        select(
            MortalityRecord.batch_id,
            func.sum(MortalityRecord.count),
            func.sum(case((MortalityRecord.record_date == today, MortalityRecord.count), else_=0)),
            func.sum(case((MortalityRecord.record_date >= week_ago, MortalityRecord.count), else_=0)),
        ).where(MortalityRecord.batch_id.in_(ids)).group_by(MortalityRecord.batch_id)
    ):
        s = out[bid]
        s.mortality_total, s.mortality_today, s.mortality_7d = int(total or 0), int(today_c or 0), int(wk or 0)

    for bid, ev, qty, wt in db.execute(
        select(BirdRecord.batch_id, BirdRecord.event_type, func.sum(BirdRecord.quantity),
               func.sum(BirdRecord.total_weight_kg))
        .where(BirdRecord.batch_id.in_(ids)).group_by(BirdRecord.batch_id, BirdRecord.event_type)
    ):
        s = out[bid]
        qty = int(qty or 0)
        if ev in OUT_EVENTS:
            s.birds_out += qty
        if ev in IN_EVENTS:
            s.birds_in += qty
        if ev == "sale":
            s.birds_sold += qty
            s.sold_weight_kg += Decimal(wt or 0)
        if ev == "cull":
            s.birds_culled += qty

    for bid, et, qty, qty_today in db.execute(
        select(FeedRecord.batch_id, FeedRecord.entry_type, func.sum(FeedRecord.quantity_kg),
               func.sum(case((FeedRecord.record_date == today, FeedRecord.quantity_kg), else_=0)))
        .where(FeedRecord.batch_id.in_(ids)).group_by(FeedRecord.batch_id, FeedRecord.entry_type)
    ):
        s = out[bid]
        qty = Decimal(qty or 0)
        if et == "received":
            s.feed_received_kg += qty
            s.feed_stock_kg += qty
        elif et == "adjustment_in":
            s.feed_stock_kg += qty
        elif et == "consumed":
            s.feed_consumed_kg += qty
            s.feed_stock_kg -= qty
            s.feed_consumed_today_kg = Decimal(qty_today or 0)
        elif et == "adjustment_out":
            s.feed_stock_kg -= qty

    for bid, litres in db.execute(
        select(WaterRecord.batch_id, func.sum(WaterRecord.consumption_litres))
        .where(WaterRecord.batch_id.in_(ids), WaterRecord.record_date == today).group_by(WaterRecord.batch_id)
    ):
        out[bid].water_today_litres = Decimal(litres) if litres is not None else None

    latest = (
        select(WeightRecord.batch_id, WeightRecord.average_weight_kg, WeightRecord.record_date,
               func.row_number().over(partition_by=WeightRecord.batch_id,
                                      order_by=(WeightRecord.record_date.desc(), WeightRecord.id.desc())).label("rn"))
        .where(WeightRecord.batch_id.in_(ids)).subquery()
    )
    for bid, avg, d in db.execute(select(latest.c.batch_id, latest.c.average_weight_kg, latest.c.record_date)
                                  .where(latest.c.rn == 1)):
        out[bid].latest_avg_weight_kg, out[bid].latest_weight_date = Decimal(avg), d

    by_id = {b.id: b for b in batches}
    for bid, s in out.items():
        b = by_id[bid]
        s.live_birds = s.chicks_placed + s.birds_in - s.mortality_total - s.birds_out
        s.mortality_pct = q(Decimal(s.mortality_total) * 100 / s.chicks_placed, "0.01") if s.chicks_placed else None
        s.feed_stock_kg = q(s.feed_stock_kg)
        if s.feed_consumed_kg > 0 and s.sold_weight_kg > 0 and s.live_birds <= 0:
            s.fcr, s.fcr_basis = q(s.feed_consumed_kg / s.sold_weight_kg), "actual"
        elif s.feed_consumed_kg > 0 and s.latest_avg_weight_kg and s.live_birds > 0:
            biomass = s.latest_avg_weight_kg * s.live_birds + s.sold_weight_kg
            if biomass > 0:
                s.fcr, s.fcr_basis = q(s.feed_consumed_kg / biomass), "estimated"
        if b.expected_feed_per_bird_g_day and s.live_birds > 0:
            s.expected_feed_today_kg = q(Decimal(b.expected_feed_per_bird_g_day) * s.live_birds / 1000)
    return out


def daily_series(db: Session, batch_id: int, days: int = 30, today: date | None = None) -> dict[str, list]:
    """Per-day mortality, feed consumed, water and average weight for charts."""
    today = today or date.today()
    start = today - timedelta(days=days - 1)
    mort = dict(db.execute(select(MortalityRecord.record_date, func.sum(MortalityRecord.count))
                           .where(MortalityRecord.batch_id == batch_id, MortalityRecord.record_date >= start)
                           .group_by(MortalityRecord.record_date)).all())
    feed = dict(db.execute(select(FeedRecord.record_date, func.sum(FeedRecord.quantity_kg))
                           .where(FeedRecord.batch_id == batch_id, FeedRecord.entry_type == "consumed",
                                  FeedRecord.record_date >= start).group_by(FeedRecord.record_date)).all())
    water = dict(db.execute(select(WaterRecord.record_date, func.sum(WaterRecord.consumption_litres))
                            .where(WaterRecord.batch_id == batch_id, WaterRecord.record_date >= start)
                            .group_by(WaterRecord.record_date)).all())
    weight = dict(db.execute(select(WeightRecord.record_date, func.avg(WeightRecord.average_weight_kg))
                             .where(WeightRecord.batch_id == batch_id).group_by(WeightRecord.record_date)).all())
    rows = []
    for i in range(days):
        d = start + timedelta(days=i)
        rows.append({
            "date": d.isoformat(),
            "mortality": int(mort[d]) if d in mort else None,
            "feed_kg": str(q(feed[d])) if d in feed else None,
            "water_litres": str(q(water[d])) if d in water and water[d] is not None else None,
            "avg_weight_kg": str(q(weight[d], "0.0001")) if d in weight else None,
        })
    return {"days": rows}
