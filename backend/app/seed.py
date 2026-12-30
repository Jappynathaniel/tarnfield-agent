"""Load the showcase cases through the normal intake, so the demo has real runs to show.

    cd backend && uv run python ../data/generate.py && uv run python -m app.seed
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from app import ingest
from app.config import settings
from app.db import tx
from app.main import init_db

DATA = Path(__file__).parents[2] / "data" / "generated"
SHOWCASE = ["kessler", "orrin", "benning", "ridgeway", "delmar", "lakefront", "tolland", "pike_warehouses"]


def files_in(folder: Path) -> list[tuple[str, bytes]]:
    return [(p.name, p.read_bytes()) for p in sorted(folder.iterdir()) if p.is_file() and p.name != "expected.json"]


def load(case_id: str, data: Path = DATA):
    folder = data / case_id
    meta = json.loads((folder / "expected.json").read_text())
    with tx() as conn:
        if dup := meta.get("duplicate_of"):  # the same business, sent first by another broker
            earlier = datetime.now(ZoneInfo(settings.timezone)) - timedelta(days=dup["received_days_ago"])
            ingest.create_submission(conn, dup["broker"], meta["subject"], files_in(folder / "prior"), "seed", earlier)
        return ingest.create_submission(conn, meta["broker"], meta["subject"], files_in(folder), "seed")


if __name__ == "__main__":
    init_db()
    with tx() as conn:
        if "--if-empty" in sys.argv and conn.execute("select 1 from submissions limit 1").fetchone():
            sys.exit(0)
    for case_id in SHOWCASE:
        load(case_id)
        print("queued", case_id)
