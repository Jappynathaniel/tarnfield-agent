"""Broker messages from templates: they can only contain checked facts, and never terms or a price.
Nothing is sent until a person approves it."""
from __future__ import annotations

import hashlib
import re

from app import audit

LABELS = {
    "application": "a completed application form", "schedule_of_values": "the schedule of values (Excel)",
    "claims_history": "five years of claims history (loss runs)", "insured.name": "the insured's legal name",
    "insured.address": "the insured's address", "insured.industry_code": "the industry code",
    "broker.name": "your brokerage name", "policy.start_date": "the policy start date", "tiv": "insured value",
    "address": "address", "construction": "construction type", "year_built": "year built",
    "sprinklered": "whether it is sprinklered", "total_tiv": "the total insured value",
    "insured.annual_revenue": "annual revenue", "insured.operations_description": "a description of operations",
}


def label(path: str) -> str:
    if m := re.match(r"locations\[(\d+|)\]\.(\w+)", path):
        return f"{LABELS.get(m[2], m[2])} for location {int(m[1]) + 1}" if m[1] else f"each location's {LABELS[m[2]]}"
    if path.startswith("claims_history ("):
        return "an up-to-date claims history (loss runs valued within the last 90 days)"
    return LABELS.get(path, path)


def compose(kind: str, ref: str, insured: str, missing=(), conflicts=()) -> tuple[str, str]:
    lines = {
        "need_info": ["To move this forward we need:", *[f"- {label(m)}" for m in missing],
                      *[f"- please confirm {label(c)}: your documents give different figures" for c in conflicts]],
        "decline": ["We have reviewed the submission and are not able to offer terms on it."],
        "moving_to_quote": ["We have what we need and are preparing a quote. It will follow separately."],
        "referred": ["Your submission has been referred for senior review. We will update you."],
        "clearance_notice": ["We already hold a submission for this business from another intermediary, "
                             "so we are not able to work on a second one at this time."],
    }[kind]
    subject = f"{ref} · {insured}"
    return subject, "\n".join([f"Re: {insured} (our reference {ref})", "", "Thank you for the submission.", "", *lines,
                               "", "Kind regards", "Tarnfield Commercial Insurance"])


def create(conn, submission_id, kind: str, run_id=None, missing=(), conflicts=()) -> None:
    s = conn.execute("select ref, insured_name from submissions where id=%s", (submission_id,)).fetchone()
    subject, body = compose(kind, s["ref"], s["insured_name"] or "your client", missing, conflicts)
    key = hashlib.sha256(f"{submission_id}|{kind}|{body}".encode()).hexdigest()
    made = conn.execute(
        """insert into outbox (submission_id, type, subject, body, drafted_by_run, idempotency_key)
           values (%s,%s,%s,%s,%s,%s) on conflict (idempotency_key) do nothing returning id""",
        (submission_id, kind, subject, body, run_id, key)).fetchone()
    if made:
        audit.write_event(conn, submission_id, "agent", "operations-agent", "draft_created",
                          {"type": kind, "subject": subject, "body": body})
