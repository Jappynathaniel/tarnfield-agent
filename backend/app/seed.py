"""Load the showcase cases through the normal intake, so the demo has real runs to show.

    cd backend && uv run python ../data/generate.py && uv run python -m app.seed
"""
from __future__ import annotations

import sys
from pathlib import Path

from app import mail
from app.db import tx
from app.main import init_db

DATA = Path(__file__).parents[2] / "data" / "generated"
SHOWCASE = ["orrin", "pike_warehouses", "delmar", "benning", "lakefront", "tolland", "kessler", "ridgeway"]
# the order above is the order of the inbox in the brief


def load(case_id: str, data: Path = DATA):
    """Deliver the case's email exactly as a broker's would arrive."""
    return mail.receive((data / case_id / "message.eml").read_bytes(), "mailbox")


if __name__ == "__main__":
    init_db()
    with tx() as conn:
        if "--if-empty" in sys.argv and conn.execute("select 1 from submissions limit 1").fetchone():
            sys.exit(0)
    for case_id in SHOWCASE:
        load(case_id)
        print("queued", case_id)
