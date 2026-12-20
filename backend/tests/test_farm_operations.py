from datetime import date, timedelta


def test_farm_shed_batch_crud(client, api):
    h, _ = api.register()
    assert client.get("/api/v1/farms", headers=h).json() == []  # empty state, no fake data
    f = api.farm(h, district="Warangal", capacity_birds=10000)
    s = api.shed(h, f["id"], "Shed 1", 5000)
    assert client.post(f"/api/v1/farms/{f['id']}/sheds", json={"name": "shed 1", "capacity_birds": 10},
                       headers=h).status_code == 409
    b = api.batch(h, f["id"], s["id"], code="B-2026-01", expected_final_weight_kg="2.2")
    assert b["stats"]["live_birds"] == 1000 and b["stats"]["mortality_total"] == 0
    # one active batch per shed
    r = client.post(f"/api/v1/farms/{f['id']}/batches", json={
        "shed_id": s["id"], "code": "B2", "batch_type": "independent", "chicks_placed": 10,
        "placement_date": date.today().isoformat()}, headers=h)
    assert r.status_code == 409
    # capacity enforced
    s2 = api.shed(h, f["id"], "Shed 2", 100)
    r = client.post(f"/api/v1/farms/{f['id']}/batches", json={
        "shed_id": s2["id"], "code": "B3", "batch_type": "independent", "chicks_placed": 500,
        "placement_date": date.today().isoformat()}, headers=h)
    assert r.status_code == 400
    # optimistic locking
    r = client.patch(f"/api/v1/farms/{f['id']}", json={"name": "Renamed farm", "version": 99}, headers=h)
    assert r.status_code == 409
    r = client.patch(f"/api/v1/farms/{f['id']}", json={"name": "Renamed farm", "version": f["version"]}, headers=h)
    assert r.status_code == 200 and r.json()["name"] == "Renamed farm"
    farms = client.get("/api/v1/farms", headers=h).json()
    assert farms[0]["shed_count"] == 2 and farms[0]["active_batches"] == 1 and farms[0]["my_role"] == "owner"


def test_company_batch_requires_linked_company(client, api):
    h, _ = api.register()
    f = api.farm(h, farm_type="company_contract")
    s = api.shed(h, f["id"])
    body = {"shed_id": s["id"], "code": "C1", "batch_type": "company", "chicks_placed": 1000,
            "placement_date": date.today().isoformat()}
    assert client.post(f"/api/v1/farms/{f['id']}/batches", json=body, headers=h).status_code == 422
    c = client.post(f"/api/v1/farms/{f['id']}/companies", json={"name": "Integrator Co"}, headers=h).json()
    k = client.post(f"/api/v1/farms/{f['id']}/contracts", json={"company_id": c["id"], "payment_model": "per_kg",
                                                                 "rate": "6.50"}, headers=h).json()
    r = client.post(f"/api/v1/farms/{f['id']}/batches", json={**body, "company_id": c["id"], "contract_id": k["id"]},
                    headers=h)
    assert r.status_code == 201, r.text


def test_daily_operations_and_stats(client, api):
    h, f, s, b = api.setup_farm(age=10, expected_feed_per_bird_g_day="50")
    fid, base = f["id"], f"/api/v1/farms/{f['id']}"
    assert client.post(f"{base}/mortality", json={"shed_id": s["id"], "count": 5, "source": "one_tap"},
                       headers=h).status_code == 201
    assert client.post(f"{base}/mortality", json={"shed_id": s["id"], "count": 5000}, headers=h).status_code == 400
    assert client.post(f"{base}/mortality", json={"shed_id": s["id"], "count": 1,
                                                  "record_date": (date.today() + timedelta(days=1)).isoformat()},
                       headers=h).status_code == 422
    client.post(f"{base}/feed", json={"shed_id": s["id"], "entry_type": "received", "quantity_kg": "500"}, headers=h)
    client.post(f"{base}/feed", json={"shed_id": s["id"], "entry_type": "consumed", "quantity_kg": "120"}, headers=h)
    client.post(f"{base}/water", json={"shed_id": s["id"], "consumption_litres": "300", "line_cleaned": True},
                headers=h)
    r = client.post(f"{base}/weight", json={"shed_id": s["id"], "sample_size": 10, "total_weight_kg": "4.5"},
                    headers=h)
    assert r.json()["average_weight_kg"] == "0.4500" and r.json()["age_days"] == 10
    client.post(f"{base}/birds", json={"shed_id": s["id"], "event_type": "cull", "quantity": 3}, headers=h)
    client.post(f"{base}/cleaning", json={"shed_id": s["id"], "area": "drinkers"}, headers=h)
    st = client.get(f"{base}/batches/{b['id']}", headers=h).json()["stats"]
    assert st["mortality_total"] == 5 and st["live_birds"] == 992
    assert st["feed_stock_kg"] == "380.000" and st["feed_consumed_kg"] == "120.000"
    assert st["fcr_basis"] == "estimated"  # never presented as actual while the batch is live
    assert st["expected_feed_today_kg"] == "49.600"
    today = client.get(f"{base}/operations/today", headers=h).json()["sheds"][0]["recorded"]
    assert today["mortality"] and today["feed"] and today["cleaning"] and not today["environment"]
    dash = client.get("/api/v1/dashboard", headers=h).json()
    assert dash["actual"]["live_birds"] == 992 and dash["actual"]["mortality_today"] == 5


def test_client_ref_idempotency(client, api):
    h, f, s, b = api.setup_farm()
    body = {"shed_id": s["id"], "count": 4, "client_ref": "offline-abc-123"}
    r1 = client.post(f"/api/v1/farms/{f['id']}/mortality", json=body, headers=h)
    r2 = client.post(f"/api/v1/farms/{f['id']}/mortality", json=body, headers=h)
    assert r1.status_code == 201 and r2.status_code == 200 and r1.json()["id"] == r2.json()["id"]
    assert client.get(f"/api/v1/farms/{f['id']}/batches/{b['id']}", headers=h).json()["stats"]["mortality_total"] == 4


def test_offline_sync_dedup_and_failures(client, api):
    h, f, s, b = api.setup_farm()
    ops = [{"client_ref": "sync-0001-aaaa", "op_type": "mortality", "farm_id": f["id"],
            "payload": {"shed_id": s["id"], "count": 2}},
           {"client_ref": "sync-0002-bbbb", "op_type": "mortality", "farm_id": f["id"],
            "payload": {"shed_id": s["id"], "count": 99999}}]
    res = client.post("/api/v1/sync", json={"operations": ops}, headers=h).json()["results"]
    assert res[0]["status"] == "synced" and res[1]["status"] == "failed"
    res2 = client.post("/api/v1/sync", json={"operations": ops[:1]}, headers=h).json()["results"]
    assert res2[0]["duplicate"] is True
    assert client.get(f"/api/v1/farms/{f['id']}/batches/{b['id']}", headers=h).json()["stats"]["mortality_total"] == 2


def test_inventory_prevents_negative_stock(client, api):
    h, f, s, b = api.setup_farm()
    base = f"/api/v1/farms/{f['id']}"
    item = client.post(f"{base}/inventory", json={"name": "Starter feed", "category": "feed", "unit": "kg",
                                                  "reorder_level": "100"}, headers=h).json()
    r = client.post(f"{base}/inventory/{item['id']}/movements", json={"txn_type": "purchase", "quantity": "200",
                                                                      "unit_cost": "30"}, headers=h)
    assert r.status_code == 201 and r.json()["balance_after"] == "200.000"
    r = client.post(f"{base}/feed", json={"shed_id": s["id"], "entry_type": "consumed", "quantity_kg": "150",
                                          "inventory_item_id": item["id"]}, headers=h)
    assert r.status_code == 201
    r = client.post(f"{base}/inventory/{item['id']}/movements", json={"txn_type": "consumption", "quantity": "60"},
                    headers=h)
    assert r.status_code == 400 and r.json()["code"] == "insufficient_stock"
    items = client.get(f"{base}/inventory", headers=h).json()
    assert items[0]["quantity_on_hand"] == "50.000" and items[0]["low_stock"] is True
    client.post(f"{base}/alerts/evaluate", headers=h)
    alerts = client.get(f"/api/v1/alerts?farm_id={f['id']}", headers=h).json()
    assert any(a["category"] == "inventory" for a in alerts)


def test_tasks_lifecycle(client, api):
    h, f, s, b = api.setup_farm()
    base = f"/api/v1/farms/{f['id']}"
    w = client.post(f"{base}/workers", json={"full_name": "Ravi Kumar"}, headers=h).json()
    t = client.post(f"{base}/tasks", json={"title": "Clean drinkers", "category": "cleaning",
                                           "worker_ids": [w["id"]], "due_date": date.today().isoformat()},
                    headers=h).json()
    assert t["status"] == "pending"
    assert client.post(f"{base}/tasks/{t['id']}/status", json={"status": "verified"}, headers=h).status_code == 400
    for st in ("in_progress", "completed", "verified"):
        r = client.post(f"{base}/tasks/{t['id']}/status", json={"status": st}, headers=h)
        assert r.status_code == 200 and r.json()["status"] == st
    # recurring daily template creates today's instance once
    tpl = client.post(f"{base}/tasks", json={"title": "Daily check", "recurrence": "daily",
                                             "due_date": (date.today() - timedelta(days=1)).isoformat()},
                      headers=h).json()
    client.get(f"{base}/tasks", headers=h)
    tasks = client.get(f"{base}/tasks", headers=h).json()
    assert len([x for x in tasks if x["recurrence_parent_id"] == tpl["id"]]) == 1


def test_maintenance_workflow_and_equipment_one_tap(client, api):
    h, f, s, b = api.setup_farm()
    base = f"/api/v1/farms/{f['id']}"
    e = client.post(f"{base}/equipment", json={"name": "Fan 1", "category": "fan", "shed_id": s["id"]},
                    headers=h).json()
    client.post(f"{base}/equipment/{e['id']}/status", json={"status": "problem", "note": "Not spinning"}, headers=h)
    issues = client.get(f"{base}/maintenance", headers=h).json()
    assert len(issues) == 1 and issues[0]["source"] == "one_tap" and issues[0]["priority"] == "high"
    iid = issues[0]["id"]
    w = client.post(f"{base}/workers", json={"full_name": "Repair Person"}, headers=h).json()
    client.patch(f"{base}/maintenance/{iid}", json={"assigned_worker_id": w["id"]}, headers=h)
    client.patch(f"{base}/maintenance/{iid}", json={"status": "in_progress"}, headers=h)
    r = client.patch(f"{base}/maintenance/{iid}", json={"status": "resolved", "cost": "450", "record_expense": True,
                                                        "note": "Replaced capacitor"}, headers=h).json()
    assert r["status"] == "resolved" and len(r["history"]) == 4
    assert client.get(f"{base}/equipment", headers=h).json()[0]["status"] == "working"
    assert client.get(f"{base}/expenses", headers=h).json()[0]["amount"] == "450.00"


def test_alerts_environment_threshold_and_dedup(client, api):
    h, f, s, b = api.setup_farm()
    base = f"/api/v1/farms/{f['id']}"
    # No thresholds configured -> no environment alert
    client.post(f"{base}/environment", json={"shed_id": s["id"], "temperature_c": "38"}, headers=h)
    assert not [a for a in client.get("/api/v1/alerts", headers=h).json() if a["category"] == "environment"]
    client.put(f"{base}/settings", json={"temp_min_c": "18", "temp_max_c": "32"}, headers=h)
    client.post(f"{base}/environment", json={"shed_id": s["id"], "temperature_c": "38"}, headers=h)
    client.post(f"{base}/environment", json={"shed_id": s["id"], "temperature_c": "39"}, headers=h)
    env = [a for a in client.get("/api/v1/alerts", headers=h).json() if a["category"] == "environment"]
    assert len(env) == 1 and env[0]["occurrences"] == 2 and env[0]["priority"] == "high"
    # back in range resolves it
    client.post(f"{base}/environment", json={"shed_id": s["id"], "temperature_c": "28"}, headers=h)
    assert not [a for a in client.get("/api/v1/alerts", headers=h).json() if a["category"] == "environment"]


def test_mortality_anomaly_alert(client, api):
    h, f, s, b = api.setup_farm(age=10)
    base = f"/api/v1/farms/{f['id']}"
    for i in range(1, 8):
        client.post(f"{base}/mortality", json={"shed_id": s["id"], "count": 2,
                                               "record_date": (date.today() - timedelta(days=i)).isoformat()},
                    headers=h)
    client.post(f"{base}/mortality", json={"shed_id": s["id"], "count": 3}, headers=h)
    assert not [a for a in client.get("/api/v1/alerts", headers=h).json() if a["category"] == "mortality"]
    client.post(f"{base}/mortality", json={"shed_id": s["id"], "count": 20}, headers=h)
    alerts = [a for a in client.get("/api/v1/alerts", headers=h).json() if a["category"] == "mortality"]
    assert len(alerts) == 1 and "veterinarian" in alerts[0]["message"]
    # notification delivered to owner
    assert client.get("/api/v1/notifications/unread-count", headers=h).json()["count"] >= 1


def test_batch_lifecycle_and_comparison(client, api):
    h, f, s, b = api.setup_farm(age=40)
    base = f"/api/v1/farms/{f['id']}"
    assert client.post(f"{base}/batches/{b['id']}/status", json={"status": "closed"}, headers=h).status_code == 400
    r = client.post(f"{base}/batches/{b['id']}/status", json={"status": "completed"}, headers=h)
    assert r.json()["status"] == "completed" and r.json()["actual_end_date"]
    b2 = api.batch(h, f["id"], s["id"], code="B2", age=5)
    r = client.get(f"{base}/analytics/batch-comparison?batch_ids={b['id']},{b2['id']}", headers=h).json()
    assert [x["code"] for x in r["batches"]] == ["B1", "B2"] and "profit" in r["batches"][0]
    assert client.get(f"{base}/analytics/trends?metric=mortality", headers=h).status_code == 200
    assert client.get(f"{base}/analytics/performance", headers=h).json()["finance_visible"] is True
