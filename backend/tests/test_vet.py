"""Veterinarian workspace, stage 1: profile, credential review, farm connections and access."""
from datetime import date, timedelta

from app.api.v1.auth import grant_role
from app.models import FarmMember, User


def _admin(api, db):
    h, data = api.register(roles=["buyer"])
    grant_role(db, db.get(User, data["user"]["id"]), "admin")
    db.commit()
    return h


def _upload(client, h, user_id, name="cert.pdf"):
    r = client.post("/api/v1/documents", headers=h,
                    data={"entity_type": "user", "entity_id": str(user_id), "kind": "certificate"},
                    files={"file": (name, b"%PDF-1.4 test certificate", "application/pdf")})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _vet(client, api, name="Dr Rao", complete=True):
    h, data = api.register(roles=["veterinarian"], name=name)
    uid = data["user"]["id"]
    body = {"legal_name": name, "qualification": "B.V.Sc. & A.H.", "registration_number": "TS-1234",
            "registration_council": "Telangana State Veterinary Council", "district": "Yadadri",
            "state": "Telangana", "consultation_modes": ["video", "in_person"], "specializations": ["broiler"]}
    if complete:
        body["certificate_document_id"] = _upload(client, h, uid)
    r = client.put("/api/v1/vet/profile", json=body, headers=h)
    assert r.status_code == 200, r.text
    return h, uid


def _verify(client, api, db, vh, admin_h=None):
    assert client.post("/api/v1/vet/verification/submit", headers=vh).status_code == 200
    ah = admin_h or _admin(api, db)
    pid = client.get("/api/v1/admin/vets?status=pending", headers=ah).json()[0]["profile_id"]
    r = client.post(f"/api/v1/admin/vets/{pid}/decide", headers=ah,
                    json={"decision": "verified", "note": "Approved",
                          "evidence": "Checked TS-1234 on the council register on 21 Dec 2026"})
    assert r.status_code == 200, r.text
    return ah, pid


def test_profile_and_review_flow(client, api, db):
    vh, uid = _vet(client, api, complete=False)
    p = client.get("/api/v1/vet/profile", headers=vh).json()
    assert p["verification_status"] == "not_submitted" and not p["is_verified"]
    # cannot submit without the registration certificate
    r = client.post("/api/v1/vet/verification/submit", headers=vh)
    assert r.status_code == 400 and "certificate" in r.text
    # uploading the certificate does not verify anyone
    doc = _upload(client, vh, uid)
    body = {**{k: p[k] for k in ("legal_name", "qualification", "registration_number", "registration_council",
                                 "district", "state", "consultation_modes", "specializations")},
            "certificate_document_id": doc}
    assert client.put("/api/v1/vet/profile", json=body, headers=vh).json()["verification_status"] == "not_submitted"
    assert client.post("/api/v1/vet/verification/submit", headers=vh).json()["verification_status"] == "pending"
    # the vet cannot approve themselves
    assert client.get("/api/v1/admin/vets", headers=vh).status_code == 403
    ah = _admin(api, db)
    pid = client.get("/api/v1/admin/vets?status=pending", headers=ah).json()[0]["profile_id"]
    # verifying needs a written note of what was checked
    r = client.post(f"/api/v1/admin/vets/{pid}/decide", headers=ah, json={"decision": "verified", "note": "ok"})
    assert r.status_code == 422
    r = client.post(f"/api/v1/admin/vets/{pid}/decide", headers=ah,
                    json={"decision": "needs_info", "note": "Certificate photo is blurred"})
    assert r.json()["verification_status"] == "needs_info"
    assert client.post("/api/v1/vet/verification/submit", headers=vh).json()["verification_status"] == "pending"
    client.post(f"/api/v1/admin/vets/{pid}/decide", headers=ah,
                json={"decision": "verified", "note": "Approved", "evidence": "Council register entry TS-1234 matches"})
    me = client.get("/api/v1/vet/profile", headers=vh).json()
    assert me["is_verified"] and me["verification_status"] == "verified"
    hist = client.get("/api/v1/vet/verification/history", headers=vh).json()
    assert [e["to_status"] for e in hist][:2] == ["verified", "pending"]
    assert all("evidence" not in e for e in hist)  # reviewer notes stay with admins
    # changing the registration number sends the profile back to review
    body["registration_number"] = "TS-9999"
    assert client.put("/api/v1/vet/profile", json=body, headers=vh).json()["verification_status"] == "pending"
    # an admin can suspend a verified vet
    client.post(f"/api/v1/admin/vets/{pid}/decide", headers=ah,
                json={"decision": "verified", "note": "Re-checked", "evidence": "Council register entry TS-9999 matches"})
    r = client.post(f"/api/v1/admin/vets/{pid}/decide", headers=ah, json={"decision": "suspended", "note": "Complaint"})
    assert r.json()["verification_status"] == "suspended"


def test_expired_registration_reads_expired(client, api, db):
    vh, uid = _vet(client, api)
    _verify(client, api, db, vh)
    from app.models import VetProfile
    p = db.query(VetProfile).filter_by(user_id=uid).one()
    p.registration_valid_until = date.today() - timedelta(days=1)
    db.commit()
    assert client.get("/api/v1/vet/profile", headers=vh).json()["verification_status"] == "expired"


def test_private_documents_hidden_from_farm_owner(client, api, db):
    vh, uid = _vet(client, api)
    oh, f, s, b = api.setup_farm()
    doc = client.get("/api/v1/vet/profile", headers=vh).json()["certificate"]["id"]
    assert client.get(f"/api/v1/documents/{doc}/content", headers=oh).status_code == 403
    pub = client.get(f"/api/v1/vets/{uid}", headers=oh).json()
    assert "certificate" not in pub and "email" not in pub


def test_owner_invites_vet_and_access_follows_link(client, api, db):
    oh, f, s, b = api.setup_farm()
    vh, uid = _vet(client, api)
    # before connecting the vet cannot open the farm, even by guessing its id
    assert client.get(f"/api/v1/farms/{f['id']}", headers=vh).status_code == 404
    assert client.get(f"/api/v1/farms/{f['id']}/batches", headers=vh).status_code == 404
    r = client.post(f"/api/v1/farms/{f['id']}/vets/invite", headers=oh,
                    json={"vet_user_id": uid, "vet_type": "primary", "message": "Please look after our broilers"})
    assert r.status_code == 201, r.text
    link = r.json()
    # a second open invite is refused
    assert client.post(f"/api/v1/farms/{f['id']}/vets/invite", headers=oh, json={"vet_user_id": uid}).status_code == 409
    mine = client.get("/api/v1/vet/connections", headers=vh).json()
    assert mine[0]["status"] == "pending" and "owner_name" not in mine[0]["farm"]
    assert client.post(f"/api/v1/vet/connections/{link['id']}/accept", headers=vh).json()["status"] == "accepted"
    assert client.get(f"/api/v1/farms/{f['id']}", headers=vh).status_code == 200
    # vets never see money
    assert client.get(f"/api/v1/farms/{f['id']}/expenses", headers=vh).status_code == 403
    dash = client.get("/api/v1/dashboard/veterinarian", headers=vh).json()
    assert not dash["empty"] and dash["totals"]["farms"] == 1 and dash["totals"]["live_birds"] == 1000
    # owner revokes: access ends, the link stays as history
    assert client.post(f"/api/v1/farms/{f['id']}/vets/{link['id']}/revoke", headers=oh, json={}).status_code == 400
    r = client.post(f"/api/v1/farms/{f['id']}/vets/{link['id']}/revoke", headers=oh, json={"reason": "Contract ended"})
    assert r.json()["status"] == "revoked"
    assert client.get(f"/api/v1/farms/{f['id']}", headers=vh).status_code == 404
    assert client.get(f"/api/v1/farms/{f['id']}/vets", headers=oh).json()[0]["close_reason"] == "Contract ended"


def test_end_date_stops_access(client, api, db):
    oh, f, s, b = api.setup_farm()
    vh, uid = _vet(client, api)
    link = client.post(f"/api/v1/farms/{f['id']}/vets/invite", headers=oh, json={"vet_user_id": uid}).json()
    client.post(f"/api/v1/vet/connections/{link['id']}/accept", headers=vh)
    assert client.get("/api/v1/farms", headers=vh).json()  # listed while in force
    from app.models import VetFarmLink
    l = db.get(VetFarmLink, link["id"])
    l.starts_on, l.ends_on = date.today() - timedelta(days=10), date.today() - timedelta(days=1)
    db.commit()
    assert client.get(f"/api/v1/farms/{f['id']}", headers=vh).status_code == 404
    assert client.get("/api/v1/farms", headers=vh).json() == []
    assert client.get("/api/v1/dashboard/veterinarian", headers=vh).json()["empty"]


def test_vet_request_and_search_hides_private_data(client, api, db):
    oh, f, s, b = api.setup_farm()
    client.patch(f"/api/v1/farms/{f['id']}", headers=oh, json={"district": "Yadadri"})
    vh, uid = _vet(client, api)
    found = client.get("/api/v1/vet/farms/search?q=Green", headers=vh).json()
    assert found and set(found[0]) == {"id", "name", "district", "state", "poultry_type", "link_status"}
    # non-vets cannot search farms
    assert client.get("/api/v1/vet/farms/search?q=Green", headers=oh).status_code == 403
    r = client.post("/api/v1/vet/connections", headers=vh, json={"farm_id": f["id"], "message": "Nearby vet"})
    assert r.status_code == 201
    lid = r.json()["id"]
    assert client.get(f"/api/v1/farms/{f['id']}", headers=vh).status_code == 404  # still needs the owner's yes
    # another farm's owner cannot answer it
    oh2, f2, _, _ = api.setup_farm()
    assert client.post(f"/api/v1/farms/{f2['id']}/vets/{lid}/accept", headers=oh2, json={}).status_code == 404
    assert client.post(f"/api/v1/farms/{f['id']}/vets/{lid}/accept", headers=oh2, json={}).status_code == 404
    r = client.post(f"/api/v1/farms/{f['id']}/vets/{lid}/accept", headers=oh, json={"vet_type": "consulting"})
    assert r.json()["status"] == "accepted"
    assert r.json()["vet"]["email"]  # contact details once connected
    assert client.get(f"/api/v1/farms/{f['id']}", headers=vh).status_code == 200


def test_one_primary_vet_per_farm(client, api, db):
    oh, f, s, b = api.setup_farm()
    v1h, v1 = _vet(client, api, "Dr One")
    v2h, v2 = _vet(client, api, "Dr Two")
    l1 = client.post(f"/api/v1/farms/{f['id']}/vets/invite", headers=oh, json={"vet_user_id": v1, "vet_type": "primary"}).json()
    l2 = client.post(f"/api/v1/farms/{f['id']}/vets/invite", headers=oh, json={"vet_user_id": v2, "vet_type": "primary"}).json()
    assert client.post(f"/api/v1/vet/connections/{l1['id']}/accept", headers=v1h).status_code == 200
    assert client.post(f"/api/v1/vet/connections/{l2['id']}/accept", headers=v2h).status_code == 409
    # the same vet can serve several farms with one account
    oh2, f2, _, _ = api.setup_farm()
    l3 = client.post(f"/api/v1/farms/{f2['id']}/vets/invite", headers=oh2, json={"vet_user_id": v1, "vet_type": "primary"}).json()
    assert client.post(f"/api/v1/vet/connections/{l3['id']}/accept", headers=v1h).status_code == 200
    assert client.get("/api/v1/dashboard/veterinarian", headers=v1h).json()["totals"]["farms"] == 2


def test_clinical_records_need_verification_and_scope(client, api, db):
    oh, f, s, b = api.setup_farm()
    vh, uid = _vet(client, api)
    link = client.post(f"/api/v1/farms/{f['id']}/vets/invite", headers=oh,
                       json={"vet_user_id": uid, "scopes": ["flock_data"]}).json()
    client.post(f"/api/v1/vet/connections/{link['id']}/accept", headers=vh)
    body = {"shed_id": s["id"], "batch_id": b["id"], "findings": "Respiratory signs in 3 birds"}
    r = client.post(f"/api/v1/farms/{f['id']}/veterinary", json=body, headers=vh)
    assert r.status_code == 403 and "verified" in r.text  # not verified yet
    _verify(client, api, db, vh)
    r = client.post(f"/api/v1/farms/{f['id']}/veterinary", json=body, headers=vh)
    assert r.status_code == 403 and "clinical" in r.text  # farm allowed flock data only
    client.post(f"/api/v1/farms/{f['id']}/vets/{link['id']}/update", headers=oh,
                json={"scopes": ["flock_data", "clinical_records"]})
    assert client.post(f"/api/v1/farms/{f['id']}/veterinary", json=body, headers=vh).status_code == 201


def test_generic_verification_refuses_vet_type(client, api):
    vh, _ = api.register(roles=["veterinarian"])
    r = client.post("/api/v1/verifications", headers=vh, json={"verification_type": "veterinarian"})
    assert r.status_code == 400
