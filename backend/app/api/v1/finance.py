"""Expenses, revenue, companies, contracts, settlements and profitability. All totals are computed in Python/SQL."""
from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import func, select

from app.api.deps import DB, CurrentUser, FarmAccess, accessible_farm_ids, get_batch_in_farm, resolve_farm_access
from app.api.v1.farms import farm_access
from app.core.errors import Conflict, DomainError, Forbidden, NotFound
from app.core.permissions import CAP_FINANCE, CAP_MANAGE, CAP_OWNER
from app.core.security import utcnow
from app.models import Batch, Company, CompanyRelationship, Contract, Expense, Revenue, Settlement, Supplier
from app.models.inventory_finance import EXPENSE_CATEGORIES, REVENUE_CATEGORIES
from app.schemas.common import ORM, Dec, OptDec
from app.services import audit
from app.services.metrics import batch_stats
from app.services.profit import compute_company_settlement, money, period_profitability, settlement_inputs_for

router = APIRouter(tags=["finance"])


def finance_access(farm_id: int, user: CurrentUser, db: DB) -> FarmAccess:
    return resolve_farm_access(db, user, farm_id).require(CAP_FINANCE)


def _finance_farm_ids(db, user, farm_id: int | None) -> list[int]:
    """Farms whose finance this user may see. A farm worker asking for finance gets a 403, not an empty total."""
    if farm_id:
        return [resolve_farm_access(db, user, farm_id).require(CAP_FINANCE).farm.id]
    accesses = [resolve_farm_access(db, user, i) for i in accessible_farm_ids(db, user)]
    ids = [a.farm.id for a in accesses if a.can(CAP_FINANCE)]
    if not ids and any(a.role == "worker" for a in accesses):
        raise Forbidden("Farm workers cannot view farm analytics or finance")
    return ids


# ------------------------------------------------------------------ expenses


class ExpenseIn(BaseModel):
    category: Literal[EXPENSE_CATEGORIES]  # type: ignore[valid-type]
    amount: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    expense_date: date = Field(default_factory=date.today)
    batch_id: int | None = None
    shed_id: int | None = None
    supplier_id: int | None = None
    description: str | None = Field(default=None, max_length=1000)
    invoice_number: str | None = Field(default=None, max_length=80)
    payment_method: str | None = Field(default=None, max_length=30)
    payment_reference: str | None = Field(default=None, max_length=120)
    client_ref: str | None = Field(default=None, max_length=64, pattern=r"^[A-Za-z0-9_\-:.]+$")


class ExpenseOut(ORM):
    id: int
    farm_id: int
    batch_id: int | None
    shed_id: int | None
    supplier_id: int | None
    category: str
    amount: Dec
    expense_date: date
    description: str | None
    invoice_number: str | None
    payment_method: str | None
    payment_reference: str | None
    created_at: datetime


def _check_links(db, access: FarmAccess, batch_id, supplier_id):
    if batch_id:
        get_batch_in_farm(db, access, batch_id)
    if supplier_id:
        s = db.get(Supplier, supplier_id)
        if not s or s.farm_id != access.farm.id:
            raise DomainError("Supplier not found on this farm")


@router.get("/farms/{farm_id}/expenses", response_model=list[ExpenseOut])
def list_expenses(db: DB, access: FarmAccess = Depends(finance_access), batch_id: int | None = None,
                  category: str | None = None, date_from: date | None = None, date_to: date | None = None,
                  limit: int = Query(200, le=1000), offset: int = 0):
    stmt = select(Expense).where(Expense.farm_id == access.farm.id)
    if batch_id:
        stmt = stmt.where(Expense.batch_id == batch_id)
    if category:
        stmt = stmt.where(Expense.category == category)
    if date_from:
        stmt = stmt.where(Expense.expense_date >= date_from)
    if date_to:
        stmt = stmt.where(Expense.expense_date <= date_to)
    return db.scalars(stmt.order_by(Expense.expense_date.desc(), Expense.id.desc()).limit(limit).offset(offset)).all()


@router.post("/farms/{farm_id}/expenses", response_model=ExpenseOut, status_code=201)
def create_expense(body: ExpenseIn, db: DB, access: FarmAccess = Depends(finance_access)):
    if body.client_ref:
        ex = db.scalar(select(Expense).where(Expense.client_ref == body.client_ref, Expense.farm_id == access.farm.id))
        if ex:
            return ex
    _check_links(db, access, body.batch_id, body.supplier_id)
    e = Expense(farm_id=access.farm.id, created_by_id=access.user.id, **body.model_dump())
    db.add(e)
    db.flush()
    audit.record(db, user_id=access.user.id, action="expense.create", entity_type="expense", entity_id=e.id,
                 farm_id=access.farm.id, after=audit.snapshot(e))
    db.commit()
    return e


@router.delete("/farms/{farm_id}/expenses/{expense_id}", status_code=204)
def delete_expense(expense_id: int, db: DB, access: FarmAccess = Depends(finance_access)):
    access.require(CAP_OWNER)
    e = db.get(Expense, expense_id)
    if not e or e.farm_id != access.farm.id:
        raise NotFound("Expense not found")
    audit.record(db, user_id=access.user.id, action="expense.delete", entity_type="expense", entity_id=e.id,
                 farm_id=access.farm.id, before=audit.snapshot(e))
    db.delete(e)
    db.commit()


# ------------------------------------------------------------------ revenue


class RevenueIn(BaseModel):
    category: Literal[REVENUE_CATEGORIES]  # type: ignore[valid-type]
    revenue_date: date = Field(default_factory=date.today)
    batch_id: int | None = None
    birds_sold: int | None = Field(default=None, ge=0)
    weight_kg: Decimal | None = Field(default=None, ge=0)
    unit_price: Decimal | None = Field(default=None, ge=0)
    price_basis: Literal["per_kg", "per_bird", "per_unit"] | None = None
    amount: Decimal | None = Field(default=None, gt=0)
    buyer_name: str | None = Field(default=None, max_length=150)
    payment_reference: str | None = Field(default=None, max_length=120)
    description: str | None = None
    record_bird_sale: bool = Field(default=True, description="Also record the birds leaving the batch")
    client_ref: str | None = Field(default=None, max_length=64, pattern=r"^[A-Za-z0-9_\-:.]+$")

    @model_validator(mode="after")
    def _amount(self):
        if self.amount is None:
            if self.unit_price is None or self.price_basis is None:
                raise ValueError("Provide amount, or unit price with price basis")
            qty = {"per_kg": self.weight_kg, "per_bird": self.birds_sold}.get(self.price_basis)
            if qty is None:
                raise ValueError("Quantity for the chosen price basis is missing")
            self.amount = money(Decimal(qty) * self.unit_price)
            if self.amount <= 0:
                raise ValueError("Amount must be positive")
        return self


class RevenueOut(ORM):
    id: int
    farm_id: int
    batch_id: int | None
    category: str
    birds_sold: int | None
    weight_kg: OptDec
    unit_price: OptDec
    price_basis: str | None
    amount: Dec
    revenue_date: date
    buyer_name: str | None
    settlement_id: int | None
    payment_reference: str | None
    description: str | None
    created_at: datetime


@router.get("/farms/{farm_id}/revenues", response_model=list[RevenueOut])
def list_revenues(db: DB, access: FarmAccess = Depends(finance_access), batch_id: int | None = None,
                  limit: int = Query(200, le=1000), offset: int = 0):
    stmt = select(Revenue).where(Revenue.farm_id == access.farm.id)
    if batch_id:
        stmt = stmt.where(Revenue.batch_id == batch_id)
    return db.scalars(stmt.order_by(Revenue.revenue_date.desc(), Revenue.id.desc()).limit(limit).offset(offset)).all()


@router.post("/farms/{farm_id}/revenues", response_model=RevenueOut, status_code=201)
def create_revenue(body: RevenueIn, db: DB, access: FarmAccess = Depends(finance_access)):
    if body.client_ref:
        ex = db.scalar(select(Revenue).where(Revenue.client_ref == body.client_ref, Revenue.farm_id == access.farm.id))
        if ex:
            return ex
    batch = get_batch_in_farm(db, access, body.batch_id) if body.batch_id else None
    if body.category == "company_settlement":
        raise DomainError("Company settlement revenue is recorded by marking the settlement as paid")
    r = Revenue(farm_id=access.farm.id, created_by_id=access.user.id,
                **body.model_dump(exclude={"record_bird_sale"}))
    db.add(r)
    db.flush()
    if batch and body.category == "bird_sale" and body.birds_sold and body.record_bird_sale:
        from app.services.operations import BirdIn, create_operation
        create_operation(db, access, "birds", BirdIn(
            shed_id=batch.shed_id, batch_id=batch.id, record_date=body.revenue_date, event_type="sale",
            quantity=body.birds_sold, total_weight_kg=body.weight_kg, notes=f"Sale recorded with revenue #{r.id}",
            client_ref=f"{body.client_ref}:birds" if body.client_ref else None))
    audit.record(db, user_id=access.user.id, action="revenue.create", entity_type="revenue", entity_id=r.id,
                 farm_id=access.farm.id, after=audit.snapshot(r))
    db.commit()
    return r


# ------------------------------------------------------------------ summary & profitability


@router.get("/finance/summary")
def finance_summary(user: CurrentUser, db: DB, date_from: date | None = None, date_to: date | None = None,
                    farm_id: int | None = None):
    """Totals across farms where the user may see finance. Actual records only."""
    ids = _finance_farm_ids(db, user, farm_id)
    if not ids:
        return {"farms": [], "revenue": "0.00", "expenses": "0.00", "profit": "0.00", "by_category": {},
                "data_category": "actual"}

    def flt(stmt, col):
        if date_from:
            stmt = stmt.where(col >= date_from)
        if date_to:
            stmt = stmt.where(col <= date_to)
        return stmt

    rev = db.scalar(flt(select(func.coalesce(func.sum(Revenue.amount), 0)).where(Revenue.farm_id.in_(ids)),
                        Revenue.revenue_date))
    exp = db.scalar(flt(select(func.coalesce(func.sum(Expense.amount), 0)).where(Expense.farm_id.in_(ids)),
                        Expense.expense_date))
    by_cat = dict(db.execute(flt(select(Expense.category, func.sum(Expense.amount)).where(Expense.farm_id.in_(ids)),
                                 Expense.expense_date).group_by(Expense.category)).all())
    return {"farms": ids, "revenue": str(money(rev)), "expenses": str(money(exp)), "profit": str(money(rev - exp)),
            "by_category": {k: str(money(v)) for k, v in sorted(by_cat.items(), key=lambda kv: -kv[1])},
            "data_category": "actual"}


@router.get("/finance/profitability")
def profitability(user: CurrentUser, db: DB, granularity: Literal["month", "year"] = "month",
                  year: int | None = None, farm_id: int | None = None):
    ids = _finance_farm_ids(db, user, farm_id)
    return {"granularity": granularity, "data_category": "actual",
            "rows": period_profitability(db, ids, year, granularity)}


# ------------------------------------------------------------------ companies & contracts


class CompanyIn(BaseModel):
    name: str = Field(min_length=2, max_length=150)
    registration_number: str | None = None
    contact_name: str | None = None
    contact_phone: str | None = Field(default=None, pattern=r"^\+?[0-9]{10,15}$")
    contact_email: str | None = None
    address: str | None = None


class CompanyOut(ORM):
    id: int
    name: str
    registration_number: str | None
    contact_name: str | None
    contact_phone: str | None
    contact_email: str | None
    address: str | None


@router.get("/farms/{farm_id}/companies", response_model=list[CompanyOut])
def farm_companies(db: DB, access: FarmAccess = Depends(farm_access)):
    return db.scalars(select(Company).join(CompanyRelationship, CompanyRelationship.company_id == Company.id)
                      .where(CompanyRelationship.farm_id == access.farm.id).order_by(Company.name)).all()


@router.post("/farms/{farm_id}/companies", response_model=CompanyOut, status_code=201)
def add_company(body: CompanyIn, db: DB, access: FarmAccess = Depends(farm_access)):
    """Create a company record and link it to the farm."""
    access.require(CAP_MANAGE)
    c = Company(created_by_id=access.user.id, **body.model_dump())
    db.add(c)
    db.flush()
    db.add(CompanyRelationship(company_id=c.id, farm_id=access.farm.id, started_on=date.today()))
    audit.record(db, user_id=access.user.id, action="company.create", entity_type="company", entity_id=c.id,
                 farm_id=access.farm.id)
    db.commit()
    return c


class ContractIn(BaseModel):
    company_id: int
    reference: str | None = Field(default=None, max_length=80)
    start_date: date | None = None
    end_date: date | None = None
    payment_model: Literal["per_kg", "per_bird", "fixed"]
    rate: Decimal = Field(ge=0)
    target_fcr: Decimal | None = Field(default=None, gt=0, le=10)
    fcr_incentive_per_kg_per_point: Decimal | None = Field(default=None, ge=0)
    allowed_mortality_pct: Decimal | None = Field(default=None, ge=0, le=100)
    mortality_deduction_per_bird: Decimal | None = Field(default=None, ge=0)
    terms_text: str | None = None
    extra_rules: dict | None = None


class ContractOut(ORM):
    id: int
    company_id: int
    farm_id: int
    reference: str | None
    status: str
    start_date: date | None
    end_date: date | None
    payment_model: str
    rate: Dec
    target_fcr: OptDec
    fcr_incentive_per_kg_per_point: OptDec
    allowed_mortality_pct: OptDec
    mortality_deduction_per_bird: OptDec
    terms_text: str | None
    extra_rules: dict | None
    version: int


@router.get("/farms/{farm_id}/contracts", response_model=list[ContractOut])
def list_contracts(db: DB, access: FarmAccess = Depends(farm_access)):
    access.require(CAP_MANAGE)  # contract rates are money: not for workers or vets
    return db.scalars(select(Contract).where(Contract.farm_id == access.farm.id).order_by(Contract.id.desc())).all()


@router.post("/farms/{farm_id}/contracts", response_model=ContractOut, status_code=201)
def create_contract(body: ContractIn, db: DB, access: FarmAccess = Depends(farm_access)):
    access.require(CAP_MANAGE)
    if not db.scalar(select(CompanyRelationship.id).where(CompanyRelationship.farm_id == access.farm.id,
                                                          CompanyRelationship.company_id == body.company_id)):
        raise DomainError("Company is not linked to this farm")
    if body.start_date and body.end_date and body.end_date < body.start_date:
        raise DomainError("End date must be after start date")
    c = Contract(farm_id=access.farm.id, created_by_id=access.user.id, **body.model_dump())
    db.add(c)
    db.flush()
    audit.record(db, user_id=access.user.id, action="contract.create", entity_type="contract", entity_id=c.id,
                 farm_id=access.farm.id, after=audit.snapshot(c))
    db.commit()
    return c


# ------------------------------------------------------------------ settlements


class SettlementIn(BaseModel):
    birds_delivered: int = Field(ge=0)
    weight_delivered_kg: Decimal = Field(ge=0)
    extra_incentives: Decimal = Field(default=Decimal("0"), ge=0)
    extra_deductions: Decimal = Field(default=Decimal("0"), ge=0)
    feed_consumed_kg: Decimal | None = Field(default=None, ge=0, description="Defaults to recorded feed consumption")
    notes: str | None = None


class SettlementOut(ORM):
    id: int
    batch_id: int
    farm_id: int
    company_id: int
    contract_id: int | None
    status: str
    birds_delivered: int
    weight_delivered_kg: Dec
    feed_consumed_kg: OptDec
    growing_payment: Dec
    incentives: Dec
    deductions: Dec
    net_settlement: Dec
    calculation: dict
    payment_reference: str | None
    paid_at: datetime | None
    notes: str | None
    version: int


def _compute(db, batch: Batch, body: SettlementIn):
    if batch.batch_type != "company":
        raise DomainError("Settlements apply to company/contract batches")
    if not batch.contract_id:
        raise DomainError("Attach a contract to this batch first")
    contract = db.get(Contract, batch.contract_id)
    st = batch_stats(db, [batch])[batch.id]
    feed = body.feed_consumed_kg if body.feed_consumed_kg is not None else (st.feed_consumed_kg or None)
    inputs = settlement_inputs_for(contract, batch, birds_delivered=body.birds_delivered,
                                   weight_delivered_kg=body.weight_delivered_kg, mortality_count=st.mortality_total,
                                   feed_consumed_kg=feed, extra_incentives=body.extra_incentives,
                                   extra_deductions=body.extra_deductions)
    return contract, feed, compute_company_settlement(inputs), inputs


@router.post("/farms/{farm_id}/batches/{batch_id}/settlement/preview")
def preview_settlement(batch_id: int, body: SettlementIn, db: DB, access: FarmAccess = Depends(finance_access)):
    batch = get_batch_in_farm(db, access, batch_id)
    _, feed, result, inputs = _compute(db, batch, body)
    return {"data_category": "calculated", "feed_consumed_kg": str(feed) if feed is not None else None,
            "mortality_count": inputs.mortality_count, **result.as_dict()}


@router.get("/farms/{farm_id}/batches/{batch_id}/settlement", response_model=SettlementOut | None)
def get_settlement(batch_id: int, db: DB, access: FarmAccess = Depends(finance_access)):
    get_batch_in_farm(db, access, batch_id)
    return db.scalar(select(Settlement).where(Settlement.batch_id == batch_id))


@router.put("/farms/{farm_id}/batches/{batch_id}/settlement", response_model=SettlementOut)
def save_settlement(batch_id: int, body: SettlementIn, db: DB, access: FarmAccess = Depends(finance_access)):
    """Create or recalculate the draft settlement (idempotent per batch)."""
    batch = get_batch_in_farm(db, access, batch_id)
    contract, feed, r, inputs = _compute(db, batch, body)
    s = db.scalar(select(Settlement).where(Settlement.batch_id == batch.id).with_for_update())
    if s and s.status != "draft":
        raise Conflict(f"Settlement is {s.status} and can no longer be recalculated")
    calc = {**r.as_dict(), "inputs": {k: (str(v) if isinstance(v, Decimal) else v) for k, v in vars(inputs).items()}}
    values = dict(birds_delivered=body.birds_delivered, weight_delivered_kg=body.weight_delivered_kg,
                  feed_consumed_kg=feed, growing_payment=r.growing_payment, incentives=r.incentives,
                  deductions=r.deductions, net_settlement=r.net_settlement, calculation=calc, notes=body.notes)
    if s:
        for k, v in values.items():
            setattr(s, k, v)
    else:
        s = Settlement(batch_id=batch.id, farm_id=access.farm.id, company_id=batch.company_id, contract_id=contract.id,
                       created_by_id=access.user.id, **values)
        db.add(s)
    db.flush()
    audit.record(db, user_id=access.user.id, action="settlement.save", entity_type="settlement", entity_id=s.id,
                 farm_id=access.farm.id, after={"net_settlement": str(s.net_settlement)})
    db.commit()
    return s


class SettlementStatusIn(BaseModel):
    status: Literal["confirmed", "paid", "disputed"]
    payment_reference: str | None = Field(default=None, max_length=120)
    paid_on: date | None = None


SETTLEMENT_FLOW = {"draft": {"confirmed", "disputed"}, "confirmed": {"paid", "disputed"}, "disputed": {"draft",
                   "confirmed"}, "paid": set()}


@router.post("/farms/{farm_id}/batches/{batch_id}/settlement/status", response_model=SettlementOut)
def settlement_status(batch_id: int, body: SettlementStatusIn, db: DB, access: FarmAccess = Depends(finance_access)):
    get_batch_in_farm(db, access, batch_id)
    s = db.scalar(select(Settlement).where(Settlement.batch_id == batch_id).with_for_update())
    if not s:
        raise NotFound("No settlement for this batch")
    if body.status not in SETTLEMENT_FLOW[s.status]:
        raise DomainError(f"Cannot change settlement from {s.status} to {body.status}")
    prev = s.status
    s.status = body.status
    if body.status == "paid":
        if not body.payment_reference:
            raise DomainError("Payment reference is required when marking a settlement as paid")
        s.payment_reference = body.payment_reference
        s.paid_at = utcnow()
        if s.net_settlement > 0 and not db.scalar(select(Revenue.id).where(Revenue.settlement_id == s.id)):
            db.add(Revenue(farm_id=s.farm_id, batch_id=s.batch_id, category="company_settlement",
                           amount=s.net_settlement, revenue_date=body.paid_on or date.today(), settlement_id=s.id,
                           birds_sold=s.birds_delivered, weight_kg=s.weight_delivered_kg,
                           payment_reference=body.payment_reference, created_by_id=access.user.id,
                           description="Company settlement"))
    audit.record(db, user_id=access.user.id, action="settlement.status", entity_type="settlement", entity_id=s.id,
                 farm_id=access.farm.id, before={"status": prev}, after={"status": s.status})
    db.commit()
    return s
