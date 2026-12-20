"""Worker dashboard: scoping to the worker's own sheds and tasks, check-in/out, daily entry, issue reports, and the
finance/analytics wall (enforced by the server, not the UI)."""
from datetime import date


def _setup(client, api, shed_restricted=True):
    ho, _ = api.register()
    f = api.farm(ho)
    s1 = api.shed(ho, f["id"], "Shed 1")
    s2 = api.shed(ho, f["id"], "Shed 2")
    b1 = api.batch(ho, f["id"], s1["id"], code="B1", chick_cost_per_bird="38.50", expected_sale_price_per_kg="110")
    b2 = api.batch(ho, f["id"], s2["id"], code="B2")
    hw, w = api.register(roles=("worker",), name="Ravi Kumar")
    r = client.post(f"/api/v1/farms/{f['id']}/members",
                    json={"identifier": w["user"]["email"], "role": "worker",
                          "shed_ids": [s1["id"]] if shed_restricted else []}, headers=ho)
    assert r.status_code == 201, r.text
    return ho, hw, f, s1, s2, b1, b2


def _worker_id(client, h, farm_id):
    rows = client.get(f"/api/v1/farms/{farm_id}/workers", headers=h).json()
    assert len(rows) == 1
    return rows[0]["id"]


def test_dashboard_only_shows_my_sheds_and_tasks(client, api):
    ho, hw, f, s1, s2, b1, b2 = _setup(client, api)
    fid = f["id"]
    # the owner's worker list now includes the member's profile
    wid = [x for x in client.get(f"/api/v1/farms/{fid}/workers", headers=ho).json() if x["full_name"] == "Ravi Kumar"]
    assert len(wid) == 1 and wid[0]["shed_ids"] == [s1["id"]]
    wid = wid[0]["id"]
    other = client.post(f"/api/v1/farms/{fid}/workers", json={"full_name": "Someone Else"}, headers=ho).json()
    today = date.today().isoformat()
    mine = client.post(f"/api/v1/farms/{fid}/tasks", json={"title": "Clean drinkers", "shed_id": s1["id"],
                                                          "due_date": today, "worker_ids": [wid]}, headers=ho).json()
    client.post(f"/api/v1/farms/{fid}/tasks", json={"title": "Fix fan", "shed_id": s2["id"], "due_date": today,
                                                   "worker_ids": [wid]}, headers=ho)  # shed 2: not visible
    client.post(f"/api/v1/farms/{fid}/tasks", json={"title": "Their job", "shed_id": s1["id"], "due_date": today,
                                                   "worker_ids": [other["id"]]}, headers=ho)  # someone else's
    overdue = client.post(f"/api/v1/farms/{fid}/tasks", json={"title": "Old job", "shed_id": s1["id"],
                                                             "due_date": "2026-01-01", "worker_ids": [wid]},
                          headers=ho).json()

    d = client.get("/api/v1/dashboard/worker", headers=hw).json()
    assert d["farm"]["id"] == fid and d["first_name"] == "Ravi"
    assert [s["name"] for s in d["sheds"]] == ["Shed 1"] and d["all_sheds"] is False
    assert [c["shed_name"] for c in d["shed_cards"]] == ["Shed 1"]
    card = d["shed_cards"][0]
    assert card["batch"]["code"] == "B1" and card["batch"]["age_days"] == 20 and card["entry_today"] is None
    titles = [t["title"] for g in d["tasks"]["groups"] for t in g["tasks"]]
    assert titles == ["Old job", "Clean drinkers"]  # overdue first; shed 2 and other people's tasks hidden
    assert d["tasks"]["total"] == 2 and d["tasks"]["overdue"] == 1
    assert d["attendance"]["status"] == "not_marked"
    assert "cost" not in str(d) and "price" not in str(d)

    # a shed-2 record or task is off limits even by id
    assert client.get(f"/api/v1/farms/{fid}/sheds/{s2['id']}", headers=hw).status_code == 403
    assert client.post(f"/api/v1/farms/{fid}/daily-entries", json={"shed_id": s2["id"], "mortality_count": 1},
                       headers=hw).status_code == 403
    # completing my task works (with a note)
    r = client.post(f"/api/v1/farms/{fid}/tasks/{mine['id']}/status",
                    json={"status": "completed", "note": "done before lunch"}, headers=hw)
    assert r.status_code == 200 and r.json()["completion_note"] == "done before lunch"
    d = client.get("/api/v1/dashboard/worker", headers=hw).json()
    assert d["tasks"]["done"] == 1 and d["week"]["tasks_done"] == 1
    assert overdue["id"] in [t["id"] for g in d["tasks"]["groups"] for t in g["tasks"]]


def test_worker_sees_only_own_people_data(client, api):
    ho, hw, f, *_ = _setup(client, api)
    fid = f["id"]
    client.post(f"/api/v1/farms/{fid}/workers", json={"full_name": "Someone Else"}, headers=ho)
    hw2, w2 = api.register(roles=("worker",), name="Second Worker")
    client.post(f"/api/v1/farms/{fid}/members", json={"identifier": w2["user"]["email"], "role": "worker"}, headers=ho)
    workers = client.get(f"/api/v1/farms/{fid}/workers", headers=hw).json()
    assert [w["full_name"] for w in workers] == ["Ravi Kumar"]
    members = client.get(f"/api/v1/farms/{fid}/members", headers=hw).json()
    assert {m["role"] for m in members} == {"owner", "worker"} and len(members) == 2  # owner + me, not worker 2
    client.post(f"/api/v1/farms/{fid}/attendance/me/check-in", headers=hw2)
    assert client.get(f"/api/v1/farms/{fid}/attendance", headers=hw).json() == []  # not the other worker's


def test_check_in_and_out(client, api):
    ho, hw, f, *_ = _setup(client, api)
    fid = f["id"]
    assert client.post(f"/api/v1/farms/{fid}/attendance/me/check-out", headers=hw).status_code == 400
    r = client.post(f"/api/v1/farms/{fid}/attendance/me/check-in", headers=hw)
    assert r.status_code == 200 and r.json()["status"] == "present" and r.json()["check_in_at"]
    first = r.json()["check_in_at"]
    assert client.post(f"/api/v1/farms/{fid}/attendance/me/check-in", headers=hw).json()["check_in_at"] == first
    r = client.post(f"/api/v1/farms/{fid}/attendance/me/check-out", headers=hw)
    assert r.status_code == 200 and r.json()["check_out_at"] and r.json()["worked_minutes"] >= 0
    # the owner sees it on their attendance card
    att = client.get(f"/api/v1/farms/{fid}/dashboard/attendance", headers=ho).json()
    me = [w for w in att["workers"] if w["name"] == "Ravi Kumar"][0]
    assert me["status"] == "present" and me["check_in_at"] and me["check_out_at"]
    # owners don't use the worker check-in
    assert client.post(f"/api/v1/farms/{fid}/attendance/me/check-in", headers=ho).status_code == 403


def test_daily_entry_feeds_owner_data_and_blocks_duplicates(client, api):
    ho, hw, f, s1, s2, b1, b2 = _setup(client, api)
    fid = f["id"]
    body = {"shed_id": s1["id"], "mortality_count": 3, "feed_kg": "120.5", "water_litres": "900",
            "health_status": "needs_vet", "note": "Two birds gasping", "client_ref": "web-entry-0001"}
    r = client.post(f"/api/v1/farms/{fid}/daily-entries", json=body, headers=hw)
    assert r.status_code == 201, r.text
    assert r.json()["batch_id"] == b1["id"] and r.json()["mortality_count"] == 3
    # the same offline retry returns the saved entry; a different second entry for the same day is refused
    assert client.post(f"/api/v1/farms/{fid}/daily-entries", json=body, headers=hw).status_code == 200
    r = client.post(f"/api/v1/farms/{fid}/daily-entries", json={**body, "client_ref": "web-entry-0002"}, headers=hw)
    assert r.status_code == 409
    # eggs only on layer farms
    r = client.post(f"/api/v1/farms/{fid}/daily-entries", json={"shed_id": s1["id"], "eggs_collected": 10,
                                                               "entry_date": "2026-12-15"}, headers=hw)
    assert r.status_code == 400
    # owner sees the numbers through the normal records and dashboard
    mort = client.get(f"/api/v1/farms/{fid}/mortality", headers=ho).json()
    assert [m["count"] for m in mort] == [3]
    dash = client.get("/api/v1/dashboard", headers=ho).json()
    assert dash["actual"]["mortality_today"] == 3
    health = client.get(f"/api/v1/farms/{fid}/health", headers=ho).json()
    assert health[0]["severity"] == "high" and "gasping" in health[0]["observations"]
    notes = client.get("/api/v1/notifications", headers=ho).json()
    assert any("Vet needed" in n["title"] for n in (notes["items"] if isinstance(notes, dict) else notes))
    d = client.get("/api/v1/dashboard/worker", headers=hw).json()
    assert d["shed_cards"][0]["entry_today"]["mortality_count"] == 3


def test_daily_entry_through_offline_sync(client, api):
    ho, hw, f, s1, *_ = _setup(client, api)
    op = {"client_ref": "web-sync-entry-1", "op_type": "daily_entry", "farm_id": f["id"],
          "payload": {"shed_id": s1["id"], "mortality_count": 1, "health_status": "ok"}}
    r1 = client.post("/api/v1/sync", json={"operations": [op]}, headers=hw).json()["results"][0]
    r2 = client.post("/api/v1/sync", json={"operations": [op]}, headers=hw).json()["results"][0]
    assert r1["status"] == "synced" and r2["status"] == "synced" and r2["duplicate"] is True
    assert len(client.get(f"/api/v1/farms/{f['id']}/daily-entries", headers=ho).json()) == 1


def test_report_issue_notifies_owner(client, api):
    ho, hw, f, s1, *_ = _setup(client, api)
    fid = f["id"]
    r = client.post(f"/api/v1/farms/{fid}/issues/report", json={"kind": "equipment", "note": "Fan 2 stopped"}, headers=hw)
    assert r.status_code == 201 and r.json()["record_type"] == "maintenance_issue"
    assert r.json()["title"] == "Equipment broken in Shed 1"  # the worker's only shed is used
    r = client.post(f"/api/v1/farms/{fid}/issues/report", json={"kind": "feed_shortage", "shed_id": s1["id"]}, headers=hw)
    assert r.json()["record_type"] == "alert"
    r = client.post(f"/api/v1/farms/{fid}/issues/report", json={"kind": "disease", "shed_id": s1["id"]}, headers=hw)
    assert r.json()["record_type"] == "health_record"
    notes = client.get("/api/v1/notifications", headers=ho).json()
    titles = [n["title"] for n in (notes["items"] if isinstance(notes, dict) else notes)]
    assert "Equipment broken in Shed 1" in titles and "Feed shortage in Shed 1" in titles
    d = client.get("/api/v1/dashboard/worker", headers=hw).json()
    assert any(a["title"] == "Feed shortage in Shed 1" and a["todo"] == "feed" for a in d["alerts"])


def test_workers_get_403_on_finance_and_analytics(client, api):
    ho, hw, f, s1, s2, b1, b2 = _setup(client, api, shed_restricted=False)
    fid = f["id"]
    for path in (f"/api/v1/farms/{fid}/expenses", f"/api/v1/farms/{fid}/revenues", "/api/v1/finance/summary",
                 f"/api/v1/finance/summary?farm_id={fid}", "/api/v1/finance/profitability",
                 f"/api/v1/farms/{fid}/contracts", f"/api/v1/farms/{fid}/batches/{b1['id']}/settlement",
                 f"/api/v1/farms/{fid}/analytics/performance", f"/api/v1/farms/{fid}/analytics/trends",
                 f"/api/v1/farms/{fid}/analytics/batch-comparison?batch_ids={b1['id']},{b2['id']}",
                 f"/api/v1/farms/{fid}/dashboard/profit", f"/api/v1/farms/{fid}/dashboard/stock",
                 f"/api/v1/farms/{fid}/dashboard/trends", f"/api/v1/farms/{fid}/dashboard/attendance",
                 "/api/v1/dashboard"):
        assert client.get(path, headers=hw).status_code == 403, path
    # money fields are blanked wherever a worker can still read the record
    b = client.get(f"/api/v1/farms/{fid}/batches/{b1['id']}", headers=hw).json()
    assert b["chick_cost_per_bird"] is None and b["expected_sale_price_per_kg"] is None
    assert client.get(f"/api/v1/farms/{fid}/batches/{b1['id']}", headers=ho).json()["chick_cost_per_bird"] == "38.50"
    client.post(f"/api/v1/farms/{fid}/inventory", json={"name": "Starter", "category": "feed", "unit": "kg"}, headers=ho)
    item = client.get(f"/api/v1/farms/{fid}/inventory", headers=ho).json()[0]
    client.post(f"/api/v1/farms/{fid}/inventory/{item['id']}/movements",
                json={"txn_type": "purchase", "quantity": "500", "unit_cost": "32"}, headers=ho)
    assert client.get(f"/api/v1/farms/{fid}/inventory", headers=hw).json()[0]["average_unit_cost"] is None
    mv = client.get(f"/api/v1/farms/{fid}/inventory/{item['id']}/movements", headers=hw).json()
    assert mv and all(m["unit_cost"] is None for m in mv)
    client.post(f"/api/v1/farms/{fid}/feed", json={"shed_id": s1["id"], "entry_type": "received", "quantity_kg": "100",
                                                  "unit_cost": "30"}, headers=ho)
    feed = client.get(f"/api/v1/farms/{fid}/feed", headers=hw).json()
    assert feed[0]["unit_cost"] is None and feed[0]["total_cost"] is None
    # the AI assistant refuses money questions for workers too
    r = client.post("/api/v1/ai/assistant", json={"farm_id": fid, "question": "What are my biggest expenses?"},
                    headers=hw)
    assert "permission" in r.json()["answer"].lower()


def test_no_farm_yet_empty_state(client, api):
    hw, _ = api.register(roles=("worker",))
    d = client.get("/api/v1/dashboard/worker", headers=hw).json()
    assert d["farm"] is None and d["farms"] == []
