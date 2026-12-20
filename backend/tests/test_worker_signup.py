"""A worker can sign up on their own, but sees no farm data until a farm owner adds them."""


def test_worker_signup_then_owner_adds_them(client, api):
    hw, w = api.register(roles=("worker",))
    assert w["user"]["roles"] == ["worker"]
    assert client.get("/api/v1/farms", headers=hw).json() == []
    # a worker cannot create farms
    r = client.post("/api/v1/farms", json={"name": "Mine", "poultry_type": "broiler", "farm_type": "independent"}, headers=hw)
    assert r.status_code == 403

    ho, _ = api.register()
    f = api.farm(ho)
    assert client.get(f"/api/v1/farms/{f['id']}", headers=hw).status_code in (403, 404)

    r = client.post(f"/api/v1/farms/{f['id']}/members", json={"identifier": w["user"]["email"], "role": "worker"}, headers=ho)
    assert r.status_code == 201, r.text
    farms = client.get("/api/v1/farms", headers=hw).json()
    assert [(x["id"], x["my_role"], x["can_view_finance"]) for x in farms] == [(f["id"], "worker", False)]


def test_signup_still_rejects_staff_only_roles(client):
    for role in ("admin", "farm_manager"):
        r = client.post("/api/v1/auth/register", json={"full_name": "X Y", "email": f"{role}@example.com", "password": "secret123", "roles": [role]})
        assert r.status_code == 422
