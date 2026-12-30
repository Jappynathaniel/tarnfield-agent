import uuid
from concurrent.futures import ThreadPoolExecutor

import psycopg
import pytest

from app import audit
from app.db import tx
from app.state import IllegalTransition, resume, transition


def new_submission() -> str:
    with tx() as conn:
        return conn.execute(
            "insert into submissions (ref, thread_id, subject, due_at) values (%s,'t','s',now()) returning id",
            (str(uuid.uuid4()),)).fetchone()["id"]


def state_of(sid) -> str:
    with tx() as conn:
        return conn.execute("select state from submissions where id=%s", (sid,)).fetchone()["state"]


def move(sid, *states, actor=("agent", "ops")):
    for s in states:
        with tx() as conn:
            transition(conn, sid, s, *actor)


def test_illegal_transition_changes_nothing(db):
    sid = new_submission()
    with pytest.raises(IllegalTransition):
        move(sid, "awaiting_decision")
    assert state_of(sid) == "received"


def test_agent_cannot_decide_or_respond(db):
    sid = new_submission()
    move(sid, "read", "cleared", "checked", "investigated", "prepared", "awaiting_decision")
    with pytest.raises(IllegalTransition, match="only a person"):
        move(sid, "decided")
    move(sid, "decided", actor=("user", "uw"))
    with pytest.raises(IllegalTransition, match="only a person"):
        move(sid, "responded")


def test_state_and_record_commit_together(db):
    sid = new_submission()
    with pytest.raises(RuntimeError), tx() as conn:
        transition(conn, sid, "read", "agent", "ops")
        raise RuntimeError("crash after the change")
    assert state_of(sid) == "received"
    with tx() as conn:
        assert audit.events(conn, sid) == []


def test_review_and_resume(db):
    sid = new_submission()
    move(sid, "read", "needs_review")
    with tx() as conn:
        assert resume(conn, sid, "assistant", "file fixed") == "read"


@pytest.mark.parametrize("sql", ["update audit_events set actor_id='x'", "delete from audit_events",
                                 "truncate audit_events"])
def test_log_is_append_only(db, sql):
    move(new_submission(), "read")
    with pytest.raises(psycopg.errors.RaiseException, match="append-only"), tx() as conn:
        conn.execute(sql)


def test_tampering_is_detected(db):
    sid = new_submission()
    move(sid, "read", "cleared", "checked")
    with tx() as conn:
        assert audit.verify_chain(conn) is None
        target = audit.events(conn, sid)[1]["id"]
    with tx() as conn:  # someone with owner rights bypasses the trigger
        conn.execute("alter table audit_events disable trigger audit_no_update")
        conn.execute("update audit_events set actor_id='someone else' where id=%s", (target,))
    with tx() as conn:
        assert audit.verify_chain(conn) == target


def test_parallel_writes_keep_one_chain(db):
    ids = [new_submission() for _ in range(20)]
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda s: move(s, "read", "cleared"), ids))
    with tx() as conn:
        assert audit.verify_chain(conn) is None
