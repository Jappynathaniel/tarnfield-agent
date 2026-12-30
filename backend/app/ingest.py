"""A submission arrives: give it a reference, a due time and its files. Same file twice is stored once."""
from __future__ import annotations

import hashlib
import mimetypes
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from app import audit
from app.config import settings

MAX_BYTES = 10_000_000
ALLOWED = (".pdf", ".xlsx", ".txt", ".eml")


def due_at(received: datetime) -> datetime:
    """Before 15:00 on a working day: 18:00 that day. Otherwise 12:00 the next working day."""
    local = received.astimezone(ZoneInfo(settings.timezone))
    if local.weekday() < 5 and local.hour < 15:
        return local.replace(hour=18, minute=0, second=0, microsecond=0)
    nxt = local + timedelta(days=1)
    while nxt.weekday() >= 5:
        nxt += timedelta(days=1)
    return nxt.replace(hour=12, minute=0, second=0, microsecond=0)


def add_files(conn, sid, files: list[tuple[str, bytes]]) -> int:
    added = 0
    for filename, content in files:
        name = filename.replace("\\", "/").split("/")[-1]
        if not name.lower().endswith(ALLOWED) or len(content) > MAX_BYTES:
            raise ValueError(f"{name}: only {', '.join(ALLOWED)} up to 10 MB")
        row = conn.execute(
            """insert into documents (submission_id, filename, mime, sha256, content) values (%s,%s,%s,%s,%s)
               on conflict (submission_id, sha256) do nothing returning id""",
            (sid, name, mimetypes.guess_type(name)[0] or "application/octet-stream",
             hashlib.sha256(content).hexdigest(), content)).fetchone()
        added += bool(row)
    return added


def enqueue(conn, sid, kind: str) -> None:
    conn.execute("insert into jobs (submission_id, kind) values (%s,%s)", (sid, kind))


def create_submission(conn, broker: str, subject: str, files: list[tuple[str, bytes]], actor: str,
                      received: datetime | None = None, thread_id: str | None = None):
    received = received or datetime.now(ZoneInfo(settings.timezone))
    broker_id = conn.execute(
        """insert into brokers (name, email) values (%s,%s) on conflict (name) do update set name=excluded.name
           returning id""", (broker, f"submissions@{''.join(broker.lower().split())}.example")).fetchone()["id"]
    conn.execute("select pg_advisory_xact_lock(814002)")  # references are unique and gapless
    n = conn.execute("select count(*) as n from submissions").fetchone()["n"] + 1
    ref = f"TCI-{received.year}-{n:04d}"
    sid = conn.execute(
        """insert into submissions (ref, broker_id, thread_id, subject, received_at, due_at)
           values (%s,%s,%s,%s,%s,%s) returning id""",
        (ref, broker_id, thread_id or ref, subject, received, due_at(received))).fetchone()["id"]
    add_files(conn, sid, files)
    audit.write_event(conn, sid, "user", actor, "received",
                      {"broker": broker, "subject": subject, "files": [f[0] for f in files]})
    enqueue(conn, sid, "new_submission")
    return sid
