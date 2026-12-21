"""Order state machine, stock reservation, payment status sync, transaction ledger and anomaly signals."""
import secrets
import statistics
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import Conflict, DomainError, Forbidden
from app.core.security import utcnow
from app.models import Listing, Order, OrderStatusHistory, PaymentReference, Transaction, User
from app.services import audit
from app.services.alerts import raise_alert
from app.services.notifications import notify

# (from, to) -> roles allowed to perform it
TRANSITIONS: dict[tuple[str, str], set[str]] = {
    ("PLACED", "ACCEPTED"): {"seller"},
    ("PLACED", "REJECTED"): {"seller"},
    ("PLACED", "CANCELLED"): {"buyer", "seller", "admin"},
    ("ACCEPTED", "PREPARING"): {"seller"},
    ("ACCEPTED", "CANCELLED"): {"buyer", "seller", "admin"},
    ("PREPARING", "READY"): {"seller"},
    ("PREPARING", "CANCELLED"): {"seller", "admin"},
    ("READY", "OUT_FOR_DELIVERY"): {"seller"},
    ("READY", "DELIVERED"): {"seller"},  # pickup handed over
    ("OUT_FOR_DELIVERY", "DELIVERED"): {"seller"},
    ("OUT_FOR_DELIVERY", "FAILED"): {"seller", "admin"},
    ("DELIVERED", "COMPLETED"): {"buyer", "admin"},
    ("DELIVERED", "DISPUTED"): {"buyer"},
    ("COMPLETED", "DISPUTED"): {"buyer"},
    ("OUT_FOR_DELIVERY", "DISPUTED"): {"buyer"},
    ("DISPUTED", "COMPLETED"): {"admin"},
    ("DISPUTED", "REFUNDED"): {"admin"},
    ("CANCELLED", "REFUNDED"): {"seller", "admin"},
    ("REJECTED", "REFUNDED"): {"seller", "admin"},
    ("FAILED", "REFUNDED"): {"seller", "admin"},
    ("FAILED", "CANCELLED"): {"seller", "admin"},
}
RESTOCK_ON = {"REJECTED", "CANCELLED", "FAILED"}
TERMINAL = {"REFUNDED"}
DELIVERY_STATUS = {"PLACED": "not_started", "ACCEPTED": "not_started", "PREPARING": "preparing", "READY": "ready",
                   "OUT_FOR_DELIVERY": "in_transit", "DELIVERED": "delivered", "COMPLETED": "delivered",
                   "DISPUTED": "disputed", "REJECTED": "cancelled", "CANCELLED": "cancelled", "FAILED": "failed",
                   "REFUNDED": "cancelled"}


def actor_role(order: Order, user: User) -> str | None:
    if user.id == order.seller_id:
        return "seller"
    if user.id == order.buyer_id:
        return "buyer"
    if "admin" in user.role_codes:
        return "admin"
    return None


def allowed_next(order: Order, role: str | None) -> list[str]:
    out = []
    for (frm, to), roles in TRANSITIONS.items():
        if frm == order.status and role in roles:
            if to == "OUT_FOR_DELIVERY" and order.fulfillment != "delivery":
                continue
            if to == "COMPLETED" and order.payment_status != "paid":
                continue
            if to == "REFUNDED" and order.payment_status != "paid":
                continue
            out.append(to)
    return out


def new_order_number() -> str:
    return f"OVL-{utcnow():%y%m%d}-{secrets.token_hex(3).upper()}"


def place_order(db: Session, buyer: User, *, items: list[tuple[int, Decimal]], fulfillment: str,
                delivery_address: str | None, buyer_note: str | None, idempotency_key: str) -> tuple[Order, bool]:
    existing = db.scalar(select(Order).where(Order.buyer_id == buyer.id, Order.idempotency_key == idempotency_key))
    if existing:
        return existing, False
    if not items:
        raise DomainError("Order has no items")
    listing_ids = sorted({lid for lid, _ in items})
    # Lock listings in id order to avoid deadlocks; prevents overselling under concurrency
    listings = {l.id: l for l in db.scalars(select(Listing).where(Listing.id.in_(listing_ids))
                                            .order_by(Listing.id).with_for_update())}
    if len(listings) != len(listing_ids):
        raise DomainError("One or more listings no longer exist")
    sellers = {l.seller_id for l in listings.values()}
    if len(sellers) != 1:
        raise DomainError("Place a separate order for each seller")
    seller_id = sellers.pop()
    if seller_id == buyer.id:
        raise DomainError("You cannot buy your own listing")
    if fulfillment == "delivery" and not delivery_address:
        raise DomainError("Delivery address is required")
    order = Order(order_number=new_order_number(), buyer_id=buyer.id, seller_id=seller_id,
                  idempotency_key=idempotency_key, fulfillment=fulfillment, delivery_address=delivery_address,
                  buyer_note=buyer_note, subtotal=Decimal(0), delivery_fee=Decimal(0), total=Decimal(0))
    subtotal = Decimal(0)
    delivery_fee = Decimal(0)
    from app.models import OrderItem, Product
    from app.services.buyer import category_map, is_restricted
    cats = category_map(db)
    for lid, qty in items:
        l = listings[lid]
        qty = Decimal(qty)
        if l.status != "active":
            raise DomainError(f"'{l.title}' is not available")
        if is_restricted(cats, l.category, l.subcategory):
            raise DomainError(f"'{l.title}' is a regulated product and can't be bought through checkout")
        if fulfillment == "delivery" and not l.allows_delivery:
            raise DomainError(f"'{l.title}' is pickup only")
        if fulfillment == "pickup" and not l.allows_pickup:
            raise DomainError(f"'{l.title}' is delivery only")
        if qty < l.min_order_qty:
            raise DomainError(f"Minimum order for '{l.title}' is {l.min_order_qty} {l.unit}")
        if qty > l.quantity_available:
            raise Conflict(f"Only {l.quantity_available} {l.unit} of '{l.title}' available")
        line = (qty * l.price_per_unit).quantize(Decimal("0.01"), ROUND_HALF_UP)
        product = db.get(Product, l.product_id)
        order.items.append(OrderItem(listing_id=l.id, product_id=l.product_id, product_name=product.name, unit=l.unit,
                                     quantity=qty, unit_price=l.price_per_unit, line_total=line))
        subtotal += line
        if fulfillment == "delivery":
            delivery_fee = max(delivery_fee, Decimal(l.delivery_fee))
        l.quantity_available = Decimal(l.quantity_available) - qty
        if l.quantity_available == 0:
            l.status = "sold_out"
    order.subtotal, order.delivery_fee = subtotal, delivery_fee
    order.total = subtotal + delivery_fee
    order.history.append(OrderStatusHistory(to_status="PLACED", actor_id=buyer.id))
    db.add(order)
    db.flush()
    audit.record(db, user_id=buyer.id, action="order.place", entity_type="order", entity_id=order.id,
                 after={"total": str(order.total), "seller_id": seller_id})
    notify(db, seller_id, "order", f"New order {order.order_number}", f"Total ₹{order.total}",
           link=f"/market/orders/{order.id}")
    detect_order_anomalies(db, order)
    return order, True


def transition(db: Session, order: Order, user: User, to: str, reason: str | None = None) -> Order:
    role = actor_role(order, user)
    if role is None:
        raise Forbidden("Not your order")
    if (order.status, to) not in TRANSITIONS:
        raise DomainError(f"Order cannot move from {order.status} to {to}")
    if role not in TRANSITIONS[(order.status, to)]:
        raise Forbidden(f"As {role} you cannot move this order to {to}")
    if to not in allowed_next(order, role):
        if to == "COMPLETED":
            raise DomainError("Payment must be confirmed before the order can be completed")
        if to == "REFUNDED":
            raise DomainError("Only paid orders can be refunded")
        raise DomainError(f"Order cannot move to {to}")
    if to in ("REJECTED", "CANCELLED", "FAILED", "DISPUTED") and not reason:
        raise DomainError("Please give a reason")
    prev = order.status
    if to in RESTOCK_ON and prev not in RESTOCK_ON:
        for it in order.items:
            l = db.scalar(select(Listing).where(Listing.id == it.listing_id).with_for_update())
            l.quantity_available = Decimal(l.quantity_available) + Decimal(it.quantity)
            if l.status == "sold_out":
                l.status = "active"
    order.status = to
    order.history.append(OrderStatusHistory(from_status=prev, to_status=to, actor_id=user.id, reason=reason))
    if to == "COMPLETED":
        order.completed_at = utcnow()
        write_ledger(db, order)
    audit.record(db, user_id=user.id, action="order.status", entity_type="order", entity_id=order.id,
                 before={"status": prev}, after={"status": to, "reason": reason})
    other = order.buyer_id if user.id == order.seller_id else order.seller_id
    notify(db, other, "order", f"Order {order.order_number}: {to.replace('_', ' ').title()}", reason,
           link=f"/market/orders/{order.id}")
    db.flush()
    return order


def latest_payment(db: Session, order: Order) -> PaymentReference | None:
    return db.scalar(select(PaymentReference).where(PaymentReference.order_id == order.id)
                     .order_by(PaymentReference.id.desc()).limit(1))


def write_ledger(db: Session, order: Order) -> None:
    """Durable, append-only ledger rows (one per order line). Idempotent via unique(order_item_id)."""
    pay = db.scalar(select(PaymentReference).where(PaymentReference.order_id == order.id,
                                                   PaymentReference.status == "succeeded")
                    .order_by(PaymentReference.id.desc()).limit(1))
    for it in order.items:
        if db.scalar(select(Transaction.id).where(Transaction.order_item_id == it.id)):
            continue
        db.add(Transaction(
            transaction_ref=f"TXN-{order.order_number}-{it.id}", order_id=order.id, order_item_id=it.id,
            buyer_id=order.buyer_id, seller_id=order.seller_id, product_id=it.product_id, product_name=it.product_name,
            quantity=it.quantity, unit=it.unit, unit_price=it.unit_price, line_total=it.line_total,
            order_total=order.total, currency=order.currency, payment_reference_id=pay.id if pay else None,
            payment_status=order.payment_status, order_status=order.status,
            delivery_status=DELIVERY_STATUS[order.status], completed_at=order.completed_at or utcnow()))


def apply_payment_status(db: Session, pay: PaymentReference, status: str) -> None:
    """Move a payment reference forward and mirror it on the order. Never moves backwards."""
    order_rank = {"created": 0, "pending": 1, "failed": 2, "cancelled": 2, "succeeded": 3, "refunded": 4}
    if order_rank[status] < order_rank[pay.status] or status == pay.status:
        return
    if pay.status == "succeeded" and status in ("failed", "cancelled"):
        return
    pay.status = status
    pay.status_changed_at = utcnow()
    if pay.order_id:
        order = db.get(Order, pay.order_id)
        order.payment_status = {"succeeded": "paid", "pending": "pending", "created": "pending", "failed": "failed",
                                "refunded": "refunded", "cancelled": "cancelled"}[status]
        if status == "failed":
            raise_alert(db, dedup_key=f"payment_failed:{pay.id}", category="payment", priority="medium",
                        title=f"Payment failed for order {order.order_number}",
                        message="The buyer's payment did not go through.", user_id=order.buyer_id)
        notify(db, order.seller_id, "payment", f"Payment {status} for {order.order_number}", None,
               link=f"/market/orders/{order.id}")


def detect_order_anomalies(db: Session, order: Order) -> None:
    """Simple, explainable transaction anomaly signals for admin review (not automatic action)."""
    history = [Decimal(x) for x in db.scalars(select(Order.total).where(
        Order.seller_id == order.seller_id, Order.status == "COMPLETED").order_by(Order.id.desc()).limit(50))]
    if len(history) >= 5:
        med = Decimal(statistics.median(history))
        if med > 0 and order.total > med * 5:
            raise_alert(db, dedup_key=f"txn_anomaly_amount:{order.id}", category="transaction_anomaly",
                        priority="medium", title=f"Unusually large order {order.order_number}",
                        message=f"Total ₹{order.total} is more than 5× this seller's median completed order (₹{med}).",
                        data={"order_id": order.id, "median": str(med)}, notify_users=False)
    recent = db.scalar(select(func.count(Order.id)).where(Order.buyer_id == order.buyer_id,
                                                          Order.created_at >= utcnow() - timedelta(hours=1))) or 0
    if recent > 10:
        raise_alert(db, dedup_key=f"txn_anomaly_velocity:{order.buyer_id}:{utcnow():%Y%m%d%H}",
                    category="transaction_anomaly", priority="medium", title="High order velocity",
                    message=f"Buyer #{order.buyer_id} placed {recent} orders in the last hour.",
                    data={"buyer_id": order.buyer_id}, notify_users=False)
