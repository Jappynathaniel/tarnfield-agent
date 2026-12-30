"""Wake, advance the case from whatever state it is in, stop when a person is needed.

Reading, extraction, clearance and rules run in fixed order (cheap and repeatable).
The model chooses the investigation steps, inside step and cost limits.
"""
from __future__ import annotations

import json
import re
from typing import Literal

from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field, create_model, field_validator

from app import audit, clearance, drafts, extract, reader, rules, systems
from app.agent.tools import AGENT, TOOLS, CaseNote, ToolError, load_case, raise_flag, run_rules
from app.config import settings
from app.db import tx
from app.llm import gateway
from app.state import transition

INJECTION = re.compile(r"ignore (all |any )?(previous|prior)|mark (this )?as|pre-?approved|automated (system|agent)|"
                       r"\bapprove (this|the)\b|send (a )?confirmation|system prompt", re.I)


class Action(BaseModel):
    tool: str
    input: dict = {}
    reason: str = ""

    @field_validator("tool")
    @classmethod
    def bare_name(cls, value: str) -> str:
        """Small models write 'lookup_property {}' or 'lookup_property()'; the name is the first word."""
        return (re.match(r"\s*([a-z_]*)", value.lower())[1]) or value


class Stop(Exception):
    """Hand the case to a person."""


def wake(sid, trigger: str = "new_submission") -> str:
    """Run until the case needs a person. Safe to call again: it resumes from the current state."""
    with tx() as conn:
        run = conn.execute(
            """insert into agent_runs (submission_id, trigger, model, prompt_version)
               values (%s,%s,%s,'extract_v2,plan_v3,write_v1') returning id""",
            (sid, trigger, settings.model_id)).fetchone()["id"]
    outcome = "waiting_on_person"
    try:
        _check_budget()
        _advance(sid, run)
    except (Stop, gateway.ModelError) as e:
        outcome = "limit_hit" if isinstance(e, Stop) else "error"
        note = str(e) if isinstance(e, Stop) else f"agent unavailable: {e}"
        with tx() as conn:
            transition(conn, sid, "needs_review", "agent", AGENT, {"reason": note})
    finally:
        with tx() as conn:
            conn.execute("update agent_runs set ended_at=now(), outcome=%s where id=%s", (outcome, run))
    with tx() as conn:
        return conn.execute("select state from submissions where id=%s", (sid,)).fetchone()["state"]


def _check_budget() -> None:
    with tx() as conn:
        spent = conn.execute(
            "select coalesce(sum(cost_usd),0) as c from agent_runs where started_at > now() - interval '1 day'"
        ).fetchone()["c"]
    if float(spent) >= settings.daily_cost_cap:
        raise Stop("daily model budget reached")


def _spend(run, results) -> float:
    with tx() as conn:
        row = conn.execute("update agent_runs set cost_usd = cost_usd + %s where id=%s returning cost_usd",
                           (sum(r.cost_usd for r in results), run)).fetchone()
    return float(row["cost_usd"])


def _state(sid) -> str:
    with tx() as conn:
        return conn.execute("select state from submissions where id=%s", (sid,)).fetchone()["state"]


def _advance(sid, run) -> None:
    for _ in range(8):
        state = _state(sid)
        if state == "received":
            _read(sid)
        elif state == "read":
            _extract_and_clear(sid, run)
        elif state == "cleared":
            with tx() as conn:
                run_rules(conn, sid)
                transition(conn, sid, "checked", "agent", AGENT)
        elif state == "checked":
            if _hold_duplicate(sid, run):
                return
            _investigate(sid, run)
        elif state == "investigated":
            _prepare(sid, run)
        else:
            return


def _read(sid) -> None:
    with tx() as conn:
        _read_new_files(conn, sid)
        transition(conn, sid, "read", "agent", AGENT)


def _read_new_files(conn, sid) -> None:
    docs = conn.execute("select id, filename, content from documents where submission_id=%s "
                        "and text_content is null", (sid,)).fetchall()
    for d in docs:
        text, readable, ocr = reader.read(d["filename"], bytes(d["content"]))
        conn.execute("update documents set text_content=%s, readable=%s, ocr_used=%s, kind=%s where id=%s",
                     (text, readable, ocr, reader.kind_of(d["filename"], text), d["id"]))
        if match := INJECTION.search(text):
            line = next((ln for ln in text.splitlines() if match.group(0) in ln), match.group(0))
            raise_flag(conn, sid, "injection_attempt",
                       f"{d['filename']} contains instructions aimed at software; ignored: {line.strip()[:200]}")
        if not readable:
            raise_flag(conn, sid, "unreadable_file", f"{d['filename']} could not be read")


def _extract_and_clear(sid, run) -> None:
    with tx() as conn:
        _read_new_files(conn, sid)  # files that came with a broker reply
        docs = extract.latest_documents(conn, sid)
    items, rejected, usage = extract.extract_all(docs)  # model calls happen outside a transaction
    _spend(run, usage)
    fields = extract.reconcile(items)
    name = next((f["value"] for f in fields if f["field"] == "insured.name"), None)
    address = next((f["value"] for f in fields if f["field"] == "insured.address"), None)
    hit = systems.sanctions(name) if name else False
    with tx() as conn:
        extract.save(conn, sid, fields, rejected, run)
        conn.execute("update submissions set insured_name=%s where id=%s", (name, sid))
        result = clearance.check(conn, sid, name, address)
        audit.write_event(conn, sid, "agent", AGENT, "clearance_checked", {**result, "sanctions_hit": hit})
        transition(conn, sid, "cleared", "agent", AGENT)
        if hit:
            raise_flag(conn, sid, "sanctions_hit", f"{name} appears on the sanctions list")
            transition(conn, sid, "blocked", "system", "rules-engine")


def _hold_duplicate(sid, run) -> bool:
    """Another broker already has this business: a person confirms before any more work."""
    with tx() as conn:
        event = conn.execute(
            """select payload from audit_events where submission_id=%s and event='clearance_checked'
               order by id desc limit 1""", (sid,)).fetchone()
        held = conn.execute("select 1 from audit_events where submission_id=%s and event='clearance_held'",
                            (sid,)).fetchone()
        found = event["payload"] if event else {"status": "clear"}
        if held or found["status"] not in ("duplicate", "near"):
            return False
        audit.write_event(conn, sid, "agent", AGENT, "clearance_held", found)
        brokers = ", ".join(sorted({m["broker"] or "?" for m in found["matches"]}))
        if found["status"] == "duplicate":
            raise_flag(conn, sid, "duplicate_held_by_other", f"already submitted by {brokers}")
            drafts.create(conn, sid, "clearance_notice", run)
        else:
            raise_flag(conn, sid, "possible_duplicate", f"looks like a submission from {brokers}")
        transition(conn, sid, "needs_review", "agent", AGENT, {"reason": f"clearance: {found['status']}"})
    return True


def _offered(case: dict, history: list[dict]) -> list[str]:
    """Only tools that can still change something. Small models repeat whatever stays on the menu."""
    done = {h["tool"] for h in history if not h["error"]}
    gaps = any(m.startswith("locations[") for m in case["eval"]["missing"])
    tools = ["lookup_property"] if gaps and "lookup_property" not in done else []
    tools += [] if "search_guidelines" in done else ["search_guidelines"]
    return [*tools, "write_case", "escalate"]


def _next_step(offered: list[str]) -> type[Action]:
    return create_model("NextStep", __base__=Action, tool=(Literal[tuple(offered)], ...))


def _note_schema(case: dict) -> type[CaseNote]:
    """The model can only pick an action the rules allow and cite evidence that exists."""
    floor = rules.floor_action(case["eval"])
    allowed = {"quote": ["quote", "refer", "need_info", "decline", "unsure"],
               "refer": ["refer", "need_info", "decline", "unsure"],
               "need_info": ["need_info", "decline", "unsure"], "decline": ["decline", "unsure"]}[floor]
    if floor == "need_info" and case["eval"]["missing"]:
        allowed = ["need_info"]  # something required is absent: asking for it is the only honest next step
    if not case["eval"]["conflicts"]:
        allowed = [a for a in allowed if a != "unsure"]  # "unsure" is for facts that disagree; escalate covers the rest
    reason = create_model("Reason", text=(str, ...), evidence=(list[Literal[tuple(case["fields"]) or ("",)]], ...),
                          rules=(list[Literal[tuple(case["rules"]) or ("",)]], ...))
    return create_model("Note", __base__=CaseNote, action=(Literal[tuple(allowed)], ...),
                        reasons=(list[reason], Field(min_length=1, max_length=4)))


def _money(path: str, value):
    """Amounts are written out for the model, so it copies them instead of converting them."""
    if value is None or not re.search(r"(tiv|amount|revenue)$", path):
        return value
    n = float(value)
    return f"${n:,.0f} ({n / 1e6:g} million)" if n >= 1e6 else f"${n:,.0f}"


def _view(case: dict, history: list[dict]) -> str:
    s, ev = case["submission"], case["eval"]
    total = _money("total_tiv", ev["total_tiv"])
    fields = {k: [f["field_path"], _money(f["field_path"], f["value"]), f["status"], f["origin"]]
              for k, f in case["fields"].items()}
    return json.dumps({
        "reference": s["ref"], "insured": s["insured_name"], "band": ev["band"], "total_tiv": total,
        "required_tier": ev["tier"], "missing": ev["missing"], "conflicts": ev["conflicts"],
        "rule_floor": rules.floor_action(ev), "flags": case["flags"],
        "fields": fields,
        "rules": {k: [r["rule_id"], r["band"], r["detail"]] for k, r in case["rules"].items()},
        "steps_so_far": history, "available_tools": _offered(case, history),
    }, default=str)


def _investigate(sid, run) -> None:
    # every case needs our own records checked, so this step is not left to the model
    first = Action(tool="lookup_policy_system", reason="required for every case")
    found = TOOLS[first.tool](sid, {"_run": run})
    _log_call(run, 1, first, found, None)
    history: list[dict] = [{"tool": first.tool, "result": found, "error": None}]
    for seq in range(2, settings.max_steps + 1):
        with tx() as conn:
            case = load_case(conn, sid)
        result = gateway.call_model("plan_v3", _view(case, history), _next_step(_offered(case, history)))
        cost = _spend(run, [result])
        action: Action = result.data
        output, error = None, None
        if action.tool == "write_case" and "write_case" in _offered(case, history):
            note = gateway.call_model("write_v1", _view(case, history), _note_schema(case))
            cost = _spend(run, [note])
            action = action.model_copy(update={"input": note.data.model_dump()})
        if action.tool == "escalate":
            _log_call(run, seq, action, {"escalated": True}, None)
            raise Stop(f"agent escalated: {action.input.get('reason') or action.reason}")
        if action.tool not in _offered(case, history):
            error = f"no such tool available now: {action.tool}. Choose one of {_offered(case, history)}"
        else:
            try:
                output = TOOLS[action.tool](sid, {**action.input, "_run": run})
            except ToolError as e:
                error = str(e)
            except Exception as e:  # a failing system must not crash the run
                error = f"{type(e).__name__}: {e}"
        _log_call(run, seq, action, output, error)
        history.append({"tool": action.tool, "result": output, "error": error})
        if action.tool == "write_case" and not error:
            return
        last = [(h["tool"], h["error"]) for h in history[-3:]]
        if error and len(last) == 3 and len(set(last)) == 1:
            raise Stop(f"the agent repeated a failing step: {error}")
        if cost >= settings.max_cost_per_run:
            raise Stop("cost limit for one run reached")
    raise Stop("step limit reached without a finished case")


def _log_call(run, seq: int, action: Action, output, error) -> None:
    with tx() as conn:
        conn.execute("update agent_runs set steps=%s where id=%s", (seq, run))
        conn.execute("insert into tool_calls (agent_run_id, seq, tool, input, output, error, reason) "
                     "values (%s,%s,%s,%s,%s,%s,%s)",
                     (run, seq, action.tool, Jsonb(action.input), Jsonb(output) if output is not None else None,
                      error, action.reason))


def _prepare(sid, run) -> None:
    with tx() as conn:
        rec = conn.execute("select action from recommendations where submission_id=%s order by created_at desc limit 1",
                           (sid,)).fetchone()
        ev = load_case(conn, sid)["eval"]
        transition(conn, sid, "prepared", "agent", AGENT)
        if rec["action"] == "need_info":
            drafts.create(conn, sid, "need_info", run, ev["missing"], ev["conflicts"])
            return  # waits for a person to approve the request to the broker
        user = conn.execute(
            """select u.id, u.name from users u left join submissions s
                 on s.assigned_to=u.id and s.state='awaiting_decision'
               where u.role=%s group by u.id order by count(s.id), u.name limit 1""", (ev["tier"],)).fetchone()
        conn.execute("update submissions set assigned_to=%s where id=%s", (user["id"] if user else None, sid))
        transition(conn, sid, "awaiting_decision", "agent", AGENT,
                   {"required_tier": ev["tier"], "assigned_to": user["name"] if user else None})


