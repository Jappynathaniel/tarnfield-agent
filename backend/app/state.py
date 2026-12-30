"""The only way a submission changes state."""
from __future__ import annotations

from app import audit

ALLOWED: dict[str, set[str]] = {
    "received": {"read"},
    "read": {"cleared"},
    "cleared": {"checked", "blocked"},
    "checked": {"investigated", "blocked"},
    "investigated": {"prepared"},
    "prepared": {"waiting_on_broker", "awaiting_decision"},
    "waiting_on_broker": {"read"},
    "awaiting_decision": {"decided", "awaiting_decision", "read"},  # self: referred upwards
    "decided": {"responded"},
    "responded": {"handed_off"},
    "blocked": set(),
    "handed_off": set(),
    "needs_review": set(),  # leaves only through resume()
}
HUMAN_ONLY = {"decided", "responded"}
TERMINAL = {"handed_off"}


class IllegalTransition(Exception):
    pass


def _locked(conn, submission_id) -> dict:
    row = conn.execute("select state, prior_state from submissions where id = %s for update",
                       (submission_id,)).fetchone()
    if row is None:
        raise IllegalTransition("no such submission")
    return row


def transition(conn, submission_id, to: str, actor_type: str, actor_id: str,
               payload: dict | None = None, versions: dict | None = None) -> None:
    current = _locked(conn, submission_id)["state"]
    if to in HUMAN_ONLY and actor_type != "user":
        raise IllegalTransition(f"only a person can move a case to '{to}'")
    if to == "needs_review":
        if current in TERMINAL | {"needs_review"}:
            raise IllegalTransition(f"{current} -> needs_review")
        conn.execute("update submissions set state = 'needs_review', prior_state = %s where id = %s",
                     (current, submission_id))
    else:
        if to not in ALLOWED[current]:
            raise IllegalTransition(f"{current} -> {to}")
        conn.execute("update submissions set state = %s where id = %s", (to, submission_id))
    audit.write_event(conn, submission_id, actor_type, actor_id, "state_changed", payload,
                      from_state=current, to_state=to, versions=versions)


def resume(conn, submission_id, user_id: str, note: str) -> str:
    """A person sends a needs_review case back to where it was."""
    row = _locked(conn, submission_id)
    if row["state"] != "needs_review":
        raise IllegalTransition("case is not in review")
    conn.execute("update submissions set state = prior_state, prior_state = null where id = %s", (submission_id,))
    audit.write_event(conn, submission_id, "user", user_id, "state_changed", {"note": note},
                      from_state="needs_review", to_state=row["prior_state"])
    return row["prior_state"]
