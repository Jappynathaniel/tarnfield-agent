from fastapi.testclient import TestClient

from app import app

client = TestClient(app)


def test_tolland_undisclosed_claim_found():
    r = client.get("/policies", params={"q": "Tolland"})
    assert r.status_code == 200
    assert r.json()[0]["claims"][0]["amount"] == 310000


def test_property_is_always_unconfirmed():
    rows = client.get("/property", params={"insured": "Kessler Machine Shop LLC"}).json()
    assert rows and all(r["status"] == "unconfirmed" for r in rows)


def test_record_creation_is_idempotent():
    body = {"submission_ref": "TCI-1", "insured": "X", "total_tiv": 1, "decision": "quote", "reason": "ok"}
    a = client.post("/records", params={"idempotency_key": "k1"}, json=body).json()
    b = client.post("/records", params={"idempotency_key": "k1"}, json=body).json()
    assert a["record_id"] == b["record_id"] and b["duplicate"] is True
