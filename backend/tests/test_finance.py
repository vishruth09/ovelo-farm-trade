from datetime import date
from decimal import Decimal

import pytest

from app.services.profit import SettlementInputs, compute_company_settlement, compute_profit, money


def test_independent_profit_calculation():
    r = compute_profit(revenue=Decimal("250000"), costs=Decimal("190000"), birds_placed=2000, birds_sold=1900,
                       kg_sold=Decimal("4180"))
    assert r.profit == Decimal("60000.00")
    assert r.cost_per_bird == Decimal("100.00")        # 190000 / 1900
    assert r.cost_per_kg == Decimal("45.45")            # 190000 / 4180
    assert r.revenue_per_bird == Decimal("131.58")
    assert r.profit_per_bird == Decimal("31.58")
    assert r.profit_per_kg == Decimal("14.35")
    assert r.cost_per_bird_placed == Decimal("95.00")
    assert r.margin_pct == Decimal("24.00")


def test_loss_and_division_by_zero():
    r = compute_profit(Decimal("0"), Decimal("1500.50"), 100, 0, Decimal("0"))
    assert r.profit == Decimal("-1500.50")
    assert r.cost_per_bird is None and r.cost_per_kg is None and r.margin_pct is None


def test_company_settlement_per_kg_with_incentive_and_deduction():
    r = compute_company_settlement(SettlementInputs(
        payment_model="per_kg", rate=Decimal("6.50"), birds_placed=10000, birds_delivered=9400,
        weight_delivered_kg=Decimal("20000"), mortality_count=600, feed_consumed_kg=Decimal("32000"),
        target_fcr=Decimal("1.700"), fcr_incentive_per_kg_per_point=Decimal("0.02"),
        allowed_mortality_pct=Decimal("5"), mortality_deduction_per_bird=Decimal("40"),
        extra_incentives=Decimal("1000"), extra_deductions=Decimal("250")))
    assert r.growing_payment == Decimal("130000.00")     # 20000 * 6.50
    assert r.fcr == Decimal("1.600")                     # 32000 / 20000
    assert r.fcr_incentive == Decimal("4000.00")         # 10 points (0.01 each) * 0.02 * 20000
    assert r.incentives == Decimal("5000.00")
    assert r.excess_mortality_birds == 100               # 600 - 5% of 10000
    assert r.mortality_deduction == Decimal("4000.00")
    assert r.deductions == Decimal("4250.00")
    assert r.net_settlement == Decimal("130750.00")
    assert r.net_settlement == r.growing_payment + r.incentives - r.deductions


def test_company_settlement_models():
    base = dict(rate=Decimal("12"), birds_placed=1000, birds_delivered=950, weight_delivered_kg=Decimal("2000"),
                mortality_count=50)
    assert compute_company_settlement(SettlementInputs(payment_model="per_bird", **base)).net_settlement == Decimal(
        "11400.00")
    assert compute_company_settlement(SettlementInputs(payment_model="fixed", **base)).net_settlement == Decimal(
        "12.00")
    # FCR worse than target -> no incentive; no deduction when rules absent
    r = compute_company_settlement(SettlementInputs(payment_model="per_kg", feed_consumed_kg=Decimal("4000"),
                                                    target_fcr=Decimal("1.6"),
                                                    fcr_incentive_per_kg_per_point=Decimal("0.05"), **base))
    assert r.fcr_incentive == 0 and r.deductions == 0
    with pytest.raises(ValueError):
        compute_company_settlement(SettlementInputs(payment_model="barter", **base))


def test_money_rounding():
    assert money("10.005") == Decimal("10.01") and money(None) == Decimal("0.00")


def test_expense_revenue_api_and_batch_profit(client, api):
    h, f, s, b = api.setup_farm(age=35, expected_final_weight_kg="2.2", expected_sale_price_per_kg="110")
    base = f"/api/v1/farms/{f['id']}"
    for cat, amt in (("chicks", "40000"), ("feed", "120000"), ("labor", "15000")):
        assert client.post(f"{base}/expenses", json={"category": cat, "amount": amt, "batch_id": b["id"]},
                           headers=h).status_code == 201
    assert client.post(f"{base}/expenses", json={"category": "feed", "amount": "-5"}, headers=h).status_code == 422
    fin = client.get(f"{base}/batches/{b['id']}/financials", headers=h).json()
    assert fin["actual"]["costs"] == "175000.00" and fin["actual"]["revenue"] == "0.00"
    assert fin["estimated"]["data_category"] == "estimated" and fin["estimated"]["available"] is True
    r = client.post(f"{base}/revenues", json={"category": "bird_sale", "batch_id": b["id"], "birds_sold": 950,
                                              "weight_kg": "2090", "unit_price": "105", "price_basis": "per_kg"},
                    headers=h)
    assert r.status_code == 201 and r.json()["amount"] == "219450.00"
    fin = client.get(f"{base}/batches/{b['id']}/financials", headers=h).json()["actual"]
    assert fin["profit"] == "44450.00" and fin["birds_sold"] == 950 and fin["cost_per_kg"] == "83.73"
    # revenue recorded the birds leaving the batch
    assert client.get(f"{base}/batches/{b['id']}", headers=h).json()["stats"]["birds_sold"] == 950
    summ = client.get("/api/v1/finance/summary", headers=h).json()
    assert summ["profit"] == "44450.00" and list(summ["by_category"])[0] == "feed"
    prof = client.get("/api/v1/finance/profitability?granularity=month", headers=h).json()["rows"]
    assert prof[-1]["profit"] == "44450.00"
    sc = client.post(f"{base}/batches/{b['id']}/scenario", json={"final_weight_kg": "2.4", "sale_price_per_kg": "100",
                                                                 "additional_mortality_pct": "1"}, headers=h).json()
    assert sc["data_category"] == "scenario"


def test_company_settlement_api_flow(client, api):
    h, _ = api.register()
    f = api.farm(h, farm_type="company_contract")
    s = api.shed(h, f["id"], capacity=20000)
    base = f"/api/v1/farms/{f['id']}"
    c = client.post(f"{base}/companies", json={"name": "Integrator Co"}, headers=h).json()
    k = client.post(f"{base}/contracts", json={"company_id": c["id"], "payment_model": "per_kg", "rate": "6.50",
                                               "allowed_mortality_pct": "5", "mortality_deduction_per_bird": "40"},
                    headers=h).json()
    b = client.post(f"{base}/batches", json={"shed_id": s["id"], "code": "C1", "batch_type": "company",
                                             "company_id": c["id"], "contract_id": k["id"], "chicks_placed": 10000,
                                             "placement_date": "2026-11-01"}, headers=h).json()
    client.post(f"{base}/mortality", json={"shed_id": s["id"], "count": 600, "record_date": "2026-11-20"}, headers=h)
    body = {"birds_delivered": 9400, "weight_delivered_kg": "20000"}
    prev = client.post(f"{base}/batches/{b['id']}/settlement/preview", json=body, headers=h).json()
    assert prev["net_settlement"] == "126000.00"  # 130000 - 100 excess birds * 40
    st = client.put(f"{base}/batches/{b['id']}/settlement", json=body, headers=h).json()
    assert st["status"] == "draft"
    client.post(f"{base}/batches/{b['id']}/settlement/status", json={"status": "confirmed"}, headers=h)
    assert client.post(f"{base}/batches/{b['id']}/settlement/status", json={"status": "paid"},
                       headers=h).status_code == 400  # reference required
    r = client.post(f"{base}/batches/{b['id']}/settlement/status", json={"status": "paid",
                                                                          "payment_reference": "NEFT-123"}, headers=h)
    assert r.json()["status"] == "paid"
    assert client.put(f"{base}/batches/{b['id']}/settlement", json=body, headers=h).status_code == 409
    revs = client.get(f"{base}/revenues", headers=h).json()
    assert len(revs) == 1 and revs[0]["amount"] == "126000.00" and revs[0]["category"] == "company_settlement"
