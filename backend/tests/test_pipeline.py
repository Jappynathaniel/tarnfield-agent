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

from app import audit, auth, extract, ingest, mail, seed, systems, worker
from app.agent import loop, tools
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
    reply = [("files", ("reply.eml", (data / "orrin" / "reply.eml").read_bytes()))]
    assert api.post("/mail", files=reply, headers=assistant).status_code == 201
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
        if prompt_id == "extract_v2":
            return fake_model.call(prompt_id, inputs, schema)
        return gateway.Result(loop.Action(tool="send_email", reason="?"), "scripted", prompt_id, 0, 0, 0.0)

    monkeypatch.setattr(gateway, "call_model", circles)
    case = run(api, data, "kessler")
    assert case["submission"]["state"] == "needs_review"
    assert "repeated a failing step" in case["review_reason"]["reason"]
    with tx() as conn:
        assert audit.verify_chain(conn) is None
        errors = conn.execute("select count(*) as n from tool_calls where error like 'no such tool%'").fetchone()["n"]
    assert errors == 3 and settings.max_steps and loop.wake


def test_due_time():
    zone = ZoneInfo(settings.timezone)
    assert ingest.due_at(datetime(2026, 12, 30, 10, tzinfo=zone)) == datetime(2026, 12, 30, 18, tzinfo=zone)
    assert ingest.due_at(datetime(2027, 1, 1, 16, tzinfo=zone)) == datetime(2027, 1, 4, 12, tzinfo=zone)


ATTACHMENTS = {"orrin": 3, "pike_warehouses": 2, "delmar": 4, "benning": 5, "lakefront": 3, "tolland": 4,
               "kessler": 2, "ridgeway": 6}  # the counts in the client's inbox


@pytest.mark.parametrize("case_id,count", ATTACHMENTS.items())
def test_inbox_matches_the_brief_and_every_attachment_is_stored(api, data, case_id, count):
    sid = seed.load(case_id, data)
    with tx() as conn:
        names = [r["filename"] for r in conn.execute("select filename from documents where submission_id=%s", (sid,))]
    assert len(names) == count + 1 and "email.txt" in names


def test_same_email_twice_is_one_case(api, data):
    assert seed.load("kessler", data) == seed.load("kessler", data)


def test_same_business_from_another_broker_is_held(api, data):
    run(api, data, "kessler")
    raw = (data / "kessler" / "message.eml").read_bytes()
    raw = raw.replace(b"Orchard Risk <submissions@orchardrisk.example>", b"Other Brokers <new@otherbrokers.example>")
    sid = mail.receive(raw.replace(b"<kessler@broker.example>", b"<second@broker.example>"), "mailbox")
    drain()
    case = api.get(f"/submissions/{sid}", headers=api.as_("senior")).json()
    assert case["submission"]["state"] == "needs_review"
    assert [m["type"] for m in case["outbox"]] == ["clearance_notice"]


def test_stranger_cannot_reply_into_a_case(api, data):
    run(api, data, "orrin")
    raw = (data / "orrin" / "reply.eml").read_bytes().replace(b"@haldenbrokerage.example", b"@someoneelse.example")
    with pytest.raises(Exception, match="not from the broker"):
        mail.receive(raw, "mailbox")


def test_small_model_habits_are_tolerated():
    assert loop.Action(tool="lookup_policy_system {}").tool == "lookup_policy_system"
    item = extract.Item(field="insured.name", value="Orrin Inc.", quote="[page 1]From: x\n\nfor Orrin Inc.")
    assert extract.verify(item, "[page 1]\nFrom: x\n\nfor Orrin Inc.") is None


def test_a_total_is_never_read_as_one_location():
    item = extract.Item(field="locations[0].tiv", value="8,400,000", quote="Total insured value: 8,400,000")
    assert extract.tidy(item, []).field == "total_tiv"


def test_missing_information_leaves_only_asking_for_it():
    case = {"eval": {"band": "refer", "missing": ["claims_history"], "conflicts": []}, "fields": {}, "rules": {}}
    schema = loop._note_schema(case).model_json_schema()
    action = schema["properties"]["action"]
    assert action.get("enum", [action.get("const")]) == ["need_info"]


def test_a_wrong_amount_in_the_summary_is_refused():
    case = {"eval": {"total_tiv": "57000000"}, "fields": {"F1": {"field_path": "total_tiv", "value": 57000000.0}},
            "rules": {}}
    assert tools.unsupported_amounts("Total insured value is $57,000,000 ($57 million).", case) == []
    assert tools.unsupported_amounts("Total insured value is $570 million.", case) == ["$570 million"]


def test_name_from_the_model_loses_trailing_punctuation_and_listed_claims_cancel_none(monkeypatch):
    reply = extract.Extraction(items=[
        extract.Item(field="insured.name", value="Acme Inc.", quote="Insured: Acme Inc."),
        extract.Item(field="claims.none_declared", value="true", quote="claim $5,000"),
        extract.Item(field="claims[0].amount", value="5,000", quote="claim $5,000")])
    monkeypatch.setattr(extract.gateway, "call_model",
                        lambda *a: gateway.Result(reply, "scripted", "extract_v2", 0, 0, 0.0))
    found, _, _ = extract.extract_all([{"id": 1, "filename": "a.pdf", "kind": "other", "readable": True,
                                        "text_content": "[page 1]\nInsured: Acme Inc.\n2023: claim $5,000"}])
    assert [i["field"] for i in found] == ["insured.name", "claims[0].amount"]
    assert found[0]["value"] == "Acme Inc"
