"""The audit log. Events are written on the caller's connection, so a state change and its
record commit together or not at all.

Limit: the chain detects edits and removals inside the log. Removing the newest rows is only
detectable if the latest hash is also kept outside the database.
"""
from __future__ import annotations

from psycopg.types.json import Jsonb


def write_event(conn, submission_id, actor_type: str, actor_id: str, event: str, payload: dict | None = None,
                *, from_state: str | None = None, to_state: str | None = None, versions: dict | None = None) -> None:
    conn.execute(
        """insert into audit_events
           (submission_id, actor_type, actor_id, event, from_state, to_state, payload, versions)
           values (%s,%s,%s,%s,%s,%s,%s,%s)""",
        (submission_id, actor_type, actor_id, event, from_state, to_state, Jsonb(payload or {}), Jsonb(versions or {})),
    )


def events(conn, submission_id) -> list[dict]:
    return conn.execute("select * from audit_events where submission_id = %s order by id", (submission_id,)).fetchall()


def verify_chain(conn) -> int | None:
    """Return the id of the first broken event, or None if the whole chain is intact."""
    row = conn.execute(
        """select id from (
             select a.id, a.hash, a.prev_hash, audit_hash(a) as expected,
                    coalesce(lag(a.hash) over (order by a.id), 'genesis') as before
             from audit_events a) x
           where hash <> expected or prev_hash <> before
           order by id limit 1"""
    ).fetchone()
    return row["id"] if row else None
