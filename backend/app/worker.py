"""A small queue on Postgres. One job per case at a time; a crash leaves the job to be picked up again."""
from __future__ import annotations

import logging
import time

from app import decide
from app.agent.loop import wake
from app.db import tx
from app.state import IllegalTransition, transition

log = logging.getLogger("worker")


def claim() -> dict | None:
    with tx() as conn:
        return conn.execute(
            """update jobs set locked_at=now(), attempts=attempts+1 where id = (
                 select id from jobs where done_at is null and run_after <= now() and attempts < 3
                   and (locked_at is null or locked_at < now() - interval '5 minutes')
                 order by id for update skip locked limit 1)
               returning *""").fetchone()


def run_one() -> bool:
    job = claim()
    if not job:
        return False
    try:
        if job["kind"] == "hand_off":
            decide.hand_off(job["submission_id"])
        else:
            wake(job["submission_id"], job["kind"])
        with tx() as conn:
            conn.execute("update jobs set done_at=now() where id=%s", (job["id"],))
    except Exception as e:
        log.exception("job %s failed", job["id"])
        with tx() as conn:
            conn.execute("update jobs set locked_at=null, last_error=%s, run_after=now() + interval '30 seconds' "
                         "where id=%s", (str(e)[:500], job["id"]))
        if job["attempts"] >= 3:
            _give_up(job, e)
    return True


def _give_up(job: dict, error: Exception) -> None:
    try:
        with tx() as conn:
            transition(conn, job["submission_id"], "needs_review", "system", "worker",
                       {"reason": f"failed three times: {type(error).__name__}"})
    except IllegalTransition:
        pass  # already with a person, or finished


def forever() -> None:
    while True:
        try:
            if not run_one():
                time.sleep(2)
        except Exception:
            log.exception("worker loop")
            time.sleep(10)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    forever()
