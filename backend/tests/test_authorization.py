"""RBAC + farm-level + shed-level authorization is enforced server-side."""


def _member(client, api, owner_h, farm_id, role, **kw):
    h, data = api.register(roles=["buyer"] if role != "veterinarian" else ["veterinarian"])
    r = client.post(f"/api/v1/farms/{farm_id}/members", json={"identifier": data["user"]["email"], "role": role, **kw},
                    headers=owner_h)
    assert r.status_code == 201, r.text
    return h, r.json()


def test_buyer_cannot_create_farm(client, api):
    h, _ = api.register(roles=["buyer"])
    assert client.post("/api/v1/farms", json={"name": "X farm", "poultry_type": "broiler",
                                              "farm_type": "independent"}, headers=h).status_code == 403


def test_non_member_cannot_see_farm(client, api):
    h, f, s, b = api.setup_farm()
    other, _ = api.register()
    assert client.get(f"/api/v1/farms/{f['id']}", headers=other).status_code == 404
    assert client.get(f"/api/v1/farms/{f['id']}/batches", headers=other).status_code == 404
    assert client.post(f"/api/v1/farms/{f['id']}/mortality", json={"shed_id": s["id"], "count": 1},
                       headers=other).status_code == 404


def test_worker_permissions(client, api):
    h, f, s, b = api.setup_farm()
    wh, _ = _member(client, api, h, f["id"], "worker")
    # can record operations
    assert client.post(f"/api/v1/farms/{f['id']}/mortality", json={"shed_id": s["id"], "count": 2},
                       headers=wh).status_code == 201
    # cannot manage sheds or see finance
    assert client.post(f"/api/v1/farms/{f['id']}/sheds", json={"name": "S2", "capacity_birds": 10},
                       headers=wh).status_code == 403
    assert client.get(f"/api/v1/farms/{f['id']}/expenses", headers=wh).status_code == 403
    assert client.get(f"/api/v1/farms/{f['id']}/batches/{b['id']}/financials", headers=wh).status_code == 403
    assert client.get("/api/v1/dashboard", headers=wh).status_code == 403  # workers use /dashboard/worker


def test_shed_level_restriction(client, api):
    h, f, s, b = api.setup_farm()
    s2 = api.shed(h, f["id"], "Shed 2")
    wh, _ = _member(client, api, h, f["id"], "worker", shed_ids=[s["id"]])
    sheds = client.get(f"/api/v1/farms/{f['id']}/sheds", headers=wh).json()
    assert [x["id"] for x in sheds] == [s["id"]]
    assert client.post(f"/api/v1/farms/{f['id']}/water", json={"shed_id": s2["id"]}, headers=wh).status_code == 403


def test_manager_finance_flag(client, api):
    h, f, s, b = api.setup_farm()
    mh, m = _member(client, api, h, f["id"], "manager")
    assert client.get(f"/api/v1/farms/{f['id']}/expenses", headers=mh).status_code == 403
    client.patch(f"/api/v1/farms/{f['id']}/members/{m['id']}", json={"can_view_finance": True}, headers=h)
    assert client.get(f"/api/v1/farms/{f['id']}/expenses", headers=mh).status_code == 200
    # manager cannot add another manager (owner only)
    other, od = api.register()
    assert client.post(f"/api/v1/farms/{f['id']}/members", json={"identifier": od["user"]["email"], "role": "manager"},
                       headers=mh).status_code == 403


def test_only_veterinarian_writes_vet_records(client, api, db):
    h, f, s, b = api.setup_farm()
    body = {"shed_id": s["id"], "batch_id": b["id"], "findings": "Respiratory signs in 3 birds"}
    assert client.post(f"/api/v1/farms/{f['id']}/veterinary", json=body, headers=h).status_code == 403
    vh, _ = _member(client, api, h, f["id"], "veterinarian")
    # a vet whose credentials Ovelo has not verified cannot write professional records
    assert client.post(f"/api/v1/farms/{f['id']}/veterinary", json=body, headers=vh).status_code == 403
    from app.models import User, VetProfile
    me = client.get("/api/v1/auth/me", headers=vh).json()
    db.add(VetProfile(user_id=me["id"], verification_status="verified"))
    db.commit()
    r = client.post(f"/api/v1/farms/{f['id']}/veterinary", json=body, headers=vh)
    assert r.status_code == 201 and r.json()["record_kind"] == "professional"
    # vet cannot see finance
    assert client.get(f"/api/v1/farms/{f['id']}/expenses", headers=vh).status_code == 403


def test_admin_endpoints_require_admin(client, api):
    h, _ = api.register()
    assert client.get("/api/v1/admin/overview", headers=h).status_code == 403
    assert client.get("/api/v1/admin/audit-logs", headers=h).status_code == 403
