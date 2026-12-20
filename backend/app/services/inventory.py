"""Stock movements inside a SQL transaction with row locks; negative stock is rejected."""
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import DomainError, NotFound
from app.models import InventoryItem, InventoryTransaction


def adjust_stock(
    db: Session,
    *,
    item_id: int,
    farm_id: int,
    delta: Decimal,
    txn_type: str,
    user_id: int | None,
    unit_cost: Decimal | None = None,
    batch_id: int | None = None,
    shed_id: int | None = None,
    supplier_id: int | None = None,
    reference: str | None = None,
    client_ref: str | None = None,
    note: str | None = None,
) -> InventoryTransaction:
    if client_ref:
        existing = db.scalar(select(InventoryTransaction).where(InventoryTransaction.client_ref == client_ref))
        if existing:
            return existing  # idempotent replay
    item = db.scalar(select(InventoryItem).where(InventoryItem.id == item_id).with_for_update())
    if not item or item.farm_id != farm_id:
        raise NotFound("Inventory item not found")
    delta = Decimal(delta)
    if delta == 0:
        raise DomainError("Quantity must not be zero")
    new_balance = Decimal(item.quantity_on_hand) + delta
    if new_balance < 0:
        raise DomainError(
            f"Not enough stock of {item.name}: {item.quantity_on_hand} {item.unit} available", "insufficient_stock"
        )
    if txn_type == "purchase" and unit_cost is not None and delta > 0:
        # weighted average cost
        old_value = Decimal(item.average_unit_cost or 0) * Decimal(item.quantity_on_hand)
        item.average_unit_cost = ((old_value + Decimal(unit_cost) * delta) / new_balance).quantize(
            Decimal("0.0001"), ROUND_HALF_UP)
    item.quantity_on_hand = new_balance
    txn = InventoryTransaction(
        item_id=item.id, farm_id=farm_id, batch_id=batch_id, shed_id=shed_id, supplier_id=supplier_id,
        txn_type=txn_type, quantity_delta=delta, unit_cost=unit_cost, balance_after=new_balance,
        reference=reference, client_ref=client_ref, note=note, created_by_id=user_id,
    )
    db.add(txn)
    db.flush()
    return txn
