"""Read models for the screens: queue, case page, audit export, metrics."""
from __future__ import annotations

import io
import json
from datetime import UTC, datetime

from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

from app import audit, rules

SEES_CLAIMS = {*rules.TIERS, "compliance"}


def queue(conn) -> list[dict]:
    return conn.execute(
        """select s.id, s.ref, s.insured_name, s.subject, s.state, s.appetite_band, s.required_tier, s.total_tiv,
             s.received_at, s.due_at, b.name as broker, u.name as assigned,
             (s.state not in ('decided','responded','handed_off','blocked') and s.due_at < now()
              and not exists (select 1 from outbox o where o.submission_id=s.id and o.sent_at is not null)) as overdue
           from submissions s left join brokers b on b.id=s.broker_id left join users u on u.id=s.assigned_to
           order by (s.state in ('responded','handed_off','blocked')), s.due_at, s.ref""").fetchall()


def outbox(conn) -> list[dict]:
    return conn.execute(
        """select o.id, o.type, o.subject, o.body, o.sent_at, o.submission_id, s.ref, s.insured_name, s.due_at,
             b.name as broker
           from outbox o join submissions s on s.id=o.submission_id left join brokers b on b.id=s.broker_id
           order by (o.sent_at is not null), s.due_at""").fetchall()


def case(conn, sid, role: str) -> dict | None:
    s = conn.execute("""select s.*, b.name as broker from submissions s left join brokers b on b.id=s.broker_id
                        where s.id=%s""", (sid,)).fetchone()
    if not s:
        return None

    def rows(sql: str) -> list[dict]:
        return conn.execute(sql, (sid,)).fetchall()

    fields = rows("""select e.field_path, e.value, e.status, e.origin, e.source_quote, e.source_page, d.filename
                     from extracted_fields e left join documents d on d.id=e.source_document_id
                     where e.submission_id=%s order by e.field_path""")
    out = {
        "submission": s,
        "fields": fields,
        "rules": rows("select rule_set, rule_id, passed, band, detail from rule_results where submission_id=%s"),
        "recommendation": next(iter(rows("select action, summary, reasons, created_at from recommendations "
                                         "where submission_id=%s order by created_at desc limit 1")), None),
        "flags": [r["payload"] for r in rows("select payload from audit_events where submission_id=%s "
                                             "and event='flag_raised' order by id")],
        "documents": rows("select id, filename, kind, readable, ocr_used from documents where submission_id=%s "
                          "order by uploaded_at, filename"),
        "outbox": rows("select id, type, subject, body, approved_at, sent_at from outbox where submission_id=%s"),
        "decisions": rows("""select d.action, d.reason, d.overrode_recommendation, d.decided_at, u.name
                             from decisions d join users u on u.id=d.decided_by where d.submission_id=%s
                             order by d.decided_at"""),
        "review_reason": next(iter(rows("""select payload->>'reason' as reason from audit_events
            where submission_id=%s and to_state='needs_review' order by id desc limit 1""")), None),
    }
    if role not in SEES_CLAIMS:  # claims detail is for underwriters and compliance
        out["fields"] = [f for f in fields if not f["field_path"].startswith(("claims[", "history["))]
        out["rules"] = [r for r in out["rules"] if r["rule_id"] != "claims"]
        out["recommendation"] = None
    return out


def audit_trail(conn, sid) -> dict:
    return {"events": audit.events(conn, sid), "first_broken_event": audit.verify_chain(conn)}


def audit_pdf(ref: str, trail: dict) -> bytes:
    styles, buf = getSampleStyleSheet(), io.BytesIO()
    status = ("Hash chain verified" if trail["first_broken_event"] is None
              else f"HASH CHAIN BROKEN at event {trail['first_broken_event']}")
    story = [Paragraph(f"Audit record {ref}", styles["Title"]),
             Paragraph(f"{status}. Exported {datetime.now(UTC):%Y-%m-%d %H:%M} UTC.", styles["Normal"])]
    for e in trail["events"]:
        move = f" · {e['from_state']} → {e['to_state']}" if e["to_state"] else ""
        detail = json.dumps(e["payload"], default=str).replace("&", "&amp;").replace("<", "&lt;")
        story += [Spacer(1, 8),
                  Paragraph(f"<b>#{e['id']} {e['at']:%Y-%m-%d %H:%M:%S %Z} · {e['event']}{move} · "
                            f"{e['actor_type']}: {e['actor_id']}</b>", styles["Normal"]),
                  Paragraph(detail, styles["Code"] if len(detail) < 90 else styles["BodyText"]),
                  Paragraph(f"versions {json.dumps(e['versions'])} · hash {e['hash'][:16]}…", styles["Italic"])]
    SimpleDocTemplate(buf, pagesize=A4).build(story)
    return buf.getvalue()


def metrics(conn) -> dict:
    return conn.execute(
        """with first_response as (
             select submission_id, min(at) as at from audit_events where event in ('sent','decided')
             group by submission_id),
           cost as (select submission_id, sum(cost_usd) as usd from agent_runs group by submission_id)
           select count(*) as submissions,
             count(*) filter (where s.state='awaiting_decision') as awaiting_decision,
             count(*) filter (where s.state='needs_review') as needs_review,
             count(*) filter (where f.at is not null and f.at <= s.due_at) as answered_on_time,
             count(*) filter (where f.at is not null or s.due_at < now()) as due_or_answered,
             (select count(*) from decisions) as decisions,
             (select count(*) from decisions where overrode_recommendation) as overrides,
             coalesce(round(avg(c.usd), 4), 0) as avg_cost_usd
           from submissions s left join first_response f on f.submission_id=s.id
             left join cost c on c.submission_id=s.id""").fetchone()
