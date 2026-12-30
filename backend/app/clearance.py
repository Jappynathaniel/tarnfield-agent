"""Is this business already with us? Exact name = duplicate; close name or same address = ask a person."""
from __future__ import annotations

from difflib import SequenceMatcher

from app import normalise


def check(conn, submission_id, name: str | None, address: str | None) -> dict:
    if not name:
        return {"status": "unknown", "matches": []}
    mine = conn.execute("select received_at, broker_id from submissions where id=%s", (submission_id,)).fetchone()
    others = conn.execute(
        """select s.ref, s.insured_name, b.name as broker,
             (select value #>> '{}' from extracted_fields e where e.submission_id=s.id
               and e.field_path='insured.address' limit 1) as address
           from submissions s left join brokers b on b.id = s.broker_id
           where s.id <> %s and s.insured_name is not null and s.received_at <= %s
             and s.broker_id is distinct from %s and s.state <> 'blocked'""",
        (submission_id, mine["received_at"], mine["broker_id"])).fetchall()
    key, matches = normalise.name_key(name), []
    for o in others:
        other = normalise.name_key(o["insured_name"])
        if other == key:
            matches.append({"ref": o["ref"], "broker": o["broker"], "kind": "duplicate"})
        elif SequenceMatcher(None, key, other).ratio() >= 0.8 or (
                address and o["address"] and normalise.squash(address) == normalise.squash(o["address"])):
            matches.append({"ref": o["ref"], "broker": o["broker"], "kind": "near"})
    status = "duplicate" if any(m["kind"] == "duplicate" for m in matches) else "near" if matches else "clear"
    return {"status": status, "matches": matches}
