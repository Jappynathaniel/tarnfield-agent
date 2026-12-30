"""Client for the policy system, property data and sanctions list (stand-ins in the demo)."""
from __future__ import annotations

import httpx

from app.config import settings

client: httpx.Client | None = None  # tests substitute the stand-in app here


def _client() -> httpx.Client:
    return client or httpx.Client(base_url=settings.stubs_url, timeout=20)


def policies(name: str) -> list[dict]:
    return _client().get("/policies", params={"q": name}).raise_for_status().json()


def property_data(insured: str) -> list[dict]:
    r = _client().get("/property", params={"insured": insured})
    return [] if r.status_code == 404 else r.raise_for_status().json()


def sanctions(name: str) -> bool:
    return _client().get("/sanctions", params={"name": name}).raise_for_status().json()["hit"]


def create_record(body: dict, idempotency_key: str) -> dict:
    r = _client().post("/records", json=body, params={"idempotency_key": idempotency_key})
    return r.raise_for_status().json()
