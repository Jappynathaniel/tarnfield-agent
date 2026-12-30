"""The agent's tools. There is deliberately no tool that decides, sends, or edits rules."""
from __future__ import annotations

import json
import re

import yaml
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ValidationError

from app import audit, normalise, rules, systems
from app.db import tx
from app.state import transition

AGENT = "operations-agent"


class Reason(BaseModel):
    text: str
    evidence: list[str] = []
    rules: list[str] = []


class CaseNote(BaseModel):
    action: str
    summary: str
    reasons: list[Reason]


class ToolError(Exception):
    """Returned to the agent as text so it can correct itself."""


def load_case(conn, sid) -> dict:
    s = conn.execute("select * from submissions where id=%s", (sid,)).fetchone()
    rows = conn.execute(
        """select e.*, d.filename from extracted_fields e left join documents d on d.id=e.source_document_id
           where e.submission_id=%s order by e.field_path, e.origin, d.filename""", (sid,)).fetchall()
    docs = conn.execute("select kind, filename, readable, ocr_used from documents where submission_id=%s",
                        (sid,)).fetchall()
    ev = rules.evaluate(rows, docs, s["received_at"].date())
    flags = [r["payload"] for r in conn.execute(
        "select payload from audit_events where submission_id=%s and event='flag_raised' order by id", (sid,))]
    fields = {f"F{n}": r for n, r in enumerate(rows, 1)}
    rule_ids = {f"R{n}": r for n, r in enumerate(ev["results"], 1)}
    return {"submission": s, "fields": fields, "rules": rule_ids, "eval": ev, "documents": docs, "flags": flags}


def raise_flag(conn, sid, code: str, detail: str) -> None:
    seen = conn.execute(
        "select 1 from audit_events where submission_id=%s and event='flag_raised' and payload->>'code'=%s",
        (sid, code)).fetchone()
    if not seen:
        audit.write_event(conn, sid, "agent", AGENT, "flag_raised", {"code": code, "detail": detail})


def run_rules(conn, sid) -> dict:
    case = load_case(conn, sid)
    ev, v = case["eval"], rules.versions()
    conn.execute("delete from rule_results where submission_id=%s", (sid,))
    for r in ev["results"]:
        conn.execute(
            """insert into rule_results (submission_id, rule_set, rule_version, rule_id, passed, band, detail)
               values (%s,%s,%s,%s,%s,%s,%s)""",
            (sid, r["rule_set"], v.get(r["rule_set"], "-"), r["rule_id"], r["passed"], r["band"], Jsonb(r["detail"])))
    conn.execute(
        """update submissions set appetite_band=%s, total_tiv=%s, required_tier=%s,
           insured_name=%s, policy_start_date=%s where id=%s""",
        (ev["band"], ev["total_tiv"], ev["tier"], ev["facts"]["values"].get("insured.name"),
         ev["facts"]["values"].get("policy.start_date"), sid))
    audit.write_event(conn, sid, "system", "rules-engine", "rules_evaluated",
                      {"band": ev["band"], "tier": ev["tier"], "total_tiv": ev["total_tiv"], "missing": ev["missing"],
                       "conflicts": ev["conflicts"], "results": ev["results"]}, versions=v)
    return ev


def lookup_policy_system(sid, args: dict) -> dict:
    with tx() as conn:
        name = load_case(conn, sid)["submission"]["insured_name"]
    if not name:
        return {"note": "no insured name to search for"}
    found = systems.policies(name)
    with tx() as conn:
        case = load_case(conn, sid)
        conn.execute("delete from extracted_fields where submission_id=%s and origin='policy_system'", (sid,))
        declared = {(c.get("year"), c.get("amount")) for c in case["eval"]["facts"]["claims"].values()}
        for p in found:
            for n, c in enumerate(p["claims"]):
                conn.execute(
                    """insert into extracted_fields (submission_id, field_path, value, status, source_quote, origin)
                       values (%s,%s,%s,'confirmed',%s,'policy_system')""",
                    (sid, f"history[{n}]", Jsonb({**c, "policy_id": p["policy_id"]}),
                     f"{p['policy_id']}: {c['year']} {c['cause']} claim ${c['amount']:,}"))
                if (c["year"], c["amount"]) not in declared:
                    raise_flag(conn, sid, "undisclosed_claim",
                               f"{p['policy_id']} shows a ${c['amount']:,} {c['cause']} claim in {c['year']} "
                               "that the broker's documents do not mention")
        run_rules(conn, sid)
    return {"policies": found}


def lookup_property(sid, args: dict) -> dict:
    with tx() as conn:
        name = load_case(conn, sid)["submission"]["insured_name"]
    found = systems.property_data(name) if name else []
    with tx() as conn:
        conn.execute("delete from extracted_fields where submission_id=%s and origin='property_data'", (sid,))
        for i, loc in enumerate(found):
            for key in ("construction", "year_built", "sprinklered"):
                if loc.get(key) is not None:
                    conn.execute(
                        """insert into extracted_fields (submission_id, field_path, value, status, origin)
                           values (%s,%s,%s,'unconfirmed','property_data')""",
                        (sid, f"locations[{i}].{key}", Jsonb(loc[key])))
        run_rules(conn, sid)
    return {"locations": found}


def search_guidelines(sid, args: dict) -> dict:
    words = [w for w in str(args.get("query", "")).lower().split() if len(w) > 2]
    hits = [f"{name}: {line.strip()}" for name in ("appetite", "authority", "completeness")
            for line in str(yaml_text(name)).splitlines() if any(w in line.lower() for w in words)]
    return {"matches": hits[:12]}


def yaml_text(name: str) -> str:
    return yaml.safe_dump(rules.load(name), sort_keys=False)


def write_case(sid, args: dict) -> dict:
    try:
        note = CaseNote.model_validate(args)
    except ValidationError as e:
        raise ToolError(f"invalid case note: {e.errors()[0]['loc']} {e.errors()[0]['msg']}") from e
    with tx() as conn:
        case = load_case(conn, sid)
        looked = conn.execute(
            """select 1 from tool_calls t join agent_runs r on r.id=t.agent_run_id
               where r.id=%s and t.tool='lookup_policy_system' and t.error is null""", (args.get("_run"),)).fetchone()
        if not looked:
            raise ToolError("call lookup_policy_system before writing the case")
        if not note.reasons:
            raise ToolError("give at least one reason")
        order = ["quote", "refer", "need_info", "decline", "unsure"]
        floor = rules.floor_action(case["eval"])
        if note.action not in order:
            raise ToolError(f"action must be one of {order}")
        if order.index(note.action) < order.index(floor) or (floor == "need_info" and note.action == "refer"):
            raise ToolError(f"the rules require at least '{floor}'")
        wrong = unsupported_amounts(" ".join([note.summary, *(r.text for r in note.reasons)]), case)
        if wrong:
            raise ToolError(f"these amounts are not in the case, correct or remove them: {', '.join(wrong)}")
        reasons = []
        for r in note.reasons:
            bad = [x for x in r.evidence if x not in case["fields"]] + [x for x in r.rules if x not in case["rules"]]
            if bad or not (r.evidence or r.rules):
                raise ToolError(f"reason '{r.text[:40]}' cites nothing real: {bad or 'no ids'}")
            reasons.append({"text": r.text, "evidence": [_snapshot(case["fields"][x]) for x in r.evidence],
                            "rules": [case["rules"][x] for x in r.rules]})
        conn.execute(
            """insert into recommendations (submission_id, agent_run_id, action, summary, reasons, flags)
               values (%s,%s,%s,%s,%s,%s)""",
            (sid, args.get("_run"), note.action, note.summary, Jsonb(reasons), Jsonb(case["flags"])))
        audit.write_event(conn, sid, "agent", AGENT, "recommended",
                          {"action": note.action, "summary": note.summary, "reasons": reasons, "flags": case["flags"]},
                          versions={**rules.versions(), "prompt": "plan_v3,write_v1"})
        transition(conn, sid, "investigated", "agent", AGENT)
    return {"saved": True}


AMOUNT = re.compile(r"\$\s?\d[\d,]*(?:\.\d+)?(?:\s?(?:million|thousand|billion|[kmb]\b))?"
                    r"|\b\d[\d,]*(?:\.\d+)?\s?(?:million|billion)\b", re.I)


def unsupported_amounts(text: str, case: dict) -> list[str]:
    """Money written in the summary must be a figure the case actually holds."""
    seen = json.dumps([case["eval"], [f["value"] for f in case["fields"].values()],
                       [r["detail"] for r in case["rules"].values()]], default=str)
    known = [normalise.money(m) for m in AMOUNT.findall(seen)]
    known += [float(n) for n in re.findall(r"\d+(?:\.\d+)?", seen)]
    known.append(sum(f["value"] for f in case["fields"].values() if f["field_path"].endswith(".amount")
                     and isinstance(f["value"], int | float)))
    return [m for m in AMOUNT.findall(text)
            if not any(k and abs(normalise.money(m) - k) <= 0.005 * k for k in known)]


def _snapshot(f: dict) -> dict:
    """Copied into the record so it replays even if fields are re-read later."""
    return {"field": f["field_path"], "value": f["value"], "status": f["status"], "origin": f["origin"],
            "quote": f["source_quote"], "page": f["source_page"], "document": f.get("filename")}


TOOLS = {"lookup_policy_system": lookup_policy_system, "lookup_property": lookup_property,
         "search_guidelines": search_guidelines, "write_case": write_case}
