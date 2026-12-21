"""Buyer workspace stage 1: profile and business verification, addresses, categories, search, saved items and alerts,
cart, checkout integration, suppliers and dashboard."""
import uuid

from app.api.v1.auth import grant_role
from app.models import MarketCategory, User, Verification

B = "/api/v1"
GSTIN = "36ABCDE1234F1Z5"


def _admin(api, db):
    h, data = api.register(roles=["buyer"], name="Admin")
    grant_role(db, db.get(User, data["user"]["id"]), "admin")
    db.commit()
    return h


def _upload(client, h, user_id):
    r = client.post(f"{B}/documents", headers=h,
                    data={"entity_type": "user", "entity_id": str(user_id), "kind": "certificate"},
                    files={"file": ("gst.pdf", b"%PDF-1.4 gst certificate", "application/pdf")})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _seller(client, api, name="Sunrise Poultry", state="Telangana", district="Siddipet"):
    h, data = api.register(roles=["seller"])
    r = client.put(f"{B}/marketplace/seller-profile", headers=h, json={
        "business_name": name, "seller_type": "farmer", "state": state, "district": district})
    assert r.status_code == 200, r.text
    return h, data["user"]["id"]


def _listing(client, h, category="live_birds", unit="bird", title="Broiler birds", price="150", qty="500",
             **kw):
    p = client.post(f"{B}/marketplace/products", headers=h, json={"name": title, "category": category, "unit": unit})
    assert p.status_code == 201, p.text
    body = {"product_id": p.json()["id"], "title": title, "price_per_unit": price, "quantity_available": qty,
            "allows_delivery": True, "delivery_fee": "100", "state": "Telangana", "district": "Siddipet", **kw}
    r = client.post(f"{B}/marketplace/listings", headers=h, json=body)
    assert r.status_code == 201, r.text
    return r.json()


def test_individual_profile_never_asks_for_business_details(client, api):
    h, _ = api.register(roles=["buyer"])
    assert client.get(f"{B}/buyer/profile", headers=h).json()["exists"] is False
    r = client.put(f"{B}/buyer/profile", headers=h, json={
        "buyer_type": "individual", "business_name": "ignored", "tax_id": GSTIN, "district": "Siddipet",
        "state": "Telangana", "preferred_categories": ["eggs", "live_birds.broiler"]})
    assert r.status_code == 200, r.text
    p = r.json()
    assert p["business_name"] is None and p["tax_id"] is None and not p["is_commercial"]
    assert "business" not in [c["key"] for c in p["checklist"]]
    assert client.post(f"{B}/buyer/verification/submit", headers=h).status_code == 400
    # unknown categories are refused; bad GSTIN is refused
    assert client.put(f"{B}/buyer/profile", headers=h, json={
        "buyer_type": "individual", "preferred_categories": ["rockets"]}).status_code == 400
    assert client.put(f"{B}/buyer/profile", headers=h, json={
        "buyer_type": "retailer", "business_name": "Shop", "tax_id": "12345"}).status_code == 422


def test_business_verification_needs_admin_review(client, api, db):
    h, data = api.register(roles=["buyer"], name="Ravi")
    uid = data["user"]["id"]
    assert client.put(f"{B}/buyer/profile", headers=h, json={"buyer_type": "horeca"}).status_code == 400  # no name
    doc = _upload(client, h, uid)
    r = client.put(f"{B}/buyer/profile", headers=h, json={
        "buyer_type": "horeca", "business_name": "Hotel Annapurna", "tax_id": GSTIN.lower(), "document_ids": [doc]})
    assert r.status_code == 200 and r.json()["tax_id"] == GSTIN
    assert r.json()["verification_status"] == "not_submitted"  # uploading never verifies
    assert client.post(f"{B}/buyer/verification/submit", headers=h).json()["verification_status"] == "pending"
    assert client.post(f"{B}/buyer/verification/submit", headers=h).status_code == 409

    # another user can't use or open this buyer's documents
    oh, other = api.register(roles=["buyer"])
    assert client.get(f"{B}/documents/{doc}/content", headers=oh).status_code == 403
    assert client.put(f"{B}/buyer/profile", headers=oh, json={
        "buyer_type": "retailer", "business_name": "Copycat", "document_ids": [doc]}).status_code == 400
    assert client.get(f"{B}/admin/buyers", headers=oh).status_code == 403

    ah = _admin(api, db)
    assert [b["user_id"] for b in client.get(f"{B}/admin/buyers", headers=ah).json()] == [uid]
    assert client.post(f"{B}/admin/buyers/{uid}/decide", headers=ah,
                       json={"decision": "verified", "note": "Looks fine"}).status_code == 400  # evidence required
    r = client.post(f"{B}/admin/buyers/{uid}/decide", headers=ah, json={
        "decision": "verified", "note": "GSTIN checked", "evidence": "GST portal lookup on 21 Dec, active"})
    assert r.status_code == 200 and r.json()["verification_status"] == "verified"
    hist = client.get(f"{B}/buyer/verification/history", headers=h).json()
    assert hist[0]["to_status"] == "verified" and "evidence" not in hist[0]

    # changing business details after verification sends it back for review
    r = client.put(f"{B}/buyer/profile", headers=h, json={
        "buyer_type": "horeca", "business_name": "Hotel Annapurna Grand", "tax_id": GSTIN, "document_ids": [doc]})
    assert r.json()["verification_status"] == "pending" and r.json()["notice"] == "re_review"


def test_addresses_are_private_and_one_default(client, api):
    h, _ = api.register(roles=["buyer"])
    a1 = client.post(f"{B}/buyer/addresses", headers=h, json={"label": "Shop", "line1": "12 Market Road",
                                                               "district": "Siddipet", "state": "Telangana"}).json()
    assert a1["is_default"] is True  # first address becomes default
    a2 = client.post(f"{B}/buyer/addresses", headers=h, json={"label": "Godown", "line1": "Plot 4, Gajwel",
                                                               "is_default": True}).json()
    rows = client.get(f"{B}/buyer/addresses", headers=h).json()
    assert [r["id"] for r in rows if r["is_default"]] == [a2["id"]]
    oh, _ = api.register(roles=["buyer"])
    assert client.patch(f"{B}/buyer/addresses/{a1['id']}", headers=oh, json={"label": "x", "line1": "hijack"}).status_code == 404
    assert client.delete(f"{B}/buyer/addresses/{a1['id']}", headers=oh).status_code == 404
    assert client.delete(f"{B}/buyer/addresses/{a2['id']}", headers=h).status_code == 204
    assert client.get(f"{B}/buyer/addresses", headers=h).json()[0]["is_default"] is True


def test_categories_and_search_filters(client, api, db):
    tree = client.get(f"{B}/market/categories").json()
    live = next(c for c in tree if c["code"] == "live_birds")
    assert "live_birds.broiler" in [c["code"] for c in live["children"]]
    assert next(c for c in tree if c["code"] == "medicine")["restricted"] is True

    sh, sid = _seller(client, api)
    # subcategory must belong to the category; unknown attributes are dropped; numbers are checked
    p = client.post(f"{B}/marketplace/products", headers=sh, json={"name": "Birds", "category": "live_birds",
                                                                  "unit": "bird"}).json()
    bad = {"product_id": p["id"], "title": "Birds", "price_per_unit": "150", "quantity_available": "10",
           "subcategory": "eggs.table"}
    assert client.post(f"{B}/marketplace/listings", headers=sh, json=bad).status_code == 400
    heavy = _listing(client, sh, title="Heavy Cobb broilers", subcategory="live_birds.broiler",
                     attributes={"breed": "Cobb 500", "avg_weight_kg": "2.6", "colour": "white"})
    assert heavy["attributes"] == {"breed": "Cobb 500", "avg_weight_kg": "2.6"}
    _listing(client, sh, title="Light Ross broilers", price="120", subcategory="live_birds.broiler",
             attributes={"breed": "Ross 308", "avg_weight_kg": "1.8"}, min_order_qty="200")
    _listing(client, sh, category="eggs", unit="tray", title="Table eggs", price="210", subcategory="eggs.table",
             attributes={"grade": "A"})
    oh, _ = _seller(client, api, name="Coastal Hatchery", state="Andhra Pradesh", district="Guntur")
    _listing(client, oh, category="chicks", unit="bird", title="Day old chicks", price="38", state="Andhra Pradesh",
             district="Guntur")

    def s(qs=""):
        r = client.get(f"{B}/market/search?{qs}")
        assert r.status_code == 200, r.text
        return r.json()

    assert s()["total"] == 4
    assert s("category=live_birds")["total"] == 2
    assert [i["title"] for i in s("category=live_birds&amin_avg_weight_kg=2.2")["items"]] == ["Heavy Cobb broilers"]
    assert [i["title"] for i in s("category=live_birds&a_breed=ross")["items"]] == ["Light Ross broilers"]
    assert s("category=live_birds&max_moq=100")["total"] == 1
    assert s("q=coastal")["items"][0]["title"] == "Day old chicks"  # matches the seller's business name
    assert s("q=Eggs")["items"][0]["title"] == "Table eggs"  # matches a category name
    assert s("district=guntur")["total"] == 1
    assert [i["title"] for i in s("sort=price_asc&limit=2")["items"]] == ["Day old chicks", "Light Ross broilers"]
    page = s("limit=3&offset=3")
    assert len(page["items"]) == 1 and page["has_more"] is False
    assert s("verified=true")["total"] == 0  # no approved verification yet
    db.add(Verification(user_id=sid, verification_type="business", status="approved", method="document_review"))
    db.commit()
    assert s("verified=true")["total"] == 3
    assert "Heavy Cobb broilers" in client.get(f"{B}/market/suggest?q=cobb").json()["products"]


def test_restricted_products_cannot_be_bought(client, api):
    sh, _ = _seller(client, api)
    med = _listing(client, sh, category="medicine", unit="piece", title="Antibiotic")
    assert med["restricted"] is True
    bh, _ = api.register(roles=["buyer"])
    assert client.put(f"{B}/buyer/cart/items", headers=bh, json={"listing_id": med["id"], "quantity": "1"}).status_code == 400
    r = client.post(f"{B}/orders", headers={**bh, "Idempotency-Key": uuid.uuid4().hex}, json={
        "items": [{"listing_id": med["id"], "quantity": "1"}], "fulfillment": "pickup"})
    assert r.status_code == 400 and "regulated" in r.text


def test_cart_totals_problems_and_checkout(client, api, db):
    sh, sid = _seller(client, api)
    birds = _listing(client, sh, price="150.50", qty="100", min_order_qty="10")
    eggs = _listing(client, sh, category="eggs", unit="tray", title="Eggs", price="210", qty="5")
    bh, _ = api.register(roles=["buyer"])
    assert client.put(f"{B}/buyer/cart/items", headers=bh, json={"listing_id": birds["id"], "quantity": "12"}).status_code == 200
    cart = client.put(f"{B}/buyer/cart/items", headers=bh, json={"listing_id": eggs["id"], "quantity": "8"}).json()
    g = cart["groups"][0]
    assert g["subtotal"] == "3486.00"  # 12*150.50 + 8*210
    assert g["delivery_fee"] == "100" or g["delivery_fee"] == "100.00"
    eggs_line = next(i for i in g["items"] if i["listing_id"] == eggs["id"])
    assert eggs_line["problems"] == ["over_stock"] and g["ok"] is False
    # below minimum order is flagged too
    cart = client.put(f"{B}/buyer/cart/items", headers=bh, json={"listing_id": birds["id"], "quantity": "5"}).json()
    assert "below_moq" in next(i for i in cart["groups"][0]["items"] if i["listing_id"] == birds["id"])["problems"]
    # own listings can't be carted
    assert client.put(f"{B}/buyer/cart/items", headers=sh, json={"listing_id": birds["id"], "quantity": "10"}).status_code == 400

    # seller changes the price: the cart shows it until the buyer accepts it
    v = client.get(f"{B}/marketplace/listings/{birds['id']}").json()["version"]
    client.patch(f"{B}/marketplace/listings/{birds['id']}", headers=sh, json={"price_per_unit": "160", "version": v})
    client.put(f"{B}/buyer/cart/items", headers=bh, json={"listing_id": birds["id"], "quantity": "10"})
    client.put(f"{B}/buyer/cart/items", headers=bh, json={"listing_id": eggs["id"], "quantity": "2",
                                                         "saved_for_later": True})
    cart = client.get(f"{B}/buyer/cart", headers=bh).json()
    line = cart["groups"][0]["items"][0]
    assert line["price_changed"] is True and line["line_total"] == "1600.00"
    assert [i["listing_id"] for i in cart["saved_for_later"]] == [eggs["id"]]
    cart = client.post(f"{B}/buyer/cart/items/{birds['id']}/reprice", headers=bh).json()
    assert cart["groups"][0]["items"][0]["price_changed"] is False and cart["groups"][0]["ok"] is True

    # checkout with a saved address: the server re-prices, and ordered lines leave the cart
    addr = client.post(f"{B}/buyer/addresses", headers=bh, json={"label": "Hotel", "line1": "5 Station Road",
                                                                  "contact_phone": "9876543210"}).json()
    r = client.post(f"{B}/orders", headers={**bh, "Idempotency-Key": uuid.uuid4().hex}, json={
        "items": [{"listing_id": birds["id"], "quantity": "10"}], "fulfillment": "delivery",
        "delivery_address_id": addr["id"]})
    assert r.status_code == 201, r.text
    assert r.json()["total"] == "1700.00" and "5 Station Road" in r.json()["delivery_address"]
    cart = client.get(f"{B}/buyer/cart", headers=bh).json()
    assert cart["groups"] == [] and len(cart["saved_for_later"]) == 1
    # someone else's address can't be used
    oh, _ = api.register(roles=["buyer"])
    r = client.post(f"{B}/orders", headers={**oh, "Idempotency-Key": uuid.uuid4().hex}, json={
        "items": [{"listing_id": birds["id"], "quantity": "10"}], "fulfillment": "delivery",
        "delivery_address_id": addr["id"]})
    assert r.status_code == 404

    # import a device cart: valid lines move in, bad ones are reported
    r = client.post(f"{B}/buyer/cart/import", headers=oh, json={"items": [
        {"listing_id": birds["id"], "quantity": "10"}, {"listing_id": 99999, "quantity": "1"}]}).json()
    assert r["skipped"] == [99999] and r["count"] == 1


def test_saved_items_and_alerts(client, api, db):
    bh, buyer = api.register(roles=["buyer"])
    r = client.post(f"{B}/buyer/saved-searches", headers=bh, json={
        "name": "Broilers near Siddipet", "query": {"category": "live_birds", "district": "siddipet",
                                                   "max_price": "160", "junk": "x"}})
    assert r.status_code == 201 and "junk" not in r.json()["query"]
    assert client.post(f"{B}/buyer/saved-searches", headers=bh, json={"name": "empty", "query": {}}).status_code == 400

    sh, sid = _seller(client, api)
    cheap = _listing(client, sh, price="150")
    _listing(client, sh, price="190", title="Pricey birds")  # over max price: no alert
    _listing(client, sh, category="eggs", unit="tray", title="Eggs")  # other category: no alert
    notes = client.get(f"{B}/notifications", headers=bh).json()
    items = notes["items"] if isinstance(notes, dict) else notes
    alerts = [n for n in items if n["category"] == "market"]
    assert len(alerts) == 1 and alerts[0]["link"] == f"/market/listings/{cheap['id']}"

    assert client.put(f"{B}/buyer/saved/listings/{cheap['id']}", headers=bh).status_code == 204
    assert client.put(f"{B}/buyer/saved/listings/{cheap['id']}", headers=bh).status_code == 204  # idempotent
    assert client.get(f"{B}/market/search", headers=bh).json()["items"][-1]["saved"] in (True, False)
    assert [l["id"] for l in client.get(f"{B}/buyer/saved/listings", headers=bh).json()] == [cheap["id"]]
    assert client.put(f"{B}/buyer/saved/suppliers/{sid}", headers=bh).status_code == 204
    assert client.put(f"{B}/buyer/saved/suppliers/{buyer['user']['id']}", headers=bh).status_code == 404
    assert client.post(f"{B}/buyer/views/{cheap['id']}", headers=bh).status_code == 204
    assert [l["id"] for l in client.get(f"{B}/buyer/recent", headers=bh).json()] == [cheap["id"]]
    # another buyer's saved search can't be touched
    oh, _ = api.register(roles=["buyer"])
    sid_search = client.get(f"{B}/buyer/saved-searches", headers=bh).json()[0]["id"]
    assert client.delete(f"{B}/buyer/saved-searches/{sid_search}", headers=oh).status_code == 404


def test_suppliers_and_dashboard_use_real_records(client, api, db):
    bh, _ = api.register(roles=["buyer"])
    d = client.get(f"{B}/buyer/dashboard", headers=bh).json()
    assert d["is_new"] and d["marketplace_listings"] == 0 and d["recently_added"] == []
    assert d["metrics"]["month_spend"] == "0.00" and d["metrics"]["active_orders"] == 0

    sh, sid = _seller(client, api)
    birds = _listing(client, sh)
    _seller(client, api, name="Empty Traders", state="Karnataka", district="Kolar")
    sup = client.get(f"{B}/market/suppliers").json()
    assert sup["total"] == 2 and sup["items"][0]["business_name"] == "Sunrise Poultry"
    assert sup["items"][0]["active_listings"] == 1 and sup["items"][0]["categories"] == ["live_birds"]
    assert client.get(f"{B}/market/suppliers?category=live_birds").json()["total"] == 1
    detail = client.get(f"{B}/market/suppliers/{sid}").json()
    assert detail["listings"][0]["id"] == birds["id"] and "phone" not in detail and "email" not in detail

    client.put(f"{B}/buyer/profile", headers=bh, json={"buyer_type": "individual", "preferred_categories": ["live_birds"],
                                                       "preferred_locations": ["Siddipet"]})
    r = client.post(f"{B}/orders", headers={**bh, "Idempotency-Key": uuid.uuid4().hex}, json={
        "items": [{"listing_id": birds["id"], "quantity": "10"}], "fulfillment": "pickup"})
    assert r.status_code == 201
    d = client.get(f"{B}/buyer/dashboard", headers=bh).json()
    assert d["metrics"]["active_orders"] == 1 and d["metrics"]["outstanding_payments"] == "1500.00"
    assert d["metrics"]["suppliers_used"] == 1 and not d["is_new"]
    assert d["recommended"][0]["id"] == birds["id"] and d["recommended_basis"] == ["categories", "locations"]


def test_admin_manages_subcategories(client, api, db):
    ah = _admin(api, db)
    bh, _ = api.register(roles=["buyer"])
    body = {"code": "quail_t", "parent_code": "live_birds", "name": "Quail (test)"}
    assert client.post(f"{B}/admin/market-categories", headers=bh, json=body).status_code == 403
    try:
        assert client.post(f"{B}/admin/market-categories", headers=ah, json=body).status_code == 201
        assert client.post(f"{B}/admin/market-categories", headers=ah, json=body).status_code == 409
        assert client.post(f"{B}/admin/market-categories", headers=ah, json={
            **body, "code": "x_t", "parent_code": "live_birds.broiler"}).status_code == 400
        r = client.patch(f"{B}/admin/market-categories/live_birds.quail_t", headers=ah, json={"is_active": False})
        assert r.status_code == 200
        live = next(c for c in client.get(f"{B}/market/categories").json() if c["code"] == "live_birds")
        assert "live_birds.quail_t" not in [c["code"] for c in live["children"]]
        assert client.patch(f"{B}/admin/market-categories/eggs", headers=ah, json={
            "attributes": [{"key": "Bad Key", "label": "x", "type": "text"}]}).status_code == 422
    finally:  # categories are kept between tests, so remove the test row
        c = db.get(MarketCategory, "live_birds.quail_t")
        if c:
            db.delete(c)
            db.commit()
