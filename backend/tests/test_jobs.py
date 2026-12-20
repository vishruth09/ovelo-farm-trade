"""Farm jobs marketplace: public job cards, applying, hiring into the right sheds, positions, permissions and the
phone-number rule. All rules are enforced by the server."""
from app.core.config import settings

OPENING = {"title": "Shed helper", "positions": 2, "pay_amount": "15000", "pay_period": "month",
           "housing_provided": True, "food_provided": False}


def _owner_with_opening(client, api, **kw):
    ho, owner = api.register(name="Shilpa Reddy")
    f = api.farm(ho, village="Gajwel", district="Siddipet", state="Telangana")
    s1 = api.shed(ho, f["id"], "Shed 1")
    s2 = api.shed(ho, f["id"], "Shed 2")
    api.batch(ho, f["id"], s1["id"], code="B1")
    r = client.post(f"/api/v1/farms/{f['id']}/openings", json={**OPENING, "shed_ids": [s1["id"]], **kw}, headers=ho)
    assert r.status_code == 201, r.text
    return ho, f, s1, s2, r.json()


def _worker(api, name="Ravi Kumar", phone=None):
    return api.register(roles=("worker",), name=name, phone=phone)


def test_worker_sees_public_card_only_before_acceptance(client, api):
    ho, f, s1, s2, o = _owner_with_opening(client, api)
    assert o["district"] == "Siddipet" and o["farm_type"] == "broiler" and o["positions_open"] == 2
    hw, _ = _worker(api)

    jobs = client.get("/api/v1/jobs", headers=hw).json()
    assert jobs["total"] == 1
    card = jobs["items"][0]
    assert card["farm_name"] == "Green Acres" and card["owner_name"] == "Shilpa Reddy"
    assert card["village"] == "Gajwel" and card["pay_amount"] == "15000.00" and card["housing_provided"] is True
    assert "shed_ids" not in card and "farm_id" not in card  # nothing that points into the farm
    detail = client.get(f"/api/v1/jobs/{o['id']}", headers=hw).json()
    assert "shed_ids" not in detail and detail["description"] is None

    # filters
    assert client.get("/api/v1/jobs?district=siddi", headers=hw).json()["total"] == 1
    assert client.get("/api/v1/jobs?district=Warangal", headers=hw).json()["total"] == 0
    assert client.get("/api/v1/jobs?min_pay=20000", headers=hw).json()["total"] == 0
    assert client.get("/api/v1/jobs?housing=true&farm_type=broiler&q=helper", headers=hw).json()["total"] == 1

    # applied but not yet accepted: still no way into the farm
    assert client.post(f"/api/v1/jobs/{o['id']}/apply", json={"message": "5 years on broilers"},
                       headers=hw).status_code == 201
    fid = f["id"]
    for path in (f"/api/v1/farms/{fid}", f"/api/v1/farms/{fid}/sheds", f"/api/v1/farms/{fid}/batches",
                 f"/api/v1/farms/{fid}/alerts", f"/api/v1/farms/{fid}/openings",
                 f"/api/v1/farms/{fid}/openings/{o['id']}/applications", f"/api/v1/finance/summary?farm_id={fid}"):
        assert client.get(path, headers=hw).status_code in (403, 404), path
    assert client.get("/api/v1/farms", headers=hw).json() == []
    assert client.get("/api/v1/dashboard/worker", headers=hw).json()["farm"] is None


def test_accept_creates_membership_with_sheds_and_unlocks_dashboard(client, api):
    ho, f, s1, s2, o = _owner_with_opening(client, api)
    hw, w = _worker(api)
    app = client.post(f"/api/v1/jobs/{o['id']}/apply", headers=hw).json()
    apps = client.get(f"/api/v1/farms/{f['id']}/openings/{o['id']}/applications", headers=ho).json()
    assert [a["worker"]["full_name"] for a in apps] == ["Ravi Kumar"]
    owner_notes = client.get("/api/v1/notifications", headers=ho).json()
    assert any("New applicant" in n["title"] for n in owner_notes)

    r = client.post(f"/api/v1/applications/{app['id']}/accept", headers=ho)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "accepted" and r.json()["opening"]["positions_open"] == 1

    members = client.get(f"/api/v1/farms/{f['id']}/members", headers=ho).json()
    mine = [m for m in members if m["user_id"] == w["user"]["id"]][0]
    assert mine["role"] == "worker" and mine["shed_ids"] == [s1["id"]]
    d = client.get("/api/v1/dashboard/worker", headers=hw).json()
    assert d["farm"]["id"] == f["id"] and [s["name"] for s in d["sheds"]] == ["Shed 1"]
    assert client.get(f"/api/v1/farms/{f['id']}/sheds/{s2['id']}", headers=hw).status_code == 403
    assert any("You joined" in n["title"] for n in client.get("/api/v1/notifications", headers=hw).json())
    assert client.get("/api/v1/workers/me/applications", headers=hw).json()[0]["status"] == "accepted"


def test_duplicates_positions_and_filled_status(client, api):
    ho, f, s1, s2, o = _owner_with_opening(client, api)
    hw1, _ = _worker(api, "Worker One")
    hw2, _ = _worker(api, "Worker Two")
    hw3, _ = _worker(api, "Worker Three")
    a1 = client.post(f"/api/v1/jobs/{o['id']}/apply", headers=hw1).json()
    assert client.post(f"/api/v1/jobs/{o['id']}/apply", headers=hw1).status_code == 409  # twice
    a2 = client.post(f"/api/v1/jobs/{o['id']}/apply", headers=hw2).json()
    a3 = client.post(f"/api/v1/jobs/{o['id']}/apply", headers=hw3).json()

    assert client.post(f"/api/v1/applications/{a1['id']}/accept", headers=ho).status_code == 200
    # accepted worker can't apply to the same farm again
    o2 = client.post(f"/api/v1/farms/{f['id']}/openings", json={**OPENING, "title": "Night guard"}, headers=ho).json()
    assert client.post(f"/api/v1/jobs/{o2['id']}/apply", headers=hw1).status_code == 409
    r = client.post(f"/api/v1/applications/{a2['id']}/accept", headers=ho)
    assert r.json()["opening"]["positions_open"] == 0 and r.json()["opening"]["status"] == "filled"
    # filled: no more hires, no longer listed, can't reopen without adding positions
    assert client.post(f"/api/v1/applications/{a3['id']}/accept", headers=ho).status_code == 409
    assert o["id"] not in [j["id"] for j in client.get("/api/v1/jobs", headers=hw3).json()["items"]]
    assert client.patch(f"/api/v1/farms/{f['id']}/openings/{o['id']}", json={"status": "open"},
                        headers=ho).status_code == 400
    r = client.patch(f"/api/v1/farms/{f['id']}/openings/{o['id']}", json={"positions": 3}, headers=ho)
    assert r.json()["positions_open"] == 1 and r.json()["status"] == "open"
    assert client.patch(f"/api/v1/farms/{f['id']}/openings/{o['id']}", json={"positions": 1},
                        headers=ho).status_code == 400  # 2 already hired


def test_one_farm_per_worker_and_daily_limit(client, api, monkeypatch):
    ho, f, s1, s2, o = _owner_with_opening(client, api)
    ho2, _ = api.register(name="Other Owner")
    f2 = api.farm(ho2, name="Kaveri Farms")
    o2 = client.post(f"/api/v1/farms/{f2['id']}/openings", json=OPENING, headers=ho2).json()
    hw, _ = _worker(api)
    a1 = client.post(f"/api/v1/jobs/{o['id']}/apply", headers=hw).json()
    a2 = client.post(f"/api/v1/jobs/{o2['id']}/apply", headers=hw).json()
    assert client.post(f"/api/v1/applications/{a1['id']}/accept", headers=ho).status_code == 200
    assert client.post(f"/api/v1/applications/{a2['id']}/accept", headers=ho2).status_code == 409
    monkeypatch.setattr(settings, "JOB_ALLOW_MULTIPLE_FARMS", True)
    assert client.post(f"/api/v1/applications/{a2['id']}/accept", headers=ho2).status_code == 200

    monkeypatch.setattr(settings, "JOB_MAX_APPLICATIONS_PER_DAY", 1)
    hw2, _ = _worker(api, "Busy Worker")
    o3 = client.post(f"/api/v1/farms/{f2['id']}/openings", json={**OPENING, "title": "Cleaner"}, headers=ho2).json()
    o4 = client.post(f"/api/v1/farms/{f2['id']}/openings", json={**OPENING, "title": "Feeder"}, headers=ho2).json()
    assert client.post(f"/api/v1/jobs/{o3['id']}/apply", headers=hw2).status_code == 201
    assert client.post(f"/api/v1/jobs/{o4['id']}/apply", headers=hw2).status_code == 429


def test_only_own_farm_managers_can_hire(client, api):
    ho, f, s1, s2, o = _owner_with_opening(client, api)
    hx, _ = api.register(name="Stranger Owner")
    api.farm(hx, name="Stranger Farm")
    hw, _ = _worker(api)
    app = client.post(f"/api/v1/jobs/{o['id']}/apply", headers=hw).json()
    fid = f["id"]

    # another farm's owner
    assert client.post(f"/api/v1/farms/{fid}/openings", json=OPENING, headers=hx).status_code == 404
    assert client.get(f"/api/v1/farms/{fid}/openings/{o['id']}/applications", headers=hx).status_code == 404
    for d in ("shortlist", "accept", "reject"):
        assert client.post(f"/api/v1/applications/{app['id']}/{d}", headers=hx).status_code == 404
    # the applicant themselves, and a worker member of the farm
    assert client.post(f"/api/v1/applications/{app['id']}/accept", headers=hw).status_code == 404
    hm, m = _worker(api, "Farm Worker")
    client.post(f"/api/v1/farms/{fid}/members", json={"identifier": m["user"]["email"], "role": "worker"}, headers=ho)
    assert client.post(f"/api/v1/farms/{fid}/openings", json=OPENING, headers=hm).status_code == 403
    assert client.post(f"/api/v1/applications/{app['id']}/accept", headers=hm).status_code == 403
    # a manager may hire
    hmg, mg = api.register(roles=("buyer",), name="Manager")  # managers are made by the owner, not at sign-up
    client.post(f"/api/v1/farms/{fid}/members", json={"identifier": mg["user"]["email"], "role": "manager"}, headers=ho)
    assert client.post(f"/api/v1/applications/{app['id']}/shortlist", headers=hmg).status_code == 200
    # owners can't apply for jobs
    assert client.post(f"/api/v1/jobs/{o['id']}/apply", headers=hx).status_code == 403


def test_phone_hidden_until_shortlisted_and_invites(client, api):
    ho, f, s1, s2, o = _owner_with_opening(client, api)
    hw, w = _worker(api, phone="+919876543210")
    assert client.put("/api/v1/workers/me/profile", json={
        "district": "Siddipet", "village": "Gajwel", "experience_years": 4, "skills": ["feeding", "vaccination"],
        "farm_types": ["broiler"], "languages": ["Telugu", "Hindi"], "expected_pay": "14000", "is_available": True},
        headers=hw).status_code == 200

    found = client.get("/api/v1/workers/search?district=siddipet&skill=vaccination&farm_type=broiler", headers=ho).json()
    assert found["total"] == 1 and found["items"][0]["phone"] is None and found["items"][0]["email"] is None
    assert client.get("/api/v1/workers/search?skill=driver", headers=ho).json()["total"] == 0
    assert client.get("/api/v1/workers/search", headers=hw).status_code == 403  # workers can't browse workers

    app = client.post(f"/api/v1/jobs/{o['id']}/apply", headers=hw).json()
    url = f"/api/v1/farms/{f['id']}/openings/{o['id']}/applications"
    assert client.get(url, headers=ho).json()[0]["worker"]["phone"] is None
    client.post(f"/api/v1/applications/{app['id']}/shortlist", headers=ho)
    row = client.get(url, headers=ho).json()[0]
    assert row["worker"]["phone"] == "+919876543210" and row["worker"]["contact_visible"] is True
    # withdraw, then an invite brings them in directly
    assert client.post(f"/api/v1/applications/{app['id']}/withdraw", headers=hw).json()["status"] == "withdrawn"
    assert client.get(url, headers=ho).json()[0]["worker"]["phone"] is None
    r = client.post(f"/api/v1/farms/{f['id']}/openings/{o['id']}/invite",
                    json={"worker_user_id": w["user"]["id"], "message": "Please join us"}, headers=ho)
    assert r.status_code == 201
    assert client.post(f"/api/v1/farms/{f['id']}/openings/{o['id']}/invite", json={"worker_user_id": w["user"]["id"]},
                       headers=ho).status_code == 409
    invites = client.get("/api/v1/workers/me/invites", headers=hw).json()
    assert invites[0]["status"] == "sent" and invites[0]["job"]["farm_name"] == "Green Acres"
    r = client.post(f"/api/v1/invites/{invites[0]['id']}/accept", headers=hw)
    assert r.status_code == 200 and r.json()["farm_id"] == f["id"]
    assert client.get("/api/v1/dashboard/worker", headers=hw).json()["farm"]["id"] == f["id"]
    summary = client.get(f"/api/v1/farms/{f['id']}/hiring/summary", headers=ho).json()
    assert summary["open"] == 1 and summary["openings"][0]["positions_open"] == 1
