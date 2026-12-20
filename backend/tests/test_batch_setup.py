"""Create-batch improvements: suggested codes, breeds, preset companies and contract types."""
from datetime import date

from app.services.batch_setup import farm_code, normalize_breed


def _body(shed_id, **kw):
    return {"shed_id": shed_id, "code": kw.pop("code", "X-1"), "chicks_placed": 1000,
            "placement_date": date.today().isoformat(), **kw}


def test_farm_code_and_breed_helpers():
    assert farm_code("Sri Poultry Farm") == "SPF"
    assert farm_code("Greenfield") == "GRE"
    assert farm_code("The Sun and Moon Farms") == "SMF"
    assert farm_code("") == "BAT"
    assert normalize_breed("cobb500") == "Cobb 500"
    assert normalize_breed("  ross   308 ") == "Ross 308"
    assert normalize_breed("Kadaknath") == "Kadaknath"  # "Other" kept as typed
    assert normalize_breed("   ") is None


def test_next_code_increments_and_stays_unique(client, api):
    h, _ = api.register()
    f = api.farm(h, name="Sri Poultry Farm")
    base = f"/api/v1/farms/{f['id']}"
    yymm = date.today().strftime("%y%m")
    code = client.get(f"{base}/batches/next-code", headers=h).json()["code"]
    assert code == f"SPF-{yymm}-01"
    s1 = api.shed(h, f["id"], "Shed 1", 5000)
    assert client.post(f"{base}/batches", json=_body(s1["id"], code=code, contract_type="own"), headers=h).status_code == 201
    assert client.get(f"{base}/batches/next-code", headers=h).json()["code"] == f"SPF-{yymm}-02"
    # the same code (any case) is refused with a clear reason
    s2 = api.shed(h, f["id"], "Shed 2", 5000)
    r = client.post(f"{base}/batches", json=_body(s2["id"], code=code.lower(), contract_type="own"), headers=h)
    assert r.status_code == 409 and r.json()["code"] == "batch_code_taken"
    # another month starts again at 01
    assert client.get(f"{base}/batches/next-code?on=2025-01-15", headers=h).json()["code"] == "SPF-2501-01"


def test_company_options_show_presets_by_name(client, api):
    h, _ = api.register()
    f = api.farm(h)
    opts = client.get(f"/api/v1/farms/{f['id']}/company-options", headers=h).json()
    names = [o["name"] for o in opts]
    assert names[:4] == sorted(["Sneha Farms", "Srinivasa Hatcheries", "Suguna Poultry", "Venky's (Venkateshwara Hatcheries)"])
    assert all(o["preset"] and not o["linked"] for o in opts)
    # calling again does not duplicate presets
    assert len(client.get(f"/api/v1/farms/{f['id']}/company-options", headers=h).json()) == 4


def test_integration_batch_with_preset_and_other_company(client, api):
    h, _ = api.register()
    f = api.farm(h, farm_type="company_contract")
    base = f"/api/v1/farms/{f['id']}"
    suguna = next(o for o in client.get(f"{base}/company-options", headers=h).json() if o["name"] == "Suguna Poultry")
    s1 = api.shed(h, f["id"], "Shed 1", 5000)
    r = client.post(f"{base}/batches", json=_body(s1["id"], code="I-1", contract_type="integration", company_id=suguna["id"],
                                                  breed="cobb 500", growing_charge_per_kg="7.50",
                                                  company_supplies_chicks=True, lease_rent_amount="999"), headers=h)
    assert r.status_code == 201, r.text
    b = r.json()
    assert b["batch_type"] == "company" and b["contract_type"] == "integration"
    assert b["company_name"] == "Suguna Poultry" and b["breed"] == "Cobb 500"
    assert b["growing_charge_per_kg"] == "7.50" and b["lease_rent_amount"] is None  # rent only for leased
    linked = {o["name"]: o["linked"] for o in client.get(f"{base}/company-options", headers=h).json()}
    assert linked["Suguna Poultry"] is True
    # "Other": a typed company name is created once and linked
    s2 = api.shed(h, f["id"], "Shed 2", 5000)
    r = client.post(f"{base}/batches", json=_body(s2["id"], code="I-2", contract_type="integration",
                                                  company_name="  Balaji   Hatcheries "), headers=h)
    assert r.status_code == 201, r.text
    assert r.json()["company_name"] == "Balaji Hatcheries"
    opts = client.get(f"{base}/company-options", headers=h).json()
    assert [o["name"] for o in opts].count("Balaji Hatcheries") == 1


def test_contract_types_and_legacy_payload(client, api):
    h, _ = api.register()
    f = api.farm(h)
    base = f"/api/v1/farms/{f['id']}"
    s1, s2, s3, s4 = (api.shed(h, f["id"], f"Shed {i}", 5000) for i in range(1, 5))
    # leased keeps its rent and drops company terms
    r = client.post(f"{base}/batches", json=_body(s1["id"], code="L-1", contract_type="leased", lease_rent_amount="15000",
                                                  company_id=123, growing_charge_per_kg="5"), headers=h)
    assert r.status_code == 201, r.text
    b = r.json()
    assert (b["contract_type"], b["batch_type"], b["company_id"], b["lease_rent_amount"]) == ("leased", "independent", None, "15000.00")
    # old clients sending only batch_type still work
    r = client.post(f"{base}/batches", json=_body(s2["id"], code="O-1", batch_type="independent"), headers=h)
    assert r.status_code == 201 and r.json()["contract_type"] == "own"
    # integration without a company, or mismatched types, are rejected
    assert client.post(f"{base}/batches", json=_body(s3["id"], code="E-1", contract_type="integration"), headers=h).status_code == 422
    assert client.post(f"{base}/batches", json=_body(s3["id"], code="E-2", contract_type="own", batch_type="company"),
                       headers=h).status_code == 422
    assert client.post(f"{base}/batches", json=_body(s4["id"], code="E-3"), headers=h).status_code == 422
