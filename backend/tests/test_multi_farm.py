"""One owner, several farms at different places: each farm keeps its own location, sheds and batches."""
from datetime import date


def test_owner_with_two_farms_in_different_places(client, api):
    h, _ = api.register()
    a = api.farm(h, name="Shilpa Poultry Farms", village="Gajwel", district="Siddipet", state="Telangana",
                 address="Survey no. 12")
    b = api.farm(h, name="Shilpa Poultry Farms", district="Medak", state="Telangana")  # same name, other place is fine
    farms = client.get("/api/v1/farms", headers=h).json()
    assert {(f["id"], f["district"]) for f in farms} == {(a["id"], "Siddipet"), (b["id"], "Medak")}
    assert all(f["my_role"] == "owner" for f in farms)
    assert next(f for f in farms if f["id"] == a["id"])["address"] == "Survey no. 12"

    # sheds are per farm: the same shed name can exist on both farms
    sa = api.shed(h, a["id"], "Shed 1", 4500)
    sb = api.shed(h, b["id"], "Shed 1", 3000)
    assert [s["id"] for s in client.get(f"/api/v1/farms/{a['id']}/sheds", headers=h).json()] == [sa["id"]]
    assert [s["id"] for s in client.get(f"/api/v1/farms/{b['id']}/sheds", headers=h).json()] == [sb["id"]]

    # a shed of one farm cannot be used for a batch on the other
    r = client.post(f"/api/v1/farms/{b['id']}/batches", json={
        "shed_id": sa["id"], "code": "X-1", "contract_type": "own", "chicks_placed": 100,
        "placement_date": date.today().isoformat()}, headers=h)
    assert r.status_code == 404

    counts = {f["id"]: f["shed_count"] for f in client.get("/api/v1/farms", headers=h).json()}
    assert counts == {a["id"]: 1, b["id"]: 1}


def test_other_owner_cannot_see_my_farms(client, api):
    h1, _ = api.register()
    h2, _ = api.register()
    f = api.farm(h1, district="Siddipet")
    assert client.get("/api/v1/farms", headers=h2).json() == []
    assert client.get(f"/api/v1/farms/{f['id']}", headers=h2).status_code in (403, 404)
