"""Everything only a person can do. The server enforces tier and reason; the screen is not trusted."""
from __future__ import annotations

from app import audit, drafts, ingest, rules, systems
from app.db import tx
from app.state import resume, transition

UNDERWRITERS = rules.TIERS
RESPONSE_FOR = {"quote": "moving_to_quote", "decline": "decline", "refer": "referred"}


class Refused(Exception):
    def __init__(self, message: str, status: int = 409):
        super().__init__(message)
        self.status = status


def decide(sid, user: dict, action: str, reason: str) -> None:
    if user["role"] not in UNDERWRITERS:
        raise Refused("only underwriters decide", 403)
    if action not in RESPONSE_FOR or not reason.strip():
        raise Refused("choose quote, decline or refer and give a reason", 422)
    with tx() as conn:
        s = conn.execute("select state, required_tier from submissions where id=%s for update", (sid,)).fetchone()
        if not s or s["state"] != "awaiting_decision":
            raise Refused("this case is not waiting for a decision")
        if UNDERWRITERS.index(user["role"]) < UNDERWRITERS.index(s["required_tier"]):
            raise Refused(f"this case needs {s['required_tier'].replace('_', ' ')} authority", 403)
        if action == "refer" and user["role"] == "cuo":
            raise Refused("there is no higher tier to refer to", 422)
        rec = conn.execute("select id, action from recommendations where submission_id=%s "
                           "order by created_at desc limit 1", (sid,)).fetchone()
        overrode = bool(rec) and rec["action"] != action
        conn.execute(
            """insert into decisions (submission_id, recommendation_id, decided_by, decided_role, action, reason,
               overrode_recommendation) values (%s,%s,%s,%s,%s,%s,%s)""",
            (sid, rec and rec["id"], user["id"], user["role"], action, reason.strip(), overrode))
        payload = {"action": action, "reason": reason.strip(), "role": user["role"],
                   "recommended": rec and rec["action"], "overrode_recommendation": overrode}
        audit.write_event(conn, sid, "user", user["email"], "decided", payload)
        if action == "refer":
            higher = UNDERWRITERS[max(UNDERWRITERS.index(user["role"]), UNDERWRITERS.index(s["required_tier"])) + 1]
            conn.execute("update submissions set required_tier=%s, assigned_to=null where id=%s", (higher, sid))
            transition(conn, sid, "awaiting_decision", "user", user["email"], {"referred_to": higher})
        else:
            transition(conn, sid, "decided", "user", user["email"])
        drafts.create(conn, sid, RESPONSE_FOR[action])


def approve(outbox_id, user: dict, body: str | None = None) -> None:
    """Approve (and optionally edit) a broker message. Approval is the only path to 'sent'."""
    if user["role"] != "assistant":
        raise Refused("only an underwriting assistant sends broker messages", 403)
    with tx() as conn:
        m = conn.execute("select * from outbox where id=%s for update", (outbox_id,)).fetchone()
        if not m or m["sent_at"]:
            raise Refused("no unsent message with that id")
        sid = m["submission_id"]
        edited = body is not None and body.strip() and body != m["body"]
        conn.execute("update outbox set body=%s, approved_by=%s, approved_at=now(), sent_at=now() where id=%s",
                     (body if edited else m["body"], user["id"], outbox_id))
        audit.write_event(conn, sid, "user", user["email"], "sent",
                          {"type": m["type"], "edited": bool(edited), "body": body if edited else m["body"]})
        state = conn.execute("select state from submissions where id=%s", (sid,)).fetchone()["state"]
        if m["type"] == "need_info" and state == "prepared":
            transition(conn, sid, "waiting_on_broker", "user", user["email"])
        elif state == "decided":
            transition(conn, sid, "responded", "user", user["email"])
            ingest.enqueue(conn, sid, "hand_off")


def broker_reply(sid, user: dict, files: list[tuple[str, bytes]]) -> None:
    with tx() as conn:
        s = conn.execute("select state from submissions where id=%s for update", (sid,)).fetchone()
        if not s or s["state"] != "waiting_on_broker":
            raise Refused("this case is not waiting for the broker")
        ingest.add_files(conn, sid, files)
        audit.write_event(conn, sid, "user", user["email"], "broker_replied", {"files": [f[0] for f in files]})
        transition(conn, sid, "read", "user", user["email"])
        ingest.enqueue(conn, sid, "broker_reply")


def resolve(sid, user: dict, note: str) -> None:
    if user["role"] not in ("assistant", *UNDERWRITERS):
        raise Refused("not allowed", 403)
    if not note.strip():
        raise Refused("say what you checked", 422)
    with tx() as conn:
        resume(conn, sid, user["email"], note.strip())
        ingest.enqueue(conn, sid, "retry")


def hand_off(sid) -> None:
    """Write the record to the policy system. The idempotency key makes retries safe."""
    with tx() as conn:
        row = conn.execute(
            """select s.ref, s.insured_name, s.total_tiv, d.action, d.reason from submissions s
               join decisions d on d.submission_id=s.id where s.id=%s and s.state='responded'
               order by d.decided_at desc limit 1""", (sid,)).fetchone()
    if not row:
        return
    record = systems.create_record(
        {"submission_ref": row["ref"], "insured": row["insured_name"] or "unknown",
         "total_tiv": float(row["total_tiv"] or 0), "decision": row["action"], "reason": row["reason"]}, row["ref"])
    with tx() as conn:
        audit.write_event(conn, sid, "system", "hand-off", "handed_off", {"record_id": record["record_id"]})
        transition(conn, sid, "handed_off", "system", "hand-off")
