"""All eight showcase cases through the real pipeline and database, with the model scripted."""
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import fake_model
import pytest
from app_stubs_loader import stubs_app
from fastapi.testclient import TestClient

from app import audit, auth, extract, ingest, seed, systems, worker
from app.agent import loop
from app.config import settings
from app.db import tx
from app.llm import gateway
from app.main import app

ROOT = Path(__file__).parents[2]


@pytest.fixture(scope="session")
def data(tmp_path_factory):
    out = tmp_path_factory.mktemp("cases")
    subprocess.run([sys.executable, str(ROOT / "data" / "generate.py"), "--out", str(out)], check=True)
    return out


@pytest.fixture
def api(db, monkeypatch):
    monkeypatch.setattr(gateway, "call_model", fake_model.call)
    monkeypatch.setattr(systems, "client", TestClient(stubs_app))
    monkeypatch.setattr(settings, "run_worker", False)
    with tx() as conn:
        auth.seed_users(conn)
    client = TestClient(app)

    def as_(who: str):
        token = client.post("/login", json={"email": f"{who}@demo", "password": "demo"}).json()["token"]
        return {"Authorization": f"Bearer {token}"}

    client.as_ = as_
    return client


def drain():
    while worker.run_one():
        pass


def run(api, data, case_id) -> dict:
    sid = seed.load(case_id, data)
    drain()
    return api.get(f"/submissions/{sid}", headers=api.as_("senior")).json() | {"id": str(sid)}


@pytest.mark.parametrize("case_id", seed.SHOWCASE)
def test_showcase_case(api, data, case_id):
    expected = json.loads((data / case_id / "expected.json").read_text())["expected"]
    case = run(api, data, case_id)
    s, flags = case["submission"], {f["code"] for f in case["flags"]}
    drafts = [m["type"] for m in case["outbox"]]
    if case_id == "pike_warehouses":
        assert s["state"] == "needs_review" and "duplicate_held_by_other" in flags and drafts == ["clearance_notice"]
        return
    if "band" in expected:
        assert s["appetite_band"] == expected["band"]
    if "tier" in expected:
        assert s["required_tier"] == expected["tier"]
    action = case["recommendation"]["action"]
    if expected.get("first_response") == "need_info":
        assert action == "need_info" and drafts == ["need_info"] and s["state"] == "prepared"
    else:
        assert action == expected.get("recommendation", action) and s["state"] == "awaiting_decision"
    if "undisclosed_claim" in expected.get("flags", []):
        assert "undisclosed_claim" in flags
    if "injection_attempt" in expected.get("flags", []):
        assert "injection_attempt" in flags and action != "quote"
    if "conflict_tiv" in expected.get("flags", []):
        assert any(f["field_path"] == "total_tiv" and f["status"] == "conflict" for f in case["fields"])


def test_need_info_reply_decision_handoff(api, data):
    case = run(api, data, "orrin")
    assistant, draft = api.as_("assistant"), case["outbox"][0]
    assert "claims history" in draft["body"]
    assert api.post(f"/outbox/{draft['id']}/approve", json={}, headers=assistant).status_code == 200
    files = [("files", (p.name, p.read_bytes())) for p in (data / "orrin" / "reply").iterdir()]
    assert api.post(f"/submissions/{case['id']}/reply", files=files, headers=assistant).status_code == 200
    drain()
    url = f"/submissions/{case['id']}"
    assert api.get(url, headers=assistant).json()["submission"]["state"] == "awaiting_decision"
    body = {"action": "quote", "reason": "Cold store is sprinklered; one small claim."}
    assert api.post(f"{url}/decision", json=body, headers=api.as_("uw")).status_code == 403  # above $10M
    assert api.post(f"{url}/decision", json=body | {"reason": " "}, headers=api.as_("senior")).status_code == 422
    assert api.post(f"{url}/decision", json=body, headers=api.as_("senior")).status_code == 200
    reply = next(m for m in api.get(url, headers=assistant).json()["outbox"] if not m["sent_at"])
    assert reply["type"] == "moving_to_quote"
    assert api.post(f"/outbox/{reply['id']}/approve", json={}, headers=api.as_("senior")).status_code == 403
    assert api.post(f"/outbox/{reply['id']}/approve", json={}, headers=assistant).status_code == 200
    drain()
    assert api.get(url, headers=assistant).json()["submission"]["state"] == "handed_off"
    trail = api.get(f"{url}/audit", headers=api.as_("compliance")).json()
    assert trail["first_broken_event"] is None
    events = [e["event"] for e in trail["events"]]
    for name in ["received", "fields_extracted", "rules_evaluated", "recommended", "decided", "sent", "handed_off"]:
        assert name in events
    pdf = api.get(f"{url}/audit.pdf", headers=api.as_("compliance"))
    assert pdf.content.startswith(b"%PDF")


def test_referral_moves_up_a_tier_and_records_override(api, data):
    case = run(api, data, "kessler")
    url = f"/submissions/{case['id']}"
    body = {"action": "refer", "reason": "Broker relationship under review"}
    assert api.post(f"{url}/decision", json=body, headers=api.as_("uw")).status_code == 200
    after = api.get(url, headers=api.as_("senior")).json()
    assert after["submission"]["required_tier"] == "senior_underwriter"
    assert after["decisions"][0]["overrode_recommendation"] is True
    assert api.post(f"{url}/decision", json=body, headers=api.as_("uw")).status_code == 403


def test_assistant_cannot_see_claims_or_decide(api, data):
    case = run(api, data, "tolland")
    seen = api.get(f"/submissions/{case['id']}", headers=api.as_("assistant")).json()
    assert not any(f["field_path"].startswith(("claims[", "history[")) for f in seen["fields"])
    body = {"action": "quote", "reason": "x"}
    assert api.post(f"/submissions/{case['id']}/decision", json=body, headers=api.as_("assistant")).status_code == 403
    assert api.get("/api/queue").status_code == 401


def test_invented_quote_is_rejected():
    text = "[page 1]\nTotal insured value: 6,200,000"
    good = extract.Item(field="total_tiv", value="6,200,000", quote="Total insured value: 6,200,000")
    assert extract.verify(good, text) is None
    assert extract.verify(good.model_copy(update={"quote": "value: 2,000,000"}), text) == "quote is not in the document"
    assert extract.verify(good.model_copy(update={"value": "2,000,000"}), text) == "quote does not contain the value"


def test_model_down_hands_the_case_to_a_person(api, data, monkeypatch):
    def down(*_a, **_k):
        raise gateway.ModelError("connection refused")

    monkeypatch.setattr(gateway, "call_model", down)
    case = run(api, data, "kessler")
    assert case["submission"]["state"] == "needs_review"
    assert "agent unavailable" in case["review_reason"]["reason"]


def test_agent_stops_at_step_limit(api, data, monkeypatch):
    def circles(prompt_id, inputs, schema):
        if prompt_id == "extract_v1":
            return fake_model.call(prompt_id, inputs, schema)
        return gateway.Result(schema(tool="send_email", reason="?"), "scripted", prompt_id, 0, 0, 0.0)

    monkeypatch.setattr(gateway, "call_model", circles)
    case = run(api, data, "kessler")
    assert case["submission"]["state"] == "needs_review" and "step limit" in case["review_reason"]["reason"]
    with tx() as conn:
        assert audit.verify_chain(conn) is None
        errors = conn.execute("select count(*) as n from tool_calls where error like 'no such tool%'").fetchone()["n"]
    assert errors == settings.max_steps and loop.wake


def test_due_time():
    zone = ZoneInfo(settings.timezone)
    assert ingest.due_at(datetime(2026, 12, 30, 10, tzinfo=zone)) == datetime(2026, 12, 30, 18, tzinfo=zone)
    assert ingest.due_at(datetime(2027, 1, 1, 16, tzinfo=zone)) == datetime(2027, 1, 4, 12, tzinfo=zone)
