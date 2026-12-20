from datetime import date, datetime, timedelta, timezone

from app.ai.providers import AIResult, set_provider
from app.ai.voice import parse_transcript


# ------------------------------------------------------------------ voice: structured output validation

def test_voice_parse_english_mortality():
    p = parse_transcript("Today 14 birds died in shed two", {1: "Shed 1", 2: "Shed 2"}, today=date(2026, 12, 12))
    d = p.as_dict()
    assert d["intent"] == "mortality" and d["fields"]["count"] == 14 and d["fields"]["shed_id"] == 2
    assert d["fields"]["record_date"] == "2026-12-12"
    assert d["requires_confirmation"] is True and d["data_category"] == "ai_interpretation"


def test_voice_parse_number_words_and_yesterday():
    p = parse_transcript("yesterday twenty birds died in shed 1", {1: "Shed 1"}, today=date(2026, 12, 12))
    assert p.fields["count"] == 20 and p.fields["record_date"] == "2026-12-11"


def test_voice_parse_uncertain_is_flagged():
    p = parse_transcript("hello there", {1: "Shed 1"})
    assert p.intent is None and p.as_dict()["overall_confidence"] == 0.0 and p.warnings
    p = parse_transcript("10 birds died", {1: "Shed 1", 2: "Shed 2"})
    assert "shed_id" in p.missing and p.overall_confidence < 0.6


def test_voice_interpret_then_confirm_saves_once(client, api):
    h, f, s, b = api.setup_farm()
    r = client.post("/api/v1/ai/voice/interpret", json={"farm_id": f["id"], "transcript": "Today 7 birds died"},
                    headers=h).json()
    assert r["intent"] == "mortality" and r["requires_confirmation"]
    # nothing saved before confirmation
    assert client.get(f"/api/v1/farms/{f['id']}/batches/{b['id']}", headers=h).json()["stats"]["mortality_total"] == 0
    body = {"farm_id": f["id"], "event_id": r["event_id"], "kind": "mortality",
            "payload": {**r["fields"], "shed_id": s["id"]}}
    assert client.post("/api/v1/ai/voice/confirm", json=body, headers=h).status_code == 201
    assert client.post("/api/v1/ai/voice/confirm", json=body, headers=h).status_code == 409
    assert client.get(f"/api/v1/farms/{f['id']}/batches/{b['id']}", headers=h).json()["stats"]["mortality_total"] == 7
    recs = client.get(f"/api/v1/farms/{f['id']}/mortality", headers=h).json()
    recs = recs["items"] if isinstance(recs, dict) else recs
    assert recs[0]["source"] == "voice"


# ------------------------------------------------------------------ assistant: data availability & permissions

def test_assistant_reports_unavailable_without_data(client, api):
    h, _ = api.register()
    f = api.farm(h)
    r = client.post("/api/v1/ai/assistant", json={"farm_id": f["id"], "question": "What are my biggest expenses?"},
                    headers=h).json()
    assert r["answer"] == "Data unavailable." and r["data_available"] is False


def test_assistant_answers_from_sql(client, api):
    h, f, s, b = api.setup_farm()
    client.post(f"/api/v1/farms/{f['id']}/mortality", json={"shed_id": s["id"], "count": 6}, headers=h)
    r = client.post("/api/v1/ai/assistant", json={"farm_id": f["id"], "question": "How many birds are active?"},
                    headers=h).json()
    assert r["data_available"] and "994" in r["answer"] and r["data_category"] == "observed"


def test_assistant_respects_farm_and_finance_permissions(client, api):
    h, f, s, b = api.setup_farm()
    client.post(f"/api/v1/farms/{f['id']}/expenses", json={"category": "feed", "amount": "1000"}, headers=h)
    wh, wdata = api.register(roles=["buyer"])
    # not a member -> cannot query the farm at all
    assert client.post("/api/v1/ai/assistant", json={"farm_id": f["id"], "question": "How is my farm today?"},
                       headers=wh).status_code == 404
    client.post(f"/api/v1/farms/{f['id']}/members", json={"identifier": wdata["user"]["email"], "role": "worker"},
                headers=h)
    r = client.post("/api/v1/ai/assistant", json={"farm_id": f["id"], "question": "What are my biggest expenses?"},
                    headers=wh).json()
    assert "permission" in r["answer"] and "1000" not in r["answer"]


class _FakeProvider:
    name, model = "fake", "fake-1"

    def __init__(self, text):
        self.text = text

    def complete(self, system, prompt, max_tokens=1024):
        return AIResult(text=self.text, provider="fake", model="fake-1", latency_ms=1)


def test_llm_rephrase_with_invented_numbers_is_discarded(client, api):
    h, f, s, b = api.setup_farm()
    q = {"farm_id": f["id"], "question": "How many birds are active?"}
    try:
        set_provider(_FakeProvider("You have about 5000 healthy birds."))
        r = client.post("/api/v1/ai/assistant", json=q, headers=h).json()
        assert "5000" not in r["answer"] and r["source"] == "deterministic"
        set_provider(_FakeProvider("Your farm has 1000 live birds right now."))
        r = client.post("/api/v1/ai/assistant", json=q, headers=h).json()
        assert r["source"] == "fake" and r["data_category"] == "ai_interpretation"
    finally:
        set_provider(None)


# ------------------------------------------------------------------ IoT

def _sensor(client, h, f, s):
    r = client.post(f"/api/v1/farms/{f['id']}/sensors", json={"name": "Shed 1 climate", "sensor_type": "temp_humidity",
                                                             "shed_id": s["id"]}, headers=h)
    assert r.status_code == 201, r.text
    return r.json()


def test_sensor_registration_and_ingest(client, api):
    h, f, s, b = api.setup_farm()
    assert client.get(f"/api/v1/farms/{f['id']}/sensors", headers=h).json() == []
    sensor = _sensor(client, h, f, s)
    key = sensor["device_key"]
    assert sensor["connectivity"] == "never_connected"
    ts = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
    body = {"readings": [{"metric": "temperature_c", "value": "29.5", "measured_at": ts},
                         {"metric": "humidity_pct", "value": "140", "measured_at": ts}], "battery_pct": "80"}
    assert client.post("/api/v1/iot/ingest", json=body, headers={"X-Device-Key": "wrong"}).status_code == 401
    r = client.post("/api/v1/iot/ingest", json=body, headers={"X-Device-Key": key}).json()
    assert r["accepted"] == 1 and r["rejected"][0]["reason"] == "implausible value"
    r = client.post("/api/v1/iot/ingest", json=body, headers={"X-Device-Key": key}).json()
    assert r["accepted"] == 0 and r["duplicates"] == 1
    lst = client.get(f"/api/v1/farms/{f['id']}/sensors", headers=h).json()[0]
    assert lst["connectivity"] == "online" and lst["last_reading"]["temperature_c"] == "29.5"
    env = client.get(f"/api/v1/farms/{f['id']}/environment", headers=h).json()
    env = env["items"] if isinstance(env, dict) else env
    assert len(env) == 1 and env[0]["source"] == "sensor"
    # rotated key invalidates the old one
    client.post(f"/api/v1/farms/{f['id']}/sensors/{sensor['id']}/rotate-key", headers=h)
    assert client.post("/api/v1/iot/ingest", json=body, headers={"X-Device-Key": key}).status_code == 401


def test_sensor_offline_alert(client, api, db):
    from app.models import Sensor
    from app.services.alerts import evaluate_all
    h, f, s, b = api.setup_farm()
    sensor = _sensor(client, h, f, s)
    ts = datetime.now(timezone.utc).isoformat()
    client.post("/api/v1/iot/ingest", json={"readings": [{"metric": "temperature_c", "value": "30", "measured_at": ts}]},
                headers={"X-Device-Key": sensor["device_key"]})
    row = db.get(Sensor, sensor["id"])
    row.last_seen_at = datetime.now(timezone.utc) - timedelta(hours=3)
    db.commit()
    evaluate_all(db)
    db.commit()
    alerts = [a for a in client.get("/api/v1/alerts", headers=h).json() if a["category"] == "sensor"]
    assert len(alerts) == 1
    client.post("/api/v1/iot/ingest", json={"readings": [{"metric": "temperature_c", "value": "30",
                                                          "measured_at": datetime.now(timezone.utc).isoformat()}]},
                headers={"X-Device-Key": sensor["device_key"]})
    assert not [a for a in client.get("/api/v1/alerts", headers=h).json() if a["category"] == "sensor"]
