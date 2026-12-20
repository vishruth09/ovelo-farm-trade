"""Farm Owner dashboard extras: setup checklist, batch outlook, profit, stock days left, attendance, trends."""
from datetime import date, timedelta
from decimal import Decimal

from app.services.projection import growth_slope


def _member(client, api, owner_h, farm_id, role, **kw):
    h, data = api.register(roles=["buyer"])
    r = client.post(f"/api/v1/farms/{farm_id}/members", json={"identifier": data["user"]["email"], "role": role, **kw},
                    headers=owner_h)
    assert r.status_code == 201, r.text
    return h, r.json()


def test_setup_checklist_ticks_from_real_data(client, api):
    h, _ = api.register()
    s = client.get("/api/v1/dashboard/setup", headers=h).json()
    assert s["farm_id"] is None and s["done"] == 0 and not s["complete"]
    assert [x["key"] for x in s["steps"]] == ["farm", "sheds", "batch", "workers", "daily_entry"]

    f = api.farm(h)
    s = client.get("/api/v1/dashboard/setup", headers=h).json()
    assert s["done"] == 1 and s["is_owner"] and s["steps"][0]["done"] and not s["steps"][1]["done"]

    shed = api.shed(h, f["id"])
    api.batch(h, f["id"], shed["id"])
    client.post(f"/api/v1/farms/{f['id']}/workers", json={"full_name": "Ravi"}, headers=h)
    assert client.get("/api/v1/dashboard/setup", headers=h).json()["done"] == 4
    client.post(f"/api/v1/farms/{f['id']}/mortality", json={"shed_id": shed["id"], "count": 1}, headers=h)
    s = client.get("/api/v1/dashboard/setup", headers=h).json()
    assert s["complete"] and s["done"] == 5


def test_batch_outlook_projection(client, api):
    h, f, s, b = api.setup_farm(age=20, expected_end_date=(date.today() + timedelta(days=10)).isoformat())
    base = f"/api/v1/farms/{f['id']}"
    card = client.get("/api/v1/dashboard", headers=h).json()["sheds"][0]["batch"]
    assert card["outlook"]["days_to_sale"] == 10 and card["outlook"]["reason"] == "no_weights"
    assert card["outlook"]["data_category"] == "estimated"
    # one sample is not a trend
    client.post(f"{base}/weight", json={"shed_id": s["id"], "sample_size": 10, "total_weight_kg": "6",
                                        "record_date": (date.today() - timedelta(days=6)).isoformat()}, headers=h)
    out = client.get("/api/v1/dashboard", headers=h).json()["sheds"][0]["batch"]["outlook"]
    assert out["projected_final_weight_kg"] is None and out["reason"] == "need_more_weights"
    # 0.6 kg six days ago, 1.2 kg today -> 0.1 kg/day -> 1.2 + 10 * 0.1 = 2.2 kg
    client.post(f"{base}/weight", json={"shed_id": s["id"], "sample_size": 10, "total_weight_kg": "12"}, headers=h)
    out = client.get("/api/v1/dashboard", headers=h).json()["sheds"][0]["batch"]["outlook"]
    assert out["growth_kg_per_day"] == "0.1000" and out["projected_final_weight_kg"] == "2.200"
    assert out["reason"] is None


def test_batch_outlook_without_sale_date(client, api):
    h, f, s, b = api.setup_farm()
    out = client.get("/api/v1/dashboard", headers=h).json()["sheds"][0]["batch"]["outlook"]
    assert out["days_to_sale"] is None and out["reason"] == "no_sale_date"


def test_growth_slope_rules():
    assert growth_slope([(10, Decimal("0.5"))]) is None
    assert growth_slope([(10, Decimal("0.5")), (11, Decimal("0.6"))]) is None  # span too short
    assert growth_slope([(10, Decimal("0.5")), (14, Decimal("0.9")), (12, Decimal("0.7"))]) == Decimal("0.1")


def test_profit_per_batch_and_monthly_trend(client, api):
    h, f, s, b = api.setup_farm()
    base = f"/api/v1/farms/{f['id']}"
    empty = client.get(f"{base}/dashboard/profit", headers=h).json()
    assert empty["any_records"] is False and len(empty["monthly"]) == 6
    assert all(m["profit"] is None for m in empty["monthly"])  # nothing recorded is a gap, not zero
    client.post(f"{base}/expenses", json={"category": "feed", "amount": "40000", "batch_id": b["id"]}, headers=h)
    client.post(f"{base}/expenses", json={"category": "labor", "amount": "5000"}, headers=h)  # farm-level
    client.post(f"{base}/revenues", json={"category": "bird_sale", "batch_id": b["id"], "birds_sold": 100,
                                          "weight_kg": "200", "unit_price": "250", "price_basis": "per_kg"},
                headers=h)
    p = client.get(f"{base}/dashboard/profit", headers=h).json()
    row = p["batches"][0]
    assert row["revenue"] == "50000.00" and row["expenses"] == "40000.00" and row["profit"] == "10000.00"
    this_month = p["monthly"][-1]
    assert this_month["month"] == date.today().isoformat()[:7]
    assert this_month["revenue"] == "50000.00" and this_month["expenses"] == "45000.00"
    assert this_month["profit"] == "5000.00"


def test_profit_requires_finance_permission(client, api):
    h, f, s, b = api.setup_farm()
    mh, m = _member(client, api, h, f["id"], "manager")
    assert client.get(f"/api/v1/farms/{f['id']}/dashboard/profit", headers=mh).status_code == 403
    client.patch(f"/api/v1/farms/{f['id']}/members/{m['id']}", json={"can_view_finance": True}, headers=h)
    assert client.get(f"/api/v1/farms/{f['id']}/dashboard/profit", headers=mh).status_code == 200
    stranger, _ = api.register()
    assert client.get(f"/api/v1/farms/{f['id']}/dashboard/profit", headers=stranger).status_code == 404


def test_stock_days_left(client, api):
    h, f, s, b = api.setup_farm()
    base = f"/api/v1/farms/{f['id']}"
    feed = client.post(f"{base}/inventory", json={"name": "Grower feed", "category": "feed", "unit": "kg"},
                       headers=h).json()
    med = client.post(f"{base}/inventory", json={"name": "Vitamin mix", "category": "medicine", "unit": "litre"},
                      headers=h).json()
    client.post(f"{base}/inventory", json={"name": "Wood shavings", "category": "litter", "unit": "bag"}, headers=h)
    client.post(f"{base}/inventory/{feed['id']}/movements", json={"txn_type": "purchase", "quantity": "1000"},
                headers=h)
    client.post(f"{base}/inventory/{feed['id']}/movements", json={"txn_type": "consumption", "quantity": "700"},
                headers=h)
    client.post(f"{base}/inventory/{med['id']}/movements", json={"txn_type": "purchase", "quantity": "20"},
                headers=h)
    r = client.get(f"{base}/dashboard/stock", headers=h).json()
    assert r["data_category"] == "estimated" and [i["category"] for i in r["items"]] == ["feed", "medicine"]
    fe = r["items"][0]
    # 300 kg left, 700 kg used over 7 days = 100 kg/day -> about 3 days -> highlighted
    assert fe["on_hand"] == "300.000" and fe["avg_daily_use"] == "100.000" and fe["days_left"] == "3.0"
    assert fe["low"] is True
    me = r["items"][1]
    assert me["avg_daily_use"] is None and me["days_left"] is None and me["low"] is False


def test_attendance_today(client, api):
    h, f, s, b = api.setup_farm()
    base = f"/api/v1/farms/{f['id']}"
    w1 = client.post(f"{base}/workers", json={"full_name": "Asha"}, headers=h).json()
    w2 = client.post(f"{base}/workers", json={"full_name": "Bala"}, headers=h).json()
    client.post(f"{base}/workers", json={"full_name": "Chitra"}, headers=h)
    client.put(f"{base}/attendance", json={"worker_id": w1["id"], "status": "present"}, headers=h)
    client.put(f"{base}/attendance", json={"worker_id": w2["id"], "status": "absent"}, headers=h)
    today = date.today().isoformat()
    t1 = client.post(f"{base}/tasks", json={"title": "Clean drinkers", "worker_ids": [w1["id"]], "due_date": today},
                     headers=h).json()
    client.post(f"{base}/tasks", json={"title": "Check feeders", "worker_ids": [w1["id"]], "due_date": today},
                headers=h)
    client.post(f"{base}/tasks/{t1['id']}/status", json={"status": "in_progress"}, headers=h)
    client.post(f"{base}/tasks/{t1['id']}/status", json={"status": "completed"}, headers=h)
    r = client.get(f"{base}/dashboard/attendance", headers=h).json()
    assert r["summary"]["present"] == 1 and r["summary"]["absent"] == 1 and r["summary"]["not_marked"] == 1
    asha = next(x for x in r["workers"] if x["name"] == "Asha")
    assert asha["status"] == "present" and asha["tasks_done"] == 1 and asha["tasks_pending"] == 1
    # workers (no manage capability) cannot see the team's attendance
    wh, _ = _member(client, api, h, f["id"], "worker")
    assert client.get(f"{base}/dashboard/attendance", headers=wh).status_code == 403


def test_batch_trends_have_gaps_not_zeros(client, api):
    h, f, s, b = api.setup_farm()
    base = f"/api/v1/farms/{f['id']}"
    client.post(f"{base}/mortality", json={"shed_id": s["id"], "count": 3}, headers=h)
    client.post(f"{base}/feed", json={"shed_id": s["id"], "entry_type": "consumed", "quantity_kg": "80",
                                      "record_date": (date.today() - timedelta(days=2)).isoformat()}, headers=h)
    r = client.get(f"{base}/dashboard/trends", headers=h).json()
    assert len(r["dates"]) == 30 and r["dates"][-1] == date.today().isoformat()
    bt = r["batches"][0]
    assert bt["mortality"][-1] == 3 and bt["mortality"][-2] is None
    assert bt["feed_kg"][-3] == "80.000" and bt["feed_kg"][-1] is None
    assert all(v is None for v in bt["avg_weight_kg"]) and bt["has_data"]
    # shed-restricted manager only sees their sheds' batches
    s2 = api.shed(h, f["id"], "Shed 2")
    api.batch(h, f["id"], s2["id"], code="B2")
    mh, _ = _member(client, api, h, f["id"], "manager", shed_ids=[s2["id"]])
    codes = [x["code"] for x in client.get(f"{base}/dashboard/trends", headers=mh).json()["batches"]]
    assert codes == ["B2"]
