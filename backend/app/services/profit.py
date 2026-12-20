"""Profit engine. Pure, deterministic Decimal arithmetic (never delegated to an LLM).

Company / contract:   Growing Payment + Incentives - Deductions = Net Settlement
Independent:          Revenue - Actual Costs = Profit/Loss
"""
from dataclasses import asdict, dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import extract, func, select
from sqlalchemy.orm import Session

from app.models import Batch, Contract, Expense, Revenue, Settlement

ZERO = Decimal("0")
CENT = Decimal("0.01")


def money(v: Decimal | int | float | str | None) -> Decimal:
    return Decimal(str(v or 0)).quantize(CENT, rounding=ROUND_HALF_UP)


def safe_div(a: Decimal, b: Decimal | int | None, places: str = "0.01") -> Decimal | None:
    if not b:
        return None
    return (Decimal(a) / Decimal(b)).quantize(Decimal(places), rounding=ROUND_HALF_UP)


# ------------------------------------------------------------------ company settlement


@dataclass(frozen=True)
class SettlementInputs:
    payment_model: str  # per_kg | per_bird | fixed
    rate: Decimal
    birds_placed: int
    birds_delivered: int
    weight_delivered_kg: Decimal
    mortality_count: int
    feed_consumed_kg: Decimal | None = None
    target_fcr: Decimal | None = None
    fcr_incentive_per_kg_per_point: Decimal | None = None  # paid per kg delivered per 0.01 FCR below target
    allowed_mortality_pct: Decimal | None = None
    mortality_deduction_per_bird: Decimal | None = None
    extra_incentives: Decimal = ZERO
    extra_deductions: Decimal = ZERO


@dataclass
class SettlementResult:
    growing_payment: Decimal
    fcr: Decimal | None
    fcr_incentive: Decimal
    extra_incentives: Decimal
    incentives: Decimal
    mortality_pct: Decimal | None
    excess_mortality_birds: int
    mortality_deduction: Decimal
    extra_deductions: Decimal
    deductions: Decimal
    net_settlement: Decimal

    def as_dict(self) -> dict:
        return {k: (str(v) if isinstance(v, Decimal) else v) for k, v in asdict(self).items()}


def compute_company_settlement(i: SettlementInputs) -> SettlementResult:
    if i.payment_model == "per_kg":
        growing = money(Decimal(i.rate) * Decimal(i.weight_delivered_kg))
    elif i.payment_model == "per_bird":
        growing = money(Decimal(i.rate) * i.birds_delivered)
    elif i.payment_model == "fixed":
        growing = money(i.rate)
    else:
        raise ValueError(f"Unknown payment model {i.payment_model}")

    fcr = None
    fcr_incentive = ZERO
    if i.feed_consumed_kg and i.weight_delivered_kg and Decimal(i.weight_delivered_kg) > 0:
        fcr = (Decimal(i.feed_consumed_kg) / Decimal(i.weight_delivered_kg)).quantize(Decimal("0.001"), ROUND_HALF_UP)
        if i.target_fcr and i.fcr_incentive_per_kg_per_point and fcr < Decimal(i.target_fcr):
            points = ((Decimal(i.target_fcr) - fcr) * 100).quantize(Decimal("0.01"), ROUND_HALF_UP)
            fcr_incentive = money(points * Decimal(i.fcr_incentive_per_kg_per_point) * Decimal(i.weight_delivered_kg))

    mortality_pct = safe_div(Decimal(i.mortality_count) * 100, i.birds_placed, "0.001")
    excess = 0
    mortality_deduction = ZERO
    if i.allowed_mortality_pct is not None and i.mortality_deduction_per_bird and i.birds_placed:
        allowed_birds = (Decimal(i.allowed_mortality_pct) * i.birds_placed / 100).to_integral_value(ROUND_HALF_UP)
        excess = max(0, i.mortality_count - int(allowed_birds))
        mortality_deduction = money(Decimal(excess) * Decimal(i.mortality_deduction_per_bird))

    extra_inc = money(i.extra_incentives)
    extra_ded = money(i.extra_deductions)
    if extra_inc < 0 or extra_ded < 0:
        raise ValueError("Extra incentives/deductions must be non-negative")
    incentives = money(fcr_incentive + extra_inc)
    deductions = money(mortality_deduction + extra_ded)
    return SettlementResult(
        growing_payment=growing, fcr=fcr, fcr_incentive=fcr_incentive, extra_incentives=extra_inc,
        incentives=incentives, mortality_pct=mortality_pct, excess_mortality_birds=excess,
        mortality_deduction=mortality_deduction, extra_deductions=extra_ded, deductions=deductions,
        net_settlement=money(growing + incentives - deductions),
    )


# ------------------------------------------------------------------ batch profitability


@dataclass
class ProfitResult:
    revenue: Decimal
    costs: Decimal
    profit: Decimal
    birds_placed: int
    birds_sold: int
    kg_sold: Decimal
    cost_per_bird: Decimal | None  # per bird sold
    cost_per_kg: Decimal | None
    revenue_per_bird: Decimal | None
    profit_per_bird: Decimal | None
    profit_per_kg: Decimal | None
    cost_per_bird_placed: Decimal | None
    margin_pct: Decimal | None

    def as_dict(self) -> dict:
        return {k: (str(v) if isinstance(v, Decimal) else v) for k, v in asdict(self).items()}


def compute_profit(revenue: Decimal, costs: Decimal, birds_placed: int, birds_sold: int, kg_sold: Decimal) -> ProfitResult:
    revenue, costs = money(revenue), money(costs)
    profit = money(revenue - costs)
    return ProfitResult(
        revenue=revenue, costs=costs, profit=profit, birds_placed=birds_placed, birds_sold=birds_sold,
        kg_sold=Decimal(kg_sold), cost_per_bird=safe_div(costs, birds_sold), cost_per_kg=safe_div(costs, kg_sold),
        revenue_per_bird=safe_div(revenue, birds_sold), profit_per_bird=safe_div(profit, birds_sold),
        profit_per_kg=safe_div(profit, kg_sold), cost_per_bird_placed=safe_div(costs, birds_placed),
        margin_pct=safe_div(profit * 100, revenue) if revenue else None,
    )


def batch_totals(db: Session, batch_ids: list[int]) -> dict[int, dict]:
    """Revenue, expenses (by category) and sales volume per batch, from the SQL ledger tables."""
    res: dict[int, dict] = {bid: {"revenue": ZERO, "costs": ZERO, "costs_by_category": {}, "birds_sold": 0,
                                  "kg_sold": ZERO, "revenue_by_category": {}} for bid in batch_ids}
    if not batch_ids:
        return res
    for bid, cat, amt in db.execute(select(Expense.batch_id, Expense.category, func.sum(Expense.amount))
                                    .where(Expense.batch_id.in_(batch_ids)).group_by(Expense.batch_id, Expense.category)):
        res[bid]["costs"] += Decimal(amt)
        res[bid]["costs_by_category"][cat] = str(money(amt))
    for bid, cat, amt, birds, kg in db.execute(
        select(Revenue.batch_id, Revenue.category, func.sum(Revenue.amount), func.sum(Revenue.birds_sold),
               func.sum(Revenue.weight_kg)).where(Revenue.batch_id.in_(batch_ids))
        .group_by(Revenue.batch_id, Revenue.category)
    ):
        res[bid]["revenue"] += Decimal(amt)
        res[bid]["revenue_by_category"][cat] = str(money(amt))
        res[bid]["birds_sold"] += int(birds or 0)
        res[bid]["kg_sold"] += Decimal(kg or 0)
    return res


def batch_profit(db: Session, batch: Batch) -> dict:
    t = batch_totals(db, [batch.id])[batch.id]
    result = compute_profit(t["revenue"], t["costs"], batch.chicks_placed, t["birds_sold"], t["kg_sold"])
    out = {"batch_id": batch.id, "batch_type": batch.batch_type, "data_category": "actual", **result.as_dict(),
           "costs_by_category": t["costs_by_category"], "revenue_by_category": t["revenue_by_category"]}
    if batch.batch_type == "company":
        s = db.scalar(select(Settlement).where(Settlement.batch_id == batch.id))
        out["settlement"] = None if not s else {
            "id": s.id, "status": s.status, "net_settlement": str(s.net_settlement),
            "growing_payment": str(s.growing_payment), "incentives": str(s.incentives),
            "deductions": str(s.deductions),
        }
    return out


def batch_projection(batch: Batch, live_birds: int, actual_costs: Decimal) -> dict:
    """Estimated outcome from user-entered plan values. Labelled 'estimated'; never mixed with actuals."""
    if not (batch.expected_final_weight_kg and batch.expected_sale_price_per_kg):
        return {"data_category": "estimated", "available": False,
                "reason": "Set expected final weight and selling price on the batch to see an estimate."}
    exp_mort = Decimal(batch.expected_mortality_pct or 0)
    birds = min(live_birds, int(batch.chicks_placed * (1 - exp_mort / 100)))
    kg = Decimal(birds) * Decimal(batch.expected_final_weight_kg)
    revenue = money(kg * Decimal(batch.expected_sale_price_per_kg))
    return {"data_category": "estimated", "available": True, "expected_birds": birds, "expected_kg": str(kg),
            "expected_revenue": str(revenue), "costs_to_date": str(money(actual_costs)),
            "expected_profit_before_remaining_costs": str(money(revenue - actual_costs))}


def scenario(batch: Batch, live_birds: int, actual_costs: Decimal, *, final_weight_kg: Decimal,
             sale_price_per_kg: Decimal, additional_mortality_pct: Decimal, remaining_costs: Decimal) -> dict:
    """What-if analysis. Category 'scenario'. Inputs are user assumptions, not records."""
    birds = int(Decimal(live_birds) * (1 - Decimal(additional_mortality_pct) / 100))
    kg = Decimal(birds) * Decimal(final_weight_kg)
    revenue = money(kg * Decimal(sale_price_per_kg))
    total_costs = money(Decimal(actual_costs) + Decimal(remaining_costs))
    r = compute_profit(revenue, total_costs, batch.chicks_placed, birds, kg)
    return {"data_category": "scenario", "assumptions": {
        "final_weight_kg": str(final_weight_kg), "sale_price_per_kg": str(sale_price_per_kg),
        "additional_mortality_pct": str(additional_mortality_pct), "remaining_costs": str(remaining_costs)},
        **r.as_dict()}


def period_profitability(db: Session, farm_ids: list[int], year: int | None = None, granularity: str = "month") -> list[dict]:
    """Monthly or yearly revenue/expense/profit across farms (actual records only)."""
    if not farm_ids:
        return []
    def agg(model, date_col):
        cols = [extract("year", date_col).label("y")]
        if granularity == "month":
            cols.append(extract("month", date_col).label("m"))
        stmt = select(*cols, func.sum(model.amount)).where(model.farm_id.in_(farm_ids))
        if year:
            stmt = stmt.where(extract("year", date_col) == year)
        return {tuple(int(x) for x in row[:-1]): Decimal(row[-1]) for row in db.execute(stmt.group_by(*cols))}

    rev = agg(Revenue, Revenue.revenue_date)
    exp = agg(Expense, Expense.expense_date)
    rows = []
    for key in sorted(set(rev) | set(exp)):
        r, e = rev.get(key, ZERO), exp.get(key, ZERO)
        label = f"{key[0]}-{key[1]:02d}" if granularity == "month" else str(key[0])
        rows.append({"period": label, "revenue": str(money(r)), "expenses": str(money(e)), "profit": str(money(r - e))})
    return rows


def settlement_inputs_for(contract: Contract, batch: Batch, *, birds_delivered: int, weight_delivered_kg: Decimal,
                          mortality_count: int, feed_consumed_kg: Decimal | None, extra_incentives: Decimal,
                          extra_deductions: Decimal) -> SettlementInputs:
    return SettlementInputs(
        payment_model=contract.payment_model, rate=contract.rate, birds_placed=batch.chicks_placed,
        birds_delivered=birds_delivered, weight_delivered_kg=weight_delivered_kg, mortality_count=mortality_count,
        feed_consumed_kg=feed_consumed_kg, target_fcr=contract.target_fcr,
        fcr_incentive_per_kg_per_point=contract.fcr_incentive_per_kg_per_point,
        allowed_mortality_pct=contract.allowed_mortality_pct,
        mortality_deduction_per_bird=contract.mortality_deduction_per_bird,
        extra_incentives=extra_incentives, extra_deductions=extra_deductions,
    )


def today() -> date:
    return date.today()
