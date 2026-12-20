import json
import uuid

from app.services.payments import SandboxProvider


def _seller_with_listing(client, api, qty="100", **listing_kw):
    h, data = api.register(roles=["seller"])
    assert client.post("/api/v1/marketplace/products", json={"name": "Fresh eggs", "category": "eggs",
                                                             "unit": "tray"}, headers=h).status_code == 400
    client.put("/api/v1/marketplace/seller-profile", json={"business_name": "Sunrise Poultry", "seller_type": "farmer",
                                                           "state": "Telangana"}, headers=h)
    p = client.post("/api/v1/marketplace/products", json={"name": "Fresh eggs", "category": "eggs", "unit": "tray"},
                    headers=h).json()
    l = client.post("/api/v1/marketplace/listings", json={
        "product_id": p["id"], "title": "Farm fresh eggs (30/tray)", "price_per_unit": "210",
        "quantity_available": qty, "allows_delivery": True, "delivery_fee": "40", "state": "Telangana",
        **listing_kw}, headers=h).json()
    return h, data["user"], l


def _order(client, h, listing_id, qty="2", key=None, fulfillment="delivery"):
    return client.post("/api/v1/orders", json={"items": [{"listing_id": listing_id, "quantity": qty}],
                                               "fulfillment": fulfillment, "delivery_address": "12 Market Rd"},
                       headers={**h, "Idempotency-Key": key or uuid.uuid4().hex})


def test_search_is_public_and_empty_by_default(client):
    assert client.get("/api/v1/marketplace/listings").json() == []


def test_full_order_flow_with_manual_payment_ledger_and_review(client, api):
    sh, seller, l = _seller_with_listing(client, api)
    assert client.get("/api/v1/marketplace/listings?q=eggs").json()[0]["seller_name"] == "Sunrise Poultry"
    bh, _ = api.register(roles=["buyer"])
    key = uuid.uuid4().hex
    r = _order(client, bh, l["id"], "3", key)
    assert r.status_code == 201, r.text
    o = r.json()
    assert o["total"] == "670.00" and o["status"] == "PLACED"  # 3*210 + 40
    # idempotent retry returns same order and doesn't double-reserve stock
    assert _order(client, bh, l["id"], "3", key).json()["id"] == o["id"]
    assert client.get(f"/api/v1/marketplace/listings/{l['id']}").json()["quantity_available"] == "97.000"

    def st(h, s, reason=None):
        return client.post(f"/api/v1/orders/{o['id']}/status", json={"status": s, "reason": reason}, headers=h)

    assert st(bh, "ACCEPTED").status_code == 403  # buyer cannot accept
    assert st(sh, "DELIVERED").status_code == 400  # cannot skip states
    for s in ("ACCEPTED", "PREPARING", "READY", "OUT_FOR_DELIVERY", "DELIVERED"):
        assert st(sh, s).status_code == 200, s
    assert st(bh, "COMPLETED").status_code == 400  # unpaid
    pay = client.post(f"/api/v1/orders/{o['id']}/payments", json={"method": "cash_on_delivery"},
                      headers={**bh, "Idempotency-Key": "pay-key-0001"}).json()
    assert pay["status"] == "pending" and pay["provider"] == "manual"
    assert client.post(f"/api/v1/orders/{o['id']}/payments/{pay['id']}/confirm-received",
                       json={"external_reference": "UPI-998877"}, headers=bh).status_code == 404  # buyer can't
    assert client.post(f"/api/v1/orders/{o['id']}/payments/{pay['id']}/confirm-received",
                       json={"external_reference": "UPI-998877"}, headers=sh).json()["status"] == "succeeded"
    # review before completion not allowed
    rv = {"product_quality": 5, "communication": 4, "accuracy": 5, "delivery": 4, "overall": 5, "comment": "Good"}
    assert client.post(f"/api/v1/orders/{o['id']}/review", json=rv, headers=bh).status_code == 400
    assert st(bh, "COMPLETED").status_code == 200
    tx = client.get("/api/v1/transactions?role=seller", headers=sh).json()
    assert len(tx["items"]) == 1 and tx["items"][0]["line_total"] == "630.00" and tx["total_value"] == "630.00"
    assert client.post(f"/api/v1/orders/{o['id']}/review", json=rv, headers=sh).status_code == 403
    assert client.post(f"/api/v1/orders/{o['id']}/review", json=rv, headers=bh).status_code == 201
    assert client.post(f"/api/v1/orders/{o['id']}/review", json=rv, headers=bh).status_code == 409
    pub = client.get(f"/api/v1/marketplace/sellers/{seller['id']}").json()
    assert pub["rating"]["reviews"] == 1 and pub["badges"] == []  # no manufactured verification


def test_overselling_and_restock_on_cancel(client, api):
    sh, _, l = _seller_with_listing(client, api, qty="5")
    bh, _ = api.register(roles=["buyer"])
    assert _order(client, bh, l["id"], "6").status_code == 409
    o = _order(client, bh, l["id"], "5").json()
    assert client.get(f"/api/v1/marketplace/listings/{l['id']}").json()["status"] == "sold_out"
    assert client.get("/api/v1/marketplace/listings").json() == []
    r = client.post(f"/api/v1/orders/{o['id']}/status", json={"status": "CANCELLED"}, headers=bh)
    assert r.status_code == 400  # reason required
    r = client.post(f"/api/v1/orders/{o['id']}/status", json={"status": "CANCELLED", "reason": "Changed mind"},
                    headers=bh)
    assert r.status_code == 200
    lst = client.get(f"/api/v1/marketplace/listings/{l['id']}").json()
    assert lst["status"] == "active" and lst["quantity_available"] == "5.000"


def test_cannot_buy_own_listing_or_see_others_orders(client, api):
    sh, _, l = _seller_with_listing(client, api)
    assert _order(client, sh, l["id"]).status_code == 400
    bh, _ = api.register(roles=["buyer"])
    o = _order(client, bh, l["id"]).json()
    other, _ = api.register(roles=["buyer"])
    assert client.get(f"/api/v1/orders/{o['id']}", headers=other).status_code == 404


def test_sandbox_webhook_signature_and_dedup(client, api, monkeypatch):
    from app.core.config import settings
    sh, _, l = _seller_with_listing(client, api)
    bh, _ = api.register(roles=["buyer"])
    o = _order(client, bh, l["id"]).json()
    pay = client.post(f"/api/v1/orders/{o['id']}/payments", json={"provider": "sandbox", "method": "upi"},
                      headers={**bh, "Idempotency-Key": "pay-key-0002"}).json()
    again = client.post(f"/api/v1/orders/{o['id']}/payments", json={"provider": "sandbox", "method": "upi"},
                        headers={**bh, "Idempotency-Key": "pay-key-0002"}).json()
    assert pay["id"] == again["id"] and pay["status"] == "created"
    event = json.dumps({"id": "evt_1", "provider_reference": pay["provider_reference"], "status": "succeeded",
                        "amount": pay["amount"]}).encode()
    bad = client.post("/api/v1/payments/webhooks/sandbox", content=event, headers={"X-Signature": "forged"})
    assert bad.status_code == 401
    sig = SandboxProvider(settings.PAYMENT_WEBHOOK_SECRET).sign(event)
    r1 = client.post("/api/v1/payments/webhooks/sandbox", content=event, headers={"X-Signature": sig})
    r2 = client.post("/api/v1/payments/webhooks/sandbox", content=event, headers={"X-Signature": sig})
    assert r1.json()["duplicate"] is False and r2.json()["duplicate"] is True
    assert client.get(f"/api/v1/orders/{o['id']}", headers=bh).json()["payment_status"] == "paid"
    # a late "failed" event cannot move a succeeded payment backwards
    ev2 = json.dumps({"id": "evt_2", "provider_reference": pay["provider_reference"], "status": "failed"}).encode()
    client.post("/api/v1/payments/webhooks/sandbox", content=ev2,
                headers={"X-Signature": SandboxProvider(settings.PAYMENT_WEBHOOK_SECRET).sign(ev2)})
    assert client.get(f"/api/v1/orders/{o['id']}", headers=bh).json()["payment_status"] == "paid"


def test_dispute_and_admin_refund(client, api, db):
    from app.api.v1.auth import grant_role
    from app.models import User
    sh, _, l = _seller_with_listing(client, api)
    bh, _ = api.register(roles=["buyer"])
    o = _order(client, bh, l["id"]).json()
    pay = client.post(f"/api/v1/orders/{o['id']}/payments", json={}, headers={**bh, "Idempotency-Key": "pk-000003"}
                      ).json()
    client.post(f"/api/v1/orders/{o['id']}/payments/{pay['id']}/confirm-received",
                json={"external_reference": "CASH-1"}, headers=sh)
    for s in ("ACCEPTED", "PREPARING", "READY", "OUT_FOR_DELIVERY", "DELIVERED"):
        client.post(f"/api/v1/orders/{o['id']}/status", json={"status": s}, headers=sh)
    d = client.post(f"/api/v1/orders/{o['id']}/disputes", json={"reason": "quality",
                                                                "description": "Half the eggs were cracked."},
                    headers=bh)
    assert d.status_code == 201
    assert client.get(f"/api/v1/orders/{o['id']}", headers=bh).json()["status"] == "DISPUTED"
    ah, adata = api.register(roles=["buyer"])
    u = db.get(User, adata["user"]["id"])
    grant_role(db, u, "admin")
    db.commit()
    r = client.post(f"/api/v1/admin/disputes/{d.json()['id']}/resolve",
                    json={"outcome": "refund", "resolution": "Refund approved after photos"}, headers=ah)
    assert r.status_code == 200 and r.json()["order_status"] == "REFUNDED", r.text
    assert client.get(f"/api/v1/orders/{o['id']}", headers=bh).json()["payment_status"] == "refunded"
    logs = client.get("/api/v1/admin/audit-logs?action=admin.dispute_resolve", headers=ah).json()
    assert len(logs) == 1
