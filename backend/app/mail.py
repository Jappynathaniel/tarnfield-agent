"""An email arrives. Broker, subject and attachments come from the message itself; a reply joins its case."""
from __future__ import annotations

from email import message_from_bytes, policy
from email.utils import parseaddr

from app import audit, ingest
from app.db import tx
from app.state import transition


def parse(raw: bytes) -> dict:
    msg = message_from_bytes(raw, policy=policy.default)
    name, address = parseaddr(str(msg.get("From", "")))
    if not address or not msg.get("Message-ID"):
        raise ValueError("not an email: it needs From and Message-ID headers")
    body = msg.get_body(preferencelist=("plain", "html"))
    subject = str(msg.get("Subject", "(no subject)"))
    text = f"Subject: {subject}\nFrom: {name or address}\n\n{body.get_content() if body else ''}"
    files, skipped = [("email.txt", text.encode())], []
    for part in msg.iter_attachments():
        filename, content = part.get_filename() or "attachment", part.get_payload(decode=True) or b""
        if filename.lower().endswith(ingest.ALLOWED) and 0 < len(content) <= ingest.MAX_BYTES:
            files.append((filename, content))
        else:
            skipped.append(filename)
    return {"broker": name or address.split("@")[1], "address": address.lower(), "subject": subject, "files": files,
            "skipped": skipped, "id": str(msg["Message-ID"]).strip(),
            "refs": f"{msg.get('In-Reply-To', '')} {msg.get('References', '')}".split()}


def receive(raw: bytes, actor: str):
    """Open a case, or add a reply to the one it answers. Delivering the same email twice changes nothing."""
    m = parse(raw)
    with tx() as conn:
        conn.execute("select pg_advisory_xact_lock(814004)")
        seen = conn.execute("select submission_id from audit_events where event='email_received' "
                            "and payload->>'message_id'=%s", (m["id"],)).fetchone()
        if seen:
            return seen["submission_id"]
        case = conn.execute(
            """select s.id, s.state, b.email from submissions s join brokers b on b.id=s.broker_id
               where s.thread_id = any(%s)""", (m["refs"],)).fetchone()
        if case:
            sid = _reply(conn, case, m, actor)
        else:
            sid = ingest.create_submission(conn, m["broker"], m["subject"], m["files"], actor, thread_id=m["id"])
            conn.execute("update brokers set email=%s where name=%s", (m["address"], m["broker"]))
        audit.write_event(conn, sid, "system", "mailbox", "email_received",
                          {"message_id": m["id"], "from": m["address"], "not_read": m["skipped"]})
    return sid


def _reply(conn, case: dict, m: dict, actor: str):
    sid = case["id"]
    if m["address"].split("@")[1] != case["email"].split("@")[1]:
        raise ValueError("this reply is not from the broker on that case")
    # a reply must not overwrite the first email: keep both
    n = conn.execute("select count(*) as n from documents where submission_id=%s", (sid,)).fetchone()["n"]
    files = [(f"reply-{n}.txt" if name == "email.txt" else name, content) for name, content in m["files"]]
    ingest.add_files(conn, sid, files)
    audit.write_event(conn, sid, "user", actor, "broker_replied", {"files": [f[0] for f in files]})
    if case["state"] == "waiting_on_broker":
        transition(conn, sid, "read", "system", "mailbox")
        ingest.enqueue(conn, sid, "broker_reply")
    else:  # arrived when we were not expecting it: keep it and tell a person
        audit.write_event(conn, sid, "system", "mailbox", "flag_raised",
                          {"code": "unexpected_reply", "detail": "The broker sent more while the case was not waiting"})
    return sid
