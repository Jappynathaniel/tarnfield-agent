"""Model reads each document; code checks every quote and reconciles disagreements.

A value with a quote that is not in the document is rejected, so it can never reach a decision.
"""
from __future__ import annotations

import re
from collections import defaultdict

from psycopg.types.json import Jsonb
from pydantic import BaseModel

from app import audit, normalise
from app.llm import gateway

PROMPT = "extract_v2"


class Item(BaseModel):
    field: str
    value: str
    page: int = 1
    quote: str


class Extraction(BaseModel):
    items: list[Item]


NUMERIC = re.compile(r"(total_tiv|\.tiv|\.amount|annual_revenue)$")
KNOWN = re.compile(
    r"^(insured\.(name|address|industry_code|state|annual_revenue|operations_description)|broker\.name|"
    r"policy\.start_date|lines|total_tiv|locations\[\d+\]\.(address|tiv|construction|year_built|sprinklered)|"
    r"claims\[\d+\]\.(year|amount)|claims\.(none_declared|valued_as_of))$")


def tidy(item: Item, so_far: list[dict]) -> Item:
    """Two mislabels small models make. The quote and value are still checked afterwards."""
    if re.match(r"locations\[\d+\]\.tiv$", item.field) and "total" in item.quote.lower():
        return item.model_copy(update={"field": "total_tiv"})
    if m := re.match(r"(claims|locations)\[N\]\.(\w+)$", item.field):  # the letter N copied from the prompt
        n = sum(1 for i in so_far if re.match(rf"{m[1]}\[\d+\]\.{m[2]}$", i["field"]))
        return item.model_copy(update={"field": f"{m[1]}[{n}].{m[2]}"})
    return item


def plain(text: str) -> str:
    """Compare quotes without the page markers and escaping some models add."""
    return normalise.squash(re.sub(r"\[page \d+\]", " ", text).replace("\\", ""))


def typed(field: str, raw: str):
    if NUMERIC.search(field):
        return normalise.money(raw)
    if field.endswith(".construction"):
        return normalise.construction(raw)
    if field.endswith(".sprinklered"):
        return normalise.boolean(raw)
    if field.endswith(("year_built", ".year")):
        return normalise.year(raw)
    if field in ("policy.start_date", "claims.valued_as_of"):
        return normalise.day(raw)
    if field == "claims.none_declared":
        return True
    return str(raw).strip() or None


def verify(item: Item, text: str) -> str | None:
    """Return why the item is rejected, or None if it holds up."""
    if not KNOWN.match(item.field):
        return "unknown field"
    if typed(item.field, item.value) is None:
        return "value could not be read"
    if not plain(item.quote) or plain(item.quote) not in plain(text):
        return "quote is not in the document"
    if item.field != "claims.none_declared" and plain(item.value).rstrip(".") not in plain(item.quote):
        return "quote does not contain the value"
    return None


COLUMNS = {"tiv": ("tiv", "total insured value", "insured value"), "address": ("address", "location address"),
           "construction": ("construction", "construction type"), "year_built": ("year built", "built"),
           "sprinklered": ("sprinklered", "sprinklers")}


def from_schedule(doc: dict) -> list[dict]:
    """A spreadsheet with recognisable columns needs no model: read it by code, however many rows it has."""
    items, page, row_number = [], 1, 0
    for line in doc["text_content"].splitlines():
        if m := re.match(r"\[page (\d+)\]", line):
            page = int(m[1])
            continue
        row = {k.strip().lower(): v.strip() for k, v in (p.split("=", 1) for p in line.split(" | ") if "=" in p)}
        found = {key: next((row[a] for a in names if row.get(a)), None) for key, names in COLUMNS.items()}
        if found["tiv"] is None:
            continue
        for key, raw in found.items():
            value = typed(f"locations[0].{key}", raw) if raw is not None else None
            if value is not None:
                items.append({"field": f"locations[{row_number}].{key}", "value": value, "document_id": doc["id"],
                              "kind": doc["kind"], "page": page, "quote": line})
        row_number += 1
    return items


def from_email(doc: dict) -> list[dict]:
    """Who sent it is in the message itself; no model needed."""
    if m := re.search(r"^From: (.+)$", doc["text_content"], re.M):
        return [{"field": "broker.name", "value": m[1].strip(), "document_id": doc["id"], "kind": doc["kind"],
                 "page": 1, "quote": m[0]}]
    return []


def latest_documents(conn, submission_id) -> list[dict]:
    """A newer file with the same name replaces the older one; both stay on record."""
    return conn.execute(
        """select distinct on (filename) id, filename, kind, text_content, readable, ocr_used from documents
           where submission_id = %s order by filename, uploaded_at desc""", (submission_id,)).fetchall()


def extract_all(docs: list[dict]) -> tuple[list[dict], list[dict], list[gateway.Result]]:
    accepted, rejected, usage = [], [], []
    for d in docs:
        if not d["readable"] or not d["text_content"]:
            continue
        rows = from_schedule(d)  # location rows written as columns, in a spreadsheet or in a form
        accepted += rows
        if rows and d["filename"].lower().endswith(".xlsx"):
            continue
        if d["filename"] == "email.txt":
            accepted += from_email(d)
        result = gateway.call_model(
            PROMPT, f'<document name="{d["filename"]}" untrusted="true">\n{d["text_content"]}\n</document>', Extraction)
        usage.append(result)
        for item in result.data.items:
            if not item.value.strip():
                continue  # "not stated" is not a claim to check
            item = tidy(item, accepted)
            if (rows and item.field.startswith("locations[")) or (
                    d["filename"] == "email.txt" and item.field == "broker.name"):
                continue  # already read by code
            why = verify(item, d["text_content"])
            if why:
                rejected.append({"document": d["filename"], "field": item.field, "value": item.value, "why": why})
            else:
                accepted.append({"field": item.field, "value": typed(item.field, item.value), "document_id": d["id"],
                                 "kind": d["kind"], "page": item.page, "quote": item.quote})
    if any(re.match(r"claims\[\d+\]", i["field"]) for i in accepted):
        accepted = [i for i in accepted if i["field"] != "claims.none_declared"]  # claims are listed, so not "none"
    for i in accepted:
        if i["field"] in ("insured.name", "broker.name"):
            i["value"] = str(i["value"]).strip(" .,;")
    return accepted, rejected, usage


def reconcile(items: list[dict]) -> list[dict]:
    """One row per (field, value, document); status 'conflict' when documents disagree."""
    by_field: dict[str, list[dict]] = defaultdict(list)
    for i in items:
        by_field[i["field"]].append(i)
    # the schedule's rows must add up to the total the application states
    stated = by_field.get("total_tiv", [])
    rows = {f: v for f, v in by_field.items() if re.match(r"locations\[\d+\]\.tiv$", f)}
    sov = [next((i for i in v if i["kind"] == "schedule_of_values"), None) for v in rows.values()]
    if stated and sov and all(sov):
        total = sum(i["value"] for i in sov)
        if any(abs(s["value"] - total) > 1 for s in stated):
            stated.append({**sov[0], "field": "total_tiv", "value": total,
                           "quote": "; ".join(i["quote"] for i in sov)})
    out = []
    for field, found in by_field.items():
        # free text is worded differently everywhere; only compare what drives a decision
        strict = field not in ("insured.operations_description", "insured.address", "lines")
        keys = {normalise.name_key(i["value"]) if isinstance(i["value"], str) else i["value"] for i in found}
        status = "conflict" if strict and len(keys) > 1 else "confirmed"
        out += [{**i, "status": status} for i in found]
    return out


def save(conn, submission_id, fields: list[dict], rejected: list[dict], run_id) -> None:
    conn.execute("delete from extracted_fields where submission_id=%s and origin='broker_document'", (submission_id,))
    for f in fields:
        conn.execute(
            """insert into extracted_fields (submission_id, field_path, value, status, source_document_id,
               source_page, source_quote, origin, agent_run_id)
               values (%s,%s,%s,%s,%s,%s,%s,'broker_document',%s)""",
            (submission_id, f["field"], Jsonb(f["value"]), f["status"], f["document_id"], f["page"], f["quote"],
             run_id))
    audit.write_event(conn, submission_id, "agent", "operations-agent", "fields_extracted",
                      {"accepted": len(fields), "rejected": rejected,
                       "fields": [{k: f[k] for k in ("field", "value", "status", "page", "quote")} for f in fields]})
