"""Suppliers, inventory items and stock movements (SQL transactions, no negative stock)."""
from datetime import datetime
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.api.deps import DB, FarmAccess, hide_money
from app.api.v1.farms import farm_access
from app.core.errors import Conflict, DomainError, NotFound
from app.core.permissions import CAP_MANAGE, CAP_OPS
from app.models import Expense, InventoryItem, InventoryTransaction, Supplier
from app.models.inventory_finance import INVENTORY_CATEGORIES
from app.schemas.common import ORM, Dec, OptDec
from app.services import audit
from app.services.inventory import adjust_stock

router = APIRouter(tags=["inventory"])


class SupplierIn(BaseModel):
    name: str = Field(min_length=2, max_length=150)
    supplies: str | None = Field(default=None, max_length=150)
    contact_name: str | None = None
    phone: str | None = Field(default=None, pattern=r"^\+?[0-9]{10,15}$")
    email: str | None = None
    address: str | None = None


class SupplierOut(ORM):
    id: int
    farm_id: int
    name: str
    supplies: str | None
    contact_name: str | None
    phone: str | None
    email: str | None
    address: str | None


@router.get("/farms/{farm_id}/suppliers", response_model=list[SupplierOut])
def list_suppliers(db: DB, access: FarmAccess = Depends(farm_access)):
    return db.scalars(select(Supplier).where(Supplier.farm_id == access.farm.id).order_by(Supplier.name)).all()


@router.post("/farms/{farm_id}/suppliers", response_model=SupplierOut, status_code=201)
def create_supplier(body: SupplierIn, db: DB, access: FarmAccess = Depends(farm_access)):
    access.require(CAP_MANAGE)
    s = Supplier(farm_id=access.farm.id, **body.model_dump())
    db.add(s)
    db.flush()
    audit.record(db, user_id=access.user.id, action="supplier.create", entity_type="supplier", entity_id=s.id,
                 farm_id=access.farm.id)
    db.commit()
    return s


class ItemIn(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    category: Literal[INVENTORY_CATEGORIES]  # type: ignore[valid-type]
    unit: str = Field(min_length=1, max_length=20)
    reorder_level: Decimal | None = Field(default=None, ge=0)
    default_supplier_id: int | None = None


class ItemUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=150)
    reorder_level: Decimal | None = Field(default=None, ge=0)
    default_supplier_id: int | None = None
    version: int


class ItemOut(ORM):
    id: int
    farm_id: int
    name: str
    category: str
    unit: str
    quantity_on_hand: Dec
    reorder_level: OptDec
    average_unit_cost: OptDec
    default_supplier_id: int | None
    version: int
    low_stock: bool = False


def _item_out(i: InventoryItem, access: FarmAccess | None = None) -> ItemOut:
    o = ItemOut.model_validate(i)
    if access is not None:
        hide_money(access, o, "average_unit_cost")
    o.low_stock = i.reorder_level is not None and i.quantity_on_hand <= i.reorder_level
    return o


@router.get("/farms/{farm_id}/inventory", response_model=list[ItemOut])
def list_items(db: DB, access: FarmAccess = Depends(farm_access), category: str | None = None):
    stmt = select(InventoryItem).where(InventoryItem.farm_id == access.farm.id)
    if category:
        stmt = stmt.where(InventoryItem.category == category)
    return [_item_out(i, access) for i in db.scalars(stmt.order_by(InventoryItem.name))]


@router.post("/farms/{farm_id}/inventory", response_model=ItemOut, status_code=201)
def create_item(body: ItemIn, db: DB, access: FarmAccess = Depends(farm_access)):
    access.require(CAP_MANAGE)
    if db.scalar(select(InventoryItem.id).where(InventoryItem.farm_id == access.farm.id,
                                                func.lower(InventoryItem.name) == body.name.lower())):
        raise Conflict("An item with this name already exists")
    if body.default_supplier_id:
        s = db.get(Supplier, body.default_supplier_id)
        if not s or s.farm_id != access.farm.id:
            raise DomainError("Supplier not found on this farm")
    i = InventoryItem(farm_id=access.farm.id, **body.model_dump())
    db.add(i)
    db.flush()
    audit.record(db, user_id=access.user.id, action="inventory.create_item", entity_type="inventory_item",
                 entity_id=i.id, farm_id=access.farm.id)
    db.commit()
    return _item_out(i, access)


@router.patch("/farms/{farm_id}/inventory/{item_id}", response_model=ItemOut)
def update_item(item_id: int, body: ItemUpdate, db: DB, access: FarmAccess = Depends(farm_access)):
    access.require(CAP_MANAGE)
    i = db.get(InventoryItem, item_id)
    if not i or i.farm_id != access.farm.id:
        raise NotFound("Item not found")
    if i.version != body.version:
        raise Conflict("This item was changed by someone else. Reload and try again.")
    for k, v in body.model_dump(exclude_unset=True, exclude={"version"}).items():
        setattr(i, k, v)
    db.commit()
    return _item_out(i, access)


class MovementIn(BaseModel):
    txn_type: Literal["purchase", "consumption", "adjustment", "return", "wastage"]
    quantity: Decimal = Field(description="Positive amount; direction comes from txn_type (adjustment may be +/-)")
    unit_cost: Decimal | None = Field(default=None, ge=0)
    batch_id: int | None = None
    shed_id: int | None = None
    supplier_id: int | None = None
    reference: str | None = Field(default=None, max_length=120)
    note: str | None = None
    client_ref: str | None = Field(default=None, max_length=64, pattern=r"^[A-Za-z0-9_\-:.]+$")
    record_expense: bool = False


class MovementOut(ORM):
    id: int
    item_id: int
    txn_type: str
    quantity_delta: Dec
    unit_cost: OptDec
    balance_after: Dec
    batch_id: int | None
    shed_id: int | None
    supplier_id: int | None
    reference: str | None
    note: str | None
    created_by_id: int | None
    created_at: datetime


@router.post("/farms/{farm_id}/inventory/{item_id}/movements", response_model=MovementOut, status_code=201)
def add_movement(item_id: int, body: MovementIn, db: DB, access: FarmAccess = Depends(farm_access)):
    if body.txn_type in ("consumption", "wastage"):
        access.require(CAP_OPS)
    else:
        access.require(CAP_MANAGE)
    if body.quantity == 0:
        raise DomainError("Quantity must not be zero")
    if body.txn_type != "adjustment" and body.quantity < 0:
        raise DomainError("Quantity must be positive")
    delta = body.quantity if body.txn_type in ("purchase", "return", "adjustment") else -body.quantity
    if body.txn_type == "return":
        delta = -abs(body.quantity)  # returning stock to a supplier
    txn = adjust_stock(db, item_id=item_id, farm_id=access.farm.id, delta=delta, txn_type=body.txn_type,
                       user_id=access.user.id, unit_cost=body.unit_cost, batch_id=body.batch_id, shed_id=body.shed_id,
                       supplier_id=body.supplier_id, reference=body.reference, client_ref=body.client_ref,
                       note=body.note)
    if body.txn_type == "purchase" and body.record_expense and body.unit_cost:
        item = db.get(InventoryItem, item_id)
        cat = item.category if item.category in ("feed", "medicine", "vaccine", "litter", "equipment", "chicks") else "other"
        db.add(Expense(farm_id=access.farm.id, batch_id=body.batch_id, supplier_id=body.supplier_id, category=cat,
                       amount=(body.unit_cost * body.quantity).quantize(Decimal("0.01")),
                       expense_date=datetime.now().date(), description=f"Purchase: {item.name}",
                       created_by_id=access.user.id))
    audit.record(db, user_id=access.user.id, action="inventory.movement", entity_type="inventory_transaction",
                 entity_id=txn.id, farm_id=access.farm.id, after={"delta": str(delta), "type": body.txn_type})
    db.commit()
    return hide_money(access, MovementOut.model_validate(txn), "unit_cost")


@router.get("/farms/{farm_id}/inventory/{item_id}/movements", response_model=list[MovementOut])
def list_movements(item_id: int, db: DB, access: FarmAccess = Depends(farm_access), limit: int = Query(100, le=500)):
    rows = db.scalars(select(InventoryTransaction).where(InventoryTransaction.farm_id == access.farm.id,
                                                         InventoryTransaction.item_id == item_id)
                      .order_by(InventoryTransaction.id.desc()).limit(limit)).all()
    return [hide_money(access, MovementOut.model_validate(t), "unit_cost") for t in rows]
