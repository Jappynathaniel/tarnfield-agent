"""Stand-in systems for the demo: policy system, property data, sanctions list.

Seeded from data/cases.yaml. In-memory: created records are lost on restart (fine for the demo;
the real hand-off target is the policy system's API).
"""
from __future__ import annotations

import uuid
from pathlib import Path

import yaml
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

CASES = yaml.safe_load((Path(__file__).parent.parent / "data" / "cases.yaml").read_text())

app = FastAPI(title="Tarnfield stand-in systems")

# ---- seed: policy system (prior policies and claims, from the cases) -------------------------
POLICIES: list[dict] = [
    {"policy_id": "TCI-P-2019-0441", "insured": "Tolland Furniture Inc", "state": "NC",
     "claims": [{"year": 2021, "amount": 310000, "cause": "fire"}]},
]
RECORDS: dict[str, dict] = {}  # idempotency_key -> record

# ---- seed: property data, built from case locations (unconfirmed by design) ----------------
PROPERTY = {
    c["insured"]: [
        {"construction": loc.get("construction"), "year_built": loc.get("year_built"),
         "sprinklered": loc.get("sprinklered"), "tiv": loc.get("tiv")}
        for loc in (c.get("locations") or [])
    ]
    for c in CASES
    if c.get("insured")  # scenario variants have no insured of their own
}

SANCTIONED = {"Sanctioned Holdings Ltd"}  # demo list; no real case matches it


class RecordIn(BaseModel):
    submission_ref: str
    insured: str
    total_tiv: float
    decision: str
    reason: str


@app.get("/health")
def health() -> dict:
    return {"ok": True, "service": "stubs"}


@app.get("/policies")
def policies(q: str) -> list[dict]:
    q = q.lower()
    return [p for p in POLICIES if q in p["insured"].lower()]


@app.get("/property")
def property_data(insured: str) -> list[dict]:
    rows = PROPERTY.get(insured)
    if rows is None:
        raise HTTPException(404, "no property data for insured")
    return [{**r, "status": "unconfirmed"} for r in rows]


@app.get("/sanctions")
def sanctions(name: str) -> dict:
    return {"name": name, "hit": name in SANCTIONED}


@app.post("/records", status_code=201)
def create_record(body: RecordIn, idempotency_key: str) -> dict:
    if idempotency_key in RECORDS:  # retries never create duplicates
        return {**RECORDS[idempotency_key], "duplicate": True}
    rec = {"record_id": str(uuid.uuid4()), **body.model_dump()}
    RECORDS[idempotency_key] = rec
    return {**rec, "duplicate": False}
